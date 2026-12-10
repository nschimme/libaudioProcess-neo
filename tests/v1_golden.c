/* SPDX-License-Identifier: MIT */
/*
 * Gate 3s rule 1: bit-identity table of the v1 (vendor) exports.
 * usage: v1_golden <libaudioProcess.so>
 * Runs every v1 export on seeded synthetic input and prints one FNV-1a 64-bit
 * hash per case. Two libraries are bit-identical on v1 if the tables are equal.
 * No audio files are read.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>
#include <dlfcn.h>

#include "audio_process.h"
#include "audio_process_internal.h"

static void *lib;
static uint32_t rng = 12345u;

static uint32_t rnd(void)
{
	rng = rng * 1664525u + 1013904223u;
	return rng >> 8;
}

static void *sym(const char *name)
{
	void *p = dlsym(lib, name);
	if (!p) {
		fprintf(stderr, "missing symbol %s\n", name);
		exit(2);
	}
	return p;
}

static uint64_t fnv(uint64_t h, const void *data, size_t n)
{
	const unsigned char *p = data;
	for (size_t i = 0; i < n; i++) {
		h ^= p[i];
		h *= 1099511628211ull;
	}
	return h;
}
#define FNV0 14695981039346656037ull

/* speech-like test signal: gated harmonics plus noise, about -20 dBFS */
static void gen_i16(int16_t *x, int n, int rate, int seed)
{
	rng = 777u + (uint32_t)seed;
	for (int i = 0; i < n; i++) {
		double t = (double)i / rate;
		double env = (fmod(t, 1.2) < 0.7) ? 1.0 : 0.05;
		double f0 = 110.0 + 30.0 * sin(2.0 * M_PI * 0.4 * t);
		double v = 0.0;
		for (int k = 1; k <= 12; k++)
			if (k * f0 < 0.45 * rate)
				v += sin(2.0 * M_PI * k * f0 * t) / k;
		v = 4000.0 * env * v + 300.0 * ((double)(int)(rnd() & 0xffff) / 32768.0 - 1.0);
		x[i] = (int16_t)v;
	}
}

static void row(const char *name, uint64_t h)
{
	printf("%-34s %016llx\n", name, (unsigned long long)h);
}

static void t_hpf_lpf(void)
{
	void (*hc)(int16_t *, int16_t *, int16_t, int16_t, int, int) = sym("audio_process_hpf_create");
	int (*hp)(int16_t *, int16_t *, int) = sym("audio_process_hpf_process");
	void (*lc)(int16_t *, int, int) = sym("audio_process_lpf_create");
	void (*lp)(int16_t *, int16_t *, int) = sym("audio_process_lpf_process");
	static int16_t x[48000], y[48000];
	int blocks[3] = {80, 160, 7};
	for (int b = 0; b < 3; b++) {
		char name[64];
		gen_i16(x, 48000, 16000, 1);
		int16_t st[16] = {0};
		hc(st, st + 8, 0, 0, 8, 8);
		for (int i = 0; i + blocks[b] <= 48000; i += blocks[b])
			hp(st, x + i, blocks[b]);
		snprintf(name, sizeof name, "hpf block=%d", blocks[b]);
		row(name, fnv(FNV0, x, sizeof x));
	}
	int rates[3] = {8000, 16000, 48000};
	for (int r = 0; r < 3; r++) {
		char name[64];
		gen_i16(y, 48000, rates[r], 2);
		int16_t st[2];
		lc(st, rates[r], 3400);
		for (int i = 0; i + 160 <= 48000; i += 160)
			lp(st, y + i, 160);
		snprintf(name, sizeof name, "lpf rate=%d", rates[r]);
		row(name, fnv(FNV0, y, sizeof y));
	}
}

static void t_ns(void)
{
	void *(*cr)(void) = sym("audio_process_ns_create");
	int (*sc)(void *, int, int) = sym("audio_process_ns_set_config");
	void (*pr)(void *, const float *const *, int, float *const *) = sym("audio_process_ns_process");
	int (*fr)(void *) = sym("audio_process_ns_free");
	int rates[4] = {8000, 16000, 32000, 48000};
	for (int r = 0; r < 4; r++)
		for (int pol = 0; pol < 4; pol++) {
			int rate = rates[r], n = rate * 3;
			int16_t *x = malloc(n * sizeof(int16_t));
			gen_i16(x, n, rate, 3);
			void *ns = cr();
			int rc = sc(ns, rate, pol);
			uint64_t h = fnv(FNV0, &rc, sizeof rc);
			int fl = rate / 100; /* 10 ms; bands of 160 for 16k, 3 bands above */
			int nb = rate > 16000 ? rate / 16000 : 1;
			int blen = rate > 16000 ? 160 : fl;
			float *in[3], *out[3];
			for (int b = 0; b < nb; b++) {
				in[b] = malloc(blen * sizeof(float));
				out[b] = malloc(blen * sizeof(float));
			}
			for (int i = 0; i + fl <= n; i += fl) {
				for (int b = 0; b < nb; b++)
					for (int k = 0; k < blen; k++)
						in[b][k] = (float)x[i + (rate > 16000 ? k * nb + b : k)] / 32768.0f;
				pr(ns, (const float *const *)in, nb, out);
				for (int b = 0; b < nb; b++)
					h = fnv(h, out[b], blen * sizeof(float));
			}
			char name[64];
			snprintf(name, sizeof name, "ns rate=%d policy=%d", rate, pol);
			row(name, h);
			fr(ns);
			for (int b = 0; b < nb; b++) { free(in[b]); free(out[b]); }
			free(x);
		}
	/* invalid inputs */
	void *ns = cr();
	int r1 = sc(ns, 12345, 1), r2 = sc(ns, 16000, 9);
	uint64_t h = fnv(FNV0, &r1, sizeof r1);
	h = fnv(h, &r2, sizeof r2);
	row("ns invalid rate/policy", h);
	fr(ns);
}

