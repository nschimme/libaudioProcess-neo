/* SPDX-License-Identifier: MIT */
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <math.h>

#include "audio_process.h"
#include "audio_process_internal.h"
#include "config.h"
#include "fft.h"
#include "util.h"
#ifdef AEC_DIAG
#include <stdio.h>
#endif

/*
 * Modern Clean-Room C11 Partitioned Block Frequency-Domain Adaptive Filter (PBFDAF)
 *
 * Implements high-throughput, low-latency, linear/non-linear Acoustic Echo Cancellation
 * supporting 8 kHz, 16 kHz, 24 kHz, 32 kHz, 44.1 kHz, and 48 kHz.
 *
 * Design features:
 *  - Split-Complex (Structure of Arrays) representation for zero-overhead SIMD autovectorization
 *  - Extended 16-partition depth covering >= 100ms acoustic reverberation tails
 *  - Circular far-end delay line pre-filled with silence (delay_ms) with zero near-end buffer drift
 *  - Enclosure resonance notch / band restraint (restrain_band_center, wide, factor)
 *  - Frequency-dependent Wiener spectral subtraction for artifact-free residual suppression
 *  - Double-Talk Detection (DTD) with coherence and structural chassis mechanical margin
 *  - Bounded FIFO architecture with zero startup priming memory corruption
 */

#define AEC_MAX_BLOCK_LEN   128
#define AEC_MAX_FFT_LEN     256
#define AEC_MAX_BINS        (AEC_MAX_FFT_LEN / 2 + 1)  /* 129 bins */
#define AEC_NUM_PARTITIONS  32
#define AEC_MAX_DELAY_SAMP  4800                       /* Up to 100ms at 48kHz */
#define AEC_FIFO_SIZE       4096
#define AEC_LAG_RING        128
#define AEC_LAG_BANDS      8                       /* Ample headroom for framing */
#ifndef AEC_TRACK_PEAKY
#define AEC_TRACK_PEAKY     0.85f /* a bin holding more of the far-end power than this is a tone (speech: median 0.3, p99 0.75) */
#endif
#ifndef AEC_TRACK_VERIFY
#define AEC_TRACK_VERIFY    120   /* adapting blocks after a shift before it is judged */
#endif
#ifndef AEC_TRACK_LOWRUN
#define AEC_TRACK_LOWRUN    200   /* adapting blocks of poor cancellation before a tracked delay is dropped */
#endif
#ifndef AEC_TRACK_HOLDOFF
#define AEC_TRACK_HOLDOFF   400   /* adapting blocks without tracking after a failed shift or a drop */
#endif
#ifndef AEC_TRACK_BLOCKS
#define AEC_TRACK_BLOCKS    8     /* adapting blocks between delay checks */
#endif
#ifndef AEC_TRACK_LATE
#define AEC_TRACK_LATE      8     /* echo peak at or beyond this partition counts as late */
#endif
#ifndef AEC_TRACK_CONFIRM
#define AEC_TRACK_CONFIRM   10    /* consecutive late checks before the delay moves */
#endif
#ifndef AEC_TRACK_KEEP
#define AEC_TRACK_KEEP      3     /* partitions of lead kept in front of the echo peak */
#endif
#ifndef AEC_GATE_NOECHO_S
#define AEC_GATE_NOECHO_S   0.5f  /* far-signal seconds without evidence of an echo that end the start-up gate */
#endif
#ifndef AEC_GATE_MAX_S
#define AEC_GATE_MAX_S      3.0f  /* far-signal seconds after which the start-up gate ends regardless */
#endif
#ifndef AEC_FAR_SNR
#define AEC_FAR_SNR         4.0f  /* far level over the loopback's own floor that counts as far signal (6 dB) */
#endif
#ifndef AEC_FLOOR_SUB_S
#define AEC_FLOOR_SUB_S     0.625f /* sub-window of the loopback floor tracker; the floor is the minimum over 4 */
#endif
#define AEC_FLOOR_SUBS      4
#ifndef AEC_FLOOR_MAX_DBFS
#define AEC_FLOOR_MAX_DBFS  -40.0f /* a steady loopback above this RMS level is signal (music, a siren), not a floor */
#endif
#define AEC_LAG_WIN         12      /* far-active blocks a challenger lag must lead */
#define AEC_LAG_MARGIN      0.05f   /* by this much correlation */
#ifndef AEC_OD_ECHO
#define AEC_OD_ECHO         3.0f  /* least exponent of the suppressor gain while the block is echo dominated (no near-speech state) */
#endif
/* near-speech state: the error is coherent with the microphone (c_de) and the microphone is not coherent with the echo (c_avg) */
#define AEC_NS_SET_DE       0.95f
#define AEC_NS_SET_XD       0.10f
#define AEC_NS_CLR_DE       0.90f
#define AEC_NS_CLR_XD       0.25f
/* echo memory: coherence peaks of the far end with the microphone above AEC_EM_THR count as echo for this long (0.25 / AEC_EM_DEC s) */
#define AEC_EM_THR          0.25f
#define AEC_EM_DEC          0.075f
#ifndef AEC_ERR_CLIP
#define AEC_ERR_CLIP        1e-5f /* |E| / (P * far power) above this is scaled down in the gradient (robust update) */
#endif
#ifndef AEC_XD_EVID
#define AEC_XD_EVID         0.6f  /* far-near coherence at the estimated lag that counts as echo evidence before the filter cancels */
#endif
#ifndef AEC_LAG_CONFIRM
#define AEC_LAG_CONFIRM     40    /* delay checks with the same accepted lag before a lag beyond the filter span moves the delay */
#endif
#ifndef AEC_WIPE_K
#define AEC_WIPE_K 3.0f
#endif
#ifndef AEC_MU0
#define AEC_MU0             0.4f
#endif
#ifndef AEC_MU_MIN
#define AEC_MU_MIN          0.3f
#endif
#ifndef AEC_FLOOR_M0
#define AEC_FLOOR_M0        0.15f
#endif
#ifndef AEC_FLOOR_M1
#define AEC_FLOOR_M1        0.001f
#endif
#ifndef AEC_FLOOR_M2
#define AEC_FLOOR_M2        0.0003f
#endif
#ifndef AEC_MU0_8K
#define AEC_MU0_8K          0.6f
#endif
#ifndef AEC_MU_MIN_8K
#define AEC_MU_MIN_8K       0.45f
#endif
#ifndef AEC_MU_DECAY
#define AEC_MU_DECAY        0.9995f
#endif

struct aec_state {
	int block_len;            /* L: frame partition length (e.g. 64 or 128) */
	int fft_len;              /* N = 2 * L: 128 or 256 */
	int num_bins;             /* K = N / 2 + 1: 65 or 129 */
	int num_partitions;       /* P: number of partitions (16) */

	/* Audio rate tracking */
	int sample_rate;
	int samples_10ms;

	/* Far-end circular delay buffer */
	float far_delay_buf[AEC_MAX_DELAY_SAMP];
	int   delay_samples;
	int   delay_idx;

	/* Input ring/FIFO buffers for block framing */
	float far_fifo[AEC_FIFO_SIZE];
	float near_fifo[AEC_FIFO_SIZE];
	float out_fifo[AEC_FIFO_SIZE];
	int far_avail;
	int near_avail;
	int out_avail;

	/* Far-end time domain history (for overlap: old L samples, new L samples) */
	float x_old[AEC_MAX_BLOCK_LEN];

	/* Split-complex partition history: X_re[p][k], X_im[p][k] */
	float X_re[AEC_NUM_PARTITIONS][AEC_MAX_BINS];
	float X_im[AEC_NUM_PARTITIONS][AEC_MAX_BINS];
	int x_pos;
	int delay_base;      /* configured delay, the floor for the tracked one */
	int last_shift;      /* samples added by the last shift */
	int since_shift;     /* adapting blocks since that shift, 0 when none is pending */
	int verify_len;      /* adapting blocks after that shift before it is judged */
	int low_count;       /* adapting blocks in a row with poor linear cancellation */
	int holdoff;         /* adapting blocks left without tracking */
	float acc_near;      /* smoothed near-end energy while adapting */
	float acc_res;       /* smoothed linear residual energy while adapting */
	float best_ratio;    /* best smoothed near/residual energy ratio, slowly decaying */
	int track_count;     /* adaptation blocks since the last delay check */
	int track_late;      /* consecutive checks with the echo peak in a late partition */
	int constrain_pos;   /* next partition whose gradient is constrained (round robin) */

