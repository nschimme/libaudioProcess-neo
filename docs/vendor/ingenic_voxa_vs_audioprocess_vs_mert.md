# Ingenic audio stacks at a glance: VOXA vs libaudioProcess vs MERT

Short summary kept from the maintainer's working note (originally an untracked file in the repo root). Tags: **[SDK docs]** confirmed
in the Tassadar 2.1.0 documentation (see `tassadar_2.1.0_audio_analysis.md`); **[binary, unverified here]** came from inspecting
binaries in an earlier step that this document set could not re-check; **[unverified]** second-hand.

## libvoxa.so (new in SDK 2.1.0, T32Pro/T33)
- Ingenic's own audio DSP, not WebRTC. **[SDK docs]** ("independent audio algorithm solution"). Float code with about 3500 MXU2 SIMD
  ops, so XBurst1 MXU2 parts only (no T21/T23) **[binary, unverified here]**; the SDK docs only say "multiple chip platforms".
- A pair: `libvoxa.so` (algorithm core, 368,896 B = 360 KiB in the 2.1.0 glibc build, checked with `ls`; libc/libm only **[binary, unverified here]**) plus `libaudio.so` (IMP glue:
  `IMP_AI_VOXA_*` / `IMP_AO_VOXA_*`, profile loader, tuning server on :9000, PCM dumps **[SDK docs]**).
- `libimp` has four weak hooks (`imp_voxa_provider_attach` and three dump/tuning ones, not the VOXA API itself): VOXA turns on only if the app loads `libaudio.so`, otherwise `libimp` still `dlopen`s `libaudioProcess` **[verified in the 2.1.0 `libimp`, 2026-12-09]**. The SDK docs say only that `libimp` need not be replaced "when the VOXA integration
  interfaces remain compatible".
- 3 pipelines: Duplex (AEC), Record, Playback. Modules: HPF, HDR, FPN, AEC, ANR, AGC, PNR, VAD, DRC, EQ, HS **[SDK docs]**.
- 8/16 kHz mono s16, 10 ms steps; AEC delay auto/fixed/external, metrics (ERL/ERLE/delay); config in `voxa_profile.bin` plus a PC
  tuning tool **[SDK docs]**.

## libaudioProcess.so (the old one, "Audio1.0" / "WebRTC 1.0")
- WebRTC legacy audio processing plus the Ingenic howling suppressor, configured by `webrtc_profile.ini` **[SDK docs]**.
- Byte-identical to SDK 2.0.0, so no updates **[not determinable: no 2.0.0 copy to compare]**; the SDK selection guide says it "will gradually exit
  maintenance" with no new features or platforms.
- Vendor rule: never run WebRTC (1.0) and VOXA on the same path **[SDK docs]**.

## MERT (separate algorithm package, 0.2.0-gamma, 2026-11-04)
- Neural AEC + noise reduction on the TNPU (Uranus runtime), **40 ms frames** (640 samples at 16 kHz, 320 at 8 kHz) **[SDK docs]**.
- Not wired into `libimp`: the application feeds mic and far-end PCM itself **[SDK docs]**.
- 0.2.0 ships **no model** (`model_zoo/PRJ007` is empty, the customer supplies one) **[SDK docs, verified in the package]**; the older
  v0.0.1 drop had about 380 KiB `.mgk` models **[unverified]**. With no model it is AGC only (`model_path` NULL = AEC/NR bypass) **[SDK docs]**.

## TL;DR
VOXA is the practical AEC/NS upgrade on T32/T33 (standard IMP calls, no model, MXU2 required). MERT is a heavier TNPU experiment,
still gamma. Neither is a drop-in for the v1 `audio_process_*` ABI this repository implements.
