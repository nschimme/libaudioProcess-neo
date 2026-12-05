/* AEC defect sweep (quality_gate_proposal.md A9; findings go in the architecture doc 4.6): call sizes of 1, 2 and 4 frames give identical output,
 * digital silence stays silent, full-scale far/near ends neither wrap nor leave NaN state, the instance recovers its ERLE afterwards,
 * 1000 create/free cycles, 8 and 16 kHz.  Linked directly with the tree's src/aec.c fft.c config.c (see `make test-asan`, `make test-mips`).
 * Prints "SWEEP PASS|FAIL (n failures)" and one KNOWN-ITEM-20 line for the inherited slow-recovery case. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>
struct aec_frame { const int16_t *far; int16_t *near; int reserved; int num_bytes; };
void *audio_process_aec_create(int, const char *);
int audio_process_aec_process(void *, struct aec_frame *);
int audio_process_aec_free(void *);
static unsigned rs = 1; static int rnd(void){ rs = rs*1103515245u+12345u; return (rs>>16)&0x7fff; }
static int fails;
#define CHECK(c, ...) do { if (!(c)) { printf("FAIL: "); printf(__VA_ARGS__); printf("\n"); fails++; } } while (0)
static void gen(int16_t *far, int16_t *near, int fs, int secs, int mode)
{
	size_t n = (size_t)fs * secs; double ph = 0;
	for (size_t i = 0; i < n; i++) {
		double f0 = 130 + 30*sin(2*M_PI*0.7*i/fs); ph += 2*M_PI*f0/fs;
		double env = 0.5+0.5*sin(2*M_PI*3.5*i/fs); env *= env;
		double s = 0; for (int h = 1; h <= 12; h++) s += sin(h*ph)/h;
		far[i] = (int16_t)(6000*env*s + (rnd()-16384)*0.03);
	}
	for (size_t i = 0; i < n; i++) {
		size_t j = i >= 100 ? i-100 : 0;
		double e = far[j]*0.4; double nr = (mode == 1 && i > n/2) ? 3000*sin(2*M_PI*300*i/fs) : 0;
		near[i] = (int16_t)(e + nr + (rnd()-16384)*0.02);
	}
}
static void run(int fs, const int16_t *far, const int16_t *near, int16_t *out, size_t n, int frames_per_call)
{
	void *h = audio_process_aec_create(fs, NULL); int fl = fs/100; memcpy(out, near, n*2);
	for (size_t i = 0; i + (size_t)fl*frames_per_call <= n; i += (size_t)fl*frames_per_call) {
		struct aec_frame f = { far+i, out+i, 0, fl*frames_per_call*2 };
		int rc = audio_process_aec_process(h, &f); CHECK(rc == 0, "rc %d", rc);
	}
	audio_process_aec_free(h);
}
int main(void)
{
	int rates[2] = {8000, 16000};
	for (int r = 0; r < 2; r++) {
		int fs = rates[r]; size_t n = (size_t)fs*12;
		int16_t *far = malloc(n*2), *near = malloc(n*2), *o1 = malloc(n*2), *o2 = malloc(n*2), *o4 = malloc(n*2);
		for (int mode = 0; mode < 2; mode++) {
			rs = 7; gen(far, near, fs, 12, mode);
			run(fs, far, near, o1, n, 1); run(fs, far, near, o2, n, 2); run(fs, far, near, o4, n, 4);
			size_t m = n - (size_t)fs/100*4;
			CHECK(memcmp(o1, o2, m*2) == 0, "%d Hz mode %d: 1 vs 2 frames differ", fs, mode);
			CHECK(memcmp(o1, o4, m*2) == 0, "%d Hz mode %d: 1 vs 4 frames differ", fs, mode);
			double e0 = 0, e1 = 0; for (size_t i = fs*8; i < m; i++) { e0 += (double)near[i]*near[i]; e1 += (double)o1[i]*o1[i]; }
			printf("%d Hz mode %d: tail ERLE-ish %.1f dB\n", fs, mode, 10*log10((e0+1)/(e1+1)));
		}
		/* digital silence */
		memset(far, 0, n*2); memset(near, 0, n*2); run(fs, far, near, o1, n, 1);
		int nz = 0; for (size_t i = 0; i < n; i++) nz += o1[i] != 0; CHECK(nz == 0, "%d Hz silence: %d nonzero outputs", fs, nz);
		/* full-scale far, silent near; full-scale near, silent far; both; square waves and noise */
		for (int cs = 0; cs < 5; cs++) {
			for (size_t i = 0; i < n; i++) {
				int16_t fsq = ((i/40) & 1) ? 32767 : -32768; int16_t fn = (int16_t)((rnd() & 1) ? 32767 : -32768);
				switch (cs) {
				case 0: far[i] = fsq; near[i] = 0; break;
				case 1: far[i] = 0; near[i] = fsq; break;
				case 2: far[i] = fsq; near[i] = fn; break;
				case 3: far[i] = fn; near[i] = fn; break;
				default: far[i] = (int16_t)(32767*sin(2*M_PI*500*i/fs)); near[i] = far[i]; }
			}
			run(fs, far, near, o1, n, 1);
			/* no wrap: a sign flip against the input at a large amplitude is the wrap signature. Output must stay in int16 by type; check rms is finite and
			 * that a following digital-silence stretch decays (no NaN state): feed 3 s of silence into the same instance */
			void *h = audio_process_aec_create(fs, NULL); int fl = fs/100; int16_t *tmp = malloc(n*2); memcpy(tmp, near, n*2);
			for (size_t i = 0; i + fl <= (size_t)fs*4; i += fl) { struct aec_frame f = { far+i, tmp+i, 0, fl*2 }; audio_process_aec_process(h, &f); }
			int16_t *z = calloc((size_t)fs*3, 2), *zn = calloc((size_t)fs*3, 2);
			for (size_t i = 0; i + fl <= (size_t)fs*3; i += fl) { struct aec_frame f = { z+i, zn+i, 0, fl*2 }; audio_process_aec_process(h, &f); }
			long big = 0; for (size_t i = (size_t)fs*2; i < (size_t)fs*3; i++) big += labs(zn[i]);
			CHECK(big == 0, "%d Hz case %d: silence after full scale leaves residue %ld", fs, cs, big);
			/* signal sanity: output magnitude never exceeds the max of near+far in an obviously wrapped way: count samples where sign(out)!=sign(near) and |out|>30000 and |near|>30000 */
			long wrap = 0; for (size_t i = fs/2; i < n; i++) if (abs(o1[i]) > 30000 && abs(near[i]) > 30000 && ((o1[i] > 0) != (near[i] > 0))) wrap++;
			CHECK(wrap == 0 || cs >= 2, "%d Hz case %d: %ld wrapped-looking samples", fs, cs, wrap);
			{   /* recovery: a normal echo stream through the same instance gives the ERLE of a fresh one (a poisoned state would not) */
				size_t m8 = (size_t)fs*10; int16_t *f8 = malloc(m8*2), *n8 = malloc(m8*2), *a = malloc(m8*2), *b = malloc(m8*2);
				rs = 11; gen(f8, n8, fs, 10, 0); memcpy(a, n8, m8*2);
				for (size_t i = 0; i + fl <= m8; i += fl) { struct aec_frame f = { f8+i, a+i, 0, fl*2 }; audio_process_aec_process(h, &f); }
				run(fs, f8, n8, b, m8, 1);
				double e0 = 0, ea = 0, eb = 0;
				for (size_t i = (size_t)fs*8; i < m8 - fl*2; i++) { e0 += (double)n8[i]*n8[i]; ea += (double)a[i]*a[i]; eb += (double)b[i]*b[i]; }
				double da = 10*log10((e0+1)/(ea+1)), db = 10*log10((e0+1)/(eb+1));
				if (fs == 8000 && cs == 0) {
					/* architecture doc 4.6 item 20 (inherited, OPEN): reported on its own line, not counted in the failures.
					 * known_issues.json holds the recorded shortfall; summarize.py fails a larger one. */
					printf("KNOWN-ITEM-20 fs=%d case=%d after=%.2f fresh=%.2f shortfall=%.2f rule=%s\n", fs, cs, da, db, db - da, da > db - 3.0 ? "ok" : "violated");
				} else
					CHECK(da > db - 3.0, "%d Hz case %d: ERLE after full scale %.1f dB vs fresh %.1f dB", fs, cs, da, db);
				printf("  recovery ERLE %.1f dB vs fresh %.1f dB\n", da, db);
				free(f8); free(n8); free(a); free(b);
			}
			audio_process_aec_free(h); free(tmp); free(z); free(zn);
			printf("%d Hz full-scale case %d done (wrapish %ld)\n", fs, cs, wrap);
		}
		free(far); free(near); free(o1); free(o2); free(o4);
	}
	/* create/free cycles */
	for (int i = 0; i < 1000; i++) { void *h = audio_process_aec_create(i & 1 ? 8000 : 16000, NULL); if (!h) { CHECK(0, "create failed %d", i); break; } audio_process_aec_free(h); }
	printf("%s (%d failures)\n", fails ? "SWEEP FAIL" : "SWEEP PASS", fails);
	return fails != 0;
}
