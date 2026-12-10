/* SPDX-License-Identifier: MIT */
#include <stdint.h>
#include <math.h>

#include "core.h"

/*
 * First-order IIR low-pass filter (T32+).
 *
 * Alpha is derived from cutoff/sample_rate:
 *   alpha = (1 - e^(-2*pi*fc/fs)) * 256
 * The v1 wrapper (abi_v1.c) keeps the vendor's int16_t[2] state layout.
 */

int lpf_core_alpha_q8(int sample_rate, int cutoff_hz)
{
	float ratio = (float)cutoff_hz / (float)sample_rate;

	if (ratio > 0.0f && ratio < 0.5f) {
		double alpha = 1.0 - exp(-2.0 * M_PI * (double)ratio);
		return (int16_t)(alpha * 256.0);
	}
	return 256;
}

int16_t lpf_core_process(int16_t y0, int alpha_q8, int16_t *data, int num_samples)
{
	int32_t y = y0;
	const int32_t alpha = alpha_q8;
	int16_t *p = data;
	int n = num_samples;

	/* Unroll 4x with pointer walking */
	while (n >= 4) {
		y = (int16_t)((int16_t)((uint32_t)(((int32_t)p[0] - y) * alpha) >> 8) + y);
		p[0] = (int16_t)y;

		y = (int16_t)((int16_t)((uint32_t)(((int32_t)p[1] - y) * alpha) >> 8) + y);
		p[1] = (int16_t)y;

		y = (int16_t)((int16_t)((uint32_t)(((int32_t)p[2] - y) * alpha) >> 8) + y);
		p[2] = (int16_t)y;

		y = (int16_t)((int16_t)((uint32_t)(((int32_t)p[3] - y) * alpha) >> 8) + y);
		p[3] = (int16_t)y;

		p += 4;
		n -= 4;
	}

	while (n > 0) {
		y = (int16_t)((int16_t)((uint32_t)(((int32_t)*p - y) * alpha) >> 8) + y);
		*p++ = (int16_t)y;
		n--;
	}

	return (int16_t)y;
}
