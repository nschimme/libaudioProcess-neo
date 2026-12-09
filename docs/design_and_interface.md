# libaudioProcess-neo: current design and interface

State of branch `modernize-ns-remove-webrtc-4574710230108096695`, checked against `src/` on 2026-12-09. **This is the entry point for the contract
and the as-built design.** It owns the interface and status facts; it links to the documents that own everything else (see `README.md`
for the ownership table). Where this page and a record document disagree about the *current* state, this page is right and the record
document is out of date.

## 1. What it is

A clean-room C11 replacement for Ingenic's `libaudioProcess.so`. The vendor library wraps WebRTC (NS, AGC, AEC) plus an Ingenic howling
suppressor and is loaded by the vendor `libimp.so` (and by OpenIMP) with `dlopen`/`dlsym`. This library exports the same symbols, so an
unmodified `libimp` keeps working, and replaces the WebRTC code module by module.

Maintainer's goal: better audio on all cameras. Phase 1 is everything that helps **inside the old (v1) ABI**; phase 2 is a versioned,
additive v2 interface that OpenIMP can detect with `dlsym` (the vendor `libimp` never sees it). ABI-imposed limits (for example 32/48 kHz fed as
single-band 160-sample slices) are noted, not worked around, in v1. The forward proposal is `architecture_v2.md`.

Build: `make` (cross `mipsel-linux-`, `-Os`, LTO, `--gc-sections`, version script `src/libaudioProcess.map`, SONAME `libaudioProcess.so`,
links libm and libpthread); also `libaudioProcess.a`. `make abi-check` runs `scripts/check_abi.sh`. `make test` builds `tests/unit_tests.c` (15 tests).

## 2. Exported interface (v1)

31 symbols are exported and everything else is local (`src/libaudioProcess.map`). Three different counts appear in the documents and mean
different things:

| Count | Meaning |
|---|---|
| **31** | exported by this library |
| **27** | `audio_process_*` names the Tassadar 2.1.0 `libimp` references (aec 3, agc 5, ns 5, hpf 3, hs 3, lpf 3, drc_eq 5) |
| **19** | the names older `libimp` builds resolve with `dlsym` and that `scripts/check_abi.sh` requires (aec, agc, ns, hpf, hs x create/process/free, plus `agc_set_config`, `agc_get_config`, `ns_set_config`, `ns_get_config`). A missing name is fatal for that feature in `libimp`. OpenIMP resolves a subset of 11. |

Header: `src/audio_process.h`. Frame layouts are frozen by the vendor caller. Evidence for every row is in `caller_side_reverse_engineering.md`.

