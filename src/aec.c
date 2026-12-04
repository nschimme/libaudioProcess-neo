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
#define AEC_OD_ECHO         2.5f
#endif
/* 16 kHz only (measured there, like the per-bin overdrive weighting below): the overdrive floor while the near-speech state is off.
 * It is lower than at the other rates, because the averaged second filter below leaves less echo in double talk to be suppressed. */
#define AEC_OD_ECHO16       2.0f
/* near-speech state: the error is coherent with the microphone (c_de) and the microphone is not coherent with the echo (c_avg) */
/* Second, slowly averaged copy of the filter taps (15 kHz < fs < 17 kHz): the Kalman filter assumes a fast-moving echo path, which
 * keeps its gain high in double talk; the output is taken from whichever of the two has the lower smoothed error power. */
#define AEC_AVG_ALPHA       0.01f   /* weight of the new taps per block in the average */
#define AEC_AVG_EVERY       4       /* the average is updated every this many blocks (weight scaled) */
#define AEC_AVG_SEL_S       0.1f    /* smoothing time of the error powers the choice is made from, seconds */
#define AEC_AVG_GATE        0.7f    /* the taps are averaged only while the filter itself has less than this share of the average's error power */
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
#ifndef AEC_RR_THR
#define AEC_RR_THR 0.3f   /* coherence of the error with the far end above which a loss of cancellation counts as a path change */
#endif
#ifndef AEC_WIPE_K
#define AEC_WIPE_K 3.0f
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

#ifndef AEC_GAMMA
#define AEC_GAMMA       0.55f   /* weight of the fast echo evidence in the coherence gain */
#endif
#define AEC_GAM_MS      8.0f   /* its smoothing time */
#ifndef AEC_COH_S
#define AEC_COH_S       0.1f   /* smoothing time of the coherence statistics, seconds (was 0.025; with the fast evidence below the release stays quick) */
#endif
/* Overdrive per bin at 16 kHz only (measured there; 8 kHz loses double-talk quality in harness A3, higher rates are unmeasured): reduced
 * where the echo estimate explains little of the error power and the echo coherence is low (near speech in double talk, where the
 * full overdrive takes the near speaker down with the echo). */
#define AEC_OD_R0       2.0f   /* echo-estimate to error power ratio per bin at which the overdrive is full */
#define AEC_OD_C        0.5f   /* echo coherence at which the overdrive is full */
#define AEC_OD_MINFS    15000.0f   /* applied for AEC_OD_MINFS < fs < AEC_OD_MAXFS */
#define AEC_OD_MAXFS    17000.0f

