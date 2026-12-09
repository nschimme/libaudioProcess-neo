# How the vendor handles audio in the next SDK: Tassadar T33/T32Pro 2.1.0 (2026-11-20)

Source: the SDK drop `Tassadar-T33_T32Pro-2.1.0-20261120` (outside this repository). Method: **documentation, headers and tool
sources only**. Sections 1-5 use documentation only. Section 6a is a caller-side disassembly of the 2.1.0 `libimp.so` (the archive was unpacked into a scratchpad with a venv `py7zr`; nothing vendor is in this repository). Facts are
cited to the file they came from. Short quotations only; no SDK text is copied wholesale.

## 1. Summary

1. The vendor now ships **three audio solutions** and a selection guide (`Audio Processing Algorithm Selection Guide`, 2026-10-27):
   **VOXA** (new, recommended for "the vast majority of products"), **MERT** (AI AEC/NR on the TNPU, gamma), and **Audio1.0**
   (the WebRTC-based path that `libaudioProcess` implements, "generally not recommended, will gradually exit maintenance", no
   new features and no new platform adaptation).
2. VOXA is a **separate API surface**: `IMP_AI_VOXA_*` / `IMP_AO_VOXA_*` in `imp/imp_voxa.h`, `libaudio.so` + `libvoxa.so`,
   `voxa_profile.bin`. It is not reached through `audio_process_*` and so cannot be a drop-in for the v1 ABI.
3. VOXA and Audio1.0 **must not run on the same audio path**; WebRTC AEC/NS/AGC/HPF must be disabled before enabling VOXA.
4. Release notes (T33_T32Pro 2.1.0) list "Add the VOXA 1.0.0 audio algorithm" plus PC tools (delay tool, CLI tuning tool) and two
   VOXA PDFs. VOXA user guide V1.0.0 is dated 2026-09-10; the AEC Tuning Guide (the WebRTC INI) V1.0.0 is dated 2026-06-15.
5. For this repository: the old path stays the one used by T20-T31 and older/other SoCs and by Thingino builds on the WebRTC path,
   so the replacement keeps its value, but its upside is bounded by a vendor that has stopped evolving it (section 6).

## 2. VOXA (user guide V1.0.0, `VOXA Audio Algorithm User Guide.md`)

**Pipelines** (set before Enable; to change type/order/`with_vad` Disable, reconfigure, Enable):

| Pipeline | Input | Reference | Default `pipeline_order` | Default `active_order` |
|---|---|---|---|---|
| Duplex | AI or DMIC | AO playback | HPF → HDR → AEC → ANR → AGC → PNR → EQ → HS | HPF → AEC → ANR → AGC |
| Record | AI or DMIC | none | HPF → HDR → FPN → ANR → AGC → PNR → EQ → DRC → HS | HPF → ANR → AGC |
| Playback | AO data | none | HPF → ANR → AGC → EQ | HPF → ANR → AGC |

Modules: HPF, HDR (input-side analog-gain recommendation and limited digital pre-gain), FPN (fixed-pattern/narrowband noise),
AEC, ANR (noise reduction), AGC, PNR (periodic/harmonic noise), VAD (auxiliary path, does not modify PCM), DRC (Record only, off
by default), EQ, HS (howling suppression). Formats: **8 and 16 kHz, mono, s16, 10 ms processing granularity**; SDK frames are an integer
multiple of 10 ms. No 32/48 kHz.

**Interface (guide §3):**

- Configuration is a pipeline attribute (`IMPVoxaPipelineAttr`: `with_vad`, `output_chn_cnt`, `vi_chn_cnt`, ordered module lists) plus per-module
  structs `IMP_VOXA_*_ATTR` carried in a tagged union (`IMPVoxaDuplexModuleAttr { size, type, value.{aec,...} }`; get, modify, set).
