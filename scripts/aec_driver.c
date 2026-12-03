/* SPDX-License-Identifier: MIT */
/* AEC evaluation driver (docs/quality_gate_proposal.md section 3h).
 * usage: aec_driver LIB.so RATE FRAMES_PER_CALL FAR.raw MIC.raw OUT.raw
 * FAR.raw and MIC.raw are int16 little-endian mono at RATE. The AEC is created with
 * audio_process_aec_create(rate, NULL) and fed FRAMES_PER_CALL 10 ms frames per call
 * (1, 2 or 4; the section 3h rule uses 2). Output is written in place into the near
 * buffer, as the vendor does, and then to OUT.raw. A tail shorter than one call is
 * passed as a shorter call; samples that do not fill a 10 ms frame are copied through. */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stddef.h>
#include <dlfcn.h>

/* same layout as struct aec_frame in src/audio_process_internal.h (LP64 host: near is at 0x8,
 * which is where libimp stores the second pointer equal to near; on the 32-bit camera it is
 * the "reserved" word at 0x8, so the in-place write is consistent with the vendor call) */
struct aec_frame {
	const int16_t *far;
	int16_t *near;
	int reserved;
	int num_bytes;
};
_Static_assert(offsetof(struct aec_frame, near) == 8 || sizeof(void *) == 4, "layout");

static int16_t *slurp(const char *path, size_t *n)
{
	FILE *f = fopen(path, "rb");
	if (!f) { perror(path); exit(2); }
	fseek(f, 0, SEEK_END);
	long sz = ftell(f);
	fseek(f, 0, SEEK_SET);
	int16_t *b = malloc((size_t)sz + 2);
	if (fread(b, 1, (size_t)sz, f) != (size_t)sz) { perror("read"); exit(2); }
	fclose(f);
	*n = (size_t)sz / 2;
	return b;
}

int main(int argc, char **argv)
{
	if (argc != 7) {
		fprintf(stderr, "usage: %s LIB.so RATE FRAMES_PER_CALL FAR.raw MIC.raw OUT.raw\n", argv[0]);
		return 2;
	}
	int rate = atoi(argv[2]), fpc = atoi(argv[3]);
	if (rate <= 0 || fpc <= 0) return 2;
	void *so = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
	if (!so) { fprintf(stderr, "dlopen: %s\n", dlerror()); return 2; }
	void *(*create)(int, const char *) = dlsym(so, "audio_process_aec_create");
	int (*process)(void *, struct aec_frame *) = dlsym(so, "audio_process_aec_process");
	int (*destroy)(void *) = dlsym(so, "audio_process_aec_free");
	if (!create || !process || !destroy) { fprintf(stderr, "missing symbols\n"); return 2; }

	size_t nf, nm;
	int16_t *far = slurp(argv[4], &nf), *mic = slurp(argv[5], &nm);
	if (nf != nm) { fprintf(stderr, "far/mic length mismatch\n"); return 2; }
	size_t fs10 = (size_t)rate / 100, nfr = nm / fs10, call = fs10 * (size_t)fpc;
	void *h = create(rate, NULL);
	if (!h) { fprintf(stderr, "create failed\n"); return 1; }
	for (size_t off = 0; off < nfr * fs10; off += call) {
		size_t n = nfr * fs10 - off < call ? nfr * fs10 - off : call;
		struct aec_frame fr = { far + off, mic + off, 0, (int)(n * 2) };
		if (process(h, &fr) != 0) { fprintf(stderr, "process failed\n"); return 1; }
	}
	destroy(h);
	FILE *o = fopen(argv[6], "wb");
	if (!o) { perror(argv[6]); return 2; }
	fwrite(mic, 2, nm, o);
	fclose(o);
	return 0;
}
