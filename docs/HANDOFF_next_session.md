# Handoff (working note for the next session, not a project reference; see README.md for the project docs)

Top section written 2026-12-10 (backport plan); the 2026-12-09 OpenIMP-route section below it is older and its step 6 is superseded. Branch `modernize-ns-remove-webrtc-4574710230108096695`; PR #3 on nschimme/libaudioProcess-neo is open and its description is stale. OpenIMP work is on the local branch `audio-fx-layer` in `../openimp`.


## Next session (written 2026-12-10): backport the OpenIMP-branch improvements into this repo - START HERE
**Why.** Settled 2026-12-10 (user, for the maintainers): the library must work under the vendor `libimp` **or** OpenIMP, and **some cameras will not use OpenIMP at all** (OpenIMP lacks T32, T33, ZRT). So this repo's `src/` is the **single home** of the algorithms and is **not frozen**; the 2026-12-09 "work in OpenIMP, freeze this repo" proposal is superseded (`route_evaluation.md` "Source of truth", `architecture_v2.md` §12 item 8). OpenIMP branch `audio-fx-layer` (`../openimp`, local, base `1c8d531`, HEAD `8330b1a4`, not pushed) holds improvements this repo lacks. The T110 is T41-class (`related_raptor_hal_nn_api.md` §6.6) and runs the vendor `libimp` with this library's `.so`: exactly the pairing to protect.

**What to backport (each: rule first in `quality_gate_proposal.md`, then a test, then a commit; the gate sections already exist, so most rules are written):**
1. **AGC `mode` honoured** (OpenIMP `07eefc23`, `8330b1a4`; gate §3o + amendment 1; files `src/audio/fx/agc.c`, test `tests/audio/agc_mode_test.c`). This repo ignores `mode` (§4.6 item 24). The ABI already carries `mode` in `audio_process_agc_set_config`, so **no new export**. Behaviour: 0 unchanged, 1 = 2, 2 adaptive, 3 adaptive (vendor), 4 = OpenIMP-only fixed gain of `compressionGaindB` (keep 4 out of the vendor path; the vendor `libimp` never passes it). The default must not change for callers that pass nothing (D5). Then item 24 can be closed.
2. **Hum/comb stage: ON HOLD until §3m amendment 3 has a result** (OpenIMP `db53da94`, `28b9dbc5`; file `src/audio/fx/hum.c`, test `tests/audio/hum_test.c`). Whether the stage is valid in the real pipeline is an open measured question: the vendor path has no hook before NS, the 80 Hz HPF may already leave nothing to cut, the codec ALC levels the signal, and the evidence is one take on one camera. **This code exists only in OpenIMP**; this repo has no `hum.c`. On vendor-`libimp` cameras an additive export is never called, so the only home that reaches them is **inside `ns_process`** (default off, detector-gated, bit-identical to no stage when no line is found; D5 applies). **Amendment 3 was run 2026-12-10 (`quality_gate_proposal.md` §3m amendment 3 result): the stage is not kept as built** (false detections on white noise after about 18 s fail clause (c); the comb misses by 0.12 dB; the 120 Hz line still falls 26 dB at HPF 80 Hz, so the HPF alone does not meet R3 for that line). The maintainer decides: drop it, or spend counted builds (4 of 12 left) on the detector. Do not backport until then. It is wired but **off** in OpenIMP unless `OPENIMP_AUDIO_HUM=1`; keep it off by default until a camera run (step 5 of the 2026-12-09 list below).
3. **HPF default 80 Hz at the stream rate** (OpenIMP `7004688f`; gate §3n; `openimp_fx_hpf_setup`, test `tests/audio/hpf_test.c`). **Cannot ride on the existing ABI**: `audio_process_hpf_create(int16_t *state_x, int16_t *state_y, ...)` (`src/audio_process.h:49`) has no sample rate, which is why item 26 (fixed 300 Hz at 16 kHz design) exists. Needs an **additive export** that takes the rate, detected with `dlsym` like `audio_process_drc_create` (add to `src/libaudioProcess.map`; run `scripts/check_abi.sh`). The old exports keep today's behaviour. Note the vendor `libimp` has its own capture-thread HPF (`_ai_HPF_Filter`, `caller_side_reverse_engineering.md` §2), so on vendor-`libimp` cameras the library HPF is only reached through the caller paths listed there.
4. **Neo AEC and howling**: already identical (bit for bit on host and `qemu-mipsel`); nothing to backport. OpenIMP's `fx-equiv` is the proof (`make -C tests/t31 fx-equiv NEO_LIB=...` in `../openimp`).

