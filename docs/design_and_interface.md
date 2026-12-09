# libaudioProcess-neo: current design and interface

State of the branch `modernize-ns-remove-webrtc-4574710230108096695` (written 2026-12-09, checked against `src/`).
This page is the entry point. It describes **what the library is and how it is called**; the evidence, measurements and
decision history live in the other documents and are linked, not repeated:

- `modern_replacement_architecture.md` — ABI contract §2.1, algorithm designs §3, defects §4.6, caller audit §4.7, per-module evaluation §4.5/§4.8/§4.9 (**§4.2-§4.4 are frozen, never edit**).
- `quality_gate_proposal.md` — the release gate (quality §3, footprint §3a, performance §3b), held-out sets §3e, AEC rules §3h/§3i, results §6.
- `caller_side_reverse_engineering.md` — how the vendor `libimp.so` and OpenIMP call this library (method and findings).
- `vendor/` — Ingenic SDK material (Tassadar 2.1.0: VOXA, MERT).

## 1. What it is

A clean-room C11 replacement for Ingenic's `libaudioProcess.so`. The vendor library wraps WebRTC (NS, AGC, AEC) plus an Ingenic
howling suppressor, and is loaded by the vendor `libimp.so` (and by OpenIMP) with `dlopen`/`dlsym`. This library exports the same
symbols so that **an unmodified `libimp` keeps working**, and replaces the WebRTC code module by module.

Goal (maintainer): better audio on all cameras. Phase 1 is everything that helps **inside the old (v1) ABI**; phase 2 is a
versioned, additive v2 interface (new exports that OpenIMP can detect with `dlsym`; the vendor `libimp` never sees them).
ABI-imposed limits (e.g. 32/48 kHz fed as single-band 160-sample slices) are noted, not worked around, in v1.

Build: `make` (cross `mipsel-linux-`, `-Os`, LTO, `--gc-sections`, version script `src/libaudioProcess.map`, SONAME
`libaudioProcess.so`, links libm and libpthread only); also `libaudioProcess.a`. `make abi-check` runs `scripts/check_abi.sh`.
`make test` builds `tests/unit_tests.c` (15 tests; host, ASan/UBSan, and `qemu-mipsel -cpu XBurstR2` in CI).

## 2. Exported interface (v1)

31 symbols are exported, everything else is local (`src/libaudioProcess.map`). `scripts/check_abi.sh` fails CI if any of the **19
names `libimp` resolves with `dlsym`** is missing (aec, agc, ns, hpf, hs × create/process/free, plus `agc_set_config`,
`agc_get_config`, `ns_set_config`, `ns_get_config`). A missing name is fatal for the whole feature in `libimp`.

Public header: `src/audio_process.h`. All frame layouts below are frozen by the vendor caller.

