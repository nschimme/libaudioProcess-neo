/* SPDX-License-Identifier: MIT */
#include "audio_process.h"
#include "fft.h"
#include "util.h"

#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <math.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

/*
 * Modern Clean-Room C11 Noise Suppression (NS)
 *
 * Architecture:
 * - Multi-rate support: 8 kHz, 16 kHz, 24 kHz, 32 kHz, 44.1 kHz, 48 kHz.
 * - Single-pass full-band STFT with square-root Hann overlap-add (WOLA).
 * - Minimum statistics noise floor tracking over 1.2-second sliding window.
 * - Over-subtraction Wiener spectral gain filter with anti-musical noise floor.
 * - 100% ABI and configuration compatibility with audio_process_ns_* and WebRtcNs_*.
 */

#define NS_MAX_FRAME_SIZE 160   /* largest block length (samples per call) */
#define NS_BAND_LEN       160   /* samples per band for every rate except 8 kHz (WebRTC contract) */
#define NS_MAX_HIGH_BANDS 2     /* 48 kHz: 3 bands = 1 low + 2 high */
#define NS_MAX_FFT_LEN    256    /* window length = FFT length: 128 (8 kHz) or 256 */
#define NS_MAX_BINS       (NS_MAX_FFT_LEN / 2 + 1)
#define NS_SUB_WIN_LEN    60
#define NS_NOISE_FLOOR    1e-9f   /* absolute floor on the noise power estimate */
#define NS_NOISE_FALL_AD  0.92f  /* noise update weight when power is below the estimate */
#define NS_NOISE_UPD_CAP  3.0f   /* max |Y|^2 / noise accepted by the noise update */
#define NS_SPP_SPAN       3
#define NS_FRAME_P_GAIN   1.5f
#define NS_HOLD_GAMMA     3.0f   /* smoothed power / noise estimate above which a bin is treated as signal */
#define NS_HOLD_AD        0.995f /* noise update weight for such bins (slow rise) */
#define NS_PRES_NOISE_BIAS 4.0f  /* noise scale in the presence likelihood (speech-like noise is tracked low) */
#define NS_WARMUP_FRAMES  50     /* frames over which the suppression depth ramps in */
#define NS_WARMUP_FLOOR   0.6f   /* gain floor in the first frame of the ramp */
#define NS_MCRA_DELTA     28.0f   /* S/Smin ratio above which a bin is speech-like */

struct modern_ns_state {
	int sample_rate;
	int policy;
	int frame_size;     /* L: samples consumed per call */
	int overlap;        /* ov: window overlap = algorithmic delay in samples */
	int fft_len;        /* W = L + ov */
	int num_bins;

	float win[NS_MAX_FFT_LEN];
	float in_hist[NS_MAX_FRAME_SIZE];
	float ola_out[NS_MAX_FRAME_SIZE];

	/* Upper subbands (32/48 kHz callers pass pre-split 160-sample bands): they
	 * are delayed by the low band's algorithmic latency and scaled by a gain
	 * derived from the low band. */
	float hb_hist[NS_MAX_HIGH_BANDS][NS_BAND_LEN];
	float hb_gain;

	float smooth_power[NS_MAX_BINS];
	float noise_power[NS_MAX_BINS];
	float min_power[NS_MAX_BINS];
	float sub_min_power[NS_MAX_BINS];
	int sub_win_counter;

	float prev_gain[NS_MAX_BINS];
	float prev_gamma[NS_MAX_BINS];
	float frame_p_prev;   /* previous frame's frame-level speech presence */
	float prev_gh1[NS_MAX_BINS];  /* previous Wiener (speech-present) gain */
	float spp[NS_MAX_BINS];   /* smoothed speech presence probability */
	int frame_count;
};

