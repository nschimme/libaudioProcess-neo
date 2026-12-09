# Handoff (working note for the next session, not a project reference; see README.md for the project docs)

Top section written 2026-12-09 after the field replay; the AEC note below is from 2026-12-03 (then HEAD `226a70d`). Branch `modernize-ns-remove-webrtc-4574710230108096695`; PR #3 on nschimme/libaudioProcess-neo is open and its description is stale.


## Next session (written 2026-12-09, after the replay): progress towards the product requirements within the ABI
**Goal (maintainer, 2026-12-09).** The oracle (`475278e`) is **not** the goal. The goal is `product_requirements.md` (R1 modes, R3 hum HPF, R4 data, R6 gates,
D3-D5, D10) **within the ABI shape of this phase** (`design_and_interface.md` §2: call shapes, `WebRtcAgcConfig`, NS policy 0-3, HPF 3 arguments). The maintainer also
states the branch was **fine-tuned on the old test harness, which predates the product requirements** (its status column for R1: the older evaluation rewarded removing environmental sound).

**Where things stand (branch `modernize-ns-remove-webrtc-4574710230108096695`, pushed, HEAD `36f684f`; PR #3's description is stale).**
- Replay driver and results: `scripts/field_replay_*`, `field_observations.md` §18 (commands in the docstring of `field_replay_report.py`; the corpus and results are in `../libaudioProcess-neo-corpus/`, outside git, not to be committed).
- Defects: §4.6 item 27 (NS stuck after leading digital silence) **fixed** with `test_ns_leading_silence`; item 28 (AGC differs from the oracle on transients and after) **kept, judged against the requirements, not aligned**.
  Items 24 (AGC `mode` ignored) and 26 (HPF fixed 300 Hz at 16 kHz, ignores the caller's cutoff) are still open.
- What §18 says in requirement terms (all valid, Noorio T110, development data):
  - **NS:** attenuates the floor by 6/11/17/20 dB (oracle) and 7/13/18/22 dB (branch) at levels 0-3; **hum and comb prominence are unchanged**, so no level separates the artefacts from the floor (R1 Mode 1 needs that). The branch takes more below 250 Hz in speech (120-250 Hz at level 1: 3.4 / 6.1 dB at 1 m / 3 m against 1.4 / 2.7).
  - **HPF:** bit-identical to the oracle; removes 18 dB at 50-120 Hz and 9-12 dB at 120-250 Hz, the band with vehicles and footsteps (R3 asks for a hum HPF, not this one).
  - **AGC:** the branch is nearer transparent after events, both lower a full-scale clap; no gated row for either (R6 gap).
  - **Chain order:** the three orders (task, vendor, R3/D3) agree within 2.1 dB on this data, so R3's HPF-first premise is not tested by this camera's floor.

**Done 2026-12-09, after this note:** step 1 is written as `quality_gate_proposal.md` §3k (rows E1-E8, proposed clauses P1-P3, all report-only), harness rows 21-22 in `test_harness_impact.md`, a sealed-split proposal under `field_corpus.md` §6 item 8, and the ABI-room analysis in `design_and_interface.md` §3a (step 2 within the ABI; `architecture_v2.md` untouched). Open: steps 3-6, and the maintainer's questions in §3a.

**Route change (2026-12-09, maintainer):** the long-term goal is dropping the vendor SDK, so the work moves to OpenIMP (`../openimp`, local branch `audio-fx-layer`, commit `c588088d`, not pushed): HPF, NS and AGC are built in; criteria, evidence and the Phase 1 results are in `route_evaluation.md` (§7). Decided: the oracle is not needed for OpenIMP firmwares; the AEC is this library's, chosen over the AECM by `quality_gate_proposal.md` §3l (commit `a3826f8c` in OpenIMP builds HPF, NS, AGC, HS and AEC in; no `dlopen` left). Open: confirm the source of truth (new algorithm work in OpenIMP `src/audio/fx`); wire the AEC INI path; a real-echo AEC development round (rule first); cycles and a linked `libimp.so` size; a camera run. Done since: the shared effects layer (`dbe42204`: one `openimp_fx_chain_process` and `openimp_fx_hpf_setup` for the T31 and T40/T41 audio paths, bit-identical to the library, about 230 lines fewer). Done: the hum/comb stage H7 (OpenIMP `src/audio/fx/hum.c`, gate §3m final result; wired, off unless `OPENIMP_AUDIO_HUM=1`). Open: a camera run, the idle-engine limit, cycles, then default-on. Next: HPF default at the true rate, AGC `mode`, a mode setting; earlier: hum/comb stage, HPF default at the true rate, AGC `mode`, a mode setting. The ABI-limited list below stays as the record.

**Suggested order of work (decide with the maintainer; nothing below is agreed).**
1. **Write the rule before scoring.** A Mode 1 preservation row set (report-only first): low-band loss on footsteps/vehicle-type stimuli, weak-clap retention, recovery of ambience after loud events, hum/comb prominence change; and the Mode 2 rows (pause depth against speech retention, 3 m speech). Put it in `quality_gate_proposal.md` as a new dated section (never renumber; scripts cite sections) and in `test_harness_impact.md`.
2. **Settle how the modes reach the library inside the ABI.** The ABI has the NS policy (0-3), the AGC config and an HPF with no parameters. Open: does Mode 1 map to a policy, to a different gain floor behind the same policies, or only to the streamer adapter choosing HPF/NS/AGC off or on (D6)? Read `architecture_v2.md` before proposing.
3. **HPF (item 26, R3):** decide the cutoff and the design rate inside the 3-argument call; the vendor `libimp` side is in `caller_side_reverse_engineering.md`.
4. **Close the NS-level mapping:** the camera's `ns_level` 3 behaves like policy 1 in a quiet room (-12.4 dB) while the replay at policy 3 gives -21 dB (`field_observations.md` §18.6 item 1). Needs the `rad` source or one camera test (read-only first, restore state, never print credentials; Frigate 192.168.0.12:5000, go2rtc :1984, camera 192.168.0.74 the valid unit, 192.168.0.39 has a faulty mic and is ignored).
5. **Data (R4, D10, `field_corpus.md` §6.8):** define a sealed split for the field clips before any tuning (one camera and day must not straddle it; today every clip is development data); capture wind, a louder footstep path, a second valid camera; far-end/speaker ring for AEC.
6. Only then change `src/ns.c`, `src/hpf.c` or `src/agc.c`, tuning on development data and scoring sealed data once.

**Rules to keep (also in project memory).** Never edit `modern_replacement_architecture.md` §4.2-§4.4 (diff against HEAD before every doc commit); log defects in §4.6, never renumber; one owner per fact (README table); no audio in git; commit trailers as in history; do not push without asking; `--jobs 4`, one heavy run at a time, `/tmp` is RAM-backed.
**Gotchas from this session.** System `python3` has no scipy: use `/home/nschimme/.cache/libaudioprocess-holdout-venv/bin/python -I`. The host oracle build needs the stubs in `scripts/build_host_libs.sh`. AAC-decoded clips start with decoder-priming zeros (strip them before an NS replay; xval does). Band levels in §18 are 3.0 dB above §16's convention; compare deltas.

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
