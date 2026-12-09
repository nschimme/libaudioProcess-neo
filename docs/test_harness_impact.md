# Impact of the design findings on the test harness and metrics

Written 2026-12-09 from `design_and_interface.md`, `caller_side_reverse_engineering.md`, `vendor/tassadar_2.1.0_audio_analysis.md` and
`related_raptor_hal_nn_api.md`. **Nothing here is pre-registered.** Per the project rule, only the metrics named in
`quality_gate_proposal.md` gate a release; every item below is either *proposed* (a harness stage to add, needs your decision and a
written pass rule before it is scored) or *report-only* (printed beside the gate, never a pass/fail input).

## 1. What does not change
- The v1 gate: quality §3, footprint §3a, performance §3b, against the moving base-branch baseline; oracle `475278e` stays a report row.
- Spent sets stay spent: NS H1/H2/H5 (and D2, worn), AEC H8/H9 and the TCD test half, the AGC test half. **H3/H4 are development data** since gate §3i amendment 4 (gates A13/A14; CI `gate-aec-real` uses them), so they may be used for tuning. **H6 and H7 (NS) are sealed and unspent**: any new NS candidate (row 6) is scored there, once, under a rule written first. Nothing found here justifies re-scoring a spent set.
- Vendor figures (VOXA 17.6 % CPU / 852 KB on T33) and VOXA's ERL/ERLE/delay metrics are context, not gates. They are not comparable with the QEMU opcode-weight performance metric and must not be mixed into it.

## 2. Impacts by finding

| # | Finding (source) | Harness gap | Proposed change | Class |
|---|---|---|---|---|
| 1 | Caller contract: 4-arg `hs_process`, `ns_process(...,1,...)` with 160-sample slices at 32/48 kHz, stack-built `aec_frame`, 10 ms multiples, 9-word `drc_eq_set_config` (RE doc §4, §6) | `check_abi.sh` verifies symbol names only; unit tests call the library in the shapes we chose | **Caller-shape conformance stage**: call every entry point exactly as the vendor `libimp` and OpenIMP do, in-place and out-of-place, at 8/16/32/48 kHz; include a NULL `far` case for `aec_process`; run under ASan/UBSan and QEMU XBurstR2 | proposed |
| 2 | The 2.1.0 `libimp` resolves **27** `audio_process_*` names (incl. `lpf_*` x3, `drc_eq_*` x5); `check_abi.sh` requires 19; OpenIMP resolves 11, probes `dlsym("audio_process_drc_create")`, caps NS/AGC at 16 kHz (RE doc §4) | v2 "additive exports" promise is untested | **dlsym-surface test**: extend `check_abi.sh` to the 27 names (a dropped `lpf`/`drc_eq` export would silently break T32/T33 features), plus the 11-symbol OpenIMP set and the neo probe resolve against the built `.so`; adding a v2 export must not remove or re-type a v1 name (compare an exported-symbol/signature manifest in CI) | proposed |
| 3 | `webrtc_profile.ini` keys documented by the vendor are not all parsed (defect 22; vendor `AEC Tuning Guide`) | AEC harness drives keys we already parse | **Profile-conformance test**: one INI per documented key/value; expect either a measurable effect or an explicit "unsupported" result (no silent fall-through). Fixing defect 22 is a prerequisite for the suppression-level rows | proposed |
| 4 | `rad`'s audio ring carries audio after the enabled effects; no raw tap (`related_raptor_hal_nn_api.md` §4) | Metrics score speech quality; downstream event models (glass break, smoke, cry) are not considered | Add an **event-preservation row**: clips of impulsive events through NS/AGC, report energy and onset retention vs oracle | report-only |
| 5 | Shared CPU/NPU with detection (`related_raptor_hal_nn_api.md` §2-§3; OGX is serialized, non-preemptible, 37-400 ms) | Performance is per module opcode weight, no chain view | Report **chain cost per 10 ms tick** (HPF+AEC+NS+AGC+HS) and, once an NPU-hosted candidate exists, **worst-case wait behind a video run** against the frame period (10 ms DSP, 40 ms MERT-class) | report-only now, gate decision later |
| 6 | Learned NS / audio model would run in the OGX form (uint8 activations, Conv-style ops, no GRU/state) (`related_raptor_hal_nn_api.md` §2) | A float-gated model is not the shipped algorithm | If a learned candidate appears: a **quantised-path equivalence gate** (the shipped 8-bit engine output vs the float reference on the same clips), the existing quality rules unchanged, fresh held-out data | proposed (v2 only) |
| 7 | VOXA reports ERL, ERLE, delay, delay stability (vendor guide) | Harness reports ERLE (M2, capped 36 dB), not delay-estimate error | Report **delay-estimate error and stability** from the AEC's own estimator on the synthetic harness (known injected delay) | report-only |
| 8 | Far-end can come from a `speaker` ring with idle/low-level periods (`rad_main.c`) | Defect 16 showed the harness's digitally silent far end hid a real failure | Keep the round-2 rule (-55 dBFS loopback floor, real-level noise) as the default for every new AEC stream; add start/stop gaps typical of a ring that closes when idle | proposed |

| 9 | Audio classifiers on the processed stream (BirdNET-class, glass break, cry): they hear the output of our chain (`related_raptor_hal_nn_api.md` §4) | Quality metrics are speech-centred; band-limited, tonal, low-level, high-rate content is unscored | **Classifier-preservation row**: tonal/transient clips at 16, 32 and 48 kHz through NS/AGC/HPF, report band-wise energy retention and onset timing vs oracle; include the 32/48 kHz single-band 160-sample slicing the vendor `libimp` uses, and the OpenIMP "NS/AGC bypassed above 16 kHz" behaviour | report-only |

## 3. Risks and cautions
- **Metric mixing.** Do not put vendor CPU/RAM or VOXA metrics into the same table as gate rows without a "context" label.
- **Chain rows.** The known red rows (babble 2, "Echo" 20/40/180 ms) are chain interactions with no AEC running. Run the caller-shape stage with the real call order (AEC → NS → AGC → HPF → HS) to see whether the true call pattern changes them before anyone tunes for them.
- **Tuning on the wrong split.** Rows 4, 6 and 7 must be developed on development data only; they create no licence to touch a spent split.
- **Unchecked on 2.1.0:** `drc_eq_set_config` is 9 words in older T32/T33 builds against 8 declared here; it was not re-read on the 2.1.0 `libimp`, the newest T32/T33 build.
- **One-sided evidence.** The 2.1.0 `libimp` was read for T32Pro/T33 only; invariants for the `libimp` that Thingino ships are not re-checked (RE doc open items).

## 4. Suggested order
1. Fix defect 22 (the `profile_path` question is settled, §4.6 item 23) and add the NULL-`far` guard (small, testable), then add rows 1-3 (they test the contract we already promise).
2. Add report-only rows 4, 5, 7 to the gate summary without pass rules.
3. Pre-register rows 6 and 8 together with the first v2 or learned-audio candidate, before scoring it.
