/* SPDX-License-Identifier: MIT */
/* Host replay driver for field recordings (report-only; see docs/field_observations.md section 18).
 * Runs one stream through the library's NS -> HPF -> AGC (or the vendor order NS -> AGC -> HPF) in 160-sample (10 ms,
 * 16 kHz) ticks, serially, the way the vendor libimp record thread does (docs/design_and_interface.md section 2).
 * usage: field_replay_driver LIB.so in.s16 out.s16 NS HPF AGC ORDER [overs.txt]
 *   NS   : -1 off, 0..3 policy      HPF, AGC: 0/1      ORDER: 0 = NS,HPF,AGC (task order)  1 = NS,AGC,HPF (vendor, design section 2)  2 = HPF,NS,AGC (R3/D3)
 *   in/out: raw little-endian int16 mono 16 kHz. NS output is clamped to int16 as the caller does; the count of samples
 *   the NS stage produced beyond +-32767 before the clamp is written to overs.txt when given.
 * AGC call shape (caller_side_reverse_engineering.md): set_config(h,0,255,2,rate,{10,0,1}); process(h,&in,1,n,&out,127,&lvl,0,&sat). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <dlfcn.h>
#include <math.h>
#include "audio_process.h"

typedef void *(*f_create)(void);
typedef int (*f_ns_cfg)(void *, int, int);
typedef void (*f_ns_proc)(void *, const float *const *, int, float *const *);
typedef void (*f_hpf_create)(int16_t *, int16_t *, int16_t, int16_t, int, int);
typedef int (*f_hpf_proc)(int16_t *, int16_t *, int);
typedef int (*f_agc_cfg)(void *, int, int, int, int, WebRtcAgcConfig);
typedef int (*f_agc_proc)(void *, const int16_t *const *, size_t, size_t, int16_t *const *, int32_t, int32_t *, int16_t, uint8_t *);

#define N 160
#define SYM(t, n) ((t)dlsym(h, "audio_process_" n))

int main(int argc, char **argv)
{
	if (argc < 8) { fprintf(stderr, "usage: %s lib in out NS HPF AGC ORDER [overs]\n", argv[0]); return 2; }
	int nsl = atoi(argv[4]), hpf_on = atoi(argv[5]), agc_on = atoi(argv[6]), order = atoi(argv[7]);
	dlopen("libm.so.6", RTLD_NOW | RTLD_GLOBAL);
	void *h = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
	if (!h) { fprintf(stderr, "%s\n", dlerror()); return 1; }
	FILE *fi = fopen(argv[2], "rb");
	if (!fi) return 1;
	fseek(fi, 0, SEEK_END); long bytes = ftell(fi); fseek(fi, 0, SEEK_SET);
	size_t n = bytes / 2, ticks = n / N;
	int16_t *x = malloc(n * 2 + 2);
	if (fread(x, 2, n, fi) != n) return 1;
	fclose(fi);

	void *ns = NULL, *agc = NULL, *hum = NULL;
	typedef void (*f_hum_proc)(void *, int16_t *, int);
	f_hum_proc hump = NULL;
	if (getenv("REPLAY_HUM") && dlsym(h, "audio_process_hum_create")) {   /* candidate H (gate section 3m), ahead of NS */
		hum = ((void *(*)(int))dlsym(h, "audio_process_hum_create"))(16000);
		hump = (f_hum_proc)dlsym(h, "audio_process_hum_process");
	}
	int16_t hst[16] = {0};
	if (nsl >= 0) {
		ns = SYM(f_create, "ns_create")();
		if (SYM(f_ns_cfg, "ns_set_config")(ns, 16000, nsl) != 0) { fprintf(stderr, "ns_set_config failed\n"); return 1; }
	}
	if (hpf_on) SYM(f_hpf_create, "hpf_create")(hst, hst + 8, 0, 0, 8, 8);
	if (hpf_on && getenv("REPLAY_HPF_HZ")) {   /* gate section 3n: the cutoff designed at 16 kHz in the state's float biquad (hpf_process keeps a design whose b0 is not 0) */
		float fc = (float)atof(getenv("REPLAY_HPF_HZ")), w0 = 2.0f * 3.14159265358979323846f * fc / 16000.0f;
		float cw = cosf(w0), alpha = sinf(w0) / (2.0f * 0.7071f), a0 = 1.0f / (1.0f + alpha), bq[7];
		bq[0] = ((1.0f + cw) / 2.0f) * a0; bq[1] = -(1.0f + cw) * a0; bq[2] = bq[0];
		bq[3] = (-2.0f * cw) * a0; bq[4] = (1.0f - alpha) * a0; bq[5] = bq[6] = 0.0f;
		memcpy(hst, bq, sizeof(bq));
	}
	if (agc_on) {
		agc = SYM(f_create, "agc_create")();
		WebRtcAgcConfig c = { .targetLevelDbfs = 10, .compressionGaindB = 0, .limiterEnable = 1 };
		if (SYM(f_agc_cfg, "agc_set_config")(agc, 0, 255, 2, 16000, c) != 0) { fprintf(stderr, "agc_set_config failed\n"); return 1; }
	}
	f_ns_proc nsp = SYM(f_ns_proc, "ns_process");
	f_hpf_proc hp = SYM(f_hpf_proc, "hpf_process");
	f_agc_proc ap = SYM(f_agc_proc, "agc_process");
	long overs = 0;
	for (size_t t = 0; t < ticks; t++) {
		int16_t *c = x + t * N;
		/* stage codes: 0 NS, 1 HPF, 2 AGC */
		const int seq[3][3] = { {0, 1, 2}, {0, 2, 1}, {1, 0, 2} };
		for (int k = 0; k < 3; k++) {
			int s = seq[order][k];
			if (s == 0 && hump) hump(hum, c, N);
			if (s == 0 && nsl >= 0) {
				float fi_[N], fo[N]; const float *ip = fi_; float *op = fo;
				for (int i = 0; i < N; i++) fi_[i] = c[i];
				nsp(ns, &ip, 1, &op);
				for (int i = 0; i < N; i++) {
					float v = fo[i];
					if (v > 32767.f || v < -32768.f) overs++;
					c[i] = v > 32767.f ? 32767 : v < -32768.f ? -32768 : (int16_t)v;
				}
			} else if (s == 1 && hpf_on) {
				hp(hst, c, N);
			} else if (s == 2 && agc_on) {
				const int16_t *ip = c; int16_t *op = c; int32_t lvl = 127; uint8_t sat = 0;
				ap(agc, &ip, 1, N, &op, 127, &lvl, 0, &sat);
			}
		}
	}
	FILE *fo2 = fopen(argv[3], "wb");
	fwrite(x, 2, ticks * N, fo2); fclose(fo2);
	if (argc > 8) { FILE *f = fopen(argv[8], "w"); fprintf(f, "%ld\n", overs); fclose(f); }
	return 0;
}
