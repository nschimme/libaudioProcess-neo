# Shared NPU and the audio path: raptor-hal NN API, OGX, `rai`, and what they mean for libaudioProcess

**Owner of:** external context about neural-network inference on the cameras (who owns the accelerator, what the runner can and cannot do) and the audio
consequences. Summary of external threads as of 2026-12-09; **nothing here is implemented in this repository**. Sources read: `gtxaspec/raptor-hal` issue 30 (closed
2026-12-05), `themactep/thingino-firmware#2367` (open), `../thingino-ai` docs at `da70680` (OGX), `../raptor/rad/rad_main.c`. Not read: raptor-hal #31/#32, raptor #128/#129
themselves, `thingino-ai#105`.

## 1. Decided state

- **One NN runtime, inside Raptor.** `libraptor_hal_nn` (raptor-hal #31): tensor API `nn_load / nn_inputs / nn_outputs / nn_run / nn_free`, backends behind a vtable, post-processing (YOLO decode from #26),
  **no IMP dependency**. Other streamers get detection by linking it; there is no `nnvd` and no second socket protocol (#2367 thread, 2026-12-06).
- **Daemon `rai`** (raptor #128/#129, in review): `rvd` publishes sub-stream NV12 frames on an `nn` ring only while a reader holds it; `rai` reads it, runs the model, answers `ivs-status` / `ivs-detections`
  in `rvd`'s JSON shape. **Video only so far**; audio (PCM from `rad`'s ring, mel front end, small CNNs: smoke alarm, glass break, cry, keyword spotting) is planned but unassigned.
- **Models:** ONNX compiled offline to a package (graph, int8 weights, blob per target, manifest); the camera never parses ONNX. Proposed op set: Conv (1x1, 3x3, strided, depthwise), Add, Concat, Upsample, MaxPool,
  SiLU, ReLU, ReLU6, Sigmoid; **no attention, LSTM/GRU or dynamic shapes**.
- **Backends:** `ojzdl` (open CPU SIMD: MXU2 on T31, MXU3 on T41) first; `onna` (T41 NNA); OGX (below); vendor runtimes (Uranus, venus, libjzdl) as fallbacks. T32/T33 (TNPU/Uranus) are mentioned only as "Uranus backend (#21)".
- **Measured (Wyze v4, T41NQ):** yoloxt on onna about 130 ms per run in `rai`; RSS `rvd` 4.7 MB + `rai` 15.9 MB against 18.2 MB with detection inside `rvd`; about 13.5-17.5 MB available with the full stack.
  NN/NNA code must run on CPU0; `rai` owns that and re-pins `isp_fw_process` after an `rvd` restart (`hal_nn_isp_check`, #25).

## 2. The runner: OGX (`../thingino-ai`)
OGX is the open model format, converter and `nn_*` runtime (`tools/ogx/nn.h`); one `.ogx` runs byte-identically on the T41 NNA (`nna`), the T31 MXU2 (`mxu2`) and portable C (`cpu`). Facts that bind any audio model:

| OGX fact | Consequence |
|---|---|
| `nn_load/run/free` are serialized by one mutex **across all models**; inferences never overlap; scheduling and fairness are the caller's | A video `nn_run` blocks an audio `nn_run` for its whole duration. Measured: T41 yoloxn 37.5 ms per frame (57 ms alone, **95 ms median beside live `rvd`, p95 123, worst 400 ms**); T31 yoloxn 96-135 ms, yolov9-t about 281 ms. |
| One engine per process, chosen once; the NNA is one device | Audio and video models share one engine, hence one process. |
| The `nna` engine pins the calling thread to CPU0 for each run | CPU0 also carries ISP work; an audio inference adds CPU0 pressure. |
| Ops: Conv (incl. depthwise/grouped), BN folded, SiLU/ReLU/ReLU6/Sigmoid fused after Conv, Add, Concat (axis 1), Slice, MaxPool, AvgPool, nearest x2 Resize. **Refused by name:** LSTM/GRU, attention, Gather, dynamic shapes; Pad/Reshape/Transpose "not yet" | A convolutional audio model is expressible; a GRU-based NS (RNNoise-like) is not; most sequence layouts need Reshape/Transpose. |
| uint8 activations with per-class zero points, int8 symmetric per-channel weights, float only in the head conv; gated for detection recall | Audio regression (gain masks) at 8-bit is untested; quality is unproven. |
| One input tensor (rank 3/4, NHWC); "audio front-ends and state tensors" are listed as **not in this version** | A streaming model needs state tensors; the first audio model would be a stateless window classifier. |
| T31 has no NPU: MXU2 on the calling CPU | Learned audio competes with the DSP chain and the encoder for the same cores. |

## 3. The NPU is shared by audio and video (maintainer's constraint, 2026-12-09)
Any audio model and any video model run on the same accelerator (T41 NNA; T32/T33 TNPU through the `tnpu` driver); on T31 the "accelerator" is the CPU.

| Topic | Audio | Video | What follows |
|---|---|---|---|
| Deadline | Hard, periodic: 10 ms (DSP chain), 40 ms (MERT 0.2.0), 480/640-sample frames (vendor CryDet). A missed frame is an audible glitch. | Soft: 2-25 fps; one run 23-130 ms. | Inference is non-preemptible; a 60-125 ms video run (400 ms outlier) exceeds a 40 ms frame. |
| Priority | Real-time lanes must not queue behind video. | Best effort, droppable. | The scheduler needs a per-model **priority and latency budget**, not only a rate. |
| Memory | Small models plus per-stream state; AEC also needs the far-end. | Large; all loaded models share NNA ORAM / reserved model memory (T41) or the TNPU CMA pool (T32/T33). | Budget in the manifest; 64 MB boards cannot hold both. |
| Runtime libraries | MERT and CryDet carry their own Uranus. | Vendor video packages carry their own Uranus. | The vendor ships a **shared `uranus/` set (T32, T32Pro, T33)** for processes that load audio and video algorithms together (`algo/uranus/README.txt`); versions are strictly coupled (Uranus 0.0.6-0.0.9, `tnpu.ko` 0x010216 vs 0x02011x). One process owning the accelerator is the vendor's own advice. |

Design rule that follows: **frame-synchronous audio (NS, AEC, AGC) stays on the CPU** unless an audio priority lane with a measured worst-case wait exists; **event models (cry, smoke, bird classifiers) use a droppable lane** with latency of hundreds of ms.
Vendor evidence that audio models on the NPU already ship: CryDet (16 kHz, frames 480/640, 1.2 MB model) sits beside the video algorithms, and MERT 0.2.0 loads `.mgk` models through the same Uranus runtime (FASTAI `@resv` loads from reserved memory).

## 4. Where audio is tapped, and what that does to classifiers
`rad` captures PCM through the HAL and calls `audio_enable_ns/hpf/agc/aec` itself (`rad_main.c`); the effects run inside `libimp`'s record thread before the frame is returned.
`rad` then publishes **encoded** audio to the SHM ring `audio` (pcmu, pcma, **l16 = raw 16-bit PCM**, aac, opus) and to optional `audio2`/`audio3` rings fed from the same PCM; far-end audio comes from a separate `speaker` ring. So:
- **Every `rad` ring, L16 included, carries audio after whichever effects are enabled** (NS/AGC/HPF are ours under both vendor `libimp` and OpenIMP; AEC is ours only under the vendor `libimp`, OpenIMP runs its own AECM). **There is no raw pre-effects tap.**
- Raptor leaves HPF, NS and AGC off by default (`hpf_enabled` default false), so on a default camera the ring is close to raw; once a user enables them it is not.
- A raw tap is a change in `rad`, `libimp` or OpenIMP; **this library cannot publish a ring itself**: it runs inside the record thread and only transforms the buffer it is given.

**General audio classifiers (BirdNET-class, wideband bird or event models).** They read these rings, so they hear our processed output. Requirements, stated generically (model details are not checked here):
- **Sample rate:** wideband models want 32-48 kHz. Only an **L16 ring at the capture rate** gives that (`pcmu/pcma` are 8 kHz lossy, AAC/Opus lossy). `audio2`/`audio3` can be L16 beside the main codec.
- **Effect on content:** HPF (300 Hz) is harmless for birds. **NS** attenuates stationary and noise-like energy by up to 6.8-23 dB and can remove short tonal or impulsive calls; **AGC** shifts levels over time. Above 16 kHz the behaviour differs by `libimp` (the vendor feeds NS/AGC single-band 160-sample slices at 32/48 kHz; OpenIMP bypasses them above 16 kHz) and is the least-tested part of our chain.
- **Preferred tap:** before NS/AGC (raw L16, native rate); a second raw ring is cleaner than asking one stream to serve speech and classifiers.
- **Compute:** such models run per window, not per frame, and are heavier than a person detector: they belong in the droppable event lane, competing with video on the NPU (or with the encoder on T31).
- **OGX fit:** unverified; EfficientNet-style blocks need squeeze-and-excite (global pooling, elementwise multiply), which the OGX op list does not show (only AveragePool).

## 5. Consequences for this library
- **v1 is independent of all of this.** Nothing here changes the ABI or the gate.
- **A learned NS** (tiny int8 GRU on the filterbank band energies, the earlier spike: RNNoise-class, +0.27 D1 at 11x cycles) cannot be hosted by the NN API as specified (no GRU, no state tensors). Keep any such model private to the library on the CPU until the op set, state tensors and an audio priority lane exist; then it needs a quantised-path equivalence gate (`test_harness_impact.md` row 6).
- **Requests to the Raptor/OGX side** (to raise, none made yet): a raw pre-effects audio tap; a latency budget and priority field in the manifest; a way to split or preempt a video run; state tensors and Reshape/Transpose; an audio-model package example with golden vectors.
- **Open questions:** does `rai` get an audio lane or a separate process; is the T32/T33 TNPU in scope for raptor-hal; what are the audio hop and latency expectations; read raptor #128/#129, raptor-hal #31/#32 and `thingino-ai#105` for budget and op coverage.


## 6. SoC hardware facts with vendor citations (owner of this kind of fact)

**Owner of:** codec front end, microphone paths, accelerators and RAM as the Ingenic documents state them, with where each was read. Source archive: `../ingenic-docs/text/` (mirror of the vendor PDFs; the PDF page, not the mirror, is the stable reference).
Evidence tags: **[vendor read]** quote read on the page by the author of this section; **[lead]** summarised by a model, not yet read on the page; **[not found]** searched, nothing found. Written 2026-12-10. Chips other than T31 are still to be done.

### 6.1 T31 analog microphone path (verified 2026-12-10)
Path: microphone -> external DC-blocking capacitor (with the codec input resistance this is an RC high-pass) -> `MICP`/`MICN` -> microphone PGA (boost) -> ALC-controlled PGA -> 24-bit ADC -> AIC/I2S -> PCM over DMA to the CPU. A programmable microphone bias supplies the external microphone.

| Fact | Value | Source |
|---|---|---|
| ADC channels, input | one ADC channel, differential `MICP`/`MICN`; single-ended connection also shown | [vendor read] `<T31/Datasheets/Lumissil_T31N_DS_v1.6.pdf>` p. 35 (mirror `Lumissil_T31N_DS_v1.6.md`, "3.3.1 Microphone input"; document version 1.6, whose history says revision 1.5 changed this section to one ADC) |
| ADC resolution | 24 bit, 92 dB SNR | [vendor read] same datasheet, feature list (mirror line 380) |
| Microphone PGA (boost) | four gains: 0, 20, 30, 40 dB | [vendor read] same datasheet p. 36. **The datasheet contradicts itself, in the N, X, ZL and ZX v1.6 editions alike:** p. 35 says "0 dB to 20 dB", p. 36 lists four steps up to 40 dB. The four-step statement matches the diagram, but the diagram was probably drawn from this same datasheet, so it does not settle the question. **Resolved as far as the archive allows (2026-12-10): the boost is most likely 0 or 20 dB, and the "four gains" sentence is boilerplate.** Evidence: the T21 programming manual (same Ingenic inner-codec family) has a single `Micgain` bit in the MIC module register, "1: 20 dB, 0: 0 dB" (`<T21/SDK/T21_PM_20180802.pdf>`, PDF page 149, mirror `T21_PM_20180802.min.md` line 5455), although the T21 datasheet carries the same four-gain sentence; the T32, T33 and T41 electrical tables list the boost as 0-20 dB; the T31 camera's driver has a `mic_gain` parameter (value 1 on the Wyze Cam v3, i.e. 20 dB if it is that bit). There is no T31 programming manual in the archive, so this is **inferred, not read for T31**. Your diagram's 30 and 40 dB steps are therefore probably not real |
| ALC | built in, measures signal magnitude against a threshold and adjusts the "ALC controlled PGA" | [vendor read] same datasheet "3.3.2 ALC", p. 36 |
| ALC-controlled PGA range | -18 dB to +28.5 dB, step 1.5 dB (32 steps) | [vendor read] same, p. 36 |
| Microphone bias | programmable, 0.8 x to 0.975 x `CODEC_AVDD`, step 0.025 x `CODEC_AVDD` | [vendor read] same, "3.3.4 Microphone bias" |
| External high-pass | the DC-blocking capacitor and the input resistance form a high-pass. Datasheet example: 45 kOhm and 0.1 uF give **35.4 Hz** at 20 dB gain | [vendor read] same, p. 35. This is the board designer's choice; it is far below the 300 Hz of our HPF (item 26) and does not replace it |
| DMIC | `DMIC_CLK`, `DMIC_DAT0`, `DMIC_DAT1` pins exist (digital microphones, pin-muxed with MSC0/GMAC/SSI/I2S) | [vendor read] same, pin table (mirror lines 1255-1269) |
| ALC on by default | the codec's input ALC is **enabled by default**; kernel module parameter `alc_mode=0` disables it and the input gain is then set by hand | [vendor read] `<T31/SDK/T31 Audio API Reference.202204.pdf>` (mirror `.min.md`, section "1.3 Audio Driver", PDF pages 10-11) |
| Amic + Dmic together | supported but off by default; needs both set in the kernel; `dmic_amic_sync=1` fixes the time offset between them | [vendor read] same, section 1.3, PDF pages 10-11 |

**Read from the Wyze Cam v3 (T31, `.39`, 2026-12-10, read-only):** `/sys/module/audio/parameters/` has `alc_mode` = **1** (the hardware ALC is on, confirming the documented default), `agc_mode` = 1, `agc_noise` = 0, `mic_gain` = 1, `codec_type` = 0, `sign_mode` = 1. The T31 documents do not describe `agc_mode`, `agc_noise` or `mic_gain`; the T21 programming manual's codec AGC has a "normal" and a "limiter" mode (`reg_agc_mode`, PDF page 155) which `agc_mode` may select [lead].

### 6.2 Gain controls in the IMP audio API (T31)
| Call | Documented behaviour | Source |
|---|---|---|
| `IMP_AI_SetAlcGain(dev, chn, aiPgaGain)` | range 0-7 "corresponding to -13.5 dB, +28.5 dB, step size 6 dB" (7 steps of 6 dB span 42 dB, so -13.5 to +28.5 is consistent); applies after ALC is enabled | [vendor read] Audio API Reference 2022-04, section 2.3.26 (PDF page 40-41) |
| `IMP_AI_SetGain(dev, chn, aiGain)` | range 0-31, "-18 dB to 28.5 dB, step 1.5 dB"; used when ALC is off; both channels share the value; a value below 0 sets 0, **a value above 31 sets 10** (as written) | [vendor read] same, section 2.3.24 (PDF pages 39-40) |
| `IMP_AI_SetVol` / `IMP_AO_SetVol` / `IMP_AO_SetGain` | volume and gain calls on the input and output sides | [vendor read] same, contents list; semantics not yet read |
| `IMP_DMIC_SetVol` / `SetGain` | separate DMIC interface | [vendor read] contents list only |

**Consequences for this library (recorded 2026-12-10, nothing measured):**
- **A hardware ALC is on by default in the T31 audio driver** (`alc_mode`). It does **not** change the host comparison of our AGC with the oracle (items 24, 28): both get the same recorded input. It does affect (a) whether the field corpus represents cameras that run with ALC off, (b) possible pumping when the codec's ALC and our AGC both adapt, (c) the absolute levels read in `field_observations.md` sections 11-18, which depend on `alc_mode` and the gain index on that camera.
- **Raptor exposes two separate knobs**: `rad` has `set-gain` (stored as `[audio] gain`) and `set-alc-gain` (stored as `[audio] alc_gain`) (`../raptor/rad/rad_main.c` lines 358-380). So `"gain":25` in `rad status` is the `SetGain` index (0-31), meaning -18 + 25 x 1.5 = +19.5 dB **when ALC is off**; the documentation does not say what `SetGain` does while ALC is on. OpenIMP also implements `IMP_AI_SetAlcGain` (`../openimp/src/t31/openimp_t31_audio.c:1142`). On the Noorio T110 (not a T31, see 6.6) the audio kernel module has **no `alc_mode` parameter**, so the T31 ALC statement does not transfer to it; the T31 consequences above apply to T31 cameras such as the Wyze Cam v3, whose `alc_mode` has not been read.
- The analog high-pass sits before the codec; R3 and D3 concern the digital chain only and are unaffected.
- **Vendor HPF note:** the vendor says the AEC includes an HPF and that `IMP_AI_EnableHpf` is unnecessary when AEC is enabled; see §4.6 item 29 (checked against the open-source oracle only: its AEC does not high-pass; the vendor HPF is in `libimp`).

### 6.3 T31 CPU, memory and audio-API limits (verified 2026-12-10)
| Fact | Value | Source |
|---|---|---|
| CPU | XBurst-1 core with FPU (single and double precision), 9-stage pipeline, **1.4 GHz** operating frequency; 32 KB I-cache, 32 KB D-cache, 128 KB unified L2 | [vendor read] `<T31/Datasheets/Lumissil_T31N_DS_v1.6.pdf>` (mirror lines 208-284, feature list). The gate's 1392 MHz for %CPU figures is within 1.0-1.4 GHz/1.5 GHz ranges of several chips and is not tied to a part here |
| RAM | **512 Mbit (64 MB) DDR2 integrated on chip** (T31N) | [vendor read] same, mirror lines 226 and 401. Other T31 variants (T31X, T31ZL, T31ZX) not yet compared |
| MXU2 SIMD | **[not found]** in the T31N datasheet (searched `MXU`, `SIMD`); the MXU2 claim in section 1 and in `architecture_v2.md` section 2 comes from the OGX threads, not from an Ingenic document | searched `T31N_DS_v1.6` only; XBurst programming manuals in `../ingenic-docs/text/XBurst/` not yet searched |
| IMP audio sample rates | `IMPAudioSampleRate`: 8000, 16000, 24000, 32000, 44100, 48000, 96000 Hz. This confirms the 8-96 kHz enumeration cited in `modern_replacement_architecture.md` (section 1, capture-rate note); that the library's AEC only handles 8/16 kHz stays a property of the code, not of this list | [vendor read] `<T31/SDK/T31 Audio API Reference.202204.pdf>` section 2.8.1 (PDF pages 110-111) |
| DMIC sample rates | a separate enum `IMPDmicSampleRate` exists; values not yet read | [lead] contents list, section 2.9.1 |
| HPF in the vendor API | `IMP_AI_EnableHpf` / `SetHpfCoFrequency` / `DisableHpf` exist; the vendor note says **"Echo cancellation includes HPF function, and if echo cancellation is enabled, HPF is unnecessary"**. Depends on `libaudioProcess.so` and the configuration file `webrtc_profile.ini` | [vendor read] same, section 2.3.18 (PDF pages 34-35). Relevant to the order AEC then HPF in v1 and to item 26 |

### 6.4 T41NQ (verified 2026-12-10; the Wyze v4 class of camera)
Source for every row: [vendor read] `<T41/Datasheets/T41NQ_ds_v1.6.pdf>`, document version 1.6 (mirror `T41NQ_ds_v1.6.min.md`); page numbers are PDF pages.
| Fact | Value | Where |
|---|---|---|
| CPU | XBurst2, **dual core**, 1.0-1.4 GHz, dual-issue, SMT; MIPS32 R5 plus "Ingenic SIMD512 ISA"; 32 KB L1 D + 32 KB L1 I, 128 KB L2; FPU and SIMD engine ("FSE") | features 2.1, PDF page 12. The name "MXU3" used in the OGX threads **does not appear**; the datasheet says SIMD512 |
| Coprocessor | 700 MHz RISC-V (RV32IM) MCU | features 2.2, page 12 |
| AI engine | **1.2 TOPS int8, 4.8 TOPS int4**; the name "NNA" is not used in this datasheet | features 2.3, page 12 |
| RAM | **1 Gbit (128 MB) DDR3/DDR3L KGD in the package** | introduction and pin section (mirror lines 355, 527). The 13.5-17.5 MB "free with the full stack" in section 1 is a measured figure from the threads, not from this datasheet |
| Analog microphone | codec with 24-bit ADC, 90 dB SNR; inputs `MICPL`/`MICNL`; programmable input and output analog gains | page 14 and pin table (mirror line 1152) |
| Microphone boost PGA | **0-20 dB** (electrical table), 8-44 kOhm input resistance | page 35, table "Microphone Gain Boost PGA", and text "Microphone PGA has a gain range from 0 dB to 20 dB" (page 36). **Differs from T31N p. 36, which lists 0/20/30/40 dB**; the two chips are not interchangeable here |
| ALC | same function as T31: ALC-controlled PGA -18 dB to +28.5 dB, step 1.5 dB | page 35-36 |
| Microphone bias | 0.8 to 0.975 x AVDD, step 0.025 x AVDD, up to 3 mA | page 35-36 |
| Codec sample rates | 8, 12, 16, 24, 32, 44.1, 48 and 96 kHz | page 14 |
| DMIC | 1, 2, 3 or 4 digital microphone channels; **8, 16 or 48 kHz** DMIC sampling; SNR 90 dB | page 14 (section 2.10 Audio System) |
| Other T41 variants | T41A, T41L, T41LQ, T41N datasheets exist in the same folder; not compared | |
**Consequence:** the T31 numbers must not be copied to T41. Per-chip rows for the remaining chips follow the same pattern.

### 6.5 Other chips: datasheet-level facts (verified 2026-12-10; page numbers are PDF pages)
Folder: `../ingenic-docs/text/<chip>/Datasheets/`. Rows are [vendor read] of the quoted line unless the first column names a product brief or version note (tag **[brief]**, secondary). Ranges and variants differ within a family; the document named is the one read.
| Chip (document) | CPU | SIMD / NPU | RAM | Codec |
|---|---|---|---|---|
| T10 (`T10_DS_20160614`) | XBurst-1, 1 GHz | **MXU2.0 (SIMD128)**, p. 5 | 512 Mbit DDR2 | 24-bit DAC 93 dB; ALC listed |
| T21 (`T21_DS_20180807`) | XBurst-1, 800 MHz, p. 6 | no SIMD/MXU named | not read | 24-bit ADC 92 dB, ALC -18..+28.5 dB, rates 8-96 kHz |
| T30 (`T30 Smart Video ... Data Sheet.20180416`) | XBurst-1, 1 GHz | **MXU2.0 (SIMD128)**, p. 5 | 512 or 1024 Mbit DDR2 | ALC listed |
| T32NQ (`T32NQ_DS_v1.3`) | XBurst-1, 1.2 GHz, p. 12 | SIMD128; **TNPU 1 Tops int8** | 1 Gbit DDR3/DDR3L SIP | 24-bit DAC and ADC 90 dB; ALC; 1-4 channel DMIC; rates 8-96 kHz; boost PGA 0-20 dB |
| T33ZN (`T33ZN_ds_v0.5`) | XBurst-1, 1.0 GHz, p. 11 | SIMD128; **0.5 Tops int8 at 1 GHz** | 1 Gbit DDR3/DDR3L SIP | 24-bit ADC/DAC 90 dB; ALC; boost PGA 0-20 dB, ALC PGA -18..+28.5 dB, driver -39..+6 dB |
| T40N (`Lumissil_T40N_DS`) | **XBurst2 dual core, up to 1.0 GHz**, p. 8 | SIMD512 (32 x 512-bit registers); "typical performance: 8 TOPS" (precision not stated) | 1 Gbit DDR2 in package | 24-bit ADC 92 dB, DAC 93 dB; ALC; 1-4 channel DMIC |
| C100 (`C100_DS`) | XBurst-1, 1.2 GHz, p. 8 | not stated | not read | 24-bit ADC 92 dB, DAC 93 dB; ALC; 1-2 channel DMIC |
| T31L [version note] | 1 GHz shipping frequency | **no SIMD128** (T31N, T31X, T31ZL, T31ZX, T31A have it) | 512 Mbit DDR2 | per `T31/HDK/T31 Chip Version Description .201911_CN` (Chinese, table row "SIMD128 指令集"); columns read in the version note's table "2 版本差异"; the T31L datasheet itself is not in the archive. The same note says T31N ships at "1.5 GHz", the T31N datasheet says 1.4 GHz (recorded, not resolved) |
| T23 [brief] | XBurst-1 1.2-1.4 GHz | SIMD not mentioned in the brief | 512 Mbit DDR2 | "integrated audio codec" (`T23/Product Briefs/T23_PB_EN`). **No T23 datasheet exists in the archive** |
| T20 [brief] (`T20/Product Brief/T20_PB`) | XBurst, up to 1.0 GHz | **MXU2.0 (SIMD128)** | 64 MB or 128 MB DDR2 | integrated audio codec (details not read). No T20 datasheet in the archive |
| A1 [brief] (`A1/Product Briefs/A1_PB_EN`, `A1_CALF_PB_v1.0`) | **XBurst2 1.4 GHz dual core** | **SIMD512**; AI engine named, size not read | external DDR2/DDR3/DDR3L; CALF variant 4 Gbit DDR3L built in | codec details not read |
| T32Pro (`T32ProA/VL/VN/VNP` datasheets v0.3-0.5, briefs) | XBurst1 up to 1.2 GHz (VL/VN single core, single issue) plus a RISC-V coprocessor ("Victory0") | SIMD128; **NPU 1 TOPS int8** | 512 Mbit to 2 Gbit by variant; external LPDDR3 on one | "audio codec" section 6.5 and DMIC timings 8.9 exist; numbers not read |
| T33 variants A, DL, L, LQ, N (v0.1-0.7 datasheets) | not read | **0.5 Tops int8** in every one; ZN row above is representative | not read | not read |
| T31X / ZX / ZL | | SIMD128 per the version note (ZL, ZX, X) | X and ZX 1 Gbit DDR2 per the version note | boost-PGA text identical to T31N (6.1) |
| T23 audio (SDK guides, not a datasheet) | | | | **internal codec, analog microphone only**: `<T23/SDK/IMP T23 BSP Development Guide V1.1.pdf>` PDF page 36; **ALC enabled by default, `alc_mode` module parameter**, `SetAlcGain` / `SetGain` as on T31: `<T23/SDK/IMP T23 SDK Development GuideV1.1.pdf>` (PDF page 22) |
| T40 audio API | | | | `IMP_AI_SetGain` and `IMP_AI_SetAlcGain` are in the T40 `imp_audio.h` reference (`T40/SDK/HTML/html_en/imp__audio_8h.md`); no `EnableAlc`/`DisableAlc` there (the T41 guide has them, 6.7) |
**Corrections this made (applied in place):** `architecture_v2.md` section 2 table filled; the claim that "T32/T33 MXU2 is to confirm" is now answered (SIMD128 per datasheet). A 24-bit ADC is stated for T21, T31, T32, T33, T40, T41 and C100 (the T10 and T30 rows were not checked for it), so "24-bit" in the T31 diagram is not T31-specific. The boost-PGA range differs by chip (T31N lists 0/20/30/40 dB; T32, T33 and T41 list 0-20 dB), so a gain-index mapping from one chip must not be reused on another.

### 6.6 Camera check: the Noorio T110 is T41-class, not T31 (read-only, 2026-12-10)
Read from the camera over SSH (`/proc/cpuinfo`, `uname`, `/sys/module`; nothing was changed): `system type: xburst2-based`, `machine: ingenic,marmot`, `cpu model: Ingenic XBurst@II`, **`ASEs implemented: mxuv3`**, kernel 4.4.94, loaded module `tx_isp_t41`, `/proc/device-tree` absent. The earlier docs called this camera a T31; that was wrong and has been corrected in `route_evaluation.md`, `field_corpus.md` and the handoff. Consequences:
- The valid test unit is **XBurst2 with MXU3** (the kernel's own name), consistent with the T41 datasheet's "SIMD512" (6.4). The exact part (T41 variant or T40) is not named by the kernel.
- The on-camera audio module has these parameters: `aic_enable`, `dmic_enable`, `dmic_gpio`, `excodec_addr`, `excodec_name`, `fragment_time`, `i2c_bus`, `internal_codec`, `mic_mono_channel`, `print_level`. **No `alc_mode`**, unlike the T31 driver described in the T31 Audio API Reference (6.2). The T41-class hardware ALC (6.4) is therefore driven some other way here; how is open.
- Measurements in `field_observations.md` sections 11-18 on this unit describe a T41-class codec path (T41NQ datasheet: boost PGA 0-20 dB, ALC PGA -18..+28.5 dB), **not** the T31 path of 6.1. Its fixed-rate claims (sensor-rate comb, hard cut below 50 Hz) are unaffected as measurements, but any reading of them as a T31 codec property must be re-read.
- `rad status` on the unit: `gain` 25, `ao_gain` 22, `sample_rate` 16000, effects all off, as in the earlier docs.

### 6.7 Gain and ALC API on T41 (read 2026-12-10)
[vendor read] `<T41/SDK/IMP T41 SDK Development GuideV1.0.pdf>`, PDF page 24 (function list) and page 40 (`IMP_AI_SetGain`): `IMP_AI_SetGain` takes 0-31 for -18 to +28.5 dB in 1.5 dB steps (same as T31); **`IMP_AI_EnableAlc` / `IMP_AI_DisableAlc`** ("enable/disable ALC function of internal codec") and `IMP_AI_SetAlcGain` / `GetAlcGain` ("ALC gain range") exist as runtime calls. On T41 the ALC is therefore switched by API call, not by a kernel module parameter as on T31 (6.2). The guide has no separate detail pages for the Enable/Disable calls. `rg` over `../raptor` and `../openimp` finds no call to `IMP_AI_EnableAlc`/`DisableAlc`, but `rad` reaches the codec through raptor-hal (`audio_set_alc_gain`), which is not in the local tree and was not searched, and the T110's `/lib/libimp.so` is the **vendor** `libimp`, not OpenIMP (it contains `_ai_record_thread`/`_ai_HPF_Filter`, which `../openimp` only mentions in its reverse-engineering notes `docs/re/libimp.so_hlil.txt` and never implements; `/usr/lib/libaudioProcess.so` exports `audio_process_drc_create`, so it is this library). That is the pairing the maintainer constraint protects. **Read from the camera 2026-12-10** (`/proc/jz/audio/audio_aic_info`, read-only; driver "V30-20201030a", record path at 16 kHz mono 16 bit): `left again` **25** (equals `rad`'s `gain` 25, so that value is the analog-gain index of `IMP_AI_SetGain`), `left dgain` 195 (digital gain, meaning not documented), `alc max gain` **7** and `alc min gain` **0** (the full `SetAlcGain` range 0-7, i.e. -13.5 to +28.5 dB per the T31 reference), not muted. So an ALC gain window is configured at full range. **Whether the ALC is actually switched on is still not shown** by this file; with it on, the codec's own level control would move the effective gain inside that window. The codec registers are not exposed (`/proc/jz/codecs/codec` only names the codec: "ingenic inner codec").