- Per pipeline: `Set/Get…Pipeline`, `Enable/Disable…`, `Get/Set…ModuleAttr`, `Get…Metrics`; Duplex adds `GetDuplexVADResult`,
  `GetDuplexVIFrame`, `SetDuplexExternalDelay`; Record adds `GetRecordVADResult`. Global: `IMP_VOXA_SetProfileBinPath`
  (default `/system/etc/voxa_profile.bin`). Processed data is still read through the **existing AI/DMIC frame interfaces**; the
  application does not pass buffers through VOXA for Record/Duplex.
- Call sequence: init AI/AO → (profile path) → (pipeline) → (module attrs) → Enable → process → Disable.
- **Metrics** (`IMPVoxaMetrics`): for every pipeline `input_level_dbfs`, `output_level_dbfs`, `input_clipped`, `output_clipped`,
  `agc_gain_valid/db`, `frame_count`; Duplex only (`valid` = 1): `erl_db`, `erle_db`, `delay_ms`, `delay_stable`.
- **AEC attributes** (`voxa_profile_format.h`, `IMPVoxaAecAttr`): `delay_mode` AUTO/FIXED/EXTERNAL, `fixed_delay_ms`,
  `delay_headroom_ms`, `auto_initial_delay_ms`, `stable_delay_estimation_interval_ms`, `warm_start_delay_enabled`,
  `delay_search_min_ms/max_ms`, `startup_echo_suppression_level`, `filter_length_blocks`, `filter_convergence_speed`,
  `echo_suppression_level`, `double_talk_detection_sensitivity`, `nearend_protection_level`, `nearend_hold_ms`,
  `band_suppression_level[4]`. External delay 0-500 ms, once per complete audio frame.
- **VI** (voice-interaction output): an extra Duplex output equal to the final processed result (for KWS), not an independent
  algorithm path.
- **Debug path:** `impdbg --voxa_tuning_start 1` starts a tuning server on **TCP :9000**; PC tool `voxa_profile_tool_pc --connect
  IP:9000` edits module parameters live and shows metrics; `impdbg --voxa_dump_duplex N dir` writes `voxa_duplex_far.pcm`,
  `…near.pcm`, `…filter.pcm` (`record`: source/target; `playback`: source/target). `analyze_delay_samples.py` estimates the near/far
  delay from a 2 kHz test tone (`delay_test_2khz_fixed.pcm`; positive = near later than far).
- **Deployment:** `libaudio.so` and `libvoxa.so` should be replaced together; `libimp` need not be replaced "when the VOXA
  integration interfaces remain compatible"; `audio.ko` unchanged when the SDK audio interfaces are unchanged. Sample:
  `sample-Audio-Algo-voxa` (`--mode duplex|record|playback`, `--input amic|dmic`, `--sample-rate 8000|16000`, `--aec-aging`, `--vad`,
  `--vi`, `--metrics`, `--hdr`).

## 3. Selection guide: costs and trade-offs (T33, 16 kHz, basic 3A)

| Solution | Pipelines measured | CPU | Memory | Flash |
|---|---|---|---|---|
| VOXA | duplex AEC+ANR+AGC, playback ANR+AGC | 17.6 % | 852 KB | 461.9 KB |
| VOXA-lite | same | 16.2 % | 840 KB | 461.9 KB |
| MERT | duplex AI AEC+NR only | 18.0 % | 400 KB | 281.6 KB |
| Audio1.0 | duplex + playback | 16.0 % | 724 KB | 340.9 KB |

Vendor claims (the guide notes the columns were not measured in one session, ±0.2 points is no conclusion): VOXA stabilises AGC in about
1 s on weak input where Audio1.0 needs about 15 s; VOXA noise reduction is clearly stronger than Audio1.0; VOXA protects near-end speech
in double talk better and offers an echo-strength vs near-end-protection trade-off; MERT cancels heavy/complex echo more thoroughly
but can make speech "alternate between silence and loudness", needs listening checks, and has few parameters. Only VOXA has the
`output_for_vi` KWS output. Decision order in the guide: voice interaction needed → VOXA; else AI-capable chip and hard echo →
MERT (optionally MERT front end + VOXA back end); else VOXA; Audio1.0 only as a transition for existing products.

