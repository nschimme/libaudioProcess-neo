/* SPDX-License-Identifier: MIT */
#include <stdint.h>
#include <math.h>

#include "core.h"
#include "biquad.h"

/* Second-order Butterworth high-pass filter, Q = 0.7071. The v1 wrapper
 * (abi_v1.c) chooses 300 Hz at 16 kHz; the core takes both as arguments. */
void hpf_core_design(struct biquad *bq, int sample_rate, int cutoff_hz)
{
	float fs = (float)sample_rate;
	float fc = (float)cutoff_hz;
	float w0 = 2.0f * (float)M_PI * fc / fs;
	float cw = cosf(w0);
	float alpha = sinf(w0) / (2.0f * 0.7071f);

	float a0_inv = 1.0f / (1.0f + alpha);
	bq->b0 = ((1.0f + cw) / 2.0f) * a0_inv;
	bq->b1 = -(1.0f + cw) * a0_inv;
	bq->b2 = bq->b0;
	bq->a1 = (-2.0f * cw) * a0_inv;
	bq->a2 = (1.0f - alpha) * a0_inv;
	bq->z1 = 0.0f;
	bq->z2 = 0.0f;
}

int hpf_core_default_cutoff(int sample_rate)
{
	return 80 < sample_rate / 4 ? 80 : sample_rate / 4;
}

void hpf_core_process(struct biquad *bq, int16_t *data, int num_samples)
{
	biquad_process_block_i16(bq, data, data, num_samples);
}
