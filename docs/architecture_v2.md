# Forward architecture proposal (v2): profiles, a governor, selectable algorithms, streamer-neutral policy, and edge / NVR / split placement

**Status: proposal (2026-12-09), not decided, nothing implemented.** Every claimed improvement is a **hypothesis** paired with the gate row or harness stage that would measure it.
Inputs: `product_requirements.md` (requirements R1-R12 and decisions D1-D6), `design_and_interface.md` (what exists), `caller_side_reverse_engineering.md` (what callers do),
`related_raptor_hal_nn_api.md` (shared NPU, taps), `resources.md` (external projects and data), `test_harness_impact.md` (harness consequences), and the defect history in
`modern_replacement_architecture.md` §4.6. Decisions still needed are in section 12.

## 1. Needs

| # | Need | Source |
|---|---|---|
| N1 | Every v1 caller keeps working (vendor `libimp` 19/27 names, OpenIMP's 11); one build serves all SoCs | RE doc §4-§6; Thingino packages one build "for all Ingenic SoCs" |
| N2 | Scale across T10, T20, T21, T23, T30, T31, T32, T33, T40, T41 (and A1/C100) without per-SoC forks | the 38-build sweep covers all but **T10**; T20 3.9.0 has no NS/AEC API |
| N3 | Better quality: NS near its classical ceiling; AEC weak at 32/48 kHz; AGC `mode` ignored; HPF fixed at 300 Hz/16 kHz; vendor INI keys not parsed | design doc §3; §4.6 items 22, 24, 26; gate §6 |
| N4 | Lower CPU and footprint; no module slower than the baseline | gate P1/F rules |
| N5 | **Two operating profiles** (Mode 1 environment preservation, Mode 2 speech isolation) with a simple switch; hum removal ahead of spectral NS; self-noise and wind | R1-R4 |
| N6 | **Selectable algorithms (classical and NN), configurable priority, built-in default (D1, D3), protected stages (D4)** | R8-R10 |
| N7 | **Optional models as add-ons** (SD card), absent from the base image (D2) | D2 |
| N8 | Maintainable heuristics (the NS/AEC history is a series of guards added one at a time, §4.6 items 8-21) | defect list |
| N9 | Observability: levels, ERLE, delay, speech state, active algorithm, why degraded | S10; vendor VOXA exposes metrics |
| N10 | Non-speech consumers (event/species classifiers) and several consumers at once with different processing | `related_raptor_hal_nn_api.md` §4; S14 |
| N11 | **Streamer-neutral**: Raptor, Prudynt, TIMPS and future streamers, no one streamer's config or daemon required (D6) | R11 |
| N12 | **Placement**: edge, NVR/server, or split, with the same algorithms and the same policy | R12 |

## 2. SoC scope and capabilities

**Scope rule:** a SoC is a v1 target only if its `libimp` calls `audio_process_*`. T20 3.9.0 does not; T10 is unexamined. Design for capability tiers, not chip names, so a blank cell never blocks the design. The NVR is one more target: a host CPU with FPU and SIMD, far more RAM, no NPU assumption.

| SoC family | `libimp` reads | Wired entry points (arch doc §4.7) | SIMD | NPU | FPU | RAM class |
|---|---|---|---|---|---|---|
| T10 | **not read** | ? | ? | none (assumed) | ? | ? |
| T20 | 3.9.0 (no NS/AEC API), 3.12.0 | aec/ns/agc/hpf (3.12.0) | ? | none | ? | ? |
| T21, T23, T30 | read | aec, ns, agc, hpf; **hs on T23** | ? (vendor VOXA note says MXU2 parts exclude T21/T23, unverified) | none | ? | ? |
| T31 | read (8 builds) | aec, ns, agc, hpf, **drc**; no hs | **MXU2** (`ojzdl`) | none (CPU) | ? | 64-128 MB camera |
| T32, T33 | read (incl. 2.1.0) | all incl. **hs, drc_eq, lpf** | MXU2 (to confirm) | **TNPU** (Uranus) | ? | ? |
| T40, T41 | read | hs, drc (T41) | **MXU3** (T41, `ojzdl`) | **NNA** (T41); T40: a "1.2.0-NN" `libimp` build exists, not examined | ? | T41 v4: about 13.5-17.5 MB free with the full stack |
| A1, C100 | read | aec, ns, agc, hpf | ? | ? | ? | ? |
| NVR / server (x86, ARM) | n/a | n/a (stream API, section 5) | host SIMD | optional | yes | ample |

Blank cells are filled from CPU manuals and toolchains before any tier is hard-coded (section 12). Two facts bound the design:
- **Float already ships on every one of these SoCs** (the oracle's NS and AEC are float, and so is this library). "Some SoCs need fixed point" is a **hypothesis to measure**. The gate weights FP instructions 3.70 against 1.35 for others (gate §3b): float is expensive, not impossible.
- **The perf gate models one core only** (`qemu-mipsel -cpu XBurstR2` with howvec); any tier-specific kernel is unmeasured until the harness grows (section 10).

Capability **tiers**, chosen by a runtime probe with a safe default: **K0** portable float C (today); **K1** fixed-point hot loops (only if measured to pay off); **K2** SIMD (MXU2/MXU3 on cameras, host SIMD on an NVR); **M0** no ML (default); **M1** CPU ML plugin; **M2** NPU ML through the NN daemon (event lane only).

## 3. Fixed edges
- **v1 ABI frozen** (names, argument shapes, 10 ms and 80/160-sample conventions); v2 exports are **additive**, detected with `dlsym` (OpenIMP already probes `audio_process_drc_create`). The NVR path has **no ABI constraint** (section 5).
- **Clean-room rule**, **gate metrics and baseline rule**, **spent splits stay spent**; H6/H7 are the sealed NS sets (design doc §5).
- **On a camera the library runs inside the caller's record thread** and transforms the buffer it is given. It cannot publish rings, own the NPU, or see video load. Taps and the NN daemon live in `rad`/`libimp`/OpenIMP and the streamers.
- **One shared object for all SoCs**, so specialisation is by runtime dispatch. The base image stays free of add-on models (D2).
- **The library never overrides explicit caller settings** (D6).

## 4. Proposed architecture

```
 Policy (one streamer-neutral configuration, D6): profiles, default order + protected set (D3, D4),
         add-on location, budgets, placement per function (edge / NVR / off)
       |                              |                                     |
       v                              v                                     v
 A. This library                B. NPU / event scheduler               C. Routing and placement
 (camera record thread, or      (rai for Raptor; other streamers       (streamer adapters; rad / libimp / OpenIMP taps;
  the NVR stream processor)      link libraptor_hal_nn)                 extra audio tracks; the NVR stream processor)

 Inside the library (layer A):

   v1 ABI shim (frozen)                     v2 ABI (additive, versioned, dlsym-probed): apx_*   +   stream API for NVR use
   audio_process_{aec,ns,agc,hpf,hs,...}    chain handle, caps, profile/policy, output profiles, info/metrics
              \                               /
               +------- stage adapters -------+     each stage: create / process / reset / state_bytes / declared delay and cost
                              |
                   governor (v2 chain)                applies the policy inside the thread: which stages run, how heavy, admission control
                              |
                   implementation registry            per stage: classical (always present), CPU-ML plugin, add-ons (manifest, fallback)
                              |
                   scene features -> rule tables      level, noise floor, speech presence, far-end activity, echo state; one rule per defect
                              |
                   kernel table (by caps)             fft, biquad, dot/mac, resample, exp/log approximations: K0 / K1 / K2
```

1. **Profiles (N5).** A profile is a named parameter set for the rule tables and stages: `speech_isolation` (today's tuning, Mode 2) and `environment` (Mode 1: hum/self-noise high-pass with a profile-dependent low cutoff and, if needed, a mains-hum notch, preservation-oriented NS floors, no pumping AGC). Profiles are data, switchable at runtime without a click (crossfade, hysteresis). In **v1** a profile is only an application-side preset of the settings the ABI carries (NS level, AGC and HPF enables); the existing HPF is a fixed 300 Hz/16 kHz design that ignores the caller's cutoff (§4.6 item 26), so a v1 preset cannot claim hum removal for Mode 1. In **v2** the chain takes the profile and orders stages freely (HPF first).
2. **Stage interface.** HPF, AEC, NS, AGC, HS, DRC/EQ share `create / process / reset / state_bytes` plus a **declared added delay and cost**, so the governor, harness and footprint tools treat them alike.
3. **Implementation registry (N6, N7).** Each stage has a **classical implementation that is always present** and may have alternatives (a CPU-ML estimator, add-ons). A missing, corrupt or too-slow add-on **falls back to the classical implementation** (never silence). Add-ons are discovered at runtime from a configured location (e.g. an SD mount), may appear or disappear, and carry a **manifest declaring RAM, flash, CPU/NPU need, licence, stage and version**; load is refused if it does not fit the budget.
4. **Governor, with admission control (D4).** Holds the policy and applies it inside the thread. **Protected stages** (AEC and HS while the speaker plays, HPF, AGC) are never demoted at runtime: their budget is **reserved when an add-on is enabled or loaded**, and the add-on is refused or paused instead. NS is demotable by stepping its policy down with a ramp; add-ons always go first. Frame-synchronous audio is never delayed by a lower-priority model. The governor controls only what runs in the library's thread; cross-consumer NPU priority is layer B, routing and placement layer C. Under the **vendor `libimp` (v1) there is no priority input**: the streamer adapter, which can see both the classifier and the chain, translates the policy into the per-call settings and signals talkback with the IMP enable/disable calls.
5. **Scene features and rule tables (N8).** One implementation of "speech presence / noise floor / far-end activity / level" (`scene.c`), instantiated **per stage in v1** (stages are called separately and share no handle) and **shared inside a v2 chain**. Heuristics become rule tables (section 7).
6. **Output profiles (N10, S14).** A v2 chain can produce several outputs from one capture (raw wideband for a classifier, `environment` for recording, `speech_isolation` for intercom): an internal capability, never a user setting. Making the raw tap reachable is a `rad`/`libimp`/OpenIMP/streamer change.
7. **Kernel table.** One function-pointer table per module family chosen at init by capability; K0 always present; a faster kernel replaces K0 only if byte-identical or within a stated tolerance on golden vectors and it wins the cycle row on a model that measures it.
8. **v2 chain API (sketch, not a final signature).** `apx_abi_version()`, `apx_caps()`, `apx_chain_create(cfg)` (rate, stage list, profile, policy, output profiles), `apx_chain_set_profile / set_policy`, `apx_chain_process(chain, mic, ref, outs, n, info)` at 10 ms multiples (**`ref` optional**), `apx_chain_set_ref(...)`; `info` carries the honest metrics (levels, clipping, AGC gain, ERL/ERLE and delay with a stability flag, speech presence, active implementations, degradation reason).
9. **Streamer adapters (N11, D6).** Every streamer reaches the v1 library through IMP, so the DSP is already below all of them; only the policy is streamer-specific. Each streamer maps its UI/config onto the Thingino-owned schema (read with the shared C parser), signals talkback, and reads the same policy for its NN host. Prudynt's `IMPAudio` class uses the IMP audio API (calls to confirm); TIMPS is unread.

**Routing versus budget.** Two mechanisms kept apart in design and configuration: *routing* chooses which tap/profile a consumer reads; *budget priority* chooses who gets compute and who degrades first. "Prioritise BirdNET" means the raw tap plus a budget share, not "degrade NS first".

## 5. Placement: edge, NVR or split (maintainer's question, N12)

**The idea:** cameras send unprocessed audio; an NVR decodes, post-processes and re-encodes. **Recommendation: a split, not either/or**, decided per function (a `placement` field in the policy), with the same code and the same policy on both sides.

### 5.1 Which function runs where

| Function | Edge (camera) | NVR | Recommendation |
|---|---|---|---|
| HPF / DC removal | Cheap (about 0.1 % of a core), works in the lossless domain, keeps hum out of the codec | Possible | **Edge** (with the R3 cutoff fix); NVR may add more |
| **AEC** and **HS** (two-way) | Echo path is in the camera enclosure; mic and speaker share one clock; reference available locally (the `speaker` ring, AO); low latency | Needs the far-end reference, which RTSP does not carry; unknown playback delay and jitter; clock drift; round-trip latency of hundreds of ms | **Edge, always** (protected, D4) |
| Classical NS, Mode 2 (live talkback) | Low latency | Adds latency | **Edge during talkback** |
| NS Mode 1 / heavy or learned NS | CPU/NPU budget is shared with video; per-SoC variation | Ample compute, uniform quality, central updates, reprocessing | **NVR** |
| AGC | Irreversible once recorded | Reversible if the raw is kept | **NVR** for recordings; edge only during talkback |
| Event/species classifiers (BirdNET-class) | 36 MB model does not fit small cameras; NPU shared with video | Fits; raw wideband audio | **NVR** |
| Reprocessing archives, several renditions (Mode 1 and Mode 2) from one capture | No | Yes | **NVR only** |

Consequence: the NVR removes most of the SoC-scaling and shared-NPU pressure from audio (N2, N6), because the heavy functions leave the camera. The camera keeps only the real-time, echo-path stages and a cheap filter.

### 5.2 What the camera sends
Microphone **and** speaker do not both have to be sent: with the recommended split the NVR needs no reference, because AEC runs on the camera and the NVR receives the **AEC'd microphone**. Only a design that wanted AEC on the NVR would need a sample-aligned reference track (`rad` has the `speaker` ring), with drift compensation; the value is low and it is **not recommended**.

| Transport | Properties | Verdict |
|---|---|---|
| G.711 (pcmu/pcma) | 8 kHz, 8-bit companded, 64 kbit/s | Unusable for wideband, classifiers or heavy NS |
| AAC-LC | Lossy, band-limited, a typical 32-64 kbit/s | Acceptable for casual use; a generational loss if decoded and re-encoded |
| Opus at high bitrate | Near-transparent at about 64-128 kbit/s, wideband/fullband, widely supported (WebRTC, go2rtc); Raptor has an Opus codec | **Good default for the NVR feed** |
| L16 (raw PCM) | Lossless; 16 kHz mono about 256 kbit/s, 48 kHz mono about 768 kbit/s; Raptor has an `l16` ring | **Best fidelity on a LAN**; a few percent of a typical video stream; costly on weak Wi-Fi |

Raptor can already publish several encodings of one capture (`audio`, `audio2`, `audio3` rings), so an extra unprocessed track is possible **today when the camera's effects are off** (the default: HPF, NS and AGC off). During talkback the stream is the AEC output, which is what the NVR should keep. The effects-off default and the NVR option therefore fit together.

### 5.3 Problems to solve (and where they land)
- **Loss, jitter, clock drift:** UDP loss and jitter create gaps; the processor needs timestamp-based resynchronisation and concealment (`rad` already has resync code on the camera side). NS tolerates it; AEC does not (another reason to keep AEC on the edge).
- **A/V sync:** the NS adds 96 samples (6 ms at 16 kHz); the re-encoded track must keep the original timestamps and compensate the known delay.
- **Generational loss and evidence:** decoding a lossy stream and re-encoding degrades it. **Keep the raw (or high-quality) track and store the processed rendition alongside it.** Processed audio alters evidence, so the original stays authoritative.
- **Edge recording and no-NVR users:** a camera recording to its SD card, or used without an NVR, has no NVR step. The edge defaults (Natural = effects off plus the cheap filter) must therefore remain good on their own.
- **Live view latency:** NVR-processed audio arrives later (tens to hundreds of ms); fine for monitoring, not for talkback.
- **NVR fragmentation:** Frigate, go2rtc, Blue Iris, Home Assistant, others. The lowest common denominator is a **stream processor**: the same C core built for the host (K0 plus host SIMD) behind a small stream API (`apx_chain_*` with optional `ref`), packaged as a command-line tool and as plugins for common frameworks (an ffmpeg-usable LADSPA wrapper is one candidate, **to verify**; GStreamer element; go2rtc `exec` pipelines). Frigate already uses the camera's audio for detection (from memory, unverified), so a processed or raw feed matters to it.
- **Scale:** NVR CPU grows with the number of cameras; heavy models need admission control there too (the same governor, with larger budgets).
- **Privacy:** LAN only by default; the library itself uses no network (S11).

### 5.4 What changes in this proposal
- A **`placement`** attribute per function in the policy (edge / NVR / off), read by the streamer adapter on the camera and by the NVR processor.
- A **host build** of the core and a **stream API** without the v1 ABI constraints; the existing evaluation harness already runs the library offline on a host, so the NVR path reuses the gate's offline pipeline (R7) and its quality metrics; the edge-specific footprint and cycle gates stay on the edge build only.
- New harness rows for transport and re-encode behaviour (`test_harness_impact.md` rows 15-17).
- The camera's default **Natural** profile and **Voice during talkback** (D5) are unchanged; NVR placement is opt-in per function.

## 6. Default priority and protected set (D3, D4)
Built-in default order: (1) AEC while a two-way session is active; (2) hum/self-noise HPF; (3) noise reduction per the active profile; (4) AGC; (5) howling suppression; (6) installed add-on classifiers. **Protected** (never demoted at runtime): AEC and HS while the speaker plays, HPF, AGC. **Demotable:** NS (ramped), add-ons (first). Alarm preservation is a constraint on NS in every profile. Enforcement is by admission control (section 4, item 4). A missing or invalid user setting reverts to this default. The configuration is the streamer-neutral policy of D6; add-ons register at the end of the list unless the administrator places them.

## 7. A maintainable heuristics framework (N8)
Each guard in the defect list reacts to one failure (fall target by frame type, slow rise above 10x, gate release for low-level loopback, step boost after echo-path collapse), recorded in prose with its test elsewhere.
- **One tunables header** (`tunables.h`): every threshold, time constant and coefficient has a name, unit, range and owning rule; a lint step fails the build on new numeric literals above a threshold in rule code.
- **Rule template:** a heuristic is accepted only with (a) the defect or scenario id it fixes, (b) the metric row that justified it, (c) a scenario test that fails without it and passes with it, (d) the bound outside which it switches off.
- **Rule registry document** generated from the tables (id, defect, condition, action, test), so rules an ML estimator later makes redundant can be deleted.
- **Scene features are the only inputs** to rules; rules never read another stage's internals.
- **Heuristic budget per stage** (count and bytes of state) tracked by the footprint gate.

## 8. Opt-in ML (N6, N7)
- **Where it lives:** a separate shared object or add-on package; the base `.so` and its footprint gate do not change. Frame-synchronous models run on the CPU (M1); event models and anything on the NPU go through the NN daemon (M2) and are **not part of this library**. On an NVR the same models run on the host CPU or an accelerator it has.
- **What it replaces first:** the **estimator** behind the rules (speech presence / noise PSD for NS, possibly the residual-echo estimate for AEC), not the chain; a bad or missing model degrades to the classical estimator.
- **Add-on admission:** manifest (RAM, flash, licence, version, hash), size limit, bounds-checked loader, refusal if it does not fit (BirdNET V2.4 is about 36.4 MB FP32, more than a T41 camera has free; `resources.md`).
- **Constraints inherited from the NN stack:** no GRU/state tensors in the NN API, uint8 activations, a serialized non-preemptible NPU. M1 models stay private to a plugin until that changes; any model needs a **quantised-path equivalence gate** and fresh held-out data (`related_raptor_hal_nn_api.md` §5, `test_harness_impact.md` row 6).
- **Classifier taps are not ours** on a camera (`related_raptor_hal_nn_api.md` §4); on an NVR the raw feed (section 5.2) is the tap.

## 9. Hypotheses and the row that measures each

| # | Hypothesis | Measured by | Notes |
|---|---|---|---|
| H1 | One shared scene-feature implementation reduces `.text` and per-stage state without changing NS/AGC/AEC output beyond tolerance | gate F1-F4; B1-B3 and A-rows unchanged; bit-compare on golden clips | Stages use different time bases (80/160-sample hop, 64/128-sample blocks) |
| H2 | A shared STFT between NS and HS saves FFT cost | cycles P1/P3 per module and per chain tick | **Not** assumed for AEC (overlap-save blocks differ) |
| H3 | AEC at 32/48 kHz improves if the echo path is modelled in a 16 kHz band and the upper band is gated by the lower band's state | fresh 48 kHz held-out sets, gate A-rows, report-only 32/48 kHz M2 | Known weak spot (H9 M2 median 2.7/6.3 dB) |
| H4 | Implementing the AGC modes the oracle has (1, 3) removes a silent divergence | §4.6 item 24 test; AGC gate rows | Mode 2 is the default at 42 of 63 caller sites |
| H5 | K2 SIMD kernels cut FFT and filter cycles on cameras | needs a SIMD-capable perf model | The gate cannot see it today |
| H6 | K1 fixed-point loops pay off on a slow-FPU core | needs a model or camera measurement | Premise unproven |
| H7 | A small learned speech-presence estimator beats the classical tracker on impulsive and babble noise | sealed H6/H7 sets once, D1, CPU budget row | The +0.27 D1 spike cost 11x cycles |
| H8 | The `environment` profile removes hum/self-noise while preserving events and ambience | Mode 1 rows (`test_harness_impact.md` rows 10-11) on the R4 corpus | Needs the corpus |
| H9 | The governor degrades without audible glitches under a budget cut, and admission control protects the protected stages | `test_harness_impact.md` row 13 | New axis |
| H10 | An NVR stream processor gives better recordings than edge-only processing at lower camera cost | NVR rows (`test_harness_impact.md` rows 15-17), edge CPU/RAM with and without the feed | Depends on transport and the NVR ecosystem |
| H11 | v2 `info` metrics find regressions earlier | harness stage reading `info` | Report-only |

Footprint baseline for all comparisons: gate §8b and the current CI baseline; the target is "no growth without a measured gain".

## 10. Build, packaging, test and CI
- **Flavours:** `core` for cameras (default, one object for all SoCs), a **host build** for the NVR processor, and add-ons outside both. No per-SoC builds. Module opt-out for size is a Thingino packaging choice and must keep the 19/27-name contract each target's `libimp` needs.
- **Symbol versioning:** keep the version script; add an `APX_1` node for v2 symbols.
- **Harness:** the stages and rows in `test_harness_impact.md` plus a **scenario test per rule** and a **capability-matrix job** running unit and golden-vector tests under each kernel tier available in QEMU. The NVR path is gated by the existing offline quality metrics.
- **Perf model gap:** only XBurstR2/howvec exists. Before any K1/K2 kernel merges, extend the QEMU model (SIMD weights defined and justified) or require an on-camera measurement; report-only until pre-registered.
- **Risk of the scene layer:** a shared implementation changes what each stage sees; v1 output of NS/AGC/AEC stays within tolerance of today's on golden vectors until a deliberate, gated change says otherwise.

## 11. Phases (each ships alone, gated by existing rules)

| Phase | Content | Gate |
|---|---|---|
| P0 | Close v1 gaps: parser keys (item 22), NULL-`far` guard (25), AGC modes (24), HPF rate/cutoff (26), 27-name ABI check, caller-shape conformance stage; **streamer-neutral policy schema and reference parser; Natural/Voice preset table and the talkback auto-switch in the Raptor and Prudynt adapters** | unit tests + new harness stages; gate rows unchanged |
| P1 | `tunables.h`, rule template, registry generator; move one stage's guards into tables with scenario tests; no output change | bit-identical on golden vectors; F/P rows no worse |
| P2 | `scene.c` shared feature code, per stage; NS and AGC first | output within tolerance; F2/P1 improve or stay |
| P3 | Capability probe and kernel table, K0 only | bit-identical; P rows no worse |
| P4 | v2 chain API (`apx_*`, `APX_1`): profiles, ordering, `info`; **host build and stream API for the NVR processor** | dlsym-surface test; v1 untouched |
| P5 | Governor, admission control, implementation registry (fallback, add-on manifest, budget refusal) | budget-cut and add-on rows |
| P6 | `environment` profile candidate | R4 corpus (dev and sealed), pre-registered Mode 1 rule |
| P7 | **NVR packaging** (CLI, one framework wrapper), transport/re-encode rows | NVR rows; offline quality metrics |
| P8 | AEC 32/48 kHz candidate (H3) | fresh held-out sets, pre-registered rule |
| P9 | K2 SIMD kernels | pre-registered perf rule, SIMD perf model |
| P10 | CPU-ML estimator plugin (M1) and NVR-hosted models | sealed sets once, quantised-path gate, CPU budget row |

## 12. Decisions needed
Decided so far: D1-D6 (`product_requirements.md` §3). Still open:
1. **Placement (R12):** adopt the split of section 5 (edge: AEC, HS, HPF, talkback; NVR: heavy NS, classifiers, reprocessing)? Transport for the unprocessed feed (Opus at high bitrate or L16)? First NVR target (ffmpeg/go2rtc/Frigate)?
2. **Policy:** storage and format (INI or JSON, fixed path) and ownership of the reference parser.
3. Is the **scene-feature layer** wanted (it changes every stage's internals), or only the rule tables?
4. **v2 chain API, governor and stream API:** now or after P0-P3? Who consumes the chain first (OpenIMP, a streamer, the NVR processor)?
5. **SoC scope for optimisation** (T10 unexamined; T20 3.9.0 has no API) and who fills the capability matrix.
6. **Fixed point (K1) and SIMD (K2):** measure first (extend the perf model or measure on cameras)?
7. **ML plugin (M1):** now, or after the NN stack has state tensors and an audio lane (or only on the NVR)?
8. **Pre-registration:** which rows of `test_harness_impact.md` become gates, and how Mode 1 is defined as a measurable clause.
9. **Add-ons:** signatures required? Location?

## 13. Non-goals and risks
- Not replacing the NN stack, owning an accelerator, publishing rings, or changing the video side; not re-litigating spent splits or the pre-registered metrics.
- **Risks:** scene-layer coupling; heuristics growing again without the template; a governor that cannot see the classifier under the vendor `libimp`; SIMD kernels no one can measure; ML quality at 8-bit unproven; add-on RAM exceeding what small cameras have; NVR fragmentation and transport fidelity; blank capability cells (T10 in particular).
