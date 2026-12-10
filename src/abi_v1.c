/* SPDX-License-Identifier: MIT */
/*
 * v1: the frozen vendor ABI (src/libaudioProcess.map, scripts/check_abi.sh).
 * Argument translation, the vendor state-pointer overlays and the legacy
 * defaults only; the algorithms are in the core (core.h).
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "audio_process.h"
#include "audio_process_internal.h"
#include "biquad.h"
#include "config.h"
#include "core.h"
#include "drc_eq_internal.h"

#define V1_AGC_MODE_DEFAULT 2 /* adaptive digital */

/* ---- AEC ---- */

void *audio_process_aec_create(int sample_rate, const char *profile_path)
{
	struct aec_handle *h = calloc(1, sizeof(*h));
	if (!h)
		return NULL;

	h->magic = AEC_MAGIC;
	h->sample_rate = sample_rate;

	struct aec_config cfg;
	config_load(profile_path, &cfg);

	h->far_gain = cfg.far_gain;
	h->near_gain = cfg.near_gain;

	h->aec = aec_core_create(sample_rate, &cfg);
	if (!h->aec) {
		free(h);
		return NULL;
	}
	return h;
}

int audio_process_aec_process(struct aec_handle *h, struct aec_frame *f)
{
	if (!h || h->magic != AEC_MAGIC || !f || !h->aec)
		return -1;

	int bytes_per_10ms = (h->sample_rate * 2) / 100;
	if (bytes_per_10ms == 0)
		return -1;

	/* the vendor shape: whole 10 ms frames, the rest of num_bytes is ignored */
	int num_frames = f->num_bytes / bytes_per_10ms;
	int n10 = h->sample_rate / 100;
	for (int i = 0; i < num_frames; i++)
		aec_core_process(h->aec, f->far + i * n10, f->near + i * n10, n10);
	return 0;
}

int audio_process_aec_free(struct aec_handle *h)
{
	if (!h || h->magic != AEC_MAGIC)
		return -1;

	aec_core_free(h->aec);
	h->aec = NULL;
	free(h);
	return 0;
}

/* ---- AGC (the vendor defaults: levels 0-255, adaptive digital, target 3, gain 9, limiter on, 16 kHz) ---- */

void *audio_process_agc_create(void)
{
	return agc_core_create(16000, 0, 255, V1_AGC_MODE_DEFAULT,
			       (WebRtcAgcConfig){ 3, 9, 1 });
}

int audio_process_agc_set_config(void *agc, int min_level, int max_level,
				 int mode, int sample_rate,
				 WebRtcAgcConfig config)
{
	(void)mode; /* v1 ignores the vendor mode (§4.6 item 24): the adaptive path always runs */
	return agc_core_configure(agc, min_level, max_level, V1_AGC_MODE_DEFAULT,
				  sample_rate > 0 ? sample_rate : 16000, config);
}

void audio_process_agc_get_config(void *agc, WebRtcAgcConfig *out)
{
	agc_core_get_config(agc, out);
}

int audio_process_agc_process(void *agc, const int16_t *const *in_near,
			      size_t num_bands, size_t samples,
			      int16_t *const *out, int32_t in_mic_level,
			      int32_t *out_mic_level, int16_t echo,
			      uint8_t *saturation_warning)
{
	(void)echo;
	return agc_core_process_adaptive(agc, in_near, num_bands, samples, out,
					 in_mic_level, out_mic_level, saturation_warning);
}

int audio_process_agc_free(void *agc)
{
	if (!agc)
		return -1;
	agc_core_free(agc);
	return 0;
}

/* ---- NS (default 16 kHz, policy 2) ---- */

void *audio_process_ns_create(void)
{
	return ns_core_create(16000, 2);
}

int audio_process_ns_set_config(void *ns, int sample_rate, int policy)
{
	return ns_core_configure(ns, sample_rate, policy);
}

void audio_process_ns_get_config(void)
{
}

void audio_process_ns_process(void *ns, const float *const *in_bands,
			      int num_bands, float *const *out_bands)
{
	ns_core_process(ns, in_bands, num_bands, out_bands);
}

int audio_process_ns_free(void *ns)
{
	if (!ns)
		return -1;
	ns_core_free(ns);
	return 0;
}

/* ---- HPF: the vendor allocates the state and passes it to every call. A float biquad (28 bytes) is overlaid on
 * its 32-byte buffer; hpf_create only fills it, and the filter is designed on the first process call
 * (300 Hz at 16 kHz: speech HPF that removes DC and rumble). ---- */

#define V1_HPF_CUTOFF_HZ 300
#define V1_HPF_RATE 16000

static inline void set_w16(int16_t *ptr, int16_t val, int count)
{
	if (!ptr || count <= 0)
		return;
	for (int i = 0; i < count; i++)
		ptr[i] = val;
}