/* Frequency-domain Kalman filter of the echo path (partitioned-block FDKF with a diagonal state covariance) */
#define AEC_KF_A2REF    0.99f  /* state transition factor squared, per 4 ms (a random walk of the filter taps) */
#define AEC_KF_BETA     0.85f  /* smoothing of the error power the observation-noise estimate is taken from */
#define AEC_KF_LAM      0.5f   /* information carried by the overlap-save observation (half the frame is valid) */
#define AEC_KF_MU       1.3f   /* gain multiplier */
#define AEC_KF_P0       0.05f  /* state variance at start-up and after a wipe or a shift of the taps */
#define AEC_KF_PMAX     0.2f   /* ceiling for the growth by process noise, per unit of the bin's filter energy (at least 1) */
#define AEC_KF_PMIN     1e-6f
#define AEC_KF_RHO      0.1f   /* process-noise floor: fraction of the mean tap energy over the partitions */
#define AEC_KF_PSIFLOOR 0.1f   /* observation noise is at least this fraction of the smoothed error power */
#define AEC_KF_W        16.0f  /* suppressor: weight of the echo-estimate to error power ratio in the coherence gain */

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
	float X_pw[AEC_NUM_PARTITIONS][AEC_MAX_BINS];   /* |X|^2 of each slot, kept with it */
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
	float W2_re[AEC_NUM_PARTITIONS][AEC_MAX_BINS];   /* averaged taps (avg_on only) */
	float W2_im[AEC_NUM_PARTITIONS][AEC_MAX_BINS];
	float sel_sf, sel_ss, k_sel;
	int avg_on, avg_cnt;

	/* Kalman filter state of the echo filter: diagonal state-error covariance per partition and bin, smoothed
	 * error power, and the observation-noise PSD estimate */
	float Pk[AEC_NUM_PARTITIONS][AEC_MAX_BINS];
	float PEs[AEC_MAX_BINS];
	float Psi[AEC_MAX_BINS];
	float kf_a2;              /* state transition factor squared, per block */
	float wbar[AEC_MAX_BINS]; /* energy of the filter taps summed over the partitions, as of the previous block */
	float k_lam, k_beta, k_pm, k_fl, k_acc, k_best, k_ag;   /* per-instance smoothing factors, scaled by the block duration */
	float gam[AEC_MAX_BINS];  /* echo-estimate to microphone power ratio per bin, smoothed over about 8 ms */
	float k_as, k_cb, k_cbs, k_am, k_a, k_asd, k_flmax, k_ifft;   /* per-instance constants (smoothing factors, scales) */
	float Syb;                /* smoothed energy of the background echo estimate */
	float Sd;                 /* smoothed block energy of the near signal */
	float Sxx[AEC_MAX_BINS];
	float Sxd_re[AEC_MAX_BINS], Sxd_im[AEC_MAX_BINS];
	float Sdy_re[AEC_MAX_BINS], Sdy_im[AEC_MAX_BINS];
	float Sex_re[AEC_MAX_BINS], Sex_im[AEC_MAX_BINS];   /* error against the far end at the independent lag */
	float rr_avg;             /* coherence of the error with the far end at that lag (300-3500 Hz); 1 when unknown */

	/* independent delay estimate (band-energy correlation of near against past raw far blocks) */
	int   raw_T;                                  /* ring index of the far sample aligned with near_block[0] */
	float nf_hist[AEC_LAG_RING][AEC_LAG_BANDS];   /* mean-removed log band energies of raw far blocks */
	int   hist_pos;
	float mean_f[AEC_LAG_BANDS], mean_n[AEC_LAG_BANDS];
	float Clag[AEC_LAG_RING];
	int   lag_half;                               /* +1 / -1: neighbouring lag with the higher correlation */
	float Sxx2[AEC_MAX_BINS];
	float Sxd2_re[AEC_MAX_BINS], Sxd2_im[AEC_MAX_BINS];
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
		float x_time[AEC_MAX_FFT_LEN], y_time[AEC_MAX_FFT_LEN], y2_time[AEC_MAX_FFT_LEN];
		float Y2_re[AEC_MAX_BINS], Y2_im[AEC_MAX_BINS], Hf_re[AEC_MAX_BINS], Hf_im[AEC_MAX_BINS];
		float d_time[AEC_MAX_FFT_LEN], yl_time[AEC_MAX_FFT_LEN];
		float e_time[AEC_MAX_FFT_LEN], w_time[AEC_MAX_FFT_LEN], ft[AEC_MAX_FFT_LEN];
		float e_linear[AEC_MAX_BLOCK_LEN], blk[AEC_MAX_BLOCK_LEN];
		float Y_re[AEC_MAX_BINS], Y_im[AEC_MAX_BINS];
		float D_re[AEC_MAX_BINS], D_im[AEC_MAX_BINS], E_re[AEC_MAX_BINS], E_im[AEC_MAX_BINS];
		float H_re[AEC_MAX_BINS], H_im[AEC_MAX_BINS], Pe[AEC_MAX_BINS], Py[AEC_MAX_BINS];
		float cst[AEC_MAX_BINS], Eb_re[AEC_MAX_BINS], Eb_im[AEC_MAX_BINS];
		float c_dy[AEC_MAX_BINS], R[AEC_MAX_BINS], c_xd[AEC_MAX_BINS], c_de[AEC_MAX_BINS];
		float Xa_re[AEC_MAX_BINS], Xa_im[AEC_MAX_BINS], Xb_re[AEC_MAX_BINS], Xb_im[AEC_MAX_BINS];
		float F_re[AEC_MAX_BINS], F_im[AEC_MAX_BINS], Dw_re[AEC_MAX_BINS], Dw_im[AEC_MAX_BINS], nsum[AEC_MAX_BINS];
	} sc;
#ifdef AEC_DIAG
	FILE *dg, *dg2;
	long  dg_blk;
	float dg_cmax, dg_gmean;
	int   dg_copy, dg_reset;
	float dg_cde, dg_cxd, dg_hard;
#endif
};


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
	const float am = st->k_am;
	const float a = st->k_a;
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
#ifdef AEC_DIAG
	st->dg_reset += 1;
