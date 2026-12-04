# Handoff for the next session (untracked working note, not part of the project docs)

## Where things stand
- Branch `modernize-ns-remove-webrtc-4574710230108096695`, HEAD `fcb0c11`, pushed; PR #3 is open and its description is stale
  (rewrite only after the maintainer says yes). `docs/quality_gate_proposal.md` is an **untracked draft awaiting approval**.
- Read first: `docs/modern_replacement_architecture.md` (§2.1 ABI facts tagged by provenance, §3.2 NS design, §4.5 results;
  **never change §4.2-§4.4**, diff them against the original before every doc commit), `docs/thingino_ground_truth_brief.md`.
- Goal (maintainer): improve audio on all cameras. First everything that helps inside the old (v1) ABI, later a versioned v2
  interface (additive; vendor libimp must keep working; OpenIMP can detect new exports with `dlsym`). The maintainer is an
  OpenIMP contributor.

## What was delivered (all committed and pushed)
Clean-room NS with a low-delay filterbank (96-sample delay = the WebRTC NS), MCRA tracker with a frame-type fall target and a slow
rise for strong bins, policy floors = oracle attenuation, int16 output saturation, vendor-matching `set_config` (rates 8/16/32/48 kHz
only, policies 0-3, returns exactly 0/-1), 160 samples per call (80 at 8 kHz), FFT tables built at load, SONAME,
`scripts/check_abi.sh` in CI, 12 unit tests (ASan/UBSan clean) including guards for: speech transparency (16 and 8 kHz), speech after
digital silence, scale independence, in-place equality, re-convergence after a noise rise, int16-range output, state reset.
Results (lag-compensated full-length Zimtohrli, delta vs the WebRTC NS, pass = within -0.05): dev 16 kHz policy 1 +0.026 (30/34),
8 kHz +0.024; **test half (spent, single run, rule written beforehand): 16 kHz +0.015, 8 kHz +0.036, criterion met.** CI MIPS/QEMU NS
throughput about 2.2x the baseline. CI is red on babble 2 (ViSQOL) and the two "Echo" rows, which are chain interactions (no AEC runs
in them) and not NS defects; do not tune for them.

## Rules that matter
- **Trusted metric: Zimtohrli, full length, delay-compensated.** Zimtohrli does no alignment (a 96-sample delay costs a clean clip
  0.6). Advance each output by its KNOWN delay (96 samples at 16 kHz, 48 at 8 kHz) and log the cross-correlation lag as a check.
  CI's `compute_mos` truncates to 3.5 s and does not compensate; do not copy it. ViSQOL is report-only; never mix their deltas.
- Dev = speakers FA, MK; test = FG, ML (spent). New held-out data = real camera recordings (not yet available).
- Write the pass rule down BEFORE scoring; do not tune constants on a split you report; show evidence for any guard-test change.
- The oracle for "improve on what ships" is `475278e` (Thingino pins it: WebRTC NS/AGC/AEC), not `main`/`1f0a840`.
- Clean-room: read only the CALLER side of the vendor `libimp.so` (call sites, registers, struct layouts). Never read the vendor
  `libaudioProcess.so` algorithms. Do not add vendor binaries or reverse-engineering scripts to the repo without asking.
- Never `pkill -f` / `pgrep -f` with a pattern that also appears in your own command (it kills the shell).
- Commit trailers: `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` and the `Claude-Session:` line. Push to this branch is authorised.

## Next steps (the advisor's plan)
1. DONE (script kept outside the repo; ask before adding reverse-engineering tooling): caller-side invariant check over 38 libimp.so
   (one per SoC/SDK version, gtxaspec/ingenic-lib @ ea62f3d, caller side only). Call sites are located by SLOT: libimp keeps a static
   {name, &slot} table (or builds one in code) for audio_process_*; each call is `lw $25,off(base); jalr`, matched by slot address.
   Reproduces the T23 1.3.0 and T31 1.1.1 results. Result: 37 of 38 PASS on all four invariants (ns_process called with literal
   num_bands 1; no clamp between trunc.w.s and the int16 store; EnableNs rates 8/16/32/48 kHz + sltiu 4; aec_process frame is a stack
   address, $sp or $fp+off). T20 3.9.0: no ns/aec call site (older SDK without the API), N/A for NS and AEC, rates PASS; not a failure.
   The first heuristic pass reported extra float-loop call sites (T32, T33, T41-zrt, T31-ZRT) as MIXED; labelling them by slot showed
   they are other callees, so there is NO band-count caller of ns_process in any checked build (relevant to the multi-band decision).
   Not covered: the uclibc/other-gcc variants of each version (only one per SoC/version was checked), and whether this matches the variant
   Thingino ships (not looked up).