void audio_process_hpf_create(int16_t *state_x, int16_t *state_y,
			      int16_t init_x, int16_t init_y,
			      int count_x, int count_y)
{
	set_w16(state_x, init_x, count_x);
	set_w16(state_y, init_y, count_y);
}

int audio_process_hpf_process(int16_t *state, int16_t *data, int num_samples)
{
	if (!state || !data)
		return -1;

	struct biquad *bq = (struct biquad *)state;

	if (bq->b0 == 0.0f)
		hpf_core_design(bq, V1_HPF_RATE, V1_HPF_CUTOFF_HZ);

	hpf_core_process(bq, data, num_samples);
	return 0;
}

void audio_process_hpf_free(void)
{
}

/* ---- LPF: vendor state int16_t[2] = { previous output (Q0), alpha (Q8) } ---- */

void audio_process_lpf_create(int16_t *state, int sample_rate, int cutoff_freq)
{
	if (!state)
		return;
	if (sample_rate <= 0)
		sample_rate = 16000;

	state[0] = 0;
	state[1] = (int16_t)lpf_core_alpha_q8(sample_rate, cutoff_freq);
}

void audio_process_lpf_process(int16_t *state, int16_t *data, int num_samples)
{
	if (!state || !data || num_samples <= 0)
		return;

	state[0] = lpf_core_process(state[0], state[1], data, num_samples);
}

void audio_process_lpf_free(void)
{
}

/* ---- Howling suppression. Two call shapes are accepted (see docs, section 4.6):
 *  - vendor libimp: hs_process(handle, buf, buf, num_bytes): the same pointer twice (in place) and a byte count;
 *  - this library's and openimp's original shape: hs_process(handle, data, num_samples), where the third argument
 *    is a sample count of any size.
 * The vendor call is recognised by pointer equality, which holds wherever the buffer lives (on MIPS32 a heap buffer
 * can sit below 16 MB, and a count can be large, so no size threshold can tell the shapes apart). Every other call
 * is the sample-count shape. ---- */

void *audio_process_hs_create(int sample_rate, int frame_size)
{
	(void)frame_size;
	return hs_core_create(sample_rate > 0 ? sample_rate : 8000);
}

void audio_process_hs_process(void *handle, int16_t *data, uintptr_t arg2,
			      uintptr_t arg3)
{
	if (!handle || !data)
		return;

	int n;
	if (arg2 == (uintptr_t)data)
		n = (int)(arg3 / sizeof(int16_t));
	else
		n = (int)arg2;
	hs_core_process(handle, data, n);
}

void audio_process_hs_free(void *handle)
{
	hs_core_free(handle);
}

/* ---- DRC+EQ combined (T32) ---- */

void *audio_process_drc_eq_create(int sample_rate, int channels)
{
	(void)channels;
	return drc_eq_alloc(sample_rate);
}

int audio_process_drc_eq_set_config(void *handle, int drc_threshold,
				    int drc_knee, int drc_ratio,
				    int eq_num_bands, int *eq_freqs,
				    float *eq_gains, int *eq_qs)
{
	if (!handle)
		return -1;
	return drc_eq_core_configure(handle, drc_threshold, drc_knee, drc_ratio,
				     eq_num_bands, eq_freqs, eq_gains, eq_qs);
}

int audio_process_drc_eq_enable(void *handle, int drc_enable, int eq_enable)
{
	struct drc_eq_state *s = handle;
	if (!s)
		return -1;
	s->enabled_drc = drc_enable;
	s->enabled_eq = eq_enable;
	return 0;
}

void audio_process_drc_eq_process(void *handle, const float *const *in,
				  float *const *out)
{
	if (!handle || !in || !*in || !out || !*out)
		return;
	drc_eq_core_process(handle, in[0], out[0]);
}

void audio_process_drc_eq_free(void *handle)
{
	free(handle);
}

/* ---- DRC only (T41 ZRT) ---- */

void *audio_process_drc_create(int sample_rate, int channels)
{
	(void)channels;
	struct drc_eq_state *s = drc_eq_alloc(sample_rate);
	if (s)
		s->enabled_drc = 1;
	return s;
}

int audio_process_drc_set_config(void *handle, int threshold, int knee,
				 int ratio, int makeup)
{
	if (!handle)
		return -1;

	(void)makeup;
	drc_core_set(handle, threshold, knee, ratio);
	return 0;
}

void audio_process_drc_process(void *handle, int16_t *data, int num_samples)
{
	if (!handle || !data || num_samples <= 0)
		return;
	drc_core_process_i16(handle, data, num_samples);
}

void audio_process_drc_free(void *handle)
{
	free(handle);
}
