/* SPDX-License-Identifier: MIT */
#ifndef AUDIO_PROCESS_CORE_H
#define AUDIO_PROCESS_CORE_H

/*
 * Internal algorithm core (gate 3s). Every entry point takes the sample rate
 * and the configuration as arguments; nothing here knows the vendor call
 * shapes (state-pointer overlay, handle magic, byte counts, default rates).
 * The v1 exports (src/abi_v1.c) translate the vendor shapes into these calls;
 * the v2 exports will do the same for the native shape.
 */

#include <stddef.h>
#include <stdint.h>

#include "audio_process.h" /* WebRtcAgcConfig */
#include "biquad.h"

struct modern_ns_state;
struct modern_agc;
struct hd_state;
struct aec_state;
struct aec_config;
struct drc_eq_state;

/* HPF: second-order Butterworth, designed for the given rate and cutoff. */
void hpf_core_design(struct biquad *bq, int sample_rate, int cutoff_hz);
/* The default cutoff for a stream (gate 3n): 80 Hz, at most rate/4. */
int  hpf_core_default_cutoff(int sample_rate);
void hpf_core_process(struct biquad *bq, int16_t *data, int num_samples);

/* LPF: first-order IIR, Q8 coefficient. Returns alpha (0-256). */
int lpf_core_alpha_q8(int sample_rate, int cutoff_hz);
/* Runs the filter from output state y0; returns the new output state. */
int16_t lpf_core_process(int16_t y0, int alpha_q8, int16_t *data, int num_samples);

/* NS: sample_rate 8000/16000/32000/48000, policy 0-3. */
struct modern_ns_state *ns_core_create(int sample_rate, int policy);
int  ns_core_configure(struct modern_ns_state *st, int sample_rate, int policy);
void ns_core_process(struct modern_ns_state *st, const float *const *in_bands,
		     int num_bands, float *const *out_bands);
void ns_core_free(struct modern_ns_state *st);

/* AGC: mode 0 passthrough, 1-3 adaptive, 4 fixed gain of compressionGaindB (gate 3o, 3t); others adaptive. */
struct modern_agc *agc_core_create(int sample_rate, int min_level, int max_level,
				   int mode, WebRtcAgcConfig config);
int  agc_core_configure(struct modern_agc *st, int min_level, int max_level,
			int mode, int sample_rate, WebRtcAgcConfig config);
void agc_core_get_config(const struct modern_agc *st, WebRtcAgcConfig *out);
/* v1's path: always the adaptive processing, whatever the configured mode (no mode test, cost-neutral). */
int  agc_core_process_adaptive(struct modern_agc *st, const int16_t *const *in_near,
			       size_t num_bands, size_t samples, int16_t *const *out,
			       int32_t in_mic_level, int32_t *out_mic_level,
			       uint8_t *saturation_warning);
/* The mode-aware path (v2). */
int  agc_core_process(struct modern_agc *st, const int16_t *const *in_near,
		      size_t num_bands, size_t samples, int16_t *const *out,
		      int32_t in_mic_level, int32_t *out_mic_level,
		      uint8_t *saturation_warning);
void agc_core_free(struct modern_agc *st);

/* Howling suppression: any number of samples per call. */
struct hd_state *hs_core_create(int sample_rate);
void hs_core_process(struct hd_state *s, int16_t *data, int num_samples);
void hs_core_free(struct hd_state *s);

/* AEC: processes one chunk of num_samples (1..2048) of far and near in place
 * of near. The output is delayed by the block length (output is zero until a
 * chunk's worth is ready), so the chunk length sets the start-up silence.
 * Returns num_samples, or -1. */
struct aec_state *aec_core_create(int sample_rate, const struct aec_config *cfg);
int  aec_core_process(struct aec_state *st, const int16_t *far, int16_t *near,
		      int num_samples);
void aec_core_free(struct aec_state *st);

/* DRC and DRC+EQ (drc_eq_internal.h): the state is explicit in the rate. */
void drc_core_process_i16(struct drc_eq_state *s, int16_t *data, int num_samples);
void drc_core_set(struct drc_eq_state *s, int threshold, int knee, int ratio);
int  drc_eq_core_configure(struct drc_eq_state *s, int drc_threshold,
			   int drc_knee, int drc_ratio, int eq_num_bands,
			   const int *eq_freqs, const float *eq_gains,
			   const int *eq_qs);
void drc_eq_core_process(struct drc_eq_state *s, const float *src, float *dst);

#endif