## 4. MERT 0.2.0-gamma (`algo/.../mert_0.2.0-gamma-20261104`, PRJ007/PRJ008/PRJ009)

- Libraries `libmert.{a,so}` (glibc and uclibc) plus separate Uranus runtime libs; TNPU driver 0x010216 (PRJ007/008) and 0x020115
  (PRJ009), Uranus core 0.0.7. **No model files are shipped** (`model_zoo/PRJ007/{glibc,uclibc}/` is empty; customers add 16 kHz or 8 kHz models);
  `model_path` NULL or `""` bypasses AEC/NR and leaves AGC only.
- Frame: **40 ms** (640 samples at 16 kHz, 320 at 8 kHz), mono s16.
- Two APIs: the legacy 0.1.x `mert_aec_create(rate, suppression_ratio, dir_bin, memsize)` / `mert_aec_process(h, mic, far, out, size)` /
  `free` / `suspend` / `resume` with `mert_aec_{eq,drc,agc}_set`; and the 0.2.x pipeline API (`mert_*_pipeline_*`, config with `frame_size`,
  `model_path` incl. FASTAI reserved-memory loading via `@resv`). The in-library AGC/EQ/DRC is conventional DSP; a 0.2.0 fix made
  the fixed-digital AGC integer fixed point (Q16 gain).
- Not integrated in `libimp`; the application feeds mic and far PCM.

### 4.1 NPU sharing between audio and video (vendor side)

- The vendor ships audio and video algorithms on the **same Uranus/TNPU stack**: video packages (ALG v0.0.5, 10 algorithms), the audio
  event algorithm **CryDet** (cry detection, 16 kHz, 480/640-sample frames) and MERT. `algo/uranus/README.txt`: audio and video each have
  their own inference library and memory; "when loading audio and video algorithms together, use this inference library", i.e. one shared
  runtime per process to avoid two copies in memory (sets for T32 0.0.7, T32Pro 0.0.9, T33 0.0.6; op lib 260804-260924).
- Version coupling is strict (Uranus, op lib, `tnpu.ko` 0x010216 vs 0x02011x are not interchangeable); the TNPU driver needs a CMA pool
  (`cma_pool_size`), so audio models also consume reserved memory. FASTAI loads a model from reserved memory (`model_path "@resv"`).
- Nothing in the docs read so far describes a scheduler or priorities between audio and video inference; MERT's 40 ms frame and the
  video detectors' tens of ms per run make that an application problem. See `../related_raptor_hal_nn_api.md` §3.

## 5. The vendor's own documentation of `webrtc_profile.ini` (`AEC Tuning Guide.md`, 2026-06-15)

Useful because it documents **the file this library parses**. Sections and keys: `[Set_Far_Frame] Frame_V` (≙ ao_vol),
`[Set_Near_Frame] Frame_V` (≙ ai_vol) and `delay_ms` (clamped at 0; example arithmetic subtracts fixed offsets: 10 − 4 − 8 = −2 → 0 at 16 kHz),
`[AEC]` keys `AEC_enable`, `enable_drift_compensation`, `set_suppression_level` (kLow/kModerate/kHigh/kMore/kMost, default
kModerate), `aec_mode` (user, dtd_debug, sup_debug, can_debug, dev_debug), `set_suppression_mode` (default 1), `set_far_pow_thd`
(800000.0), `set_safe_suppression_value` (1.3), `set_mu_min` (1e-6), `set_mu_decay` (0.9), `set_cor_thd1..4` (0.98, 0.95, 0.9, 0.8),
`enable_metrics`, `set_restrain_band_center/wide/factor`, `set_log_interval`, `enable_delay_logging`; then `[AGC]` (`AGC_enable`, `set_mode`
kFixedDigital default, target 4 dBFS, compression gain 15 dB, limiter on, analog limits 400-60000), `[HP]`, `[NS]` (`set_level` kHigh
default; kLow…kVeryHigh), `[VAD]`, the listening-mode `[NS_AI]`/`[AGC_AI]`/`[HP_AI]`, and the playback `[AGC_AO]`/`[HP_AO]` (cofrequency 400).