| Group | Entry points | Contract (v1) |
|---|---|---|
| **AEC** | `aec_create(rate, profile_path)` → handle; `aec_process(h, &frame)` → 0/-1; `aec_free(h)` | `struct aec_frame { const int16_t *far; int16_t *near; int reserved; int num_bytes; }`, built on the caller's stack. Processes `num_bytes / (rate/100*2)` whole 10 ms frames **in place** in `near`; `far` is dereferenced unconditionally. The 2.1.0 `libimp` was read and passes no NULL `far` at the AI/DMIC sites (guarded by branches), but the ground-truth brief records "null = skip" for the caller side, so a guard is still advisable (findings log in `README.md`). A tail shorter than 10 ms is left unprocessed. `profile_path` is passed straight to `fopen` in `config_load`; the architecture doc says `libimp` relays a *directory*. **Open question:** if a directory is passed, `fopen` succeeds, nothing is read and the profile is silently ignored (defaults). Verify what `libimp` passes (candidate defect 23). Block length 64 (rate <= 16 kHz) or 128 (above); the 24 kHz and 44.1 kHz rates in the source header are not exercised by any known caller (`libimp` uses 8/16/32/48 kHz). |
| **NS** | `ns_create()`; `ns_set_config(h, rate, policy)` → 0/-1; `ns_get_config()` (void, no-op); `ns_process(h, in_bands, num_bands, out_bands)`; `ns_free(h)` | `float` samples scaled as int16. **No length argument**: each call consumes exactly one block of band 0, **80 samples at 8 kHz, 160 at 16 kHz and above**. `num_bands` is the literal 1 from every known caller. `set_config`: rates 8/16/32/48 kHz only, policy 0-3, returns exactly 0 or -1 (a bad rate fails before anything changes; a bad policy fails after the state was re-initialised). In-place (in == out) is supported. Output is **not clamped** (the caller truncates to int16 without a clamp), so the library saturates to int16 range itself. Delay: 96 samples at 16 kHz, 48 at 8 kHz (same as the WebRTC NS). |
| **AGC** | `agc_create()`; `agc_set_config(h, min, max, mode, rate, WebRtcAgcConfig)` → 0/-1; `agc_get_config(h, out)`; `agc_process(h, in, num_bands, samples, out, in_mic_level, *out_mic_level, echo, *saturation)`; `agc_free(h)` | `WebRtcAgcConfig { int16 targetLevelDbfs; int16 compressionGaindB; uint8 limiterEnable; }`, target clamped 0-31, gain 0-90. `int16` in/out, any call size (output does not depend on how the stream is cut). `mode` is stored (default 2 = AdaptiveDigital, which is also `libimp`'s default) but **not used by the processing**; the vendor INI's `kFixedDigital` (3 in the WebRTC enum, from recollection of the open WebRTC source, not re-checked here) therefore has no distinct behaviour. The same-rate `set_config` on a running stream only retargets (ramp, no step); a new rate restarts. Lag 0. |
| **HPF** | `hpf_create(state_x, state_y, init_x, init_y, count_x, count_y)`; `hpf_process(state, data, n)` → int; `hpf_free()` | State buffers are **owned by the caller**; a 28-byte float biquad is overlaid onto the 32-byte allocation, designed on the first `process`. 2nd-order Butterworth, 300 Hz. OpenIMP's neo detection depends on this (float-biquad state, not coefficient pointer). |
| **LPF** (T32+) | `lpf_create(state, rate, cutoff)`; `lpf_process(state, data, n)`; `lpf_free()` | First-order IIR, `int16 state[2] = {prev, alpha Q8}`. Caller-side contract not yet read (see RE doc). |
| **HS** | `hs_create(rate, frame_size)`; `hs_process(h, data, arg2, arg3)`; `hs_free(h)` | Two call shapes accepted, chosen by pointer equality: vendor `(h, buf, buf, num_bytes)` (four arguments; 19/17 builds, see RE doc) and the original `(h, data, num_samples)`. Any length is accepted (state keeps a partial FFT window). Not wired on T31. |
| **DRC+EQ** (T32/T33) | `drc_eq_create(rate, ch)`, `drc_eq_set_config(...)`, `drc_eq_enable(h, drc, eq)`, `drc_eq_process(h, in, out)`, `drc_eq_free` | `float` planes, always `rate/100` samples, no length argument. **Open ABI defect:** the vendor calls `set_config` with nine register/stack words; this library declares eight. Off by default on every camera (§4.6/§4.7). |
| **DRC** (T31, T41) | `drc_create/set_config/process/free` | `int16` in place. Reachable from `libimp` on T31, the main Thingino SoC; contract not yet read. |

Call pattern seen at the vendor caller (§2.1, `caller_side_reverse_engineering.md`): one record thread, per 10 ms tick, serially
**AEC → NS → AGC → HPF → HS**; AEC and NS see the same buffer in place. Effects are off by default on every camera
(Raptor `rad` defaults, `rad_main.c`/`raptor.conf`: HPF off (`hpf_enabled` false), NS off (level 1 when enabled), AGC off (target 10 dBFS, gain 0); AEC enabled by the application).

## 3. Module designs (summary)

| Module | File | Design | Status |
|---|---|---|---|
| NS | `src/ns.c` | Low-delay filterbank (window = L + 3L/5, hop L; 128/256-point real FFT), MCRA-style noise tracker with frame-type fall target and slow rise for strong bins, decision-directed Wiener gain blended by an OM-LSA speech-presence probability, policy floors equal to the oracle attenuation (6.8/12.8/18.8/23 dB), saturating int16 output. FFT tables are constant data (`fft_tables.h`, generated by `scripts/gen_fft_tables.py`). | **v1 NS = G3 (5f54018).** Held-out H1/H2/H5 scored and spent; B3 deviation accepted (gate §9f); round 3 negative (§3f). Classical NS is near its ceiling; next is a v2 learned estimator. |
| AGC | `src/agc.c` | Fixed-point streaming peak-envelope follower, smoothed gain recomputed per ~1 ms sub-block with a linear ramp, peak target `32767·10^(-target/20)`, optional limiter. | Evaluated; test half spent (§4.8). |
| AEC | `src/aec.c` | Partitioned-block frequency-domain adaptive filter, **V8 (19f87dd) plus the defect-16 fix (fde2665) and variant 4 (ac085b4)**: two-path (foreground/background) filter without a hard double-talk test, output guard, filter-independent delay estimate (8 bands, hysteresis), matched-frame far/near coherence suppressor, gate release for low-level loopback, step boost after an echo-path collapse; INI keys of `webrtc_profile.ini` parsed by `src/config.c` (`[Set_Far_Frame]`, `[Set_Near_Frame]`, `[AEC]`). Scratch arrays live in the state (no big stacks). | **Not a release candidate.** Round 2 closed with a named deviation (H4 near-speech guard); weak echo removal at 32/48 kHz is a known report-only gap. Any new candidate needs fresh held-out data. Source header comments (16 partitions, DTD) are older than the code: `AEC_NUM_PARTITIONS` is 32. |
| HS | `src/howling.c` | Ingenic-style howling suppressor: FFT-window candidate detection, persistence tracking, notch filters. Tail and 8 kHz defects fixed (§4.6 items 1-2). | Fixed, tested. |
| HPF/LPF/DRC/EQ/DRC+EQ | `hpf.c lpf.c drc.c eq.c drc_eq.c biquad.c` | Small biquad/IIR/compressor blocks. HPF, LPF, DRC are bit-exact against the oracle; HS, DRC+EQ and NS are refactors (§4.5). | Done. |
| FFT | `src/fft.c` | Dedicated radix-4/split-radix real FFT replacing `fft4g.c`; tables are constant data (no load-time work, no `.bss`). | Done. |

## 4. Repository layout and verification

- `src/` library; `tests/unit_tests.c` (15 unit tests: speech transparency, silence, scale independence, in-place equality, reconvergence, int16 range, state reset, AEC divergence/no-echo loopback…), `tests/process_wav.c`, `tests/bench_and_test.c`.
- `scripts/` evaluation drivers and harnesses (`ns_driver.c`, `aec_driver.c`, `aec_harness.py`, `score_holdout*.py`, `make_h6.py`, `fetch_holdout.py`, `check_abi.sh`).
- `tools/gate/` the release gate (`run_gate.sh`, `summarize.py`, `known_issues.json`, footprint and QEMU performance tools).
- `.github/workflows/ci.yml`: `gate-fast`, `gate-aec-real`, `gate-ns-real` against the PR's base ref (moving baseline; gate metrics only, oracle is a report row), plus a manual `holdout` job.
- Oracle for "improves on what ships": `475278e` (Thingino pins it: WebRTC NS/AGC/AEC), **not** `main`.
- Metric: full-length Zimtohrli with each output advanced by its known delay; ViSQOL and DNSMOS/AECMOS are report-only unless the gate names them.

## 5. Rules that bind further work

- **Clean-room:** read only the *caller* side of vendor `libimp.so`; never the algorithms inside the vendor `libaudioProcess.so`. No vendor binaries or reverse-engineering scripts in the repo without asking.
- Pass rules are written before scoring; tune only on development data; spent held-out halves stay spent.
- Every defect found is logged in the architecture doc §4.6 and fixed.
- Footprint and performance are gated against `475278e` (MIPS/QEMU XBurstR2, howvec opcode weights).

## 6. Roadmap context

1. Finish v1 loose ends (B9, B10, CI scoring, on-device T31 run; AEC follow-up per `HANDOFF_next_session.md`).
2. v2 additive interface and an OpenIMP shim; a v2 hybrid NS is possible because "no slower than the oracle" is the speed target.
3. The vendor's next SDK (Tassadar 2.1.0, T32Pro/T33) ships **VOXA** as the new audio path and freezes `libaudioProcess.so`; see `vendor/tassadar_2.1.0_audio_analysis.md` for what that means for this library.
4. External context: the raptor-hal NN API proposal (issue #30) plans audio-event models fed from `rad`'s PCM ring and excludes GRU/LSTM; see `related_raptor_hal_nn_api.md` before choosing the v2 NS network form.