| Group | Entry points | Contract (v1) |
|---|---|---|
| **AEC** | `aec_create(rate, profile_path)`; `aec_process(h, &frame)` → 0/-1; `aec_free(h)` | `struct aec_frame { const int16_t *far; int16_t *near; int reserved; int num_bytes; }`, built on the caller's stack; processes `num_bytes / (rate/100*2)` whole 10 ms frames **in place** in `near`; a tail shorter than 10 ms is left unprocessed. `profile_path` is the **full path of the INI file** (`libimp` builds `<dir>/webrtc_profile.ini`, default `/etc/webrtc_profile.ini`; §4.6 item 23). Block length 64 (rate ≤ 16 kHz) or 128 (above); known callers use 8/16/32/48 kHz. `far` is not NULL-checked (§4.6 item 25). |
| **NS** | `ns_create()`; `ns_set_config(h, rate, policy)` → 0/-1; `ns_get_config()` (void no-op); `ns_process(h, in_bands, num_bands, out_bands)`; `ns_free(h)` | `float` samples scaled as int16. **No length argument**: each call consumes one block of band 0, **80 samples at 8 kHz, 160 at 16 kHz and above**. `num_bands` is the literal 1 in every caller found. `set_config`: rates 8/16/32/48 kHz only, policy 0-3, result exactly 0 or -1 (bad rate fails before anything changes; bad policy fails after the re-initialisation). In place is supported. Output is saturated to the int16 range by the library (the caller truncates without a clamp). Delay 96 samples at 16 kHz, 48 at 8 kHz. |
| **AGC** | `agc_create()`; `agc_set_config(h, min, max, mode, rate, WebRtcAgcConfig)` → 0/-1; `agc_get_config(h, out)`; `agc_process(h, in, num_bands, samples, out, in_mic_level, *out_mic_level, echo, *saturation)`; `agc_free(h)` | `WebRtcAgcConfig { int16 targetLevelDbfs; int16 compressionGaindB; uint8 limiterEnable; }`, target clamped 0-31, gain 0-90. `int16`, any call size (output independent of how the stream is cut), lag 0. A same-rate `set_config` on a running stream only retargets; a new rate restarts. **`mode` is stored and not used** (oracle values: 0 Unchanged, 1 AdaptiveAnalog, 2 AdaptiveDigital, 3 FixedDigital; default 2): §4.6 item 24. |
| **HPF** | `hpf_create(state_x, state_y, init_x, init_y, count_x, count_y)`; `hpf_process(state, data, n)`; `hpf_free()` | State buffers are caller-owned; a 28-byte float biquad is overlaid on the 32-byte allocation and designed on the first `process`. 2nd-order Butterworth, 300 Hz. OpenIMP tells neo from the vendor library by this (float-biquad state). |
| **LPF** (T32/T33) | `lpf_create(state, rate, cutoff)`; `lpf_process(state, data, n)`; `lpf_free()` | First-order IIR, `int16 state[2] = {prev, alpha Q8}`. Caller contract not yet read. |
| **HS** | `hs_create(rate, frame_size)`; `hs_process(h, data, arg2, arg3)`; `hs_free(h)` | Two call shapes, chosen by pointer equality: vendor `(h, buf, buf, num_bytes)` (four arguments) and the original `(h, data, num_samples)`. Any length is accepted. Not wired on T31. |
| **DRC+EQ** (T32/T33) | `drc_eq_create(rate, ch)`, `drc_eq_set_config(...)`, `drc_eq_enable(h, drc, eq)`, `drc_eq_process(h, in, out)`, `drc_eq_free` | `float` planes, always `rate/100` samples, no length argument. **Open ABI question:** the vendor calls `set_config` with nine words, this library declares eight (§4.6/§4.7); off by default on every camera. |
| **DRC** (T31, T41) | `drc_create/set_config/process/free` | `int16` in place. Reachable from `libimp` on T31; contract not read. |