Consequences found while reading it:
- **Defect 22 (logged in the architecture doc §4.6, open):** `src/config.c` does not recognise the five `set_suppression_level` names.
- The AGC/NS/HP/VAD and the `_AI`/`_AO` sections are not parsed by this library; they are read elsewhere (`libimp`/the application
  decides how they map to `agc_set_config` / `ns_set_config`). Default AGC target here (4 dBFS, gain 15) differs from the Raptor `rad` defaults (target 10 dBFS, gain 0), which are the application's choice. [unverified which component consumes them]
- The guide's AGC `set_mode` default is `kFixedDigital`. In the WebRTC enum of the oracle (`475278e`, `gain_control.h`) that is 3, while `libimp`'s `agcMode` global starts at 2 (AdaptiveDigital). Which one the INI value reaches is [unverified] (no consumer of the `[AGC]` section was found in the library). `src/agc.c` stores `mode` and ignores it (architecture doc §4.6 item 24).

## 6. Implications for libaudioProcess-neo

| Question | Answer from this drop |
|---|---|
| Does the v1 ABI change in 2.1.0? | **No** in the 2.1.0 `libimp` (section 6a): 27 `audio_process_*` names, none new, call shapes unchanged. Whether `libaudioProcess.so` is byte-identical to 2.0.0 is not determinable (no 2.0.0 copy; 2.1.0 hashes recorded). |
| Does VOXA reach us? | No. It bypasses `audio_process_*` entirely. Co-existence is a `libimp`/application question: weak-link hook and `dlopen` fallback **verified in the 2.1.0 `libimp`** (section 6a). |
| Which cameras are affected? | VOXA needs the T32Pro/T33 SDK; the older SoCs (T20-T31 and so on) keep the WebRTC path, so this library's audience stays. |
| Do we need to match VOXA? | Only through a v2 interface. VOXA and MERT show the shape the vendor is converging on: **mono 8/16 kHz, 10 ms, pipelines with named modules, runtime metrics (ERL/ERLE/delay), external delay input, double-talk/near-end protection knobs, profile-driven**. A v2 export set for OpenIMP could mirror this (metrics and delay controls in particular), without being tied to `imp_voxa.h`. |
| Benchmarks for our gate | The vendor's resource table (17.6 % CPU, 852 KB for the full 3A VOXA at 16 kHz on T33) is a plausibility reference for the performance budget; the gate stays pinned to oracle `475278e`. VOXA's ERLE/delay metrics are **report-only** ideas for the AEC harness (pre-registered gate metrics are not to be replaced). |
| Clean-room | Everything here is public documentation and tool source. Reading VOXA/libaudio/libvoxa binaries is a separate decision and has not been taken. |

## 6a. Verified in the 2.1.0 `libimp` (caller-side read, 2026-12-09; the full record is `../caller_side_reverse_engineering.md` §6)

Scope: `libimp.so` (glibc and uclibc builds, one per libc, built from `isvp_t32p`, not stripped) disassembled; `libaudio.so` and
`libvoxa.so` only through `readelf` symbol/dynamic listings; `libaudioProcess.so` only hashed. Detail in
`../caller_side_reverse_engineering.md` §6.