	/* Split-complex adaptive filter weights: W_re[p][k], W_im[p][k] */
	float W_re[AEC_NUM_PARTITIONS][AEC_MAX_BINS];
	float W_im[AEC_NUM_PARTITIONS][AEC_MAX_BINS];

	/* Foreground filter (never adapts; produces the output) */
	float Wf_re[AEC_NUM_PARTITIONS][AEC_MAX_BINS];
	float Wf_im[AEC_NUM_PARTITIONS][AEC_MAX_BINS];
	float Syb;                /* smoothed energy of the background echo estimate */
	float Sf, Sb, Sd;         /* smoothed block energies: foreground, background, near */
	int   better_count;       /* consecutive far-active blocks with Sb < 0.7 Sf */
	int   div_count;          /* consecutive far-active blocks with Sf > 2 Sd */
	int   since_reset;        /* blocks since the last background reset */       /* consecutive far-active blocks with Sb > 2 Sf */
	float Sxx[AEC_MAX_BINS];
	float Sxd_re[AEC_MAX_BINS], Sxd_im[AEC_MAX_BINS];
	float Sdy_re[AEC_MAX_BINS], Sdy_im[AEC_MAX_BINS];

	/* independent delay estimate (band-energy correlation of near against past raw far blocks) */
	int   raw_T;                                  /* ring index of the far sample aligned with near_block[0] */
	float nf_hist[AEC_LAG_RING][AEC_LAG_BANDS];   /* mean-removed log band energies of raw far blocks */
	int   hist_pos;
	float mean_f[AEC_LAG_BANDS], mean_n[AEC_LAG_BANDS];
	float Clag[AEC_LAG_RING];
	int   lag_half;                               /* +1 / -1: neighbouring lag with the higher correlation */
	float Sxx2[AEC_MAX_BINS];
	float Sxd2_re[AEC_MAX_BINS], Sxd2_im[AEC_MAX_BINS];
	float mu0;
	int   mu_hold;                                /* blocks left at the initial step after an echo-path change */
	int   lag_best;                               /* blocks, 0 when not accepted */
	int   lag_ok;
	int   lag_acc;                                /* accepted lag (blocks), -1 when none */
	int   lag_cand;                               /* challenger lag */
	int   lag_win;                                /* consecutive far-active blocks the challenger has won */
	int   gate_off;                               /* the start-up gate has ended (one-shot) */
	int   echo_seen;                              /* a lag was locked while the filter cancelled 3 dB (one-shot) */
	int   gate_noecho;                            /* far-signal blocks without evidence of an echo (start-up) */
	int   gate_far;                               /* far-signal blocks (start-up) */
	float far_lvl;                                /* smoothed far block energy, 0 before the first block */
	float floor_win[AEC_FLOOR_SUBS];              /* minimum of far_lvl in each past sub-window */
	float floor_cur;                              /* minimum in the current sub-window */
	int   floor_cnt, floor_pos;

	/* Power spectral density tracking */
	float power_X[AEC_MAX_BINS];               /* smoothed far-end power per bin */
	float echo_pwr_smooth;
	float near_pwr_smooth;
	float far_pwr_smooth;

	/* Tuning & Configuration */
	float mu;
	float mu_min;
	float mu_decay;
	float far_pow_thd;
	float safe_suppression;
	float chassis_margin_db;
	int   nlp_mode;

	/* Hardware band restraint (chassis resonance damping) */
	int   restrain_bin_start;
	int   restrain_bin_end;
	float restrain_factor;

	/* Residual-echo estimate and coherence suppressor state */
	float mPe[AEC_MAX_BINS];
	float mPy[AEC_MAX_BINS];
	float Rey, Ryy, eta;
	float Sdd[AEC_MAX_BINS], See[AEC_MAX_BINS], Syy[AEC_MAX_BINS];
	float Sde_re[AEC_MAX_BINS], Sde_im[AEC_MAX_BINS];
	int   far_hang;
	int   near_state;
	int   lag_prev, lag_same;
	float cxd_avg;
	float echo_mem;
	int   diverge;
	float d_old[AEC_MAX_BLOCK_LEN];
	int   pk_cur, pk_used;
	float Spk_dd[AEC_MAX_BINS], Spk_xx[AEC_MAX_BINS], Spk_re[AEC_MAX_BINS], Spk_im[AEC_MAX_BINS];

	/* Gains */
	float far_gain;
	float near_gain;
	/* per-block scratch, kept here so that the process call stays small on the stack */
	struct {
		float x_time[AEC_MAX_FFT_LEN], y_time[AEC_MAX_FFT_LEN], yf_time[AEC_MAX_FFT_LEN];
		float eb_time[AEC_MAX_FFT_LEN], d_time[AEC_MAX_FFT_LEN], yl_time[AEC_MAX_FFT_LEN];
		float e_time[AEC_MAX_FFT_LEN], w_time[AEC_MAX_FFT_LEN], ft[AEC_MAX_FFT_LEN];
		float e_linear[AEC_MAX_BLOCK_LEN], blk[AEC_MAX_BLOCK_LEN];
		float Y_re[AEC_MAX_BINS], Y_im[AEC_MAX_BINS], Yf_re[AEC_MAX_BINS], Yf_im[AEC_MAX_BINS];
		float D_re[AEC_MAX_BINS], D_im[AEC_MAX_BINS], E_re[AEC_MAX_BINS], E_im[AEC_MAX_BINS];
		float H_re[AEC_MAX_BINS], H_im[AEC_MAX_BINS], Pe[AEC_MAX_BINS], Py[AEC_MAX_BINS];
		float step_bins[AEC_MAX_BINS], Eb_re[AEC_MAX_BINS], Eb_im[AEC_MAX_BINS];
		float c_dy[AEC_MAX_BINS], R[AEC_MAX_BINS], c_xd[AEC_MAX_BINS], c_de[AEC_MAX_BINS];
		float Xa_re[AEC_MAX_BINS], Xa_im[AEC_MAX_BINS], Xb_re[AEC_MAX_BINS], Xb_im[AEC_MAX_BINS];
		float F_re[AEC_MAX_BINS], F_im[AEC_MAX_BINS], Dw_re[AEC_MAX_BINS], Dw_im[AEC_MAX_BINS], nsum[AEC_MAX_BINS], Es_re[AEC_MAX_BINS], Es_im[AEC_MAX_BINS];
	} sc;
#ifdef AEC_DIAG
	FILE *dg, *dg2;
	long  dg_blk;
	float dg_cmax, dg_gmean;
	int   dg_copy, dg_reset;
	float dg_cde, dg_cxd, dg_hard;
#endif
};


/* Purely linear, contiguous SIMD split-complex MAC */
static inline void split_complex_mul_add(float *__restrict__ y_re,
					float *__restrict__ y_im,
					const float *__restrict__ x_re,
					const float *__restrict__ x_im,
					const float *__restrict__ w_re,
					const float *__restrict__ w_im,
					int num_bins)
{
	#pragma GCC ivdep
	for (int k = 0; k < num_bins; k++) {
		y_re[k] += x_re[k] * w_re[k] - x_im[k] * w_im[k];
		y_im[k] += x_re[k] * w_im[k] + x_im[k] * w_re[k];
	}
}

/* Purely linear, contiguous SIMD split-complex gradient update */
static inline void split_complex_gradient_update(float *__restrict__ w_re,
						float *__restrict__ w_im,
						const float *__restrict__ e_re,
						const float *__restrict__ e_im,
						const float *__restrict__ x_re,
						const float *__restrict__ x_im,
						const float *__restrict__ step_bins,
						int num_bins)
{
	#pragma GCC ivdep
	for (int k = 0; k < num_bins; k++) {
		float gr = e_re[k] * x_re[k] + e_im[k] * x_im[k];
		float gi = e_im[k] * x_re[k] - e_re[k] * x_im[k];
		float step = step_bins[k];

		w_re[k] += step * gr;
		w_im[k] += step * gi;
	}
}

