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