- **Weak link: confirmed in effect, mechanism corrected.** `libimp` neither exports nor imports any `IMP_AI/AO_VOXA_*`; those 26
  functions live in `libaudio.so`, which needs `libvoxa.so`. `libimp` has **four WEAK undefined hooks** (`imp_voxa_provider_attach`,
  `imp_voxa_dump_enable`, `imp_voxa_dump_enable_pipeline`, `imp_voxa_tuning_control`) and exports 21 `imp_voxa_processor_*` functions
  forming an 80-byte ops table (`g_voxa_imp_ops`). `imp_voxa_processor_try_attach`, called from `IMP_AI/AO/DMIC_EnableChn`, does nothing if
  the provider hook is absent (app did not load `libaudio.so`) and otherwise hands the table over once. Its NEEDED list is only libpthread, libdl, libc.
- **Fallback: confirmed.** `libimp` still `dlopen`s `libaudioProcess.so` (RTLD_LAZY) from every `IMP_AI/AO/DMIC_Enable{Aec,Ns,Agc,Hpf,Hs,Lpf,DrcAndEq}`; nothing there checks for VOXA.
- **No ABI change for us:** exactly 27 `audio_process_*` names (aec 3, agc 5, ns 5, hpf 3, hs 3, lpf 3, drc_eq 5), identical in both builds, no new names. (`audio_process_drc_*` are not referenced by this build.) `IMP_AI/AO_EnableHpf` now resolves its own hpf triple (earlier builds showed no table).
- **Invariants hold in 2.1.0:** `ns_process(ns, in, 1, out)` at AI/AO/DMIC sites; `EnableNs` mode `sltiu 4` and rates 8/16/32/48 kHz, 80 samples at 8 kHz else 160; `aec_process(h, &frame)` with the frame `{far, mic, out=mic, count}` at `$sp+0x70`; `hs_process(h, buf, buf, n)` four args; `agc_process(h, in, 1, n, out, 127, &x, 0, &y)` (matches OpenIMP); `agc_set_config(h, 0, 0xff, *agcMode, rate, cfg{sh, sh, sb=1})`.
- **NULL `far` into `aec_process`: not seen.** The AEC path is entered only after a branch that skips it when no far/ref is enabled (read from branch structure, moderate confidence), so the crash risk in `src/aec.c` is latent, not observed.
- **Mutual exclusion is enforced in code, VOXA-side, silently.** `imp_voxa_processor_ai_enable_duplex` returns -1 if any of the per-device WebRTC enable words (set by `EnableAec`, `EnableAecRefFrame`, and several others) is nonzero; `_ai_record_thread` routes frames to the VOXA pointer when it is set, else runs the WebRTC chain. The reverse direction (WebRTC Enable refusing when VOXA is on) was not found. `imp_voxa.h` says only that VOXA is independent of Audio 1.0.
- **"`libaudioProcess.so` byte-identical to SDK 2.0.0": not determinable** (no 2.0.0 copy). 2.1.0 sizes: 413,960 B glibc, 408,428 B uclibc; sha256 glibc `1b809384…7578`, uclibc `9b1eee3d…2f2` (compare later).
- **`imp_voxa.h`** matches section 2 (26 functions, `IMPVoxaPipelineAttr`, `IMPVoxaMetrics`, tagged-union module attrs, `IMPVoxaViFrame { size, data, capacity_bytes, data_bytes, channel_count }`, `IMPVoxaVadResult { valid, probability }`, limits 16/16/4/256).

## 7. Not done / next

1. Done (section 6a). Still open: how `libaudio.so` uses the ops table (not read, clean-room), `libimp.a` static-link behaviour, and the SDK 2.0.0 `libaudioProcess.so` hash for the byte-identical claim.
2. Read `VOXA Audio Algorithm Parameter Tuning Guide` (PDF only; no markdown extraction available here) and `docs/Mert-PRJ007-测试报告-V0.2.1.docx`.
3. Read the HDK audio design application note (hardware side: analog gain, delay) for AEC delay budgeting.
4. Decide whether to compare VOXA vs neo on a T33 (needs hardware and an MXU2 part).
