# Related work: generic NN API in raptor-hal (issue #30) and what it means for the audio path

Source: `gtxaspec/raptor-hal` issue 30, "Proposal: one generic NN API (ONNX in, T31 + T41, video + audio)", opened 2026-12-05 by
Small6oy, closed the same day after the direction was settled in the comments. Follow-ups named there (not read for this page):
`themactep/thingino-firmware#2367` (RSS budget, acceptance criteria), `Small6oy/thingino-ai#105` (open ONNX to T41 path), raptor-hal #21, #22, #25, #26.
Status of this page: summary of the issue thread as of 2026-12-09 (sections 4b updates it with `thingino-firmware#2367` and the Raptor source); **nothing here is implemented in this repository**.

## 1. What was decided

- **API:** `libraptor_hal_nn` in raptor-hal, its own library and header beside the video/audio HAL libraries, **no IMP dependency**:
  `nn_load / nn_inputs / nn_outputs / nn_run / nn_free`, backends behind a vtable, post-processing (YOLO decode from #26, later softmax/top-k) in the same library, host-tested.
- **Models:** ONNX compiled **offline** on a PC to a model package (graph, int8 weights, one blob per target, manifest). The camera never parses ONNX. Operation set stated in the proposal: Conv (1x1, 3x3, strided), Add, Concat, Upsample, MaxPool, SiLU, ReLU, ReLU6, Sigmoid; **no attention, LSTM/GRU or dynamic shapes**; int8 per-channel weights.
- **Backends:** step 1 wraps `ojzdl` (open CPU SIMD runtime, MXU2 on T31, MXU3 on T41); then `onna` (T41 NNA, #25), an "OGX" backend (thingino-ai #105), vendor runtimes (Uranus, venus, libjzdl) as fallbacks.
- **Hosting:** the NN service is a **first-class Raptor daemon next to `rmd`** (not a streamer-neutral daemon). `rvd` adds a low-res raw frame ring on the existing SHM ring code; the daemon reads it as `rsd`/`rmr` read theirs, **reads PCM from `rad`'s audio ring "later"**, uses the usual control socket and config, and publishes events like `rmd`. RSS budget applies; off by default on 64 MB boards.
- **Audio plan (step 5 of the proposal):** PCM from `rad` → fixed-point mel front end → a first small CNN (smoke alarm; also glass break, baby cry, keyword spotting) → events on the same path as detections.
- **Hardware limits recorded:** T31 has no NN hardware (CPU/MXU2, about 104 ms for a person detector); T41 has an NNA that does convolution MACs only. T32/T33 (TNPU/Uranus, the SoCs of the Tassadar SDK) are not covered by the proposal beyond "Uranus runtime backend (#21, T41)".

## 2. Where it touches libaudioProcess-neo

| Point | Consequence |
|---|---|
| **PCM tap point** | A downstream NN consumer reads `rad`'s ring, which carries PCM **after** `libimp` runs AEC/NS/AGC/HPF (section 4b), so audio-event models see our processing. Event detection (smoke alarm, glass break) generally wants *unprocessed* or lightly processed audio (NS/AGC change levels and can remove impulsive events: our NS notes impulsive bursts are the thing a causal tracker suppresses, architecture doc §3.2/§6 round 3). Raised as a requirement (raw tap) for the Raptor maintainers. |
| **Our v2 NS idea vs the NN op set** | The v2 plan (spike noted in the evaluation record: RNNoise-class model, +0.27 D1 at 11x cycles) was a hybrid NS with a tiny int8 GRU on the filterbank band energies (RNNoise-like). The proposed NN API explicitly **excludes GRU/LSTM** and targets Conv-style models. Options: keep the NS network private inside this library (no dependency on the NN API); express it as a Conv/TCN model if the op set is ever used; or ask for GRU in the op set. Do **not** assume the NN API will host it. |
| **Compute budget** | An NN daemon plus detection shares the same MIPS cores. Our gate pins NS to "no slower than oracle `475278e`"; any learned NS is a second consumer of the same budget, and the issue's measured figures (T31 about 104 ms per person-detector run, daemon about 10 MB RSS) show the camera is already tight, especially on 64 MB boards. |
| **No AEC reference in the plan** | The audio ring plan carries mic PCM; an echo-cancelling NN (like MERT, which needs mic + far-end) would also need the far-end/playback stream, which is not in the proposal. |
| **Shared accelerator** | Audio and video models must share one NPU; see section 4 (deadlines, priority lane, memory, one process owns the runtime). |
| **Vendor alternative** | On T32Pro/T33 the vendor's own NN audio path is **MERT on the TNPU** (docs/vendor/tassadar_2.1.0_audio_analysis.md §4): 40 ms frames, customer-supplied models, not integrated in `libimp`. The raptor-hal proposal's "Uranus runtime" backend is the natural place a MERT-like model could be hosted open-source. |
| **Interface style** | Same pattern as our planned v2 ABI: additive, no IMP dependency, probed by the consumer (`dlsym` in OpenIMP, a vtable here). Worth aligning naming/versioning if the NS ever exposes a tensor-style v2 entry point. |

## 3. Open questions to settle before relying on this

1. ~~Which stage does `rad` publish?~~ Answered in 4b: after the `libimp` effects; raw capture is not offered.
2. Will the audio model path get GRU/LSTM, or stay convolutional (TCN/CNN on mel)?
3. Does the daemon's audio scheduling run at 10 ms hops or at mel-window rate (affects latency of any future learned NS hosted there)?
4. Is the T32/T33 TNPU path in scope for raptor-hal, or only T31/T41?
5. Read `thingino-firmware#2367` and `thingino-ai#105` (not read here) for the RSS budget numbers and the ONNX converter's actual op coverage.

## 4. The NPU is one shared resource for audio and video (maintainer's point, 2026-12-09)

Any audio model (learned NS, MERT-style AEC, event detectors such as cry or smoke) and any video model run on the **same
accelerator** (T41 NNA; T32/T33 TNPU through the `tnpu` driver; on T31 there is none, so the same MXU2 CPU that runs the camera and
this library). Design consequences:

| Topic | Audio | Video | Conflict and what to do |
|---|---|---|---|
| Deadline | Hard and periodic: 10 ms (VOXA/our v1), 40 ms (MERT 0.2.0), 480/640-sample frames (vendor CryDet). A missed frame is an audible glitch. | Soft: detector runs 2-25 fps; one run 23-100 ms (issue figures: T41 onna 23 ms, OGX 61 ms, T31 ~104 ms; 95 ms median measured beside live rvd). | Inference is **not preemptible** and runs one at a time in the proposal. A 60-100 ms video run exceeds a 40 ms MERT frame, so audio would starve unless the scheduler slices or reserves slots. |
| Priority | Real-time: must not queue behind video. | Best effort, droppable. | Scheduler needs per-model **priority and a latency budget**, not only per-model rate (the proposal lists "rate and priority"; the budget is the missing part). Video frames get dropped first. |
| Memory | Small models, but audio needs its own state per stream and the far-end reference for AEC. | Detectors are large; all loaded models share NNA ORAM / reserved model memory (T41) or the TNPU CMA pool (T32/T33, `cma_pool_size`). | A resident audio model reduces room for video; 64 MB boards cannot hold both. Budget in the manifest. |
| Runtime libs | MERT links its own Uranus build; vendor CryDet ships as an algorithm package. | Vendor video packages carry their own Uranus. | The vendor ships a **shared `uranus/` set (tnpu_t32, t32pro, t33) for processes that load audio and video algorithms together** "so two runtimes do not each take memory" (SDK `algo/uranus/README.txt`, `algo/README.md` §3). Mixed versions are called incompatible (Uranus 0.0.6-0.0.9, tnpu driver 0x010216 vs 0x02011x). One process owning the NPU is the vendor's own recommendation. |
| Ownership | A process owning the accelerator must not be rvd (crash, CPU0/ISP pinning) per the issue; but real-time audio also should not wait behind it. | | The agreed single NN daemon is a good owner **if** it reads rad's PCM and exposes a priority lane; an audio-only model that runs inside `rad` on the CPU avoids the contention entirely. |
| T31 (no NPU) | Learned audio competes with detection **on the CPU**; our DSP chain (NS/AGC/AEC) is on the same cores. | | Gate stays: no slower than the oracle for v1. A learned model must be priced against the shared CPU budget, not alone. |

Vendor evidence that audio models on the NPU are already shipping: the SDK `algo` README lists **CryDet** (audio cry detection, 16 kHz,
frame 480/640, v0.0.17 / PRJ009 v0.0.7, 1.2 MB model) next to the video algorithms, and MERT 0.2.0 loads `.mgk` models through the
same Uranus runtime, with an option to load from reserved memory (FASTAI `@resv`) for fast start.

Questions this raises for our work:
1. Do we ever put a model on the NPU? Candidate: v2 learned NS / MERT-class AEC. If yes it needs a priority lane and a frame budget; if no, keep audio on the CPU and let the NPU serve video and event models.
2. Which process runs it: `rad` (private, CPU), the shared NN daemon (priority lane), or the vendor library in the application (MERT)?
3. Need a latency number: worst-case wait of an audio inference behind one video inference (about 60-100 ms measured by the issue's author on T41).
4. Event-model input (CryDet, smoke) should come from audio **before** our NS/AGC where possible (section 2).

## 4a. OGX (thingino-ai): the runner the NN API will wrap (read 2026-12-09, `../thingino-ai` at `da70680`, docs only)

OGX = converter (`tools/onnx2ogx`), `.ogx` format and runtime with the `nn_*` C API (`tools/ogx/nn.h`). One blob runs byte-identically on
the T41 NNA (engine `nna`), the T31 MXU2 (`mxu2`) and portable C (`cpu`); `libraptor_hal_nn` (raptor-hal #31) is the same shape and
`docs/ogx-nn-api.md` there maps one onto the other. Facts that bind an audio model:

| OGX fact (source doc) | Effect on audio |
|---|---|
| Inferences **never overlap**: `nn_load/run/free` are serialized by one internal mutex **across all models**; "scheduling, rates and fairness are the caller's" (ogx-nn-api) | A video `nn_run` blocks an audio `nn_run` for its full duration. Measured: yoloxn T41 `nn_run` 37.5 ms frame / 57 ms alone / **95 ms median, p95 123, worst 400 ms beside live rvd**; T31 yoloxn 96-135 ms, yolov9-t 281 ms (ogx-results). A 40 ms MERT-class or 10 ms DSP frame cannot be served on that queue. |
| **One engine per process**, chosen once; NNA is one device (ogx-nn-api) | Audio and video models share one engine, hence one process (consistent with the vendor's shared Uranus advice). A separate audio process would need its own device access, which the NNA does not offer. |
| `nna` engine pins the calling thread to CPU0 for each run (NN instructions fault elsewhere) | CPU0 is also where ISP work is pinned (issue #30 thread); an audio inference on T41 adds CPU0 pressure even when the NNA part is short. |
| **Op set:** Conv (1x1/3x3/strided/depthwise/grouped), BN folded, SiLU/ReLU/ReLU6/Sigmoid fused after Conv, Add, Concat (axis 1), Slice, MaxPool, AvgPool, nearest x2 Resize. **Refused by name:** LSTM/GRU, attention, Gather, dynamic shapes; Pad/Reshape/Transpose "not yet" (ogx-format) | A convolutional audio model (CNN or TCN on mel/spectrogram, 2D convs with 1xk kernels) is expressible; a GRU-based NS (RNNoise-like) is not. Reshape/Transpose are needed for most sequence layouts, so even a TCN needs those executor ops. |
| uint8 activations with per-class zero points, int8 symmetric per-channel weights, QSUM/LUT activations; float only in the head conv (DFL) | Audio regression (gain masks, waveform) at 8-bit is untested; NS gains need dynamic range the converter has only been gated for detection recall. Treat quality as unproven. |
| Single input tensor, HWC RGB u8 or NHWC, rank 3 or 4; "audio front-ends and state tensors" listed under **Not in this version** | A streaming model needs state tensors (or whole-window re-evaluation); the mel front end is the caller's. The first audio model would be a stateless window classifier (cry, smoke, glass break), which fits. |
| T31: no NPU, MXU2 on the calling CPU (about 96 ms for yoloxn at `--target t31`, 6-bit PTQ) | Learned audio on T31 consumes the same cores as the DSP chain and encoder; budget it against the oracle gate. |

Consequences for the shared-NPU requirement:
1. **A real-time audio lane does not exist yet.** The runner is non-preemptible and serialized, so audio needs one of: (a) event-class models only (latency in hundreds of ms, droppable), on the shared engine; (b) a priority queue in the future scheduler that runs the next audio window ahead of pending video frames, with a worst-case wait of one video inference (about 60-125 ms, 400 ms outlier seen); (c) keep frame-synchronous audio (NS, AEC) off the NPU, on the CPU.
2. Frame-synchronous processing (v1 chain, VOXA-class, MERT 40 ms) belongs in (c) unless (b) is built and measured. Event detection (CryDet-class) fits (a) now.
3. Ask the OGX/raptor-hal side for: a per-model latency budget and priority field in the manifest, a way to preempt or split a video run (tile or layer boundaries), state tensors, Reshape/Transpose, and an audio-model package example with golden vectors.
4. Cheap to do on our side: give our learned-NS spike a deliberately OGX-compatible form (Conv/depthwise TCN, uint8-friendly, no GRU) only if a CPU-only design misses its budget; otherwise stay private.

## 4b. Where the plan stands after thingino-firmware#2367 and the Raptor source (read 2026-12-09)

- **Status of the daemon.** `thingino-firmware#2367` (still open) proposed a streamer-neutral `nnvd`; on 2026-12-06 the thread settled on **reading 2: one NN runtime, in Raptor**. The shared boundary is `libraptor_hal_nn` (raptor-hal #31: tensor API, backends, YOLO decode, no IMP); other streamers link the library, there is no `nnvd` and no second socket protocol. The daemon is **`rai`** (gtxaspec/raptor #129, in review): it reads an `nn` frame ring that `rvd` publishes only while a reader holds it (#128), runs the model, and answers `ivs-status` / `ivs-detections` in rvd's JSON shape. Open question there: whether `rmd`/`rod` poll `rai` or `rvd`.
- **Measured on a Wyze v4 (T41NQ):** yoloxt on onna about 130 ms per run in `rai`; RSS `rvd` 4.7 MB + `rai` 15.9 MB against 18.2 MB with detection inside `rvd`; the v4 has about 13.5-17.5 MB available with the full stack. A 12-minute run was clean once `rai` re-pins `isp_fw_process` after an `rvd` restart (the `hal_nn_isp_check` fix in #25). NN/NNA code must run on CPU0, and `rai` owns that.
- **Audio in the plan:** #2367's goals list audio through the same API ("keyword spotting first" because of the data), but the audio part (P6) was explicitly left to "whoever owns it"; `rai` as described handles video only. The issue's non-goals again exclude attention, LSTM/GRU and dynamic shapes.
- **Where `rad`'s PCM is tapped (answers the section 3 question, from `../raptor/rad/rad_main.c`):** `rad` captures PCM through the HAL (`audio_enable_ns`, `audio_enable_hpf`, `audio_enable_agc`, `audio_enable_aec` are called by `rad` itself, lines ~420-560) and publishes **encoded** audio to the SHM ring `audio` (pcmu, pcma, **l16 = raw 16-bit PCM**, aac, opus), with optional extra encoder rings `audio2`/`audio3` fed from the same captured PCM. The effects run inside `libimp`'s record thread before the frame is returned, so **every `rad` ring, including L16, carries audio after whichever of AEC/NS/AGC/HPF are enabled (ours for NS/AGC/HPF; AEC ours only under the vendor `libimp`)**. The far-end reference comes from the separate `speaker` ring that `rad`'s AO thread plays. There is no raw-capture tap today. Consequence: an event model reading `rad`'s ring hears the processed signal. Raptor's `rad` leaves HPF, NS and AGC **off by default** (`hpf_enabled` default false in `rad_main.c`; `raptor.conf`), so on a default camera the ring is close to raw; once a user enables them it is not. Which AEC runs depends on the `libimp`: the vendor `libimp` runs `libaudioProcess`'s AEC (ours), OpenIMP runs its own bundled AECM, so "after our AEC" holds only under the vendor `libimp`; NS, AGC and HPF are ours under both. A raw tap would need a change in `rad` or `libimp`.

## 4c. Other audio classifiers (BirdNET-class) (user question, 2026-12-09)

Question: do general audio classifiers such as BirdNET run after post-processing? **Yes, on every path that exists today:** they would read `rad`'s ring (section 4b), which is downstream of whatever `libimp` effects are enabled, and downstream of the chosen codec for all rings but `l16`. Design consequences (BirdNET parameters are from general knowledge of the project, not checked here: a few-second window at 48 kHz, mel spectrogram front end, an EfficientNet-style CNN):

| Aspect | Effect |
|---|---|
| **Sample rate** | Such models want 48 kHz (bird calls reach 8-10 kHz+). `rad` only gives raw PCM through the `l16` ring at the capture rate; `pcmu`/`pcma` are 8 kHz fixed and lossy, AAC/Opus are lossy. A classifier must read an **L16 ring at the native rate** (the `audio2`/`audio3` rings can be L16 beside the main codec). At 32/48 kHz the vendor `libimp` feeds NS/AGC as single-band 160-sample slices, and OpenIMP bypasses NS/AGC above 16 kHz; behaviour above 16 kHz differs by `libimp` and is the least-tested part of our chain (report-only in the gate). |
| **What our processing does to the content** | HPF (300 Hz) is harmless for birds. **NS** attenuates stationary and noise-like energy by up to 6.8-23 dB (policies 0-3) and can remove short tonal or impulsive calls that the tracker treats as noise; **AGC** changes levels over time, which shifts classifier confidence and can pump background noise. Both are off by default on Raptor; if a user turns them on for call quality, classifier recall changes. |
| **Preferred tap** | **Before NS/AGC** (raw L16 at native rate). Today only possible by leaving NS/AGC/HPF off; a pre-effects tap needs a change in `rad` or `libimp`. The speech chain and the classifier want different signals, so a second, raw ring is the clean answer. |
| **Compute and the shared NPU** | The model is far heavier than a persondet-class detector and runs per window, not per frame. It fits the **event lane** (hundreds of ms, droppable) in section 4a(1), not the real-time lane. On T31 it competes with the encoder and video detection on the CPU; on T41/T32/T33 it queues behind video on the NPU. |
| **Fit with OGX** | A CNN on mel spectrograms needs only convolution ops, but EfficientNet-style blocks also use squeeze-and-excite (global average pool and a multiply), which are not in the listed OGX op set (global pooling is not listed; AveragePool is). Unverified; ask whether global pooling and elementwise Mul are planned, and note the model would need uint8 quantisation. |
| **Our metrics** | Harness row 9 in `test_harness_impact.md`: classifier-preservation, report-only. |

Requirements to raise: a raw native-rate PCM ring; the sample rate and format recorded in the ring header (already present: `rss_ring_set_stream_info`); and a documented statement that classifier rings are fed from the pre-effects tap.

## 5. Recommendation

Treat issue #30 as **context that becomes a constraint as soon as any learned audio model is proposed**. For v1 nothing changes. For v2:
(a) keep any learned-NS experiment private to this library on the CPU until a scheduler with an audio priority lane exists;
(b) require, before a NPU-hosted audio model, a measured worst-case scheduling delay and a memory budget in the model manifest;
(c) ask the Raptor maintainers for a raw (pre-effects) audio tap in `rad`, a priority/latency field in the scheduler, and GRU/TCN in the op set.
