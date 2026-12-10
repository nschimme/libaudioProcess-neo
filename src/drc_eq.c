/* SPDX-License-Identifier: MIT */
#include <stdlib.h>
#include <math.h>
#include <stdint.h>

#include "audio_process.h"
#include "core.h"
#include "drc_eq_internal.h"
#include "biquad.h"

/* T32 combined DRC+EQ core; the export wrappers are in abi_v1.c */

int drc_eq_core_configure(struct drc_eq_state *s, int drc_threshold,
			  int drc_knee, int drc_ratio, int eq_num_bands,
			  const int *eq_freqs, const float *eq_gains,
			  const int *eq_qs)
{
	if (drc_threshold >= 0) {
		s->threshold = powf(10.0f, (float)drc_threshold / -20.0f);
		s->knee = powf(10.0f, (float)drc_knee / -20.0f);
		if (drc_ratio > 0)
			s->ratio = 1.0f / (float)drc_ratio;
	}

	if (eq_num_bands > 0 && eq_freqs && eq_gains) {
		if (eq_num_bands > DRC_MAX_EQ_BANDS)
			eq_num_bands = DRC_MAX_EQ_BANDS;
		s->num_eq_bands = eq_num_bands;
		for (int i = 0; i < eq_num_bands; i++) {
			float q = (eq_qs && eq_qs[i] > 0) ?
				  (float)eq_qs[i] / 10.0f : 1.0f;
			biquad_design_peaking(&s->eq_bands[i],
					      (float)s->sample_rate,
					      (float)eq_freqs[i],
					      eq_gains[i], q);
		}
	}

	return 0;
}

/* One frame of s->frame_size samples (10 ms); src may equal dst. */
void drc_eq_core_process(struct drc_eq_state *s, const float *src, float *dst)
{
	int n = s->frame_size;

	if (s->enabled_drc && s->enabled_eq && s->num_eq_bands > 0) {
		/* Fused DRC + EQ streaming pass */
		if (src != dst) {
			for (int i = 0; i < n; i++)
				dst[i] = src[i];
		}
		drc_process(s, dst, n);
		eq_process(s, dst, n);
	} else if (s->enabled_drc) {
		if (src != dst) {
			for (int i = 0; i < n; i++)
				dst[i] = src[i];
		}
		drc_process(s, dst, n);
	} else if (s->enabled_eq) {
		if (src != dst) {
			for (int i = 0; i < n; i++)
				dst[i] = src[i];
		}
		eq_process(s, dst, n);
	} else if (src != dst) {
		for (int i = 0; i < n; i++)
			dst[i] = src[i];
	}
}