static void t_agc(void)
{
	void *(*cr)(void) = sym("audio_process_agc_create");
	int (*sc)(void *, int, int, int, int, WebRtcAgcConfig) = sym("audio_process_agc_set_config");
	void (*gc)(void *, WebRtcAgcConfig *) = sym("audio_process_agc_get_config");
	int (*pr)(void *, const int16_t *const *, size_t, size_t, int16_t *const *, int32_t, int32_t *, int16_t, uint8_t *) = sym("audio_process_agc_process");
	int (*fr)(void *) = sym("audio_process_agc_free");
	int rates[3] = {8000, 16000, 32000};
	int modes[6] = {-1, 0, 1, 2, 3, 4};
	for (int r = 0; r < 3; r++)
		for (int m = 0; m < 6; m++) {
			int rate = rates[r], n = rate * 4;
			int16_t *x = malloc(n * sizeof(int16_t)), *y = malloc(n * sizeof(int16_t));
			gen_i16(x, n, rate, 4);
			void *a = cr();
			uint64_t h = FNV0;
			if (modes[m] >= 0) {
				WebRtcAgcConfig c = { .targetLevelDbfs = 3, .compressionGaindB = 20, .limiterEnable = 1 };
				int rc = sc(a, 0, 255, modes[m], rate, c);
				h = fnv(h, &rc, sizeof rc);
				WebRtcAgcConfig g;
				gc(a, &g);
				h = fnv(h, &g.targetLevelDbfs, 2);
				h = fnv(h, &g.compressionGaindB, 2);
				h = fnv(h, &g.limiterEnable, 1);
			}
			int fl = rate / 100;
			for (int i = 0; i + fl <= n; i += fl) {
				const int16_t *in[1] = { x + i };
				int16_t *out[1] = { y + i };
				int32_t ml = 0;
				uint8_t sat = 0;
				int rc = pr(a, in, 1, fl, out, 128, &ml, 0, &sat);
				h = fnv(h, &rc, sizeof rc);
				h = fnv(h, &ml, sizeof ml);
				h = fnv(h, &sat, 1);
			}
			h = fnv(h, y, n * sizeof(int16_t));
			char name[64];
			snprintf(name, sizeof name, "agc rate=%d mode=%d", rate, modes[m]);
			row(name, h);
			fr(a);
			free(x); free(y);
		}
}

static void t_hs(void)
{
	void *(*cr)(int, int) = sym("audio_process_hs_create");
	void (*pr)(void *, int16_t *, uintptr_t, uintptr_t) = sym("audio_process_hs_process");
	void (*fr)(void *) = sym("audio_process_hs_free");
	int rates[2] = {8000, 16000};
	for (int r = 0; r < 2; r++)
		for (int shape = 0; shape < 2; shape++) {
			int rate = rates[r], n = rate * 4;
			int16_t *x = malloc(n * sizeof(int16_t));
			gen_i16(x, n, rate, 5);
			/* a persistent tone on top, so the detector fires */
			for (int i = 0; i < n; i++)
				x[i] = (int16_t)(x[i] / 2 + 6000.0 * sin(2.0 * M_PI * 1500.0 * i / rate));
			void *h = cr(rate, rate / 100);
			int fl = rate / 100;
			for (int i = 0; i + fl <= n; i += fl) {
				if (shape == 0)
					pr(h, x + i, (uintptr_t)fl, 0);
				else
					pr(h, x + i, (uintptr_t)(x + i), (uintptr_t)(fl * 2));
			}
			char name[64];
			snprintf(name, sizeof name, "hs rate=%d shape=%d", rate, shape);
			row(name, fnv(FNV0, x, n * sizeof(int16_t)));
			fr(h);
			free(x);
		}
}