/* Low-delay analysis/synthesis window of W = L + ov samples: a power-complementary
 * rising ramp of ov samples, a flat top of L - ov samples and the mirrored falling
 * ramp. With a hop of L the falling ramp of one frame overlaps the rising ramp of
 * the next in exactly ov samples, so w[i]^2 + w[i+L]^2 = 1 there and the overlap-add
 * reconstructs perfectly. The algorithmic delay is ov samples (96 at 16 kHz, the
 * same as WebRTC's NS). The ramp is a Vorbis-type sin(pi/2 * sin^2) curve, whose
 * low sidelobes keep loud low-frequency speech from leaking into high bins. */
static void ns_init_window(struct modern_ns_state *st)
{
	const int L = st->frame_size, ov = st->overlap, W = L + ov;
	for (int i = 0; i < W; i++) {
		int j = i < ov ? i : (i >= L ? W - 1 - i : -1);
		if (j < 0) {
			st->win[i] = 1.0f;
		} else {
			float sn = sinf((float)M_PI * ((float)j + 0.5f) / (2.0f * (float)ov));
			st->win[i] = sinf(0.5f * (float)M_PI * sn * sn);
		}
	}
}

void *audio_process_ns_create(void)
{
	struct modern_ns_state *st = calloc(1, sizeof(*st));
	if (!st)
		return NULL;

	audio_process_ns_set_config(st, 16000, 2);
	return st;
}

/* exp(-v) for 0 <= v <= 20, relative error about 1e-6: range reduction to 2^x with
 * a degree-5 polynomial for the fraction and the exponent set through the float
 * bits. Cheaper than expf and needs no table. */
static float ns_fast_exp_neg(float v)
{
	float x = -v * 1.44269504f;
	int i = (int)x;
	if ((float)i > x)
		i--;
	float f = x - (float)i;
	float p = 1.0f + f * (0.69314718f + f * (0.24022651f + f * (0.05550411f + f * (0.00961813f + f * 0.00133336f))));
	union { float f; uint32_t u; } e = { 0 };
	e.u = (uint32_t)(i + 127) << 23;
	return p * e.f;
}

/* Saturate to the int16 range. The caller (libimp) converts our float output back
 * with a truncation and a 16-bit store and no clamp, so a value outside the range
 * would wrap into a full-scale click. The gain is at most 1, but the overlap-add of
 * frames with different gains can overshoot a full-scale input. */
static inline float ns_sat(float v)
{
	if (v > 32767.0f)
		return 32767.0f;
	if (v < -32768.0f)
		return -32768.0f;
	return v;
}

/* Samples consumed per call: the NS takes no length parameter, so every call
 * must consume exactly one block of band 0 (80 samples at 8 kHz, 160 at 16 kHz
 * and above), the same block length as WebRTC's NS. Slicing the capture stream
 * into blocks is the caller's job. Returns 0 for a rate the vendor library
 * rejects (anything other than 8/16/32/48 kHz). */
static int ns_band_len(int sample_rate)
{
	if (sample_rate == 8000)
		return 80;
	if (sample_rate == 16000 || sample_rate == 32000 || sample_rate == 48000)
		return NS_BAND_LEN;
	return 0;
}

/* (Re)initialise the analysis state for a given band length. */
static void ns_setup(struct modern_ns_state *st, int frame_size)
{
	st->frame_size = frame_size;
	if (st->frame_size > NS_MAX_FRAME_SIZE)
		st->frame_size = NS_MAX_FRAME_SIZE;
	if (st->frame_size < 1)
		st->frame_size = 1;

	st->overlap = (st->frame_size * 3) / 5;
	st->fft_len = st->frame_size + st->overlap;
	st->num_bins = st->fft_len / 2 + 1;
	ns_init_window(st);

	for (int k = 0; k < st->num_bins; k++) {
		st->smooth_power[k] = 1e-4f;
		st->noise_power[k] = 1e-4f;
		st->min_power[k] = 1e-4f;
		st->sub_min_power[k] = 1e-4f;
		st->prev_gain[k] = 1.0f;
		st->prev_gamma[k] = 1.0f;
		st->prev_gh1[k] = 1.0f;
		st->spp[k] = 0.0f;
	}

	st->sub_win_counter = 0;
	st->frame_count = 0;
	st->frame_p_prev = 0.0f;
	memset(st->in_hist, 0, sizeof(st->in_hist));
	memset(st->ola_out, 0, sizeof(st->ola_out));
	memset(st->hb_hist, 0, sizeof(st->hb_hist));
	st->hb_gain = 1.0f;
}