/* Mean-removed log energies of AEC_LAG_BANDS equal-width bands over bins 1..K-1 */
static void aec_band_log(const float *re, const float *im, int K, float *out)
{
	const int per = (K - 1) / AEC_LAG_BANDS;
	for (int b = 0; b < AEC_LAG_BANDS; b++) {
		float e = 0.0f;
		for (int k = 1 + b * per; k < 1 + (b + 1) * per; k++)
			e += re[k] * re[k] + im[k] * im[k];
		out[b] = logf(e + 1.0f);
	}
}

static void aec_far_block(const struct aec_state *st, int lag_samples, float *dst)
{
	const int L = st->block_len;
	int start = st->raw_T - lag_samples;
	while (start < 0)
		start += AEC_MAX_DELAY_SAMP;
	for (int i = 0; i < L; i++) {
		int idx = start + i;
		if (idx >= AEC_MAX_DELAY_SAMP)
			idx -= AEC_MAX_DELAY_SAMP;
		dst[i] = st->far_delay_buf[idx];
	}
}

/* Updates the lag correlations; sets st->lag_best / st->lag_ok */
static void aec_delay_estimate(struct aec_state *st, const float *D_re, const float *D_im, bool far_active)
{
	const int L = st->block_len, N = st->fft_len, K = st->num_bins;
	float *const blk = st->sc.blk, *const ft = st->sc.ft;
	float *const F_re = st->sc.F_re, *const F_im = st->sc.F_im;
	memset(ft, 0, AEC_MAX_FFT_LEN * sizeof(float));
	float lf[AEC_LAG_BANDS], ln[AEC_LAG_BANDS];
	const float dur = (float)L / (float)st->sample_rate / 0.004f;
	const float am = powf(0.98f, dur);
	const float a = powf(0.95f, dur);
	int nlag = (AEC_MAX_DELAY_SAMP - 2 * L - st->samples_10ms) / L - 1;

	if (nlag > AEC_LAG_RING - 1)
		nlag = AEC_LAG_RING - 1;
	aec_far_block(st, 0, blk);
	memcpy(ft + L, blk, L * sizeof(float));
	audio_process_rdft_forward(N, ft, F_re, F_im);
	aec_band_log(F_re, F_im, K, lf);
	aec_band_log(D_re, D_im, K, ln);

	st->hist_pos = (st->hist_pos + 1) % AEC_LAG_RING;
	for (int b = 0; b < AEC_LAG_BANDS; b++) {
		st->mean_f[b] += (1.0f - am) * (lf[b] - st->mean_f[b]);
		st->mean_n[b] += (1.0f - am) * (ln[b] - st->mean_n[b]);
		st->nf_hist[st->hist_pos][b] = lf[b] - st->mean_f[b];
		ln[b] -= st->mean_n[b];
	}
	if (!far_active)
		return;

	float cmax = -2.0f;
	int pbest = 0;
	for (int q = 0; q <= nlag; q++) {
		const float *nf = st->nf_hist[(st->hist_pos - q + AEC_LAG_RING) % AEC_LAG_RING];
		float acc = 0.0f;
		for (int b = 0; b < AEC_LAG_BANDS; b++)
			acc += nf[b] * ln[b] / (fabsf(nf[b]) * fabsf(ln[b]) + 1e-3f);
		acc /= (float)AEC_LAG_BANDS;
		st->Clag[q] = a * st->Clag[q] + (1.0f - a) * acc;
		if (st->Clag[q] > cmax) { cmax = st->Clag[q]; pbest = q; }
	}
	/* hysteresis: a challenger lag replaces the accepted one only after it has led by 0.05 for 12 far-active blocks */
	if (st->lag_acc < 0) {
		if (cmax > 0.3f)
			st->lag_acc = pbest;
	} else if (pbest != st->lag_acc && st->Clag[pbest] > st->Clag[st->lag_acc] + AEC_LAG_MARGIN) {
		if (pbest == st->lag_cand) {
			if (++st->lag_win >= AEC_LAG_WIN) {
				st->lag_acc = pbest;
				st->lag_win = 0;
			}
		} else {
			st->lag_cand = pbest;
			st->lag_win = 1;
		}
	} else {
		st->lag_win = 0;
	}
	if (st->lag_acc >= 0)
		pbest = st->lag_acc;
	st->lag_best = pbest;
	st->lag_ok = cmax > 0.3f;
	{
		float lo = pbest > 0 ? st->Clag[pbest - 1] : -9.0f;
		float hi = pbest < nlag ? st->Clag[pbest + 1] : -9.0f;
		st->lag_half = hi >= lo ? 1 : -1;
	}
#ifdef AEC_DIAG
	st->dg_cmax = cmax;
#endif
}

/* Moves the filter taps when the reference delay changes by `parts` partitions (positive: delay increased, the
 * echo then sits that many partitions earlier). The far-end spectra history belongs to the old alignment and is cleared. */
static void aec_move_taps(struct aec_state *st, int parts)
{
	const int P = st->num_partitions;
	if (parts > 0) {
		for (int p = 0; p + parts < P; p++) {
			memcpy(st->W_re[p], st->W_re[p + parts], sizeof(st->W_re[p]));
			memcpy(st->W_im[p], st->W_im[p + parts], sizeof(st->W_im[p]));
			memcpy(st->Wf_re[p], st->Wf_re[p + parts], sizeof(st->Wf_re[p]));
			memcpy(st->Wf_im[p], st->Wf_im[p + parts], sizeof(st->Wf_im[p]));
		}
		for (int p = (P - parts > 0 ? P - parts : 0); p < P; p++) {
			memset(st->W_re[p], 0, sizeof(st->W_re[p]));
			memset(st->W_im[p], 0, sizeof(st->W_im[p]));
			memset(st->Wf_re[p], 0, sizeof(st->Wf_re[p]));
			memset(st->Wf_im[p], 0, sizeof(st->Wf_im[p]));
		}
	} else if (parts < 0) {
		const int q = -parts;
		for (int p = P - 1; p >= q; p--) {
			memcpy(st->W_re[p], st->W_re[p - q], sizeof(st->W_re[p]));
			memcpy(st->W_im[p], st->W_im[p - q], sizeof(st->W_im[p]));
			memcpy(st->Wf_re[p], st->Wf_re[p - q], sizeof(st->Wf_re[p]));
			memcpy(st->Wf_im[p], st->Wf_im[p - q], sizeof(st->Wf_im[p]));
		}
		for (int p = 0; p < (q < P ? q : P); p++) {
			memset(st->W_re[p], 0, sizeof(st->W_re[p]));
			memset(st->W_im[p], 0, sizeof(st->W_im[p]));
			memset(st->Wf_re[p], 0, sizeof(st->Wf_re[p]));
			memset(st->Wf_im[p], 0, sizeof(st->Wf_im[p]));
		}
	}
	memset(st->X_re, 0, sizeof(st->X_re));
	memset(st->X_im, 0, sizeof(st->X_im));
	memset(st->x_old, 0, sizeof(st->x_old));
}

static void aec_wipe(struct aec_state *st)
{
	memset(st->W_re, 0, sizeof(st->W_re));
	memset(st->W_im, 0, sizeof(st->W_im));
	memset(st->Wf_re, 0, sizeof(st->Wf_re));
	memset(st->Wf_im, 0, sizeof(st->Wf_im));
	memset(st->X_re, 0, sizeof(st->X_re));
	memset(st->X_im, 0, sizeof(st->X_im));
	memset(st->x_old, 0, sizeof(st->x_old));
}