2. DONE: the `475278e` NS output is NOT bit-identical to the `1f0a840` NS but equal to float rounding (rel. RMS ~2e-7, max |d| < 0.01 LSB,
   8 and 16 kHz, policies 0-3). Cause: `fft4g.c` replaced by `fft.c` in `1f0a840`; NS sources unchanged. No re-scoring needed.
   Lesson for step 3: classify modules by tolerance-based OUTPUT comparison, not source diff (biquad.c, util.h, fft.c are shared).
3. DONE except AEC/AGC evaluation: classification (rule written first; harness in scratchpad) = HPF, LPF, DRC bit-exact; HS and DRC+EQ and NS
   refactors; AGC and AEC are REAL changes. Recorded in docs/modern_replacement_architecture.md section 4.5. Remaining: evaluate AGC (one
   PR, same discipline as NS), then AEC last (needs a synthetic far/near-end setup; host oracle runs the generic C path, not MIPS).
3b. BUG LIST rule (maintainer): any defect we find in the modernised code or inherited goes in section 4.6 of the architecture doc and gets fixed.
    Known: HS ignores the tail of each call and does nothing at 8 kHz (fix + test pending). Check the same chunking assumption in DRC/EQ/AEC.
3c. ABI contract audit (maintainer's concern): hs_process is called by libimp with FOUR args (handle,X,X,n) in 19 sampled builds but declared with three here (doc 4.6 item 2).
    Still to locate caller side: hs_create, lpf_*, drc_*; write a per-function contract table; ask Thingino whether HS was ever enabled on hardware.
3d. DONE: HS fixed (2383163, both call shapes + any length). drc_eq_set_config: 9-arg vendor call vs 8 declared, extra word position unknown from caller side
    (doc 4.7); ask Thingino whether DRC+EQ was ever enabled on T32/T33. Ghidra is installed: use on libimp.so ONLY, never the vendor libaudioProcess.so.
    Measure the per-block notch fade-in (HS) on a steady notch. NEXT: AGC evaluation (same discipline as NS, plus defect sweep), then AEC.
3e. AGC DONE: evaluated, fixed, dev + test half scored (test half SPENT). Result: config A (raptor default 10/0) passes except one low-SNR pause level; config B differs by design (cap) + low-SNR ripple. CI: MIPS 82.5 vs 47.6 MS/s. See doc 4.8. NEXT: AEC evaluation (last); PR #3 description is stale (wait for yes); open: 21 untraced agc mode sites, drc_eq_set_config arg layout, HS notch fade-in.
    needs the maintainer's yes to accept those deviations. CI MIPS throughput gate (>40 MS/s) unmeasured. Open: trace the 21 non-literal agc mode sites; AEC evaluation next (last);
    HS per-block notch fade-in measurement; ask Thingino about DRC+EQ and HS on T32/T33/T23.
4. Open decisions for the maintainer: approve the gate draft; what mode 4 ("music" NS policy from a `matteius` fork branch) should do
   (vendor libimp rejects it before calling the library); the shipping path (upstream `gtxaspec`, which Thingino builds from, or a
   firmware pin bump); keep or drop the multi-band NS path (no known caller).
5. Maintainer actions: on-device smoke test (NS policy 1, AGC, HPF, AEC if a speaker), real recordings, replies from Gino and Matt Davis.
6. Later: scale the NS constants by rate/16000 for 32/48 kHz (libimp feeds 160-sample slices of full-rate audio as one band); the
   v2 interface design note.

## How to rebuild the working set (the previous scratch folder is gone)
- **WebRTC baseline on the host** (no MIPS cross compiler here): `git worktree add <dir> 1f0a840`; in it list sources with
  `make -n CROSS_COMPILE= | grep -o ' [^ ]*\.c$' | grep -v _mips | sort -u`; then
  `gcc -std=c11 -D_GNU_SOURCE -O2 -fPIC -DWEBRTC_POSIX -Isrc -shared -Wl,--version-script=src/libaudioProcess.map -Wl,--no-as-needed
  $SRCS -lm -lpthread -o libbase.so`. Do the same for `475278e` to get the shipping oracle; it also needs a stub file (`WebRtc_GetCPUInfo` returning 0, empty `aec_rdft_init_sse2` and
  `WebRtcAec_InitAec_SSE2`) or dlopen fails. On the host this runs the generic AEC C path, not the device's `_mips.c` path.
- **Python:** `/home/nschimme/gitprojects/faac-benchmark/.venv` has `zimtohrli`, `visqol`, `soundfile`, `scipy` but no `pandas` or `openpyxl`;
  do not modify it. Make your own venv with `pandas openpyxl` and add a `.pth` file pointing at that venv's `site-packages`.
- **Data:** `scripts/eval_quality_tcd.py` (`ensure_dataset`, `load_test_battery`, `extract_files`) downloads and unpacks TCD-VoIP (about 265 MB).
  The 8 gate clips are the first two files of each noise type; the other 68 noise files are the held-out pool (split by speaker above).
- **Policy in `process_wav`:** `tests/process_wav.c` hardcodes policy 2; make a scratch copy that reads the policy from an environment variable.
- **Scoring:** resample to 48 kHz with `scipy.signal.resample_poly`, `zimtohrli.mos_from_signals(ref, deg)`; ViSQOL via `compute_mos` in speech mode at 16 kHz.
- **Vendor binaries (scratch only):** `gh api -H "Accept: application/vnd.github.raw" "repos/gtxaspec/ingenic-lib/contents/<path>?ref=ea62f3da40cdca2bbf7bdb89b663f89952f850c0"`;
  disassemble with `llvm-objdump -d --triple=mipsel-linux-gnu --mcpu=mips32r2`. T23 1.3.0 (`T23/lib/1.3.0/glibc/5.4.0/libimp.so`):
  `_ai_record_thread` 0x92c88-0x93928, `IMP_AI_EnableNs` 0x94138, `IMP_AI_EnableAec` 0x991c8, `IMP_AI_SetPubAttr` 0x952d0; function-pointer table
  slots: ns create/set_config/get_config/process/free = -0x286c..-0x287c, aec create/process/free = -0x2880..-0x2888, agc process -0x2864,
  hpf process -0x2890, hs process -0x289c. T31 1.1.1: record thread 0x8e0a0-0x8ea30, ns_process -0x220c, agc_process -0x21f8, aec_process -0x2218.
- Public sources cloned for reading (shallow): `gtxaspec/raptor`, `themactep/prudynt-t`, `themactep/thingino-firmware`, `opensensor/openimp`,
  `gtxaspec/libaudioProcess-neo`, `matteius/libaudioProcess-neo` (branch `feature/music-video-noise-suppression`).

## AEC evaluation: state at the usage limit (2026-11-10)
- Rule written: scratchpad RULE_AEC.txt (pre-registered; copy into doc 4.9 before scoring). Harness built but NOT yet run: aecmod.c (dlopen, 2 frames/call), aec_eval.py (synthetic far/near stream A-E, RIR delays 20/60/100 ms, echo +0/+6 dB vs near, nonlinearity, -65 dBFS mic noise). make_instance() in aec_eval.py is messy (rebuilds echo several times); clean it, smoke-test on one instance, then run dev (FA,MK) at 16 kHz, then 8 kHz, test half (FG,ML) once.
- Facts found: frame word 0x8 == near pointer at 48/48 call sites; no vendor webrtc_profile.ini available (use no profile); latency by xcorr: oracle 112 samples (16k and 8k), candidate 160 (16k) / 80 (8k) = one full 10 ms frame; near-only level change 0.00 dB both; CI AEC throughput 0.03-0.04 MS/s under QEMU vs section 4.2 gate 0.15 (log as gap); candidate filter reach about 64 ms at 16 kHz (expect failures at 100 ms path delay).
- Oracle host build fix: WebRtc_GetCPUInfo must be a function-pointer VARIABLE in the stub (stub.c), else AEC create segfaults.
- Scratchpad worktree w_o registered in git: run `git worktree prune` after deleting it.

## AEC state (2026-11-10, after the first fixes; commits 7e64e51, 561639e, docs 20398e5+)
- Harness: scratchpad aec_eval.py (soft clip now 12 x rms), aecmod.c, aec_report.py/aec_cmp2.py, RULE_AEC.txt incl. the harness correction. Test half FG/ML UNSPENT. Doc section 4.9 has before + after rows and the remaining gaps.
- Done: round-robin constraint, 32 partitions, mu 0.4/0.3, delay tracking (speech-safe tone guard 0.85, undo on failed shift, drop when cancellation collapses). Dev: 16 kHz ERLE 38-40 dB at 20-100 ms (oracle 46-56), 8 kHz 21-29 (oracle 46-57), delay reach met, double-talk fidelity better than oracle except 8 kHz 100 ms echo+0.
- Open: R1 relative (6-36 dB gap), R2 convergence (1.3-2.2 s vs 0.9-1.3), R6 recovery, MIPS throughput 0.09 vs gate 0.15, divergence guard (mu 0.5 fails the tone test; round-robin unstable at mu 0.8), residual-echo suppression (coherence-based) and a variable step/shadow filter are the candidate levers; the gain floor is NOT the lever. Unresolved: vendor webrtc_profile.ini (delay_ms etc.) unknown.