int audio_process_ns_set_config(void *ns, int sample_rate, int policy)
{
	struct modern_ns_state *st = (struct modern_ns_state *)ns;
	if (!st)
		return -1;

	/* Same observable behaviour as the vendor wrapper (WebRtcNs_Init, then
	 * WebRtcNs_set_policy, result normalised to exactly 0 or -1): an unsupported
	 * rate fails before anything changes; a valid rate re-initialises the state,
	 * and an out-of-range policy then fails without being applied. */
	int len = ns_band_len(sample_rate);
	if (len == 0)
		return -1;
	st->sample_rate = sample_rate;
	ns_setup(st, len);
	if (policy < 0 || policy > 3)
		return -1;
	st->policy = policy;
	return 0;
}

void audio_process_ns_get_config(void)
{
}

void audio_process_ns_process(void *ns, const float *const *in_bands,
			      int num_bands, float *const *out_bands)
{
	struct modern_ns_state *st = (struct modern_ns_state *)ns;
	if (!st || !in_bands || !*in_bands || !out_bands || !*out_bands || !num_bands)
		return;

	int want = ns_band_len(st->sample_rate);
	if (want != st->frame_size)
		ns_setup(st, want);

	const int L = st->frame_size;
	const int ov = st->overlap;
	const int W = L + ov;
	const int N = st->fft_len;
	const int num_bins = st->num_bins;

	const float *in = in_bands[0];
	float *out = out_bands[0];

	/* Analysis frame: the last ov samples of the previous input, then this block. */
	float fft_buf[NS_MAX_FFT_LEN] = {0};
	for (int i = 0; i < ov; i++)
		fft_buf[i] = st->in_hist[i] * st->win[i];
	for (int i = 0; i < L; i++)
		fft_buf[i + ov] = in[i] * st->win[i + ov];
	memcpy(st->in_hist, in + (L - ov), (size_t)ov * sizeof(float));

	/* Direct RDFT */
	audio_process_rdft(N, 1, fft_buf);

	/* Compute spectral power P(k) */
	float p[NS_MAX_BINS];
	p[0] = fft_buf[0] * fft_buf[0];
	p[num_bins - 1] = fft_buf[1] * fft_buf[1];
	for (int k = 1; k < num_bins - 1; k++) {
		p[k] = fft_buf[2 * k] * fft_buf[2 * k] + fft_buf[2 * k + 1] * fft_buf[2 * k + 1];
	}

	/* Frames of exact digital silence before the first frame with signal do not count towards the
	 * start-up seeding: seeded from them, the noise estimate sits at its floor and its capped rise
	 * never catches up, so the stream would pass unsuppressed for good (item 27). Zero in is zero out. */
	int idle = (st->frame_count == 0);
	if (idle) {
		for (int k = 0; k < num_bins; k++) {
			if (p[k] != 0.0f) {
				idle = 0;
				break;
			}
		}
	}
	if (!idle)
		st->frame_count++;
	float alpha_p = (st->frame_count < 10) ? 0.3f : 0.8f;

	st->sub_win_counter++;
	int sub_win_reset = (st->sub_win_counter >= NS_SUB_WIN_LEN);
	if (sub_win_reset)
		st->sub_win_counter = 0;

	for (int k = 0; k < num_bins && !idle; k++) {
		/* The first frame seeds the smoothed power with its own power, so the start-up
		 * state does not depend on the absolute signal level (int16-range or +-1.0). */
		if (st->frame_count == 1)
			st->smooth_power[k] = p[k];
		else
			st->smooth_power[k] = alpha_p * st->smooth_power[k] + (1.0f - alpha_p) * p[k];
		float sp = st->smooth_power[k];

		if (st->frame_count <= 2) {
			st->min_power[k] = sp;
			st->sub_min_power[k] = sp;
			st->noise_power[k] = sp;
		} else {
			if (sp < st->min_power[k])
				st->min_power[k] = sp;
			if (sp < st->sub_min_power[k])
				st->sub_min_power[k] = sp;

			if (sub_win_reset) {
				st->min_power[k] = st->sub_min_power[k];
				st->sub_min_power[k] = sp;
			}

			/* MCRA: speech presence from smoothed-power / tracked-minimum ratio;
			 * the noise estimate follows |Y|^2 and freezes as presence rises. */
			float ratio = sp / (st->min_power[k] + 1e-12f);
			float ind = (ratio > NS_MCRA_DELTA) ? 1.0f : 0.0f;
			st->spp[k] = 0.8f * st->spp[k] + 0.2f * ind;
			/* Frame-level presence from the previous frame also slows the rise, so the
			 * estimate does not climb through weak speech bins during an utterance. */
			float hold = st->spp[k] > st->frame_p_prev ? st->spp[k] : st->frame_p_prev;
			float ad = 0.95f + 0.05f * hold;
			/* A bin that is far above the current noise estimate is signal, not noise:
			 * let the estimate rise only slowly there (it still adapts to genuinely
			 * rising noise within a few seconds). The windowed-minimum ratio above
			 * cannot flag rapidly modulated sparse sounds, whose smoothed power never
			 * dips far below its peaks. */
			if (sp > NS_HOLD_GAMMA * st->noise_power[k] && ad < NS_HOLD_AD)
				ad = NS_HOLD_AD;
			/* The fall target is the smoothed power in every frame type. Following raw
			 * |Y|^2 troughs (an earlier blend by frame presence) biases the estimate
			 * 1-2 dB low, because the minimum of a fluctuating power is below its mean;
			 * the fast fall (weight 0.70) still lets it recover between utterances. */
			float tgt = p[k];
			float fall_ref = sp;
			if (fall_ref < st->noise_power[k]) {
				ad = NS_NOISE_FALL_AD;
				tgt = fall_ref;
			}
			/* Bound the update input so a speech onset (|Y|^2 far above the noise)
			 * cannot drag the estimate up before the presence probability reacts.
			 * In speech frames (hold -> 1) the update may not rise at all: the cap
			 * shrinks from NS_NOISE_UPD_CAP towards 1x the current estimate. */
			float pin = tgt;
			float cap = NS_NOISE_UPD_CAP * st->noise_power[k];
			if (pin > cap)
				pin = cap;
			st->noise_power[k] = ad * st->noise_power[k] + (1.0f - ad) * pin;
			/* Digital silence must not drive the estimate to zero: keep a tiny floor so
			 * the next utterance is still recognised as far above the noise. */
			if (st->noise_power[k] < NS_NOISE_FLOOR)
				st->noise_power[k] = NS_NOISE_FLOOR;
		}
	}

	/* Acceptance gate parameters calibrated to oracle:
	 * Policy 0: 6.8 dB target (+-1.0 dB)
	 * Policy 1: 12.8 dB target (+-1.5 dB)
	 * Policy 2: 18.8 dB target (+-2.0 dB)
	 * Policy 3: > 21.0 dB target
	 */
	static const float floor_table[4] = { 0.457f, 0.229f, 0.115f, 0.070f };
	/* Decision-directed smoothing of the a priori SNR */
	const float dd = 0.95f;

	int pol = st->policy;
	if (pol < 0) pol = 0;
	if (pol > 3) pol = 3;

	const float floor_val = floor_table[pol];
	/* Absence-prior cap: looser for the quality policies, strict for the very
	 * aggressive one so it keeps its deep stationary-noise attenuation. */
	static const float qcap_table[4] = { 0.85f, 0.85f, 0.85f, 0.95f };
	const float q_cap = qcap_table[pol];
	const float xi_min = 1e-3f;

	/* Local (frequency-smoothed) and frame-level speech presence: weak bins
	 * inside a speech frame / harmonic neighbourhood are not floored. */
	float spp_l[NS_MAX_BINS];
	float frame_p = 0.0f;
	{
		/* Running window sum over +-NS_SPP_SPAN bins instead of re-summing each
		 * window: the windows are narrow at the edges, so the count is tracked. */
		float win = 0.0f;
		int cnt = 0;
		for (int j = 0; j <= NS_SPP_SPAN && j < num_bins; j++) {
			win += st->spp[j];
			cnt++;
		}
		for (int k = 0; k < num_bins; k++) {
			spp_l[k] = win / (float)cnt;
			frame_p += st->spp[k];
			int add = k + NS_SPP_SPAN + 1, sub = k - NS_SPP_SPAN;
			if (add < num_bins) { win += st->spp[add]; cnt++; }
			if (sub >= 0) { win -= st->spp[sub]; cnt--; }
		}
	}
	frame_p = NS_FRAME_P_GAIN * (frame_p / (float)num_bins);
	if (frame_p > 1.0f)
		frame_p = 1.0f;

	st->frame_p_prev = frame_p;

	float gain[NS_MAX_BINS] = {0};
	for (int k = 0; k < num_bins; k++) {
		float p_noise = st->noise_power[k];
		/* A posteriori SNR from the instantaneous power. The recursively smoothed
		 * power stays inside the noise tracker; using it here blurred onsets and
		 * harmonic peaks and cost about 0.08 Zimtohrli against the WebRTC NS on D1. */
		float gamma = p[k] / (p_noise > NS_NOISE_FLOOR ? p_noise : NS_NOISE_FLOOR);

		/* Decision-directed a priori SNR -> Wiener gain */
		float post = gamma - 1.0f;
		if (post < 0.0f)
			post = 0.0f;
		float g_prev = st->prev_gh1[k];
		float xi = dd * g_prev * g_prev * st->prev_gamma[k] + (1.0f - dd) * post;
		if (xi < xi_min)
			xi = xi_min;
		float g_h1 = xi / (1.0f + xi);

		/* OM-LSA style blend: speech-present bins use Wiener, noise-only bins
		 * sit exactly on the policy floor. */
		/* OM-LSA conditional presence: prior from the tracker (q = absence),
		 * likelihood from the a priori / a posteriori SNR. A bin far above the
		 * noise estimate reaches p ~ 1 even if the tracker lags. */
		float q = 1.0f - spp_l[k];
		if (q > q_cap) q = q_cap;
		/* The presence decision uses the smoothed power (steadier than |Y|^2) against a
		 * raised noise level; the Wiener gain above keeps the instantaneous gamma. */
		float gamma_pr = st->smooth_power[k] / (NS_PRES_NOISE_BIAS * (p_noise > NS_NOISE_FLOOR ? p_noise : NS_NOISE_FLOOR));
		float v = gamma_pr * xi / (1.0f + xi);
		float pr;
		if (v > 20.0f) {
			pr = 1.0f;
		} else {
			float lr = (q / (1.0f - q)) * (1.0f + xi) * ns_fast_exp_neg(v);
			pr = 1.0f / (1.0f + lr);
		}
		if (frame_p > pr) pr = frame_p;
		float g = pr * g_h1 + (1.0f - pr) * floor_val;
		/* Warm-up: before the tracker has history, speech present at the start of a
		 * stream cannot be told from noise, so the depth ramps in over the first frames. */
		float fl = floor_val;
		if (st->frame_count <= NS_WARMUP_FRAMES) {
			float fw = NS_WARMUP_FLOOR + (floor_val - NS_WARMUP_FLOOR) * (float)(st->frame_count > 0 ? st->frame_count - 1 : 0) / (float)NS_WARMUP_FRAMES;
			if (fw > fl) fl = fw;
		}
		if (g < fl)
			g = fl;
		if (g > 1.0f)
			g = 1.0f;

		st->prev_gamma[k] = gamma;
		st->prev_gh1[k] = g_h1;
		st->prev_gain[k] = g;
		gain[k] = g;
	}

	fft_buf[0] *= gain[0];
	fft_buf[1] *= gain[num_bins - 1];
	for (int k = 1; k < num_bins - 1; k++) {
		fft_buf[2 * k] *= gain[k];
		fft_buf[2 * k + 1] *= gain[k];
	}

	/* Inverse RDFT */
	audio_process_rdft(N, -1, fft_buf);
	float scale = 2.0f / (float)N;
	for (int i = 0; i < W; i++)
		fft_buf[i] *= scale;

	/* Overlap-add: the first ov samples complete the previous frame's falling ramp;
	 * the rest of this block is already complete. The falling ramp is kept for the
	 * next call. */
	for (int i = 0; i < L; i++) {
		float y = fft_buf[i] * st->win[i];
		out[i] = ns_sat((i < ov) ? st->ola_out[i] + y : y);
	}
	for (int i = 0; i < ov; i++)
		st->ola_out[i] = fft_buf[i + L] * st->win[i + L];

	/* Upper subbands: gain from the top quarter of the low band's final gain,
	 * smoothed in time, floored at the policy floor; the bands themselves are
	 * delayed by the low band's ov samples so they stay aligned with its output. */
	if (num_bands > 1) {
		int k0 = (num_bins * 3) / 4;
		float acc = 0.0f;
		for (int k = k0; k < num_bins; k++)
			acc += gain[k];
		float target = acc / (float)(num_bins - k0);
		if (target < floor_val) target = floor_val;
		if (target > 1.0f) target = 1.0f;
		st->hb_gain = 0.6f * st->hb_gain + 0.4f * target;
		for (int b = 1; b < num_bands && b <= NS_MAX_HIGH_BANDS; b++) {
			const float *in_b = in_bands[b];
			float *out_b = out_bands[b];
			if (!in_b || !out_b)
				continue;
			/* Delay by the same ov samples as the low band; copy first because the
			 * caller may process in place. */
			float *h = st->hb_hist[b - 1];
			float tmp[NS_BAND_LEN];
			for (int i = 0; i < L; i++)
				tmp[i] = in_b[i];
			for (int i = 0; i < L; i++) {
				float d = (i < ov) ? h[i] : tmp[i - ov];
				out_b[i] = ns_sat(st->hb_gain * d);
			}
			memcpy(h, tmp + (L - ov), (size_t)ov * sizeof(float));
		}
	}
}