#endif
	const int P = st->num_partitions;
	if (parts > 0) {
		for (int p = 0; p + parts < P; p++) {
			memcpy(st->W_re[p], st->W_re[p + parts], sizeof(st->W_re[p]));
			memcpy(st->W_im[p], st->W_im[p + parts], sizeof(st->W_im[p]));
			memcpy(st->Pk[p], st->Pk[p + parts], sizeof(st->Pk[p]));
			memcpy(st->W2_re[p], st->W2_re[p + parts], sizeof(st->W2_re[p]));
			memcpy(st->W2_im[p], st->W2_im[p + parts], sizeof(st->W2_im[p]));
		}
		for (int p = (P - parts > 0 ? P - parts : 0); p < P; p++) {
			memset(st->W_re[p], 0, sizeof(st->W_re[p]));
			memset(st->W_im[p], 0, sizeof(st->W_im[p]));
			memset(st->W2_re[p], 0, sizeof(st->W2_re[p]));
			memset(st->W2_im[p], 0, sizeof(st->W2_im[p]));
			for (int k = 0; k < AEC_MAX_BINS; k++) st->Pk[p][k] = AEC_KF_P0;
		}
	} else if (parts < 0) {
		const int q = -parts;
		for (int p = P - 1; p >= q; p--) {
			memcpy(st->W_re[p], st->W_re[p - q], sizeof(st->W_re[p]));
			memcpy(st->W_im[p], st->W_im[p - q], sizeof(st->W_im[p]));
			memcpy(st->Pk[p], st->Pk[p - q], sizeof(st->Pk[p]));
			memcpy(st->W2_re[p], st->W2_re[p - q], sizeof(st->W2_re[p]));
			memcpy(st->W2_im[p], st->W2_im[p - q], sizeof(st->W2_im[p]));
		}
		for (int p = 0; p < (q < P ? q : P); p++) {
			memset(st->W_re[p], 0, sizeof(st->W_re[p]));
			memset(st->W_im[p], 0, sizeof(st->W_im[p]));
			memset(st->W2_re[p], 0, sizeof(st->W2_re[p]));
			memset(st->W2_im[p], 0, sizeof(st->W2_im[p]));
			for (int k = 0; k < AEC_MAX_BINS; k++) st->Pk[p][k] = AEC_KF_P0;
		}
	}
	memset(st->X_re, 0, sizeof(st->X_re));
	memset(st->X_im, 0, sizeof(st->X_im));
	memset(st->X_pw, 0, sizeof(st->X_pw));
	memset(st->x_old, 0, sizeof(st->x_old));
}

static void aec_kf_reset(struct aec_state *st)
{
	for (int p = 0; p < st->num_partitions; p++)
		for (int k = 0; k < AEC_MAX_BINS; k++)
			st->Pk[p][k] = AEC_KF_P0;
}

static void aec_wipe(struct aec_state *st)
{
#ifdef AEC_DIAG
	st->dg_copy = 1;
#endif
	aec_kf_reset(st);
	memset(st->W_re, 0, sizeof(st->W_re));
	memset(st->W_im, 0, sizeof(st->W_im));
	memset(st->W2_re, 0, sizeof(st->W2_re));
	memset(st->W2_im, 0, sizeof(st->W2_im));
	memset(st->X_re, 0, sizeof(st->X_re));
	memset(st->X_im, 0, sizeof(st->X_im));
	memset(st->X_pw, 0, sizeof(st->X_pw));
	memset(st->wbar, 0, sizeof(st->wbar));
	memset(st->x_old, 0, sizeof(st->x_old));
}

/* Frequency-domain convolution of the far-end history with the filter and, when the far end is active, the time
 * update of the Kalman filter (partitioned-block FDKF, diagonal covariance) in the same pass over the taps: the taps
 * of each partition and bin follow a random walk W(t+1) = A W(t) + v with the variance of v equal to
 * (1 - A^2) (|W|^2 + rho mean|W|^2). S is the state uncertainty projected into the error domain. The loop runs per
 * bin over the partitions (the sums stay in registers); the history is a ring, walked in two segments. */
static inline __attribute__((always_inline)) void aec_conv_kf(struct aec_state *st, const int kf, const int avg, float *Y_re, float *Y_im)
{
	const int K = st->num_bins, P = st->num_partitions;
	float *const S = st->sc.nsum, *const pmx = st->sc.F_im, *const cst = st->sc.cst;
	float *const wbar = st->wbar;
	const float a2 = st->kf_a2, b2 = 1.0f - a2;
	if (kf) {
		/* the ceiling and the process-noise floor come from the tap energy of the previous block, which is accumulated
		 * in this pass (one block old; it moves slowly) */
		for (int k = 0; k < K; k++) {
			const float w = wbar[k];
			pmx[k] = AEC_KF_PMAX * (w > 1.0f ? w : 1.0f);
			cst[k] = b2 * (AEC_KF_RHO / (float)P * w + AEC_KF_PMIN);
		}
	}
	const int p_split = P - st->x_pos;   /* partitions p < p_split sit in ring slots x_pos + p, the rest in slots p - p_split */
	for (int k = 0; k < K; k++) {
		float yr = 0.0f, yi = 0.0f, s = 0.0f, wb = 0.0f, y2r = 0.0f, y2i = 0.0f;
		const float pm = pmx[k], ck = cst[k];
		for (int seg = 0; seg < 2; seg++) {
			const int p0 = seg ? p_split : 0, p1 = seg ? P : p_split, d = seg ? -p_split : st->x_pos;
			for (int p = p0; p < p1; p++) {
				const float xr = st->X_re[p + d][k], xi = st->X_im[p + d][k];
				const float wr = st->W_re[p][k], wi = st->W_im[p][k];
				yr += xr * wr - xi * wi;
				yi += xr * wi + xi * wr;
				if (avg) {
					const float w2r = st->W2_re[p][k], w2i = st->W2_im[p][k];
					y2r += xr * w2r - xi * w2i;
					y2i += xr * w2i + xi * w2r;
				}
				if (kf) {
					const float pk = st->Pk[p][k];
					const float w2 = wr * wr + wi * wi;
					wb += w2;
					float v = a2 * pk + b2 * w2 + ck;
					/* process noise does not raise the variance beyond the ceiling (a larger start value only decays) */
					const float cap = pk > pm ? pk : pm;
					v = v < cap ? v : cap;
					st->Pk[p][k] = v;
					s += st->X_pw[p + d][k] * v;
				}
			}
		}
		Y_re[k] = yr;
		Y_im[k] = yi;
		if (avg) {
			st->sc.Y2_re[k] = y2r;
			st->sc.Y2_im[k] = y2i;
		}
		if (kf) {
			S[k] = s;
			wbar[k] = wb;
		}
	}
}