Call pattern at the vendor caller: one record thread, per 10 ms tick, serially **AEC → NS → AGC → HPF → HS**, in place. Application defaults that
matter for evaluation (Raptor `rad`: `hpf_enabled` false, NS off with level 1 when enabled, AGC off with target 10 dBFS and gain 0; AEC enabled by the application): every
effect is off by default (the code defaults in `rad_main.c`; note that the commented examples in Raptor's `raptor.conf` template show `true`, see `field_observations.md` §6).

## 3. Module designs and status

| Module | File | As-built design | Status |
|---|---|---|---|
| NS | `src/ns.c` | Low-delay filterbank (window L + 3L/5, hop L; 128/256-point real FFT), MCRA noise tracker with frame-type fall target and slow rise for strong bins, decision-directed Wiener gain blended by an OM-LSA presence probability, policy floors equal to the oracle attenuation (6.8/12.8/18.8/23 dB), saturating output. FFT tables are constant data (`fft_tables.h`, `scripts/gen_fft_tables.py`). | **v1 NS = G3 (`5f54018`)**, B3 deviation accepted (gate §9f); round 3 negative (gate §3f); classical NS is near its ceiling. |
| AGC | `src/agc.c` | Fixed-point streaming peak-envelope follower, gain recomputed per ~1 ms sub-block with a linear ramp, peak target `32767·10^(-target/20)`, optional limiter. | Evaluated, test half spent (arch doc §4.8); `mode` ignored (item 24). |
| AEC | `src/aec.c` | Partitioned-block frequency-domain filter, 32 partitions: two-path (foreground/background) adaptation without a hard double-talk freeze, output guard, filter-independent delay estimate (8 bands, hysteresis), matched-frame far/near coherence suppressor, gate release for low-level loopback, step boost after an echo-path collapse. Profile parsed by `src/config.c` (`[Set_Far_Frame]`, `[Set_Near_Frame]`, `[AEC]`). | **Not a release candidate.** Round 2 closed with the H4 near-speech guard as a named deviation; weak echo removal at 32/48 kHz is a known report-only gap. A new candidate needs fresh held-out data. Source-header comments (16 partitions, DTD) are older than the code. |
| HS | `src/howling.c` | Ingenic-style howling suppressor: FFT-window candidates, persistence tracking, notches. | Tail and 8 kHz defects fixed (§4.6 items 1-2). |
| HPF, LPF, DRC | `hpf.c lpf.c drc.c biquad.c` | Small biquad / IIR / compressor blocks. | Bit-exact against the oracle (arch doc §4.5). |
| EQ, DRC+EQ | `eq.c drc_eq.c` | Refactors of the oracle code. | Output-equivalent (§4.5). |
| FFT | `src/fft.c` | Dedicated radix-4/split-radix real FFT replacing `fft4g.c`; constant tables. | Done. |

## 4. Repository layout and verification
- `src/` library; `tests/unit_tests.c` (16 tests, from `test_ns_leading_silence`; 15 at the time of the AEC round; host, ASan/UBSan, and `qemu-mipsel -cpu XBurstR2` in CI); `tests/process_wav.c`, `tests/bench_and_test.c`.
- `scripts/`: evaluation drivers and harnesses (`ns_driver.c`, `aec_driver.c`, `aec_harness.py`, `score_holdout*.py`, `make_h6.py`, `fetch_holdout.py`, `check_abi.sh`, and the field replay `field_replay_driver.c`, `field_replay_report.py`, `field_replay_xval.py`, report-only).
- `tools/gate/`: the release gate (`run_gate.sh`, `summarize.py`, `known_issues.json`, footprint and QEMU performance tools).
- `.github/workflows/ci.yml`: `gate-fast`, `gate-aec-real`, `gate-ns-real` against the PR's base ref (moving baseline; gate metrics only, the oracle is a report row), plus a manual `holdout` job.
- Oracle for "improves on what ships": `475278e` (Thingino pins it), not `main`. Metric: full-length Zimtohrli, delay-compensated; ViSQOL, DNSMOS, AECMOS report-only unless the gate names them.

## 5. Evaluation data status (owner: `quality_gate_proposal.md`; summary here)

| Set | Use | Status |
|---|---|---|
| NS: D1 (development), D2 (living-noise, worn) | development | open (D2 worn) |
| NS: TCD-VoIP test half (FG, ML), H1, H2, H5 | held-out | **spent** (NS test half 2026-11-09; H1/H2/H5 scored once for G3, 2026-12-03) |
| NS: **H6** (self-mix EARS + ESC-50, 600 pairs, 48 kHz), **H7** (DNS4 ICASSP 2022 blind, 859 clips) | held-out | **sealed, unspent**: for the next NS candidate |
| AGC: test half | held-out | **spent** (2026-11-10) |
| AEC: TCD test half | held-out | **spent** (scored once) |
| AEC: H3, H4 | **development** (gate §3i amendment 4; gates A13/A14) | open for tuning |
| AEC: H8 (ICASSP 2021 blind, 16 kHz), H9 (ICASSP 2023 blind, 48 kHz) | held-out | **spent** (variant 4 `ac085b4`, 2026-12-04); a new AEC candidate needs fresh sets |

## 6. Rules that bind further work
- **Clean-room:** read only the *caller* side of vendor `libimp.so`; never the algorithms inside the vendor `libaudioProcess.so`. No vendor binaries or reverse-engineering scripts in the repo without asking.
- Pass rules are written before scoring; tune on development data only; spent splits stay spent.
- Every defect found goes into arch doc §4.6 (never renumber its items). Footprint and performance are gated against the baseline (MIPS/QEMU XBurstR2, howvec weights).

## 7. Where to go next
`product_requirements.md` (what users and the maintainer asked for, decisions D1/D2), `architecture_v2.md` (forward proposal), `resources.md` (external projects and datasets), `field_observations.md` and `field_corpus.md` (measurements on real cameras and the plan to replay them), `test_harness_impact.md` (harness and metric consequences), `related_raptor_hal_nn_api.md` (shared NPU,
classifier taps), `vendor/` (Tassadar 2.1.0: VOXA, MERT).
