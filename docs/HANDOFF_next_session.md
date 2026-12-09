# Handoff (working note for the next session, not a project reference; see README.md for the project docs)

Written 2026-12-03 at the end of the AEC development round. Branch `modernize-ns-remove-webrtc-4574710230108096695`,
HEAD `226a70d`, **not pushed** (PR #3 on nschimme/libaudioProcess-neo is open; its description is stale).


## Next session (written 2026-12-09): host replay driver on the field corpus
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