**Shape proposed 2026-12-10 (user: "or we expand this library to have two ABIs"; written up in `architecture_v2.md` §12 item 8): v1 frozen vendor ABI + v2 native ABI in the same `.so`, both over one shared core; OpenIMP uses v2 with a `dlsym` fallback to v1.** Backport order then becomes: first make the core serve both (item 1 AGC mode needs no ABI change), then define the first v2 exports. **Direction given 2026-12-10 (user: "I would imagine OpenIMP starts to call this library"; `architecture_v2.md` §12 item 8):** OpenIMP loads `libaudioProcess.so` again and the embedded copy in its `audio-fx-layer` branch is retired, not synced. So the backport is the way OpenIMP gets its improvements: an additive export for the rate-aware HPF and for one effect chain (OpenIMP's `openimp_fx_chain_process` is the model), AGC `mode` 4 and `mode` honoured inside the library. Still to settle with the maintainer: whether OpenIMP keeps its own AEC, and the first set of exports OpenIMP needs. Do not push either repo until the maintainer says so.

**Verification for each backport.** Host gate (`tools/gate/run_gate.sh`), the field replay (`scripts/field_replay_*`, corpus in `../libaudioProcess-neo-corpus/`), `scripts/check_abi.sh` (exports unchanged except the additive ones), the QEMU cycle/footprint rows (`tools/gate/`, `~/.cache/lapgate/qemu`), and a camera run: **the T110 (`.74`) is XBurst2, so XBurst1 weights need the Wyze Cam v3 (`.39`) for cycles** (its mic is faulty). Read-only on cameras first; restore state after.

**Facts learned 2026-12-10 that this work should use** (all in `related_raptor_hal_nn_api.md` §6): hardware ALC is on by default on T31 (`alc_mode=1` read on the Wyze v3) and the codec has its own AGC/limiter parameters, so our AGC sees an already-leveled signal on T31; the T110 ALC window is 0-7 with analog gain 25; boost PGA is most likely 0/20 dB; T31L has no SIMD128 (T31N/X/ZL/ZX/A do); item 29 (AEC includes an HPF) found no divergence against the open-source oracle but Ingenic's own `libaudioProcess.so` was never run.

**Working rules for the next session.** Docs-first: wrong doc text is fixed in place, code defects go to §4.6 (next number 30; never renumber); the goal is documents plus the backport. Inkling (`kilo-direct`) runs **one job at a time**; embed numbered excerpts in the prompt (`~/.claude/skills/kilo-direct/SKILL.md`, "Speed and queueing"). Delegate mechanical runs to a Sonnet subagent, `--jobs 4`, one run at a time, check free RAM (`/tmp` is RAM-backed). Compare CI against the base branch with the gate's own metrics. Commit docs separately, `docs: ...` style.

**State at the end of 2026-12-10.** This branch is clean apart from untracked `build/` and `i2`; last docs commits `2531e65`, `0d3fabe`, `96b34f3` and the vendor-verification commit before them. Still open from the vendor verification: whether `libimp` skips its own HPF when AEC is on (flag at AI-device offset 416 in `_ai_record_thread`; setter not found), running a vendor `libaudioProcess.so` for item 29 (none in the local tree), T31 `agc_mode`/`agc_noise`/`mic_gain` driver parameters undocumented.

## Next session (written 2026-12-09, end of the OpenIMP-route session): start here
**Goal (maintainer).** The product requirements (`product_requirements.md`: R1 modes, R3 hum before the spectral estimate, R6 gates, D3-D5, D10), not the oracle. **Long-term the vendor SDK goes away** (no mainline kernel for it), so the work moved into **OpenIMP** (`../openimp`, branch `audio-fx-layer`, **local, not pushed**, base `1c8d531`): the audio effects are built in and `libaudioProcess.so` is no longer loaded. The oracle `475278e` is not needed for firmwares that use OpenIMP. The maintainer decides little by asking: "you decide" and "the requirements are clear" mean apply the requirements, write the rule first, report honestly.

**Where things stand (this repo `modernize-ns-remove-webrtc-4574710230108096695`, local HEAD `89ede6a`+; OpenIMP `28b9dbc5`).**
- OpenIMP `src/audio/openimp_fx.c` (one TU over copies of this repo's `src/` at `a2712ab`, MIT, symbols renamed `openimp_fx_*`/`oifx_*`, hidden): HPF, NS, AGC, howling suppression, the **neo AEC** (chosen over the vendored WebRTC AECM by the rule `quality_gate_proposal.md` §3l; the AECM tree is deleted), the **hum/comb stage** (`src/audio/fx/hum.c`), one shared chain `openimp_fx_chain_process` for the T31/T21/T23/T30 and T40/T41 audio paths. Bit-identical to this library where it should be: `make -C tests/t31 fx-equiv NEO_LIB=...` (host and `qemu-mipsel -cpu XBurstR2`, 8 and 16 kHz). `make -C tests/t31 hum-test`, `check`-style audio tests, ASan lifecycle pass. **Nothing has run on a camera; no `libimp.so` was linked (no Thingino toolchain); cycles unmeasured.**
- Rules written before scoring, all report-only except where stated: `quality_gate_proposal.md` §3k (requirement rows E1-E8 + amendment 1), §3l (AEC choice: neo AEC wins, AECM disqualified on near-end preservation), §3m (hum stage; amendments 1 and 2; result: H7 misses two clauses by about 0.1 dB on one take, **wired but off unless `OPENIMP_AUDIO_HUM=1`**). Results of row 0: `field_observations.md` §19. Route evaluation and decisions: `route_evaluation.md`.
- Replay tooling: `scripts/field_replay_{driver.c,report.py,xval.py}`, `REPLAY_HUM=1 REPLAY_TAG=_x` runs the stage; `../openimp/tests/audio/fx_shim.c` builds a `libaudioProcess.so` from the OpenIMP code so this repo's harness scores it unchanged; `aec_shim.c` does the same for the AECM. Corpus and results are in `../libaudioProcess-neo-corpus/` (outside git; `results.json` = row 0, `results_hum*.json`, `results_section18.json`).

**Next, in this order (each: rule first, then a replay or harness run, then a commit).**
1. ~~HPF default at the true stream rate~~ **Done 2026-12-09:** gate §3n (rule, result, 80 Hz chosen), OpenIMP `openimp_fx_hpf_setup` cutoff 0 = 80 Hz at the stream rate, `make -C tests/t31 hpf-test`; `fx-equiv` now uses cutoff -1 (vendor design). Sweep: `scripts/field_hpf_sweep.py`, driver `REPLAY_HPF_HZ`. Item 26 in §4.6 still describes the vendor library; the OpenIMP default no longer has it.
2. ~~AGC `mode`~~ **Done 2026-12-09:** gate §3o + amendment 1 (0 unchanged, 1-3 adaptive as the vendor ABI always ran them, 4 = OpenIMP fixed gain of `compressionGaindB`; the amendment fixed a behaviour change for `kFixedDigital` profiles; T31 default 2); `make -C tests/t31 agc-mode-test`. Open: no ramp on a mode switch of a running stream (§3o row e); §4.6 item 24 still describes the vendor-library behaviour (this library ignores `mode`).
3. **Mode 1 / Mode 2 setting** inside OpenIMP (no ABI limit now): a setting name, what each mode turns on (hum stage, NS policy meaning, AGC); the NS `ns_level` mapping is **settled 2026-12-09**: the camera test (gate §3p) shows level k = policy k, the earlier "level 3 like policy 1" is not reproduced. Step 3 **closed as superseded**: the mode is the streamer's job (Raptor calls the IMP API; `route_evaluation.md` §8 is the spec), not an OpenIMP setting. The only OpenIMP item left from it: turn the hum stage on by default after a camera run.
4. **AEC real-echo round: rule and row 0 done 2026-12-09 (gate §3q).** Row 0 shows the capped-median gate is blind (both medians sit on the cap), so Q1 reads the per-file capped M2 interval (all three of H3 16/8 and H4 16 kHz fail today: lb -5.9, -6.4, -3.8 dB against -3) and H4 double talk "other" lb is -0.24 against -0.15; A1-A12 of the harness pass at row 0. **All public AEC blind sets are spent** (H3, H4, H8 = ICASSP 2021, H9 = ICASSP 2023; the older note claiming them fresh was wrong). Maintainer said yes to both (2026-12-09): the T110 speaker capture (D1 development set captured and stored in `../libaudioProcess-neo-corpus/aec_d1/`, gate §3r; **the sealed S1 is still to be captured on a later day with other far-end content, pinned first**) and `src/aec.c` here as the AEC source of truth with a port to OpenIMP. Done since: scorer extended and validated, D1 built and scored (row 0, gate §3q part 4, `scripts/d1_report.py`), Q6 baselines measured (part 3). **Row 0 steers the round: on the device path the AEC does not trail the oracle on echo removal; the weaknesses are double-talk near-end preservation (D1 dt other -0.14 at +6 dB, -0.35 at 0 dB; H4 dt other lb -0.24) and weak echo near the floor (D1 volume 1, H3).** Next: Q5 baseline (cold pairs, N and oracle outputs), then variant 1 aimed at double-talk near-end preservation (not the start-up gate first, as the earlier note had it); S1 (capture script with `/proc/uptime` stamps, pinned far-end content) before any claim. No variant built yet; Q5 start-up and Q6 cycles baselines not yet measured. INI path wiring (`openimp_aec_create_profile` from `IMP_AI_Set_WebrtcProfileIni_Path`) still open.
5. Before any default-on or release claim: a camera run (the T110 is **T41-class XBurst2**, not T31: see §6.6 of `related_raptor_hal_nn_api.md`; the §3b gate weights XBurst1, so the cycle check needs the Wyze Cam v3 at `.39`, whose microphone fault does not matter for cycles), cycles by the §3b howvec method (`~/.cache/lapgate/qemu` exists; the gate's QEMU was not built in this session), a linked `libimp.so` with a Thingino toolchain, a sealed field split (`field_corpus.md` §6 item 8), wind and louder-footstep captures, the idle-engine limit of the hum stage.
6. Confirm the **source of truth**. The 2026-12-09 proposal (new work in OpenIMP `src/audio/fx`, this repo frozen) conflicts with the 2026-12-10 maintainer constraint (the library must work under either caller; OpenIMP lacks T32/T33/ZRT): see the "Source of truth" paragraph in `route_evaluation.md` and `architecture_v2.md` §12 item 8. Do not freeze this repo (confirmed 2026-12-10: some cameras will not use OpenIMP at all); backport the OpenIMP-branch improvements that fit the ABI. Then push (`../openimp` branch and this branch) **only when the maintainer says so**.

**Rules to keep.** Never edit `modern_replacement_architecture.md` §4.2-§4.4 (`git diff HEAD -- docs/modern_replacement_architecture.md docs/architecture_v2.md` stays empty); log defects in §4.6, never renumber; one owner per fact; no audio in git; commit trailers as in history; do not push without asking; `--jobs 4`, one heavy run at a time, `/tmp` is RAM-backed (work in `~/.cache/libaudioprocess-holdout/`); a counted build per scored variant (R5: up to 12 a round); tune on development data only, score sealed data once.
**Gotchas from this session.** A background command's "completed" notification is the launcher shell, not the job: `pgrep -f` the real python process before reading results (twice a stale result file was read). The check script must read its own `argv` before importing the report module (it resets `sys.argv`). Files built with `#pragma GCC visibility push(hidden)` must include libc headers first. `-std=c99` host tests need `_GNU_SOURCE` (set in `openimp_fx.c`). Host ABI `_Static_assert`s in the T31 audio file fail on a 64-bit host (tests define them away). `make check` in `tests/t31` stops on a pre-existing `nv12_rotate` warning (both trees); run the audio test binaries directly. System `python3` has no scipy: use `/home/nschimme/.cache/libaudioprocess-holdout-venv/bin/python -I`. Cross-compiler `mipsel-linux-gnu-gcc` and `qemu-mipsel` are on the host; the Thingino toolchain is not.

## Previous note (kept): host replay driver on the field corpus
**Status (2026-12-09, later): built and run; results in `field_observations.md` §18, defect 27 in the architecture record §4.6.** Left open there: the camera's `ns_level` to policy mapping (§18.6 item 1), a sealed split for the field clips, and more stimuli (wind, louder footsteps). The plan below is kept as written.

**Goal.** Build the host driver that replays stored field recordings through the oracle (`475278e`, what Thingino ships) and this branch, with identical settings, and reports
per-segment metrics. **Report-only; nothing is pre-registered; no gate changes.** Plan and rules: `docs/field_corpus.md` (§7 use, §8 next steps).

**Inputs (local, outside git):** `../libaudioProcess-neo-corpus/manifest.json` and `flac/` (22 clips, about 17 MB). Most important:
- `take1_lossless_talk_clap_steps.flac`: 250 s, **lossless** (pre-encoder PCM), segments in the manifest (silence 10-33, 77-97, 225-242 s; speech 1 m 36-73 s; claps 98-134 s; speech 3 m 178-221 s; start/end claps).
- `lossless_quiet_a.flac` (44 s quiet) and `aac_quiet_a_same_time.flac` (same capture through the camera's AAC).
- AAC-decoded clips of the quiet room, music, audiobook speech with the legacy HPF/NS/AGC on the camera (`q_*`, `mus_*`, `sp_*`): valid for relative band/line statistics (AAC SNR 21-54 dB per band, `field_observations.md` §16); **music and audiobook stimuli are copyrighted, not publishable**.

**Build.** The gate already builds both libraries on the host (`tools/gate/run_gate.sh`, `scripts/ns_driver.c`, `tests/process_wav.c`); the oracle host build needs stubs for `WebRtc_GetCPUInfo`, `aec_rdft_init_sse2`, `WebRtcAec_InitAec_SSE2` (project memory). Use the NS call shape of the vendor `libimp`: 80/160-sample slices, `ns_process(ns, in, 1, out)`, then HPF/AGC per `design_and_interface.md` §2; compensate the NS delay (96 samples at 16 kHz) only when comparing against the input.

**Metrics to report per segment (as in `field_observations.md` §12-§17):** band powers (0-50, 50-120, 120-250, 250-500, 0.5-2, 2-4, 4-8 kHz); stationary-line prominence (60/120 Hz mains, the sensor-rate comb: fundamental 29.85 Hz on the Noorio T110, lines at 7..17 x 29.85 Hz); frame-level p10/p50/p90 (pause depth, dynamic range); clap onset retention and clipping; speech-band retention. Compare **oracle vs this branch vs unprocessed input** at NS levels 0-3, HPF on/off, AGC on/off.

**Rules to keep:** `docs/design_and_interface.md` §6 and `docs/product_requirements.md` D4/D5; do not put audio in git; spent splits stay spent (the field clips are development data until a sealed split is defined in `field_corpus.md` §6.8); never edit `docs/modern_replacement_architecture.md` §4.2-§4.4; commit trailers as in the repository history.

**Open questions for the maintainer before or during that session:** storage beyond the local directory; whether a public tier of noise-only clips is wanted; permission to capture more (wind, a louder footstep path, far-end/speaker ring for AEC, other cameras such as the Wyze Cam v3). Camera access used so far: the Frigate API on `192.168.0.12:5000` (recordings, go2rtc), the cameras `192.168.0.74` (Noorio T110, the valid test unit) and `192.168.0.39` (Wyze Cam v3, **faulty microphone and speaker**, its measurements are invalidated). Always restore the camera's state (effects off, sensor 30 fps, original `raptor.conf`).

## Older note: AEC follow-up (2026-12-03)

## Read first
- `docs/quality_gate_proposal.md`
  - §3h: the AEC development rule, with amendment 1 (levels, ERLE floor), amendment 2 (noise-free echo measures, echo-free-mic A3 reference) and the V8 deviation decision.
  - §6: the "AEC round" tables (row 0, V1-V10 and the re-score), the round result, the test-half result and the H3/H4 result.
  - §3e: H-A1-H-A3, plus the amendment making H-A3 at 32/48 kHz report-only.
- `docs/modern_replacement_architecture.md` §4.6 items 14-16 (AEC defects), §4.9 (AEC background).
  **Never change §4.2-§4.4**; diff them against HEAD before every doc commit.
- Project memory (`project_libaudioprocess-neo-eval-rules.md` and the feedback files) is loaded automatically.

## Where the AEC stands
- `src/aec.c` = **V8** (`19f87dd`) with the stack refactor (scratch arrays in the state). Design:
  - two-path (foreground/background) PBFDAF without the hard double-talk test;
  - an output guard that bypasses a bad block;
  - a filter-independent delay estimate (8 bands, half-block resolution, 12-block hysteresis);
  - a matched-frame far/near coherence suppressor, floor 0.001 in mode 1;
  - half-duplex start-up until the first convergence;
  - a step boost after an echo-path collapse.
- `tests/unit_tests.c` adds `test_aec_divergence_harmonic`. 15/15 tests pass on the host, under ASan+UBSan and under `qemu-mipsel -cpu XBurstR2`.
- Footprint and cycles against oracle `475278e`:

  | Item | V8 | Oracle |
  |---|---|---|
  | Heap | 203752 B | 328608 B |
  | `aec_process` stack | 5192 B | 17696 B |
  | `.text` | 40583 B | 74406 B |
  | P1 cycles per frame (16 kHz / 8 kHz) | 0.76 x | 1 x |

- **V8 is NOT a release candidate.** Result on the held-out sets (both scored once, both spent):
  - **H-A1 fails** on H3 at 16 kHz, AECMOS against the oracle: near-end single talk other -1.09; double talk other -0.65, echo -0.38; far-end echo -0.19.
  - **H-A2 passes:** ERLE 30 dB against the oracle's 13.
- **Cause (§4.6 item 16):** the half-duplex start-up gate never releases when the loopback carries low-level signal but produces no echo. Far activity is a block energy above 50 (about 1 LSB RMS), and real loopbacks always exceed it, so the near speaker is cut by up to 31 dB for the whole call.
  - Reproduction: `/tmp/claude-1000/s/262138630576/scratchpad/nstcheck.py`, on six H3 near-end clips. It may be gone after a reboot.
- The pre-round AEC is `fd1d2bf`. It is likely transparent in that case, but it has defect 14 (it freezes when the echo path has gain) and diverges on harmonic far ends.
- Oracle defect (§4.6 item 15): at 32/48 kHz the shipped AEC writes uninitialised memory into the mic signal.

## Spent and sealed data (AEC)
- **Spent for the AEC:** the TCD test half (FG, ML), H3 and H4. The TCD development half (FA, MK) is development data.
- **Fresh candidates for new held-out sets, unused by this project:** AEC Challenge ICASSP 2021 blind set, AEC Challenge ICASSP 2023 blind set. Pin them in `scripts/holdout_manifest.json` before any download, as for H6/H7.
- **NS:** H6 and H7 are still sealed and unspent; they are reserved for a future NS candidate.

## Next steps (agreed direction; the maintainer asked for a new session)
1. Decide what `src/aec.c` holds meanwhile. Either keep V8 and fix defect 16 first, or revert to `fd1d2bf`. The handoff's recommendation is to fix defect 16; ask if unsure.
2. **Fix defect 16:**
   - release the start-up gate when no echo is found, e.g. far-near coherence at every lag stays low for a set time;
   - make far activity relative to the loopback's own floor;
   - add a regression test: a low-level noise or music loopback with no echo path; the output must equal the input within 0.5 dB.
   - Also check the coherence suppressor and the echo-dominance logic for the same failure.
3. **Write a new AEC rule (new section, written before any scoring).** The harness must gain:
   - (a) a far end of low-level signal without echo in the near-only segments and in a dedicated stream;
   - (b) background noise at real levels (the H3/H4 far-end clips sit around -46/-40 dBFS);
   - (c) an AECMOS check on the harness streams, report-only or gated, since H-A1 is what failed.
   Keep the noise-free echo measures of amendment 2. Budget, choice and sealing as in §3h.
4. Pin and seal the fresh held-out sets (ICASSP 2021 and 2023 blind) before development; score once at the end.
5. Later v1 loose ends, from before the AEC round: B9 (competing-speaker clips), B10 (chain rows), CI scoring, an on-device T31 run. Then a v2 NS (learned estimator).

## Tooling
- **Harness:** `scripts/aec_harness.py` (SHA-256 `b7cb7cfc...`, frozen for the round; a change needs a dated amendment) and `scripts/aec_driver.c`.
  - Options: `--jobs`, `--cells`, `--instances`, `--test-half`, `--seed-offset`.
  - Gated measures come from the noise-free run.
- **Held-out scorer:** `scripts/score_holdout_aec.py`.
  - Venv: `/home/nschimme/.cache/libaudioprocess-holdout-venv` (onnxruntime, torch, librosa); run with `python -I`.
  - Data cache: `/home/nschimme/.cache/libaudioprocess-holdout`, on disk.
  - Results: `.../results_V8/`.
- **Host libraries:** `scripts/build_host_libs.sh LIBDIR <oracle> <candidate>`. The oracle stub now points `WebRtc_GetCPUInfo` at a function that returns 0.
- **Scratch from this round (may vanish):** `/tmp/claude-1000/s/262138630576/scratchpad/aec/`.
  - Variant sources: `variants/V1..V10`.
  - Specs: `V*_SPEC.md`.
  - Ledgers: `LEDGER*.md`.
  - Gates report: `gates/REPORT.md`.
  - Wrappers: `run_h.sh`, `build_wt.sh`.
- **MIPS/QEMU/howvec tooling:** under `/tmp/claude-1000/-home-nschimme-gitprojects-libaudioProcess-neo/eff4a42f-5f69-4995-92af-84eb52563e63/scratchpad/` (`perf`, `qemu`, `fp`). The large data folders there were deleted with the maintainer's OK.

## Working rules (also in memory)
- Write the rule before scoring. Tune only on development data, count every scored build, and score sealed sets once.
- Log every bug, including inherited ones, in §4.6 with a verified reproduction.
- **Sonnet subagents do the mechanical work** (builds, runs, scoring); the main thread writes specs and reviews. Subagents may use the advisor; the main thread skips it (maintainer's choice).
- **Memory limits:**
  - every harness run uses `--jobs 4`;
  - run one heavy job at a time (no `&`);
  - check that `free -g` shows at least 8 GB available;
  - `/tmp` is RAM-backed tmpfs, so keep held-out data on disk under `~/.cache`;
  - delete with literal absolute paths (the safety check blocks variable paths in `rm -rf`).
- Commits end with the Co-Authored-By and Claude-Session trailers. Gate commits on the tests with `&&`. Pushing this branch was authorised in earlier sessions; ask if unsure.

## 2026-12-10: vendor-document verification (ingenic-docs)
- New hardware-fact owner: `related_raptor_hal_nn_api.md` §6 (T31 and T41NQ codec front end with page citations, gain APIs, per-chip datasheet table). `architecture_v2.md` §2 table filled from it.
- Findings to act on: hardware ALC is on by default in the T31 driver (`alc_mode`); the T110 is T41-class: its ALC window is 0-7 (full range) and `again` is 25, but whether ALC is on is not shown (§6.7); T31L/ZL have no SIMD128; boost PGA range differs per chip; vendor says HPF is unnecessary when AEC is enabled.
- Done at brief/datasheet-header level: A1, T20, T32Pro. Done in this pass too: T33 variants (all 0.5 Tops), T23 audio (ALC default on, `alc_mode`), T40 gain API. Not done: the T41 ALC default on the T110 (6.7), the T40 header page (an HTML export, no PDF page), DMIC sample-rate enum, the HDK audio design note (`vendor/tassadar_2.1.0_audio_analysis.md` L153), a script check of every citation path and page marker; the T31 boost PGA is inferred 0/20 dB from the T21 programming manual (§6.1), not read in a T31 manual; the T31 `agc_mode`/`agc_noise`/`mic_gain` driver parameters are undocumented; the exact T41/T40 variant of the T110 (the kernel says only `ingenic,marmot`); item 29 is closed (no divergence, see §4.6); the only loose end is whether libimp skips its own HPF when AEC is on (low value).
- Claim inventory (101 rows): scratchpad `claim_inventory.md` (session-local).