static void pbfdaf_process_block(struct aec_state *st,
				 const float *far_block,
				 const float *near_block,
				 float *out_block)
{
	const int L = st->block_len;
	const int N = st->fft_len;
	const int K = st->num_bins;
	const int P = st->num_partitions;

	/* 1. Build extended far-end frame [x_old, x_new] and compute direct split RDFT */
	float *const x_time = st->sc.x_time;
	memcpy(x_time, st->x_old, L * sizeof(float));
	memcpy(x_time + L, far_block, L * sizeof(float));
	memcpy(st->x_old, far_block, L * sizeof(float));

	st->x_pos = (st->x_pos - 1 + P) % P;
	audio_process_rdft_forward(N, x_time, st->X_re[st->x_pos], st->X_im[st->x_pos]);

	/* 2. Frequency-domain convolution, background (Wb) and foreground (Wf) */
	float *const Y_re = st->sc.Y_re, *const Y_im = st->sc.Y_im;
	float *const Yf_re = st->sc.Yf_re, *const Yf_im = st->sc.Yf_im;
	memset(Y_re, 0, AEC_MAX_BINS * sizeof(float));
	memset(Y_im, 0, AEC_MAX_BINS * sizeof(float));
	memset(Yf_re, 0, AEC_MAX_BINS * sizeof(float));
	memset(Yf_im, 0, AEC_MAX_BINS * sizeof(float));

	for (int p = 0; p < P; p++) {
		int idx = (st->x_pos + p) % P;
		split_complex_mul_add(Y_re, Y_im,
				      st->X_re[idx], st->X_im[idx],
				      st->W_re[p], st->W_im[p], K);
		split_complex_mul_add(Yf_re, Yf_im,
				      st->X_re[idx], st->X_im[idx],
				      st->Wf_re[p], st->Wf_im[p], K);
	}

	/* 3. Inverse transforms of both echo estimates */
	float *const y_time = st->sc.y_time;
	float *const yf_time = st->sc.yf_time;
	audio_process_rdft_inverse(N, Y_re, Y_im, y_time);
	audio_process_rdft_inverse(N, Yf_re, Yf_im, yf_time);

	const float ifft_scale = 2.0f / (float)N;
	#pragma GCC ivdep
	for (int i = 0; i < N; i++) {
		y_time[i] *= ifft_scale;
		yf_time[i] *= ifft_scale;
	}

	float *const e_linear = st->sc.e_linear;
	float *const eb_time = st->sc.eb_time;
	memset(eb_time, 0, AEC_MAX_FFT_LEN * sizeof(float));
	float near_energy = 0.0f;
	float far_energy = 0.0f;
	float res_energy = 0.0f;   /* background residual */
	float yb_energy = 0.0f;    /* background echo estimate */
	float ef_energy = 0.0f;    /* foreground residual */

	#pragma GCC ivdep
	for (int i = 0; i < L; i++) {
		float d_val = near_block[i];
		float eb = d_val - y_time[L + i];
		float ef = d_val - yf_time[L + i];
		eb_time[L + i] = eb;
		e_linear[i] = ef;
		res_energy += eb * eb;
		yb_energy += y_time[L + i] * y_time[L + i];
		ef_energy += ef * ef;
		near_energy += d_val * d_val;
		far_energy += far_block[i] * far_block[i];
	}

	/* output guard: a foreground that adds energy is bypassed */
	const bool guard = ef_energy > 2.0f * near_energy;
	if (guard)
		memcpy(e_linear, near_block, L * sizeof(float));

	/* 4. Power tracking & Double-Talk Detection (DTD) */
	const float lambda = 0.90f;
	const float *X_re_0 = st->X_re[st->x_pos];
	const float *X_im_0 = st->X_im[st->x_pos];

	#pragma GCC ivdep
	for (int k = 0; k < K; k++) {
		float pwr = X_re_0[k] * X_re_0[k] + X_im_0[k] * X_im_0[k];
		st->power_X[k] = lambda * st->power_X[k] + (1.0f - lambda) * pwr;
	}

	st->near_pwr_smooth = 0.8f * st->near_pwr_smooth + 0.2f * near_energy;
	st->far_pwr_smooth = 0.8f * st->far_pwr_smooth + 0.2f * far_energy;

	/* Matched-frame spectra: near D, linear residual E, linear echo estimate Yh */
	float *const d_time = st->sc.d_time, *const yl_time = st->sc.yl_time, *const e_time = st->sc.e_time;
	memset(d_time, 0, AEC_MAX_FFT_LEN * sizeof(float));
	memset(yl_time, 0, AEC_MAX_FFT_LEN * sizeof(float));
	memset(e_time, 0, AEC_MAX_FFT_LEN * sizeof(float));
	memcpy(d_time + L, near_block, L * sizeof(float));
	memcpy(e_time + L, e_linear, L * sizeof(float));
	for (int i = 0; i < L; i++)
		yl_time[L + i] = yf_time[L + i];

	float *const D_re = st->sc.D_re, *const D_im = st->sc.D_im;
	float *const E_re = st->sc.E_re, *const E_im = st->sc.E_im;
	float *const H_re = st->sc.H_re, *const H_im = st->sc.H_im;
	audio_process_rdft_forward(N, d_time, D_re, D_im);
	audio_process_rdft_forward(N, e_time, E_re, E_im);
	audio_process_rdft_forward(N, yl_time, H_re, H_im);

	const float fs = (float)st->sample_rate;
	const bool far_active = far_energy > st->far_pow_thd;
	/* Far SIGNAL: far active and clearly above the loopback's own floor (minimum statistics over about
	 * 2.5 s) or above -40 dBFS. A loopback that carries only a steady low-level floor (codec noise) is not far signal, so it
	 * neither starts the half-duplex gate nor runs the suppressor (defect 16). Adaptation still uses far_active. */
	bool far_sig;
	{
		if (st->far_lvl <= 0.0f) {
			st->far_lvl = far_energy + 1.0f;
			for (int i = 0; i < AEC_FLOOR_SUBS; i++)
				st->floor_win[i] = st->far_lvl;
			st->floor_cur = st->far_lvl;
		} else {
			st->far_lvl = 0.8f * st->far_lvl + 0.2f * (far_energy + 1.0f);
		}
		if (st->far_lvl < st->floor_cur)
			st->floor_cur = st->far_lvl;
		if (++st->floor_cnt >= (int)(AEC_FLOOR_SUB_S * fs / (float)L)) {
			st->floor_cnt = 0;
			st->floor_win[st->floor_pos] = st->floor_cur;
			st->floor_pos = (st->floor_pos + 1) % AEC_FLOOR_SUBS;
			st->floor_cur = st->far_lvl;
		}
		float fl = st->floor_cur;
		for (int i = 0; i < AEC_FLOOR_SUBS; i++)
			if (st->floor_win[i] < fl)
				fl = st->floor_win[i];
		const float fl_max = (float)L * 1073741824.0f * powf(10.0f, AEC_FLOOR_MAX_DBFS / 10.0f);
		far_sig = far_active && (st->far_lvl > AEC_FAR_SNR * fl || st->far_lvl > fl_max);
	}
	if (far_sig)
		st->far_hang = P;
	else if (st->far_hang > 0)
		st->far_hang--;

	/* Leakage estimate eta (Valin 2007) */
	float *const Pe = st->sc.Pe, *const Py = st->sc.Py;
	float sumPe = 0.0f, sumPy = 0.0f, cov = 0.0f, var = 0.0f;
	for (int k = 0; k < K; k++) {
		Pe[k] = E_re[k] * E_re[k] + E_im[k] * E_im[k];
		Py[k] = H_re[k] * H_re[k] + H_im[k] * H_im[k];
		sumPe += Pe[k];
		sumPy += Py[k];
		float de = Pe[k] - st->mPe[k];
		float dy = Py[k] - st->mPy[k];
		cov += de * dy;
		var += dy * dy;
		st->mPe[k] += 0.05f * de;
		st->mPy[k] += 0.05f * dy;
	}
	if (far_active) {
		float ratio = sumPy / (sumPe + 1.0f);
		float beta = 0.05f * ((float)L / fs) / 0.004f * (ratio < 1.0f ? ratio : 1.0f);
		st->Rey = (1.0f - beta) * st->Rey + beta * cov;
		st->Ryy = (1.0f - beta) * st->Ryy + beta * var;
		float eta = st->Rey / (st->Ryy + 1e-9f);
		if (!(eta >= 0.005f)) eta = 0.005f;
		if (eta > 1.0f) eta = 1.0f;
		st->eta = eta;
	}

	/* 5. Baseline per-bin step size (no double-talk detector) */
	float *const step_bins = st->sc.step_bins;
	const float reg = 1e4f * (float)N;

	/* The normalisation is the energy the filter actually sees: the larger of P times the smoothed far power and
	 * the energy summed over the partitions. The smoothed power alone falls behind when the far end goes quiet
	 * after a loud passage, the step then overshoots and the filter diverges (worse with more partitions). */
	float *const nsum = st->sc.nsum;
	for (int k = 0; k < K; k++)
		nsum[k] = 0.0f;
	for (int p = 0; p < P; p++) {
		const float *xr = st->X_re[p], *xi = st->X_im[p];
		for (int k = 0; k < K; k++)
			nsum[k] += xr[k] * xr[k] + xi[k] * xi[k];
	}
	for (int k = 0; k < K; k++) {
		float pw = st->power_X[k] * (float)P;
		if (nsum[k] > pw)
			pw = nsum[k];
		float s = st->mu / (pw + reg);
		step_bins[k] = (s > 0.4f) ? 0.4f : s;
	}

	/* two-path bookkeeping: block energies on a 4 ms scale */
	{
		const float a = powf(0.9f, ((float)L / (float)st->sample_rate) / 0.004f);
		st->Sf = a * st->Sf + (1.0f - a) * ef_energy;
		st->Sb = a * st->Sb + (1.0f - a) * res_energy;
		st->Sd = a * st->Sd + (1.0f - a) * near_energy;
		st->Syb = a * st->Syb + (1.0f - a) * yb_energy;
	}

	/* 6. Filter adaptation in frequency domain */
	if (far_active) {
		float *const Eb_re = st->sc.Eb_re, *const Eb_im = st->sc.Eb_im;
		audio_process_rdft_forward(N, eb_time, Eb_re, Eb_im);
		memcpy(st->sc.Es_re, Eb_re, K * sizeof(float));
		memcpy(st->sc.Es_im, Eb_im, K * sizeof(float));
		/* robust update: an error that is large against the far power (near speech, a noise burst) is scaled down */
		for (int k = 0; k < K; k++) {
			float m2 = Eb_re[k] * Eb_re[k] + Eb_im[k] * Eb_im[k];
			float den = st->power_X[k] * (float)P + 1e-10f;
			float lim = AEC_ERR_CLIP * den;
			if (m2 > lim * lim) {
				float sc2 = lim / sqrtf(m2);
				Eb_re[k] *= sc2;
				Eb_im[k] *= sc2;
			}
		}
		for (int p = 0; p < P; p++) {
			int idx = (st->x_pos + p) % P;
			split_complex_gradient_update(st->W_re[p], st->W_im[p],
						      Eb_re, Eb_im,
						      st->X_re[idx], st->X_im[idx],
						      step_bins, K);
		}

		/* Constrain ONE partition per block, round robin (zero the
		 * uncausal half of its impulse response). All partitions get the
		 * constraint every P blocks; it costs two transforms per block
		 * instead of 2P. */
		{
			int p = st->constrain_pos;
			st->constrain_pos = (p + 1) % P;
			float *const w_time = st->sc.w_time;
			audio_process_rdft_inverse(N, st->W_re[p], st->W_im[p], w_time);

			#pragma GCC ivdep
			for (int i = 0; i < L; i++) {
				w_time[i] *= ifft_scale;
			}
			memset(w_time + L, 0, L * sizeof(float));
			audio_process_rdft_forward(N, w_time, st->W_re[p], st->W_im[p]);
		}

		/* Delay tracking: if the echo peak of the adaptive filter sits in a
		 * late partition for a while, delay the far-end reference by that
		 * amount and shift the weights down, so the filter span is spent on
		 * the echo instead of on the dead time before it. */
		/* How well does the linear filter cancel while it adapts? */
		st->acc_near = 0.98f * st->acc_near + near_energy;
		st->acc_res = 0.98f * st->acc_res + res_energy;
		const int cancelling = st->acc_res < 0.5f * st->acc_near;   /* at least 3 dB */
		/* cancellation relative to the best this filter recently achieved: a
		 * sudden 10 dB loss means the echo path changed under it */
		const float ratio = st->acc_near / (st->acc_res + 1.0f);
		st->best_ratio = ratio > st->best_ratio ? ratio : st->best_ratio * 0.9995f;
		const int collapsed = ratio < 0.1f * st->best_ratio && st->best_ratio > 10.0f;

		if (st->holdoff > 0)
			st->holdoff--;

		/* Taps are kept when the poor cancellation comes with near speech (the near signal is far above what the filter
		 * predicts as echo); when the near signal is about the size of the echo estimate the path changed and they are wiped. */
		const bool wipe = st->Sd < AEC_WIPE_K * st->Syb;

		/* a shift that did not help is undone */
		if (st->since_shift > 0 && ++st->since_shift >= st->verify_len) {
			st->since_shift = 0;
			if (!cancelling && st->delay_samples >= st->delay_base + st->last_shift) {
				st->delay_samples -= st->last_shift;
				/* keep the taps: a wrong undo (double talk makes the cancellation test fail) must not wipe a good filter */
				if (wipe)
					aec_wipe(st);
				else
					aec_move_taps(st, -st->last_shift / L);
				st->holdoff = AEC_TRACK_HOLDOFF;
			}
		}

		/* a tracked delay that cancels poorly for long (the path may have
		 * got shorter, so the echo now precedes the delayed reference) is dropped */
		if (st->delay_samples > st->delay_base) {
			if (!collapsed) {
				st->low_count = 0;
			} else if (++st->low_count >= AEC_TRACK_LOWRUN) {
				st->low_count = 0;
				st->best_ratio = 0.0f;
				st->delay_samples = st->delay_base;
				aec_wipe(st);
				st->holdoff = 0;
			}
		}

		if (++st->track_count >= AEC_TRACK_BLOCKS) {
			st->track_count = 0;

			/* A narrowband reference (a tone, a hum) has no unique delay:
			 * every multiple of its period fits. Only track a broadband one. */
			float pw_sum = 0.0f, pw_max = 0.0f;
			for (int k = 0; k < K; k++) {
				pw_sum += st->power_X[k];
				if (st->power_X[k] > pw_max)
					pw_max = st->power_X[k];
			}
			int broadband = pw_max < AEC_TRACK_PEAKY * pw_sum;

			float best = 0.0f, total = 0.0f;
			int pk = 0;
			for (int p = 0; p < P; p++) {
				float e = 0.0f;
				for (int k = 0; k < K; k++)
					e += st->W_re[p][k] * st->W_re[p][k] + st->W_im[p][k] * st->W_im[p][k];
				total += e;
				if (e > best) { best = e; pk = p; }
			}
			st->pk_cur = (total > 0.0f && best > 0.3f * total) ? pk : -1;
			/* an independently estimated echo lag beyond the filter span, stable for a while, while the
			 * filter itself shows no echo peak: bring that lag into the span */
			int want = 0, fresh = 0;
			if (st->lag_ok && st->lag_acc >= 0 && st->lag_acc == st->lag_prev) {
				if (st->lag_same < 1000)
					st->lag_same++;
			} else {
				st->lag_same = 0;
			}
			st->lag_prev = st->lag_acc;
			if (broadband && st->holdoff == 0 && st->since_shift == 0 && total > 0.0f && best > 0.3f * total && pk >= AEC_TRACK_LATE) {
				if (++st->track_late >= AEC_TRACK_CONFIRM)
					want = pk - AEC_TRACK_KEEP;
			} else {
				st->track_late = 0;
				if (broadband && st->holdoff == 0 && st->since_shift == 0 && st->lag_ok && st->lag_same >= AEC_LAG_CONFIRM &&
				    !(total > 0.0f && best > 0.3f * total)) {
					int need = st->lag_acc - st->delay_samples / L;   /* partition the echo would sit in */
					if (need >= P - AEC_TRACK_KEEP) {
						want = need - AEC_TRACK_KEEP;
						fresh = 1;   /* the weights hold no echo yet: the shifted filter needs longer to prove itself */
					}
				}
			}
			if (want > 0) {
				int shift = want;
				int room = (AEC_MAX_DELAY_SAMP - 1 - st->delay_samples) / L;
				if (shift > room)
					shift = room;
				if (shift > 0) {
					st->delay_samples += shift * L;
					st->last_shift = shift * L;
					st->since_shift = 1;
					st->verify_len = fresh ? 3 * AEC_TRACK_VERIFY : AEC_TRACK_VERIFY;
					st->low_count = 0;
					aec_move_taps(st, shift);
				}
				st->track_late = 0;
				st->lag_same = 0;
			}
		}

		if (collapsed && st->mu_hold == 0 && st->best_ratio > 10.0f) {
			st->mu = st->mu0;
			st->mu_hold = (int)(fs / (float)L);
		}
		if (st->mu_hold > 0)
			st->mu_hold--;
		else if (st->mu > st->mu_min) {
			st->mu *= st->mu_decay;
			if (st->mu < st->mu_min) st->mu = st->mu_min;
		}
	}

	/* two-path switching */
	if (far_active) {
		/* the background is promoted when it is clearly better than the foreground */
		if (st->Sb < 0.7f * st->Sf) {
			if (++st->better_count >= 8) {
				memcpy(st->Wf_re, st->W_re, sizeof(st->W_re));
				memcpy(st->Wf_im, st->W_im, sizeof(st->W_im));
				st->better_count = 0;
#ifdef AEC_DIAG
				st->dg_copy = 1;
#endif
			}
		} else {
			st->better_count = 0;
		}
		/* a background that is much worse than a foreground that works is reset to it */
		st->since_reset++;
		if (st->Sb > 4.0f * st->Sf && st->Sf < st->Sd && st->since_reset >= 8) {
			memcpy(st->W_re, st->Wf_re, sizeof(st->W_re));
			memcpy(st->W_im, st->Wf_im, sizeof(st->W_im));
			st->since_reset = 0;
#ifdef AEC_DIAG
			st->dg_reset = 1;
#endif
		}
		/* sustained foreground divergence (single blocks are only bypassed above) */
		if (st->Sf > 2.0f * st->Sd) {
			if (++st->div_count >= 8) {
				if (st->Sd > 4.0f * st->Sb) {
					memcpy(st->Wf_re, st->W_re, sizeof(st->W_re));
					memcpy(st->Wf_im, st->W_im, sizeof(st->W_im));
				}
				st->div_count = 0;
			}
		} else {
			st->div_count = 0;
		}
	}

	/* 7. Coherence / residual-echo suppressor */
	{
		const float a_s = expf(-(float)L / (fs * 0.025f));
		const float eps = 1e-6f * (float)N * (float)N;
		/* An exponentially smoothed magnitude-squared coherence of two unrelated signals reads about
		 * 1/Neff, Neff = (1 + a) / (1 - a) frames (0.08 at 16 kHz, 0.16 at 8 kHz), and a gain of 1 - c
		 * then shaves the near speaker whenever the loopback carries signal without echo (defect 16).
		 * The echo coherences below are corrected for that bias: c' = (c - b) / (1 - b), floored at 0. */
		const float cb = (1.0f - a_s) / (1.0f + a_s);
		const float cb_scale = 1.0f / (1.0f - cb);
		float *const c_dy = st->sc.c_dy;
		float *const R = st->sc.R;

		/* matched-frame far spectrum at the independently estimated lag */
		float *const Xa_re = st->sc.Xa_re, *const Xa_im = st->sc.Xa_im;
		float *const Xb_re = st->sc.Xb_re, *const Xb_im = st->sc.Xb_im;
		memset(Xa_re, 0, AEC_MAX_BINS * sizeof(float));
		memset(Xa_im, 0, AEC_MAX_BINS * sizeof(float));
		memset(Xb_re, 0, AEC_MAX_BINS * sizeof(float));
		memset(Xb_im, 0, AEC_MAX_BINS * sizeof(float));
		int xd_on = 0;   /* far-near coherence at the estimated lag joins the echo coherence */
#ifndef AEC_NO_XD
		aec_delay_estimate(st, D_re, D_im, far_active);
		/* evidence of an echo: a lag is locked AND either the linear filter cancels at least 3 dB or the far end is
		 * strongly coherent with the microphone at that lag (the filter needs longer to converge than that). The
		 * start-up phase (no half-duplex gate any more) ends when the far end is active but no echo is found, or
		 * after a fixed far-active time: a loopback with low-level signal and no echo path must not be treated as an echo (defect 16). */
		const bool echo_ev = st->lag_ok && (st->acc_res < 0.5f * st->acc_near || st->cxd_avg > AEC_XD_EVID);
		if (far_sig && echo_ev)
			st->echo_seen = 1;
		if (far_sig && !st->gate_off) {
			st->gate_far++;
			if (!echo_ev)
				st->gate_noecho++;
			if ((float)st->gate_noecho * (float)L >= AEC_GATE_NOECHO_S * fs ||
			    (float)st->gate_far * (float)L >= AEC_GATE_MAX_S * fs)
				st->gate_off = 1;
		}
		/* Only once an echo has been seen, or during the start-up phase: with a loopback that has no echo path, a
		 * spurious lag (two unrelated signals with similar envelopes) would otherwise shave the near speaker (defect 16). */
		xd_on = st->lag_ok && (st->echo_seen || !st->gate_off);
		if (xd_on) {
			float *const blk = st->sc.blk, *const ft = st->sc.ft;
			memset(ft, 0, AEC_MAX_FFT_LEN * sizeof(float));
			aec_far_block(st, st->lag_best * L, blk);
			memcpy(ft + L, blk, L * sizeof(float));
			audio_process_rdft_forward(N, ft, Xa_re, Xa_im);
			/* the true lag may lie half a block from the grid: second candidate toward the better neighbour */
			memset(ft, 0, AEC_MAX_FFT_LEN * sizeof(float));
			aec_far_block(st, st->lag_best * L + st->lag_half * (L / 2), blk);
			memcpy(ft + L, blk, L * sizeof(float));
			audio_process_rdft_forward(N, ft, Xb_re, Xb_im);
		}
#endif
		float *const c_xd = st->sc.c_xd;
		const float *Xpk_re = NULL, *Xpk_im = NULL;
		{
			float *const Dw_re = st->sc.Dw_re, *const Dw_im = st->sc.Dw_im;
			memcpy(st->sc.ft, st->d_old, L * sizeof(float));
			memcpy(st->sc.ft + L, near_block, L * sizeof(float));
			audio_process_rdft_forward(N, st->sc.ft, Dw_re, Dw_im);
			if (st->pk_cur != st->pk_used) {
				memset(st->Spk_dd, 0, sizeof(st->Spk_dd)); memset(st->Spk_xx, 0, sizeof(st->Spk_xx));
				memset(st->Spk_re, 0, sizeof(st->Spk_re)); memset(st->Spk_im, 0, sizeof(st->Spk_im));
				st->pk_used = st->pk_cur;
			}
			if (st->pk_used >= 0) {
				int idx = (st->x_pos + st->pk_used) % P;
				Xpk_re = st->X_re[idx]; Xpk_im = st->X_im[idx];
				const float b = 1.0f - a_s;
				for (int k = 0; k < K; k++) {
					float xx = Xpk_re[k] * Xpk_re[k] + Xpk_im[k] * Xpk_im[k];
					float dd = Dw_re[k] * Dw_re[k] + Dw_im[k] * Dw_im[k];
					st->Spk_dd[k] = a_s * st->Spk_dd[k] + b * dd;
					st->Spk_xx[k] = a_s * st->Spk_xx[k] + b * xx;
					st->Spk_re[k] = a_s * st->Spk_re[k] + b * (Dw_re[k] * Xpk_re[k] + Dw_im[k] * Xpk_im[k]);
					st->Spk_im[k] = a_s * st->Spk_im[k] + b * (Dw_im[k] * Xpk_re[k] - Dw_re[k] * Xpk_im[k]);
				}
			}
			memcpy(st->d_old, near_block, L * sizeof(float));
		}

		/* The coherence statistics use the background (always adapting) error when the far end is active: the
		 * foreground is held back by its promotion rule and the output guard, so its error equals the microphone
		 * much of the time and says nothing about echo. A background that adds energy (smoothed error power above
		 * the microphone's, 5 % hysteresis) is bypassed in the output. */
		const bool use_bg = far_active;
		if (use_bg) {
			float sd = 0.0f, se = 0.0f;
			for (int k = 0; k < K; k++) { sd += st->Sdd[k]; se += st->See[k]; }
			st->diverge = (st->diverge ? 1.05f : 1.0f) * se > sd;
		}
		float cxd_acc = 0.0f;
		for (int k = 0; k < K; k++) {
			float dd = D_re[k] * D_re[k] + D_im[k] * D_im[k];
			float ee = Pe[k];
			float E2_re = E_re[k], E2_im = E_im[k];
			if (use_bg) {
				E2_re = st->sc.Es_re[k]; E2_im = st->sc.Es_im[k];
				ee = E2_re * E2_re + E2_im * E2_im;
			}
			float yy = Py[k];
			/* D * conj(E), D * conj(Yh) */
			float de_re = D_re[k] * E2_re + D_im[k] * E2_im;
			float de_im = D_im[k] * E2_re - D_re[k] * E2_im;
			float dy_re = D_re[k] * H_re[k] + D_im[k] * H_im[k];
			float dy_im = D_im[k] * H_re[k] - D_re[k] * H_im[k];
			float xx = Xa_re[k] * Xa_re[k] + Xa_im[k] * Xa_im[k];
			float xd_re = D_re[k] * Xa_re[k] + D_im[k] * Xa_im[k];
			float xd_im = D_im[k] * Xa_re[k] - D_re[k] * Xa_im[k];
			float xx2 = Xb_re[k] * Xb_re[k] + Xb_im[k] * Xb_im[k];
			float xd2_re = D_re[k] * Xb_re[k] + D_im[k] * Xb_im[k];
			float xd2_im = D_im[k] * Xb_re[k] - D_re[k] * Xb_im[k];
			float b = 1.0f - a_s;
			st->Sdd[k] = a_s * st->Sdd[k] + b * dd;
			st->See[k] = a_s * st->See[k] + b * ee;
			st->Syy[k] = a_s * st->Syy[k] + b * yy;
			st->Sde_re[k] = a_s * st->Sde_re[k] + b * de_re;
			st->Sde_im[k] = a_s * st->Sde_im[k] + b * de_im;
			st->Sdy_re[k] = a_s * st->Sdy_re[k] + b * dy_re;
			st->Sdy_im[k] = a_s * st->Sdy_im[k] + b * dy_im;
			st->Sxx[k] = a_s * st->Sxx[k] + b * xx;
			st->Sxd_re[k] = a_s * st->Sxd_re[k] + b * xd_re;
			st->Sxd_im[k] = a_s * st->Sxd_im[k] + b * xd_im;
			st->Sxx2[k] = a_s * st->Sxx2[k] + b * xx2;
			st->Sxd2_re[k] = a_s * st->Sxd2_re[k] + b * xd2_re;
			st->Sxd2_im[k] = a_s * st->Sxd2_im[k] + b * xd2_im;
			R[k] = st->eta * st->Syy[k];
			c_dy[k] = (st->Sdy_re[k] * st->Sdy_re[k] + st->Sdy_im[k] * st->Sdy_im[k]) /
				  (st->Sdd[k] * st->Syy[k] + eps);
			c_xd[k] = xd_on ? (st->Sxd_re[k] * st->Sxd_re[k] + st->Sxd_im[k] * st->Sxd_im[k]) /
				  (st->Sdd[k] * st->Sxx[k] + eps) : 0.0f;
			if (xd_on) {
				float c2 = (st->Sxd2_re[k] * st->Sxd2_re[k] + st->Sxd2_im[k] * st->Sxd2_im[k]) /
					   (st->Sdd[k] * st->Sxx2[k] + eps);
				if (c2 > c_xd[k])
					c_xd[k] = c2;
			}
			if (Xpk_re && st->echo_seen) {
				float c3 = (st->Spk_re[k] * st->Spk_re[k] + st->Spk_im[k] * st->Spk_im[k]) /
					   (st->Spk_dd[k] * st->Spk_xx[k] + eps);
				if (c3 > c_xd[k])
					c_xd[k] = c3;
			}
			if (k >= (int)(300.0f * (float)N / fs) && k <= (int)(3500.0f * (float)N / fs) && k < K)
				cxd_acc += (c_xd[k] - cb) * cb_scale > 0.0f ? (c_xd[k] - cb) * cb_scale : 0.0f;
			if (c_xd[k] > c_dy[k])
				c_dy[k] = c_xd[k];
			c_dy[k] = (c_dy[k] - cb) * cb_scale;
			if (c_dy[k] < 0.0f)
				c_dy[k] = 0.0f;
		}
		{
			int ka = (int)(300.0f * (float)N / fs), kb = (int)(3500.0f * (float)N / fs);
			if (kb > K - 1) kb = K - 1;
			st->cxd_avg = cxd_acc / (float)(kb - ka + 1);
		}

		if (st->far_hang > 0) {
#ifdef AEC_DIAG_NO_SUPPRESS
			memcpy(out_block, e_linear, L * sizeof(float));
			return;
#endif
			float min_floor, oversub, od_max;
			if (st->nlp_mode == 0) {
				min_floor = AEC_FLOOR_M0; oversub = 1.0f; od_max = 2.0f;
			} else if (st->nlp_mode == 1) {
				min_floor = AEC_FLOOR_M1; oversub = 1.5f; od_max = 4.0f;
			} else {
				min_floor = AEC_FLOOR_M2; oversub = 2.0f; od_max = 6.0f;
			}
			if (st->safe_suppression > 0.0f && st->safe_suppression < 1.0f)
				min_floor *= st->safe_suppression;

			int k0 = (int)(300.0f * (float)N / fs);
			int k1 = (int)(3500.0f * (float)N / fs);
			if (k1 > K - 1) k1 = K - 1;
			if (k0 > k1) k0 = k1;
#ifdef AEC_DIAG
			float dg_gs = 0.0f;
#endif
			float c_avg = 0.0f;
			for (int k = k0; k <= k1; k++)
				c_avg += c_dy[k];
			c_avg /= (float)(k1 - k0 + 1);
			float t = (c_avg - 0.5f) / 0.4f;
			t = t < 0.0f ? 0.0f : (t > 1.0f ? 1.0f : t);
			float od = 1.0f + (od_max - 1.0f) * t;
			float *const c_de = st->sc.c_de;
			float cde_avg = 0.0f;
			for (int k = 0; k < K; k++) {
				c_de[k] = (st->Sde_re[k] * st->Sde_re[k] + st->Sde_im[k] * st->Sde_im[k]) /
					  (st->Sdd[k] * st->See[k] + eps);
				if (k >= k0 && k <= k1)
					cde_avg += c_de[k];
			}
			cde_avg /= (float)(k1 - k0 + 1);
			/* Near-speech state (hysteresis): the error follows the microphone and the far end does not. The gain is
			 * then the error-microphone coherence alone and no overdrive is applied. */
			if (cde_avg > AEC_NS_SET_DE && c_avg < AEC_NS_SET_XD)
				st->near_state = 1;
			else if (cde_avg < AEC_NS_CLR_DE || c_avg > AEC_NS_CLR_XD)
				st->near_state = 0;
			/* Echo memory: while the far end has not been coherent with the microphone for a few seconds there is
			 * no echo to suppress, and a difference between error and microphone is filter misadjustment, not echo. */
			st->echo_mem -= AEC_EM_DEC * (float)L / fs;
			if (st->echo_mem < 0.0f)
				st->echo_mem = 0.0f;
			if (c_avg > AEC_EM_THR && c_avg > st->echo_mem)
				st->echo_mem = c_avg;
			const bool no_echo = st->echo_mem <= 0.0f;
			if (!st->near_state && od < AEC_OD_ECHO)
				od = AEC_OD_ECHO;

			for (int k = 0; k < K; k++) {
				float g_lin = 1.0f - oversub * R[k] / (st->See[k] + eps);
				if (g_lin < 0.0f) g_lin = 0.0f;
				float g_coh = 1.0f - c_dy[k];
				if (!no_echo && c_de[k] < g_coh) g_coh = c_de[k];
				float g = g_lin < g_coh ? g_lin : g_coh;
				if (!(g > 0.0f)) g = 0.0f;
				if (g > 1.0f) g = 1.0f;
				if (st->near_state)
					g = c_de[k] > 1.0f ? 1.0f : c_de[k];
				else if (od > 1.0f)
					g = powf(g, od);

				if (k >= st->restrain_bin_start && k <= st->restrain_bin_end && st->restrain_factor > 0.0f)
					g *= (1.0f - st->restrain_factor);

				if (g < min_floor) g = min_floor;
				if (g > 1.0f) g = 1.0f;
#ifdef AEC_DIAG
				if (k >= k0 && k <= k1) dg_gs += g;
#endif
				if (use_bg && st->diverge) {
					E_re[k] = D_re[k];
					E_im[k] = D_im[k];
				}
				E_re[k] *= g;
				E_im[k] *= g;
			}

			audio_process_rdft_inverse(N, E_re, E_im, e_time);

			#pragma GCC ivdep
			for (int i = 0; i < L; i++)
				out_block[i] = e_time[L + i] * ifft_scale;
#ifdef AEC_DIAG
			st->dg_gmean = dg_gs / (float)(k1 - k0 + 1);
#endif
		} else {
			memcpy(out_block, e_linear, L * sizeof(float));
#ifdef AEC_DIAG
			st->dg_gmean = 1.0f;
#endif
		}
	}
#ifdef AEC_DIAG
	if (st->dg) {
		if (st->dg2) {
			fwrite(yf_time + L, sizeof(float), L, st->dg2);
			fwrite(y_time + L, sizeof(float), L, st->dg2);
		}
		fprintf(st->dg, "%ld %d %.4g %.4g %.4g %.4g %.4g %.4g %d %d %.3f %.3f %.3f %d %d %d %.3f %.3f %.0f\n", st->dg_blk, (int)far_active,
			near_energy, ef_energy, res_energy, st->Sd, st->Sf, st->Sb, st->lag_ok, st->lag_best,
			st->dg_cmax, st->dg_gmean, st->eta, st->dg_copy, st->dg_reset, (int)guard, st->dg_cde, st->dg_cxd, st->dg_hard);
		st->dg_cde = st->dg_cxd = st->dg_hard = 0;
		st->dg_copy = st->dg_reset = 0;
	}
	st->dg_blk++;
#endif
}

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

	struct aec_state *st = calloc(1, sizeof(*st));
	if (!st) {
		free(h);
		return NULL;
	}

	if (sample_rate <= 16000) {
		st->block_len = 64;
		st->fft_len = 128;
	} else {
		st->block_len = 128;
		st->fft_len = 256;
	}

	st->num_bins = (st->fft_len >> 1) + 1;
	st->num_partitions = AEC_NUM_PARTITIONS;
	st->sample_rate = sample_rate;
	st->samples_10ms = sample_rate / 100;
	st->far_gain = cfg.far_gain;
	st->near_gain = cfg.near_gain;
	st->nlp_mode = cfg.nlp_mode;

	/* Initialize far-end delay line pre-filled with silence (zeroes) */
	if (cfg.delay_ms > 0) {
		st->delay_samples = (cfg.delay_ms * sample_rate) / 1000;
		if (st->delay_samples >= AEC_MAX_DELAY_SAMP)
			st->delay_samples = AEC_MAX_DELAY_SAMP - 1;
	}
	st->delay_base = st->delay_samples;

	st->eta = 0.25f;
	st->lag_acc = -1;
	st->mu = (cfg.user_mode && cfg.mu_min > 0.0f) ? 0.35f : (sample_rate <= 8000 ? AEC_MU0_8K : AEC_MU0);
	st->mu0 = st->mu;
	st->mu_min = (cfg.user_mode && cfg.mu_min > 0.0f) ? cfg.mu_min : (sample_rate <= 8000 ? AEC_MU_MIN_8K : AEC_MU_MIN);
	st->mu_decay = (cfg.user_mode && cfg.mu_decay > 0.0f) ? cfg.mu_decay : AEC_MU_DECAY;
	st->far_pow_thd = (cfg.user_mode && cfg.far_pow_thd > 0.0f) ? cfg.far_pow_thd : 50.0f;
	st->safe_suppression = (cfg.user_mode && cfg.safe_suppression > 0.0f) ? cfg.safe_suppression : 1.0f;
	st->chassis_margin_db = 4.5f;

	if (cfg.user_mode && cfg.restrain_band_wide > 0 && cfg.restrain_factor > 0.0f) {
		float bin_hz = (float)sample_rate / (float)st->fft_len;
		float f_low = (float)cfg.restrain_band_center - (float)cfg.restrain_band_wide * 0.5f;
		float f_high = (float)cfg.restrain_band_center + (float)cfg.restrain_band_wide * 0.5f;
		if (f_low < 0.0f) f_low = 0.0f;
		st->restrain_bin_start = (int)(f_low / bin_hz);
		st->restrain_bin_end = (int)(f_high / bin_hz);
		st->restrain_factor = (cfg.restrain_factor > 0.9f) ? 0.9f : cfg.restrain_factor;
	}

	aec_rdft_init();