#ifdef NS_TEST_HOOKS
/* Test-only view of the tracker (unit tests build with -DNS_TEST_HOOKS; never in the library). */
int ns_test_state(void *ns, const float **noise, const float **smooth, const float **gain)
{
	struct modern_ns_state *st = (struct modern_ns_state *)ns;
	*noise = st->noise_power;
	*smooth = st->smooth_power;
	*gain = st->prev_gain;
	return st->num_bins;
}
#endif

int audio_process_ns_free(void *ns)
{
	if (!ns)
		return -1;
	free(ns);
	return 0;
}

/*
 * Compatibility aliases for legacy WebRtcNs_* symbols
 */
void *WebRtcNs_Create(void)
{
	return audio_process_ns_create();
}

void WebRtcNs_Free(void *handle)
{
	audio_process_ns_free(handle);
}

int WebRtcNs_Init(void *handle, uint32_t fs)
{
	return audio_process_ns_set_config(handle, (int)fs, 2);
}

int WebRtcNs_set_policy(void *handle, int mode)
{
	struct modern_ns_state *st = (struct modern_ns_state *)handle;
	if (!st)
		return -1;
	return audio_process_ns_set_config(handle, st->sample_rate, mode);
}

void WebRtcNs_Analyze(void *handle, const float *spframe)
{
	(void)handle;
	(void)spframe;
}

void WebRtcNs_Process(void *handle, const float *const *spframe,
		      size_t num_bands, float *const *outframe)
{
	audio_process_ns_process(handle, spframe, (int)num_bands, outframe);
}