static void t_aec(void)
{
	void *(*cr)(int, const char *) = sym("audio_process_aec_create");
	int (*pr)(struct aec_handle *, struct aec_frame *) = sym("audio_process_aec_process");
	int (*fr)(struct aec_handle *) = sym("audio_process_aec_free");
	int rates[2] = {8000, 16000};
	for (int r = 0; r < 2; r++) {
		int rate = rates[r], n = rate * 4;
		int16_t *far = malloc(n * sizeof(int16_t)), *near = malloc(n * sizeof(int16_t));
		gen_i16(far, n, rate, 6);
		gen_i16(near, n, rate, 7);
		int d = rate / 20; /* 50 ms echo */
		for (int i = n - 1; i >= 0; i--)
			near[i] = (int16_t)(near[i] / 4 + (i >= d ? far[i - d] / 2 : 0));
		struct aec_handle *h = cr(rate, NULL);
		int fl = rate / 100;
		uint64_t hh = FNV0;
		for (int i = 0; i + fl <= n; i += fl) {
			struct aec_frame f = { .far = far + i, .near = near + i, .num_bytes = fl * 2 };
			int rc = pr(h, &f);
			hh = fnv(hh, &rc, sizeof rc);
		}
		hh = fnv(hh, near, n * sizeof(int16_t));
		char name[64];
		snprintf(name, sizeof name, "aec rate=%d", rate);
		row(name, hh);
		fr(h);
		free(far); free(near);
	}
}

static void t_drc(void)
{
	void *(*cr)(int, int) = dlsym(lib, "audio_process_drc_create");
	int (*sc)(void *, int, int, int, int) = dlsym(lib, "audio_process_drc_set_config");
	void (*pr)(void *, int16_t *, int) = dlsym(lib, "audio_process_drc_process");
	void (*fr)(void *) = dlsym(lib, "audio_process_drc_free");
	if (cr && sc && pr && fr) {
		int rates[2] = {8000, 16000};
		for (int r = 0; r < 2; r++) {
			int rate = rates[r], n = rate * 3;
			int16_t *x = malloc(n * sizeof(int16_t));
			gen_i16(x, n, rate, 8);
			void *h = cr(rate, 1);
			int rc = sc(h, -20, 6, 4, 3);
			uint64_t hh = fnv(FNV0, &rc, sizeof rc);
			for (int i = 0; i + 160 <= n; i += 160)
				pr(h, x + i, 160);
			hh = fnv(hh, x, n * sizeof(int16_t));
			char name[64];
			snprintf(name, sizeof name, "drc rate=%d", rate);
			row(name, hh);
			fr(h);
			free(x);
		}
	}
	void *(*dc)(int, int) = dlsym(lib, "audio_process_drc_eq_create");
	int (*ds)(void *, int, int, int, int, int *, float *, int *) = dlsym(lib, "audio_process_drc_eq_set_config");
	int (*de)(void *, int, int) = dlsym(lib, "audio_process_drc_eq_enable");
	void (*dp)(void *, const float *const *, float *const *) = dlsym(lib, "audio_process_drc_eq_process");
	void (*df)(void *) = dlsym(lib, "audio_process_drc_eq_free");
	if (dc && ds && de && dp && df) {
		int rates[2] = {16000, 48000};
		for (int r = 0; r < 2; r++) {
			int rate = rates[r], n = rate * 3;
			int16_t *x = malloc(n * sizeof(int16_t));
			gen_i16(x, n, rate, 9);
			void *h = dc(rate, 1);
			int freqs[2] = {1000, 3000};
			float gains[2] = {6.0f, -6.0f};
			int qs[2] = {10, 10};
			int rc = ds(h, 20, 10, 4, 2, freqs, gains, qs);
			rc += de(h, 1, 1);
			uint64_t hh = fnv(FNV0, &rc, sizeof rc);
			float in[480], out[480];
			int fl = rate / 100; /* the core processes one 10 ms frame per call */
			for (int i = 0; i + fl <= n; i += fl) {
				for (int k = 0; k < fl; k++)
					in[k] = x[i + k] / 32768.0f;
				const float *ip = in;
				float *op = out;
				dp(h, &ip, &op);
				hh = fnv(hh, out, fl * sizeof(float));
			}
			char name[64];
			snprintf(name, sizeof name, "drc_eq rate=%d", rate);
			row(name, hh);
			df(h);
			free(x);
		}
	}
}

int main(int argc, char **argv)
{
	if (argc < 2) {
		fprintf(stderr, "usage: %s libaudioProcess.so\n", argv[0]);
		return 2;
	}
	dlopen("libm.so.6", RTLD_NOW | RTLD_GLOBAL);
	lib = dlopen(argv[1], RTLD_NOW);
	if (!lib) {
		fprintf(stderr, "dlopen: %s\n", dlerror());
		return 2;
	}
	t_hpf_lpf();
	t_ns();
	t_agc();
	t_hs();
	t_aec();
	t_drc();
	return 0;
}