#ifdef AEC_DIAG
	{
		const char *tp = getenv("AEC_TRACE");
		if (tp) {
			char nm[512];
			st->dg = fopen(tp, "w");
			snprintf(nm, sizeof(nm), "%s.yf", tp);
			st->dg2 = fopen(nm, "wb");
		}
	}
#endif

	h->aec = st;
	return h;
}

int audio_process_aec_process(struct aec_handle *h, struct aec_frame *f)
{
	if (!h || h->magic != AEC_MAGIC || !f || !h->aec)
		return -1;

	int bytes_per_10ms = (h->sample_rate * 2) / 100;
	if (bytes_per_10ms == 0)
		return -1;

	struct aec_state *st = (struct aec_state *)h->aec;
	int num_frames = f->num_bytes / bytes_per_10ms;
	int samples_10ms = h->sample_rate / 100;
	int L = st->block_len;

	const float far_gain = h->far_gain;
	const float near_gain = h->near_gain;
	const int16_t *far_ptr = f->far;
	int16_t *near_ptr = f->near;

	for (int frm = 0; frm < num_frames; frm++) {
		/* Far-end delay compensation (configured plus tracked) in a ring buffer */
		for (int i = 0; i < samples_10ms; i++) {
			st->far_delay_buf[st->delay_idx] = (float)far_ptr[i] * far_gain;
			int rd = st->delay_idx - st->delay_samples;
			if (rd < 0)
				rd += AEC_MAX_DELAY_SAMP;
			st->far_fifo[st->far_avail++] = st->far_delay_buf[rd];
			if (++st->delay_idx >= AEC_MAX_DELAY_SAMP)
				st->delay_idx = 0;
		}

		for (int i = 0; i < samples_10ms; i++) {
			st->near_fifo[st->near_avail++] = (float)near_ptr[i] * near_gain;
		}

		/* Process complete L-sample blocks */
		while (st->far_avail >= L && st->near_avail >= L) {
			float out_block[AEC_MAX_BLOCK_LEN];
			st->raw_T = (st->delay_idx - st->far_avail) % AEC_MAX_DELAY_SAMP;
			if (st->raw_T < 0)
				st->raw_T += AEC_MAX_DELAY_SAMP;
			pbfdaf_process_block(st, st->far_fifo, st->near_fifo, out_block);

			memcpy(st->out_fifo + st->out_avail, out_block, L * sizeof(float));
			st->out_avail += L;

			st->far_avail -= L;
			if (st->far_avail > 0) {
				memmove(st->far_fifo, st->far_fifo + L, st->far_avail * sizeof(float));
			}

			st->near_avail -= L;
			if (st->near_avail > 0) {
				memmove(st->near_fifo, st->near_fifo + L, st->near_avail * sizeof(float));
			}
		}

		if (st->out_avail >= samples_10ms) {
			for (int i = 0; i < samples_10ms; i++) {
				near_ptr[i] = clamp_i16(st->out_fifo[i]);
			}
			st->out_avail -= samples_10ms;
			if (st->out_avail > 0) {
				memmove(st->out_fifo, st->out_fifo + samples_10ms, st->out_avail * sizeof(float));
			}
		} else {
			memset(near_ptr, 0, samples_10ms * sizeof(int16_t));
		}

		far_ptr += samples_10ms;
		near_ptr += samples_10ms;
	}

	return 0;
}

int audio_process_aec_free(struct aec_handle *h)
{
	if (!h || h->magic != AEC_MAGIC)
		return -1;

	if (h->aec) {
#ifdef AEC_DIAG
		if (((struct aec_state *)h->aec)->dg)
			fclose(((struct aec_state *)h->aec)->dg);
		if (((struct aec_state *)h->aec)->dg2)
			fclose(((struct aec_state *)h->aec)->dg2);
#endif
		free(h->aec);
		h->aec = NULL;
	}
	free(h);
	return 0;
}