/* Measurement update of the Kalman filter. Er/Ei is the error spectrum of the block (overlap-save, first half zero).
 * The observation noise PSD (near speech, background noise, what the model cannot cancel) is what remains of the
 * smoothed error power after the predicted state uncertainty is removed. Every bin and partition gets its own gain:
 * small while the error is dominated by near-end signals, large while the filter is uncertain. No double-talk detector. */
static void aec_kf_update(struct aec_state *st, const float *Er, const float *Ei)
{
	const int K = st->num_bins, P = st->num_partitions;
	const float *const S = st->sc.nsum;
	const int p_split = P - st->x_pos;
	for (int k = 0; k < K; k++) {
		const float e2 = Er[k] * Er[k] + Ei[k] * Ei[k];
		st->PEs[k] = st->k_beta * st->PEs[k] + (1.0f - st->k_beta) * e2;
		const float ps = st->PEs[k] - S[k];
		const float fl = AEC_KF_PSIFLOOR * st->PEs[k];
		const float den = AEC_KF_MU / (S[k] + (ps > fl ? ps : fl) + 1e-9f);   /* gain multiplier over the predicted error power */
		const float er = Er[k], ei = Ei[k];
		for (int seg = 0; seg < 2; seg++) {
			const int p0 = seg ? p_split : 0, p1 = seg ? P : p_split, d = seg ? -p_split : st->x_pos;
			for (int p = p0; p < p1; p++) {
				const float xr = st->X_re[p + d][k], xi = st->X_im[p + d][k];
				const float pk = st->Pk[p][k];
				const float g = pk * den;
				st->W_re[p][k] += g * (er * xr + ei * xi);
				st->W_im[p][k] += g * (ei * xr - er * xi);
				st->Pk[p][k] = pk * (1.0f - AEC_KF_LAM * g * st->X_pw[p + d][k]);
			}
		}
	}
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
	{
		const float *xr = st->X_re[st->x_pos], *xi = st->X_im[st->x_pos];
		float *xp = st->X_pw[st->x_pos];
		for (int k = 0; k < K; k++)
			xp[k] = xr[k] * xr[k] + xi[k] * xi[k];
	}

	/* 2. Frequency-domain convolution */
	float *const Y_re = st->sc.Y_re, *const Y_im = st->sc.Y_im;
	float far_energy = 0.0f;
	for (int i = 0; i < L; i++)
		far_energy += far_block[i] * far_block[i];
	if (far_energy > st->far_pow_thd) {
		if (st->avg_on) aec_conv_kf(st, 1, 1, Y_re, Y_im);
		else aec_conv_kf(st, 1, 0, Y_re, Y_im);
	} else {
		if (st->avg_on) aec_conv_kf(st, 0, 1, Y_re, Y_im);
		else aec_conv_kf(st, 0, 0, Y_re, Y_im);
	}

	/* 3. Inverse transform of the echo estimate */
	float *const y_time = st->sc.y_time;
	audio_process_rdft_inverse(N, Y_re, Y_im, y_time);

	const float ifft_scale = st->k_ifft;
	#pragma GCC ivdep
	for (int i = 0; i < N; i++) {
		y_time[i] *= ifft_scale;
	}

	/* yv is the echo estimate that is subtracted: the filter's own, or at 16 kHz the averaged copy's while its smoothed error
	 * power over the last 0.1 s is the lower (the average holds the echo path through double talk, the filter follows changes) */
	const float *yv = y_time;
	bool use2 = false;
	if (st->avg_on) {
		float *const y2_time = st->sc.y2_time;
		audio_process_rdft_inverse(N, st->sc.Y2_re, st->sc.Y2_im, y2_time);
		float e1 = 0.0f, e2 = 0.0f;
		for (int i = 0; i < L; i++) {
			y2_time[L + i] *= ifft_scale;
			const float d1 = near_block[i] - y_time[L + i], d2 = near_block[i] - y2_time[L + i];
			e1 += d1 * d1;
			e2 += d2 * d2;
		}
		st->sel_sf = st->k_sel * st->sel_sf + (1.0f - st->k_sel) * e1;
		st->sel_ss = st->k_sel * st->sel_ss + (1.0f - st->k_sel) * e2;
		use2 = st->sel_ss < st->sel_sf;
		if (use2) yv = y2_time;
	}

	float *const e_linear = st->sc.e_linear;
	float near_energy = 0.0f;
	float res_energy = 0.0f;   /* residual */
	float yb_energy = 0.0f;    /* echo estimate */

	#pragma GCC ivdep
	for (int i = 0; i < L; i++) {
		float d_val = near_block[i];
		float eb = d_val - yv[L + i];
		e_linear[i] = eb;
		res_energy += eb * eb;
		yb_energy += yv[L + i] * yv[L + i];
		near_energy += d_val * d_val;
	}

	/* output guard: an error block that adds energy is bypassed (the filter is mis-adjusted) */
	const bool guard = res_energy > 2.0f * near_energy;
	if (guard)
		memcpy(e_linear, near_block, L * sizeof(float));

	/* 4. Power tracking & Double-Talk Detection (DTD) */
	const float lambda = st->k_lam;
	const float *X_pw_0 = st->X_pw[st->x_pos];

	#pragma GCC ivdep
	for (int k = 0; k < K; k++)
		st->power_X[k] = lambda * st->power_X[k] + (1.0f - lambda) * X_pw_0[k];

	st->near_pwr_smooth = 0.8f * st->near_pwr_smooth + 0.2f * near_energy;
	st->far_pwr_smooth = 0.8f * st->far_pwr_smooth + 0.2f * far_energy;

	/* Matched-frame spectra: near D, linear residual E, linear echo estimate Yh */
	float *const d_time = st->sc.d_time, *const yl_time = st->sc.yl_time, *const e_time = st->sc.e_time;
	memset(d_time, 0, L * sizeof(float));
	memset(yl_time, 0, L * sizeof(float));
	memcpy(d_time + L, near_block, L * sizeof(float));
	memcpy(yl_time + L, yv + L, L * sizeof(float));

	float *const D_re = st->sc.D_re, *const D_im = st->sc.D_im;
	float *const E_re = st->sc.E_re, *const E_im = st->sc.E_im;
	float *const H_re = st->sc.H_re, *const H_im = st->sc.H_im;
	audio_process_rdft_forward(N, d_time, D_re, D_im);
	audio_process_rdft_forward(N, yl_time, H_re, H_im);
	/* the transform is linear and the three signals share a zero first half: background error Eb = D - H, and the
	 * matched-frame error E is that, or the microphone itself when the output guard bypasses the filter */
	float *const Eb_re = st->sc.Eb_re, *const Eb_im = st->sc.Eb_im;
	if (use2) {
		/* the filter keeps adapting on its own error (Eb), not on the averaged copy's, so that it does not lock onto the average */
		float *const Hf_re = st->sc.Hf_re, *const Hf_im = st->sc.Hf_im;
		memset(yl_time, 0, L * sizeof(float));
		memcpy(yl_time + L, y_time + L, L * sizeof(float));
		audio_process_rdft_forward(N, yl_time, Hf_re, Hf_im);
		for (int k = 0; k < K; k++) {
			Eb_re[k] = D_re[k] - Hf_re[k];
			Eb_im[k] = D_im[k] - Hf_im[k];
			E_re[k] = guard ? D_re[k] : D_re[k] - H_re[k];
			E_im[k] = guard ? D_im[k] : D_im[k] - H_im[k];
		}
	} else {
		for (int k = 0; k < K; k++) {
			Eb_re[k] = D_re[k] - H_re[k];
			Eb_im[k] = D_im[k] - H_im[k];
			E_re[k] = guard ? D_re[k] : Eb_re[k];
			E_im[k] = guard ? D_im[k] : Eb_im[k];
		}
	}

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
			st->far_lvl = st->k_fl * st->far_lvl + (1.0f - st->k_fl) * (far_energy + 1.0f);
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
		const float fl_max = st->k_flmax;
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
		st->mPe[k] += st->k_pm * de;
		st->mPy[k] += st->k_pm * dy;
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

	/* block energies on a 4 ms scale */
	{
		const float a = st->k_asd;
		st->Sd = a * st->Sd + (1.0f - a) * near_energy;
		st->Syb = a * st->Syb + (1.0f - a) * yb_energy;
	}

	/* 6. Filter adaptation in frequency domain */
	if (far_active) {
		aec_kf_update(st, Eb_re, Eb_im);
		/* the average follows the filter only while the filter is clearly the better of the two (single talk, where the path is observed) */
		if (st->avg_on && ++st->avg_cnt >= AEC_AVG_EVERY) {
			st->avg_cnt = 0;
			if (st->sel_sf < AEC_AVG_GATE * st->sel_ss) {
				const float al = AEC_AVG_ALPHA * (float)AEC_AVG_EVERY;
				for (int p = 0; p < P; p++)
					for (int k = 0; k < K; k++) {
						st->W2_re[p][k] += al * (st->W_re[p][k] - st->W2_re[p][k]);
						st->W2_im[p][k] += al * (st->W_im[p][k] - st->W2_im[p][k]);
					}
			}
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
		st->acc_near = st->k_acc * st->acc_near + near_energy;
		st->acc_res = st->k_acc * st->acc_res + res_energy;
		const int cancelling = st->acc_res < 0.5f * st->acc_near;   /* at least 3 dB */
		/* cancellation relative to the best this filter recently achieved: a
		 * sudden 10 dB loss means the echo path changed under it */
		const float ratio = st->acc_near / (st->acc_res + 1.0f);
		st->best_ratio = ratio > st->best_ratio ? ratio : st->best_ratio * st->k_best;
		/* a loss of cancellation only counts as a changed path while the error still holds echo (is coherent with the far
		 * end at the independent lag); near speech at the level of the echo makes the ratio fall as well */
		const int collapsed = ratio < 0.1f * st->best_ratio && st->best_ratio > 10.0f && st->rr_avg > AEC_RR_THR;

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
				aec_wipe(st);
				st->delay_samples = st->delay_base;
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

	}

	/* 7. Coherence / residual-echo suppressor */
	{
		const float a_s = st->k_as;
		const float eps = 1e-6f * (float)N * (float)N;
		/* An exponentially smoothed magnitude-squared coherence of two unrelated signals reads about
		 * 1/Neff, Neff = (1 + a) / (1 - a) frames (0.02 at 16 kHz, 0.04 at 8 kHz with the 100 ms smoothing), and a gain of 1 - c
		 * then shaves the near speaker whenever the loopback carries signal without echo (defect 16).
		 * The echo coherences below are corrected for that bias: c' = (c - b) / (1 - b), floored at 0. */
		const float cb = st->k_cb;
		const float cb_scale = st->k_cbs;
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
			const float *const zblk = near_block;
			memcpy(st->sc.ft, st->d_old, L * sizeof(float));
			memcpy(st->sc.ft + L, zblk, L * sizeof(float));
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
			memcpy(st->d_old, zblk, L * sizeof(float));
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
		float cxd_acc = 0.0f, rr_acc = 0.0f;
		for (int k = 0; k < K; k++) {
			float dd = D_re[k] * D_re[k] + D_im[k] * D_im[k];
			float ee = Pe[k];
			float E2_re = E_re[k], E2_im = E_im[k];
			if (use_bg) {
				E2_re = st->sc.Eb_re[k]; E2_im = st->sc.Eb_im[k];
				ee = E2_re * E2_re + E2_im * E2_im;
			}
			float yy = Py[k];
			const float Zr = D_re[k], Zi = D_im[k];
			/* D * conj(E), D * conj(Yh) */
			float de_re = D_re[k] * E2_re + D_im[k] * E2_im;
			float de_im = D_im[k] * E2_re - D_re[k] * E2_im;
			float dy_re = Zr * H_re[k] + Zi * H_im[k];
			float dy_im = Zi * H_re[k] - Zr * H_im[k];
			float xx = Xa_re[k] * Xa_re[k] + Xa_im[k] * Xa_im[k];
			float xd_re = Zr * Xa_re[k] + Zi * Xa_im[k];
			float xd_im = Zi * Xa_re[k] - Zr * Xa_im[k];
			float xx2 = Xb_re[k] * Xb_re[k] + Xb_im[k] * Xb_im[k];
			float xd2_re = Zr * Xb_re[k] + Zi * Xb_im[k];
			float xd2_im = Zi * Xb_re[k] - Zr * Xb_im[k];
			float b = 1.0f - a_s;
			st->Sdd[k] = a_s * st->Sdd[k] + b * dd;
			st->See[k] = a_s * st->See[k] + b * ee;
			st->Syy[k] = a_s * st->Syy[k] + b * yy;
			st->Sde_re[k] = a_s * st->Sde_re[k] + b * de_re;
			st->Sde_im[k] = a_s * st->Sde_im[k] + b * de_im;
			st->Sdy_re[k] = a_s * st->Sdy_re[k] + b * dy_re;
			st->Sdy_im[k] = a_s * st->Sdy_im[k] + b * dy_im;
			{
				const float ex_re = E2_re * Xa_re[k] + E2_im * Xa_im[k], ex_im = E2_im * Xa_re[k] - E2_re * Xa_im[k];
				st->Sex_re[k] = a_s * st->Sex_re[k] + b * ex_re;
				st->Sex_im[k] = a_s * st->Sex_im[k] + b * ex_im;
			}
			st->Sxx[k] = a_s * st->Sxx[k] + b * xx;
			st->Sxd_re[k] = a_s * st->Sxd_re[k] + b * xd_re;
			st->Sxd_im[k] = a_s * st->Sxd_im[k] + b * xd_im;
			st->Sxx2[k] = a_s * st->Sxx2[k] + b * xx2;
			st->Sxd2_re[k] = a_s * st->Sxd2_re[k] + b * xd2_re;
			st->Sxd2_im[k] = a_s * st->Sxd2_im[k] + b * xd2_im;
			const float ZZ = st->Sdd[k];
			R[k] = st->eta * st->Syy[k];
			c_dy[k] = (st->Sdy_re[k] * st->Sdy_re[k] + st->Sdy_im[k] * st->Sdy_im[k]) /
				  (ZZ * st->Syy[k] + eps);
			c_xd[k] = xd_on ? (st->Sxd_re[k] * st->Sxd_re[k] + st->Sxd_im[k] * st->Sxd_im[k]) /
				  (ZZ * st->Sxx[k] + eps) : 0.0f;
			if (xd_on) {
				float c2 = (st->Sxd2_re[k] * st->Sxd2_re[k] + st->Sxd2_im[k] * st->Sxd2_im[k]) /
					   (ZZ * st->Sxx2[k] + eps);
				if (c2 > c_xd[k])
					c_xd[k] = c2;
			}
			if (Xpk_re && st->echo_seen) {
				float c3 = (st->Spk_re[k] * st->Spk_re[k] + st->Spk_im[k] * st->Spk_im[k]) /
					   (st->Spk_dd[k] * st->Spk_xx[k] + eps);
				if (c3 > c_xd[k])
					c_xd[k] = c3;
			}
			if (k >= (int)(300.0f * (float)N / fs) && k <= (int)(3500.0f * (float)N / fs) && k < K) {
				const float rr = (st->Sex_re[k] * st->Sex_re[k] + st->Sex_im[k] * st->Sex_im[k]) / (st->See[k] * st->Sxx[k] + eps);
				rr_acc += (rr - cb) * cb_scale > 0.0f ? (rr - cb) * cb_scale : 0.0f;
			}
			if (k >= (int)(300.0f * (float)N / fs) && k <= (int)(3500.0f * (float)N / fs) && k < K)
				cxd_acc += (c_xd[k] - cb) * cb_scale > 0.0f ? (c_xd[k] - cb) * cb_scale : 0.0f;
			if (c_xd[k] > c_dy[k])
				c_dy[k] = c_xd[k];
			c_dy[k] = (c_dy[k] - cb) * cb_scale;
			if (c_dy[k] < 0.0f)
				c_dy[k] = 0.0f;
			/* Fast echo evidence: the share of the microphone power in this bin that the echo estimate explains, over about
			 * 8 ms. The coherences above carry 25 ms of memory, so after near speech ends (or in the first blocks of an echo burst
			 * that follows it) they still read "near speech" and the echo passes; this does not. Half weight: the full ratio
			 * is noisy in double talk and costs near-speech quality (H3 dt other -0.28 at weight 1, -0.02 at 0.5). */
			{
				float r = yy / (dd + eps);
				r = r > 1.0f ? 1.0f : r;
				st->gam[k] = st->k_ag * st->gam[k] + (1.0f - st->k_ag) * r;
				const float gv = AEC_GAMMA * st->gam[k];
				if (gv > c_dy[k])
					c_dy[k] = gv;
			}
		}
		{
			int ka = (int)(300.0f * (float)N / fs), kb = (int)(3500.0f * (float)N / fs);
			if (kb > K - 1) kb = K - 1;
			st->cxd_avg = cxd_acc / (float)(kb - ka + 1);
			if (use_bg)
				st->rr_avg = xd_on ? rr_acc / (float)(kb - ka + 1) : 1.0f;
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
			{
				const float od_e = (fs > AEC_OD_MINFS && fs < AEC_OD_MAXFS) ? AEC_OD_ECHO16 : AEC_OD_ECHO;
				if (!st->near_state && od < od_e)
					od = od_e;
			}
#ifdef AEC_DIAG
			st->dg_cde = c_avg; st->dg_cxd = od; st->dg_hard = (float)(st->near_state + 2 * no_echo);
#endif

			for (int k = 0; k < K; k++) {
				float g_lin = 1.0f - oversub * R[k] / (st->See[k] + eps);
				if (g_lin < 0.0f) g_lin = 0.0f;
				float g_coh;
				{
					float w = AEC_KF_W * st->Syy[k] / (st->See[k] + eps);
					g_coh = 1.0f - c_dy[k] * (w > 1.0f ? 1.0f : w);
				}
				if (!no_echo && c_de[k] < g_coh) g_coh = c_de[k];
				float g = g_lin < g_coh ? g_lin : g_coh;
				if (!(g > 0.0f)) g = 0.0f;
				if (g > 1.0f) g = 1.0f;
				if (st->near_state)
					g = c_de[k] > 1.0f ? 1.0f : c_de[k];
				else if (od > 1.0f) {
					float odk = od;
					if (fs > AEC_OD_MINFS && fs < AEC_OD_MAXFS) {
						float q = st->Syy[k] / (st->See[k] * AEC_OD_R0 + eps);
						const float q2 = c_dy[k] * (1.0f / AEC_OD_C);
						if (q2 > q) q = q2;
						odk = 1.0f + (od - 1.0f) * (q > 1.0f ? 1.0f : q);
					}
					g = powf(g, odk);
				}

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
			fwrite(y_time + L, sizeof(float), L, st->dg2);
			fwrite(y_time + L, sizeof(float), L, st->dg2);
		}
		fprintf(st->dg, "%ld %d %.4g %.4g %.4g %.4g %.4g %.4g %d %d %.3f %.3f %.3f %d %d %d %.3f %.3f %.0f", st->dg_blk, (int)far_active,
			near_energy, res_energy, res_energy, st->Sd, st->Sd, st->Sd, st->lag_ok, st->lag_best,
			st->dg_cmax, st->dg_gmean, st->eta, st->dg_copy, st->dg_reset, (int)guard, st->dg_cde, st->dg_cxd, st->dg_hard);
		{
			int k0 = (int)(300.0f * (float)N / fs), k1 = (int)(3500.0f * (float)N / fs); if (k1 > K - 1) k1 = K - 1;
			float yd = 0, gm = 0, pr = 0, pe = 0, e2s = 0; int np = 0;
			for (int k = k0; k <= k1; k++) {
				float dd = D_re[k] * D_re[k] + D_im[k] * D_im[k], yy = H_re[k] * H_re[k] + H_im[k] * H_im[k];
				yd += yy > dd; gm += st->gam[k];
				const float pm = AEC_KF_PMAX * (st->wbar[k] > 1.0f ? st->wbar[k] : 1.0f);
				for (int p = 0; p < P; p++) { pr += st->Pk[p][k] / pm; np++; }
				pe += st->PEs[k]; e2s += Eb_re[k] * Eb_re[k] + Eb_im[k] * Eb_im[k];
			}
			int nb = k1 - k0 + 1;
			fprintf(st->dg, " %d %.3f %.3f %.3f %.3f %.3f %d\n", st->delay_samples, yd / nb, gm / nb, pr / np, pe / (e2s + 1e-9f), st->Syb / (st->Sd + 1e-9f), (int)st->diverge);
		}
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
	{
		const float dur = (float)st->block_len / (float)sample_rate / 0.004f;
		st->k_am = powf(0.98f, dur);
		st->k_a = powf(0.95f, dur);
		st->k_asd = powf(0.9f, dur);
		st->k_as = expf(-(float)st->block_len / ((float)sample_rate * AEC_COH_S));
		st->k_cb = (1.0f - st->k_as) / (1.0f + st->k_as);
		st->k_cbs = 1.0f / (1.0f - st->k_cb);
		st->k_flmax = (float)st->block_len * 1073741824.0f * powf(10.0f, AEC_FLOOR_MAX_DBFS / 10.0f);
		st->k_ifft = 2.0f / (float)st->fft_len;
	}
	{
		/* Smoothing factors are per second (referred to the 4 ms block of 16 kHz, where they are unchanged); the counts of
		 * the tracked-delay logic and the lag hysteresis stay in blocks (tried per second at 8 kHz: no gain, H3 8 kHz). */
		const float r = (float)st->block_len / (float)sample_rate / 0.004f;
		st->k_lam = powf(0.9f, r);
		st->k_beta = powf(AEC_KF_BETA, r);
		st->k_pm = 1.0f - powf(0.95f, r);
		st->k_fl = powf(0.8f, r);
		st->k_acc = powf(0.98f, r);
		st->k_best = powf(0.9995f, r);
		st->k_ag = expf(-(float)st->block_len / ((float)sample_rate * AEC_GAM_MS * 0.001f));
	}
	st->kf_a2 = powf(AEC_KF_A2REF, ((float)st->block_len / (float)sample_rate) / 0.004f);
	st->avg_on = (sample_rate > AEC_OD_MINFS && sample_rate < AEC_OD_MAXFS);
	st->k_sel = expf(-(float)st->block_len / ((float)sample_rate * AEC_AVG_SEL_S));
	aec_kf_reset(st);
	for (int k = 0; k < AEC_MAX_BINS; k++) st->PEs[k] = 0.0f;
	st->lag_acc = -1;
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
