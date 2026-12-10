# Forward architecture proposal (v2): profiles, a governor, selectable algorithms, streamer-neutral policy, and edge-first placement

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
| N5 | **Two operating profiles** (Mode 1 environment preservation, Mode 2 speech isolation) with a simple switch; hum, thump and wind reduction ahead of or inside spectral NS (D10) | R1-R4 |
| N6 | **Selectable algorithms (classical and NN), configurable priority, built-in default (D1, D3), protected stages (D4)** | R8-R10 |
| N7 | **Optional models as add-ons** (SD card), absent from the base image (D2) | D2 |
| N8 | Maintainable heuristics (the NS/AEC history is a series of guards added one at a time, §4.6 items 8-21) | defect list |
| N9 | Observability: levels, ERLE, delay, speech state, active algorithm, why degraded | S10; vendor VOXA exposes metrics |
| N10 | Non-speech consumers (event/species classifiers) and several consumers at once with different processing | `related_raptor_hal_nn_api.md` §4; S14 |
| N11 | **Streamer-neutral**: Raptor, Prudynt, TIMPS and future streamers, no one streamer's config or daemon required (D6) | R11 |
| N12 | **Placement: edge first** (D7); an NVR option is kept open architecturally but out of scope | R12, D7, D8 |

## 2. SoC scope and capabilities

**Scope rule:** a SoC is a v1 target only if its `libimp` calls `audio_process_*`. T20 3.9.0 does not; T10 is unexamined. Design for capability tiers, not chip names, so a blank cell never blocks the design.

| SoC family | `libimp` reads | Wired entry points (arch doc §4.7) | SIMD | NPU | FPU | RAM class |
|---|---|---|---|---|---|---|
| T10 | **not read** | ? | SIMD128 | none (assumed) | ? | see §6.5 |
| T20 | 3.9.0 (no NS/AEC API), 3.12.0 | aec/ns/agc/hpf (3.12.0) | SIMD128 (MXU2.0) [brief] | none | ? | see §6.5 |
| T21 | read | aec, ns, agc, hpf | none stated (consistent with the vendor VOXA note that MXU2 parts exclude T21) | none | ? | see §6.5 |
| T23 | read | aec, ns, agc, hpf; **hs on T23** | ? (no datasheet) | none | ? | see §6.5 |
| T30 | read | aec, ns, agc, hpf | SIMD128 | none | ? | see §6.5 |
| T31 | read (8 builds) | aec, ns, agc, hpf, **drc**; no hs | SIMD128 (MXU2) on N/X/ZL/ZX/A; **none on T31L** | none (CPU) | yes | 64 MB (T31N) to 128 MB; "64-128 MB camera" |
| T32, T32Pro, T33 | read (incl. 2.1.0) | all incl. **hs, drc_eq, lpf** | SIMD128 | **TNPU** | ? | see §6.5 |
| T40, T41 | read | hs, drc (T41) | SIMD512 (the OGX threads call it MXU3; not an Ingenic name) | T41: 1.2 Tops int8 (OGX calls it NNA); T40: "1.2.0-NN" `libimp` build exists, not examined | yes | T41 v4: about 13.5-17.5 MB free with the full stack (measured) |
| A1 | read | aec, ns, agc, hpf | SIMD512 [brief] | AI engine (size not read) | ? | see §6.5 |
| C100 | read | aec, ns, agc, hpf | ? | ? | ? | see §6.5 |

Values (MHz, Tops, RAM sizes), page numbers and the evidence tag are in `related_raptor_hal_nn_api.md` §6, the hardware-fact owner; this table was corrected from it on 2026-12-10.

Remaining blank cells are filled from CPU manuals and toolchains before any tier is hard-coded (section 12). Two facts bound the design:
- **Float already ships on every one of these SoCs** (the oracle's NS and AEC are float, and so is this library). "Some SoCs need fixed point" is a **hypothesis to measure**. The gate weights FP instructions 3.70 against 1.35 for others (gate §3b): float is expensive, not impossible.
- **The perf gate models one core only** (`qemu-mipsel -cpu XBurstR2` with howvec); any tier-specific kernel is unmeasured until the harness grows (section 10).

Capability **tiers**, chosen by a runtime probe with a safe default: **K0** portable float C (today); **K1** fixed-point hot loops (only if measured to pay off); **K2** SIMD (MXU2/MXU3); **M0** no ML (default); **M1** CPU ML plugin; **M2** NPU ML through the NN daemon (event lane only).

## 3. Fixed edges
- **v1 ABI frozen** (names, argument shapes, 10 ms and 80/160-sample conventions); v2 exports are **additive**, detected with `dlsym` (OpenIMP already probes `audio_process_drc_create`).
- **Clean-room rule**, **gate metrics and baseline rule**, **spent splits stay spent**; H6/H7 are the sealed NS sets (design doc §5).
- **On a camera the library runs inside the caller's record thread** and transforms the buffer it is given. It cannot publish rings, own the NPU, or see video load. Taps and the NN daemon live in `rad`/`libimp`/OpenIMP and the streamers.
- **One shared object for all SoCs**, so specialisation is by runtime dispatch. The base image stays free of add-on models (D2).
- **The library never overrides explicit caller settings** (D6).

## 4. Proposed architecture

```
 Policy (one streamer-neutral JSON configuration, D6, D9): profiles, default order + protected set (D3, D4),
         add-on location, budgets
       |                              |                                     |
       v                              v                                     v
 A. This library                B. NPU / event scheduler               C. Routing
 (camera record thread)         (rai for Raptor; other streamers       (streamer adapters; rad / libimp / OpenIMP taps;
                                 link libraptor_hal_nn)                 extra audio tracks)

 Inside the library (layer A):

   v1 ABI shim (frozen)                     v2 ABI (additive, versioned, dlsym-probed): apx_*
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

1. **Profiles (N5).** A profile is a named parameter set for the rule tables and stages: `speech_isolation` (today's tuning, Mode 2) and `environment` (Mode 1: hum/self-noise high-pass with a profile-dependent low cutoff and, if needed, a mains-hum notch; a **tracked line/comb notch** for the camera's stationary noise (mains 120 Hz and the **sensor-frame-rate comb**, whose frequency follows the sensor rate times a unit-specific offset, `field_observations.md` §15: seed from the sensor rate where the caller can supply it, refine from the signal); **wind and thump detectors** that gate low-frequency reduction so vehicles and footsteps survive; preservation-oriented NS floors; no pumping AGC). Profiles are data, switchable at runtime without a click (crossfade, hysteresis). In **v1** a profile is only an application-side preset of the settings the ABI carries (NS level, AGC and HPF enables); the existing HPF is a fixed 300 Hz/16 kHz design that ignores the caller's cutoff (§4.6 item 26), so a v1 preset cannot claim hum removal for Mode 1. In **v2** the chain takes the profile and orders stages freely (HPF first).
2. **Stage interface.** HPF, AEC, NS, AGC, HS, DRC/EQ share `create / process / reset / state_bytes` plus a **declared added delay and cost**, so the governor, harness and footprint tools treat them alike.
3. **Implementation registry (N6, N7).** Each stage has a **classical implementation that is always present** and may have alternatives (a CPU-ML estimator, add-ons). A missing, corrupt or too-slow add-on **falls back to the classical implementation** (never silence). Add-ons are discovered at runtime from a configured location (e.g. an SD mount), may appear or disappear, and carry a **manifest declaring RAM, flash, CPU/NPU need, licence, stage and version**; load is refused if it does not fit the budget.
4. **Governor, with admission control (D4).** Holds the policy and applies it inside the thread. **Protected stages** (AEC and HS while the speaker plays, HPF, AGC) are never demoted at runtime: their budget is **reserved when an add-on is enabled or loaded**, and the add-on is refused or paused instead. NS is demotable by stepping its policy down with a ramp; add-ons always go first. Frame-synchronous audio is never delayed by a lower-priority model. The governor controls only what runs in the library's thread; cross-consumer NPU priority is layer B, routing and placement layer C. Under the **vendor `libimp` (v1) there is no priority input**: the streamer adapter, which can see both the classifier and the chain, translates the policy into the per-call settings and signals talkback with the IMP enable/disable calls.
5. **Scene features and rule tables (N8).** One implementation of "speech presence / noise floor / far-end activity / level" (`scene.c`), instantiated **per stage in v1** (stages are called separately and share no handle) and **shared inside a v2 chain**. Heuristics become rule tables (section 7).
6. **Output profiles (N10, S14).** A v2 chain can produce several outputs from one capture (raw wideband for a classifier, `environment` for recording, `speech_isolation` for intercom): an internal capability, never a user setting. Making the raw tap reachable is a `rad`/`libimp`/OpenIMP/streamer change.
7. **Kernel table.** One function-pointer table per module family chosen at init by capability; K0 always present; a faster kernel replaces K0 only if byte-identical or within a stated tolerance on golden vectors and it wins the cycle row on a model that measures it.
8. **v2 chain API (sketch, not a final signature).** `apx_abi_version()`, `apx_caps()`, `apx_chain_create(cfg)` (rate, stage list, profile, policy, output profiles), `apx_chain_set_profile / set_policy`, `apx_chain_process(chain, mic, ref, outs, n, info)` at 10 ms multiples (**`ref` optional**), `apx_chain_set_ref(...)`; `info` carries the honest metrics (levels, clipping, AGC gain, ERL/ERLE and delay with a stability flag, speech presence, active implementations, degradation reason).
9. **Streamer adapters (N11, D6).** Every streamer reaches the v1 library through IMP, so the DSP is already below all of them; only the policy is streamer-specific. Each streamer maps its UI/config onto the Thingino-owned schema (read with the shared C parser), signals talkback, and reads the same policy for its NN host. Prudynt's `IMPAudio` class uses the IMP audio API (calls to confirm); TIMPS is unread.

**Routing versus budget.** Two mechanisms kept apart in design and configuration: *routing* chooses which tap/profile a consumer reads; *budget priority* chooses who gets compute and who degrades first. "Prioritise BirdNET" means the raw tap plus a budget share, not "degrade NS first".

## 5. Placement: edge first; an NVR option kept open but out of scope (D7, D8)

**Decision (maintainer, 2026-12-09):** processing runs **on the camera (edge)**. Running it on an NVR is **out of scope** for now and is kept only as an architectural option. Reasons given: most users consume cameras through **go2rtc and WebRTC** or proprietary ecosystems (**HomeKit, Matter**), where no NVR-side processing step exists, so only edge processing reaches them; an NVR integration would be a **secondary integration** (**LightNVR, Frigate**) and is only reasonable if the software can be packaged for an NVR. **Transport stays standard RTSP with the codecs the cameras already offer (AAC, Opus, G.711 and others); no special transport is added** (D8).

### 5.1 What this means for the design
- **The edge defaults carry the product.** For go2rtc/WebRTC and HomeKit/Matter users the camera's own stream is the only audio there is, so the **Natural** default and the **Voice-during-talkback** switch (D5) must be good on their own, with no downstream repair. This raises the importance of R1-R3 on the camera.
- **Heavy work stays bounded by the camera**: the SoC scaling (N2), the shared NPU and CPU (N6) and add-on RAM (D2) remain real constraints, not something an NVR absorbs. The governor, admission control and protected set (D4) therefore stay in the design.
- **Output codec is the camera's choice and is lossy** (AAC, Opus, G.711): processing happens before encoding on the camera, which is the best place for it.

### 5.2 The NVR option, kept open without work now
An NVR-side processor would receive whatever the camera streams over RTSP, decode it, process and re-encode. Properties recorded so a future decision can be made quickly:
- **Fidelity is limited to the stream codec.** Over standard RTSP the NVR gets AAC, Opus or G.711, all lossy and some narrowband (G.711 is 8 kHz): wideband noise reduction and classifiers get less than raw, and re-encoding adds a generational loss. Keeping the original track beside a processed one is the mitigation.
- **Two-way audio cannot move**: AEC and howling suppression need the speaker reference, the shared clock and low latency, none of which RTSP carries; they stay on the camera whatever else is decided.
- **What an NVR could still do well:** heavy or learned noise reduction, reprocessing archives, classifiers too large for a camera (BirdNET-class), several renditions of one recording. Integration would target LightNVR and Frigate, packaged as a command-line tool or a framework wrapper (an ffmpeg-usable LADSPA wrapper is one candidate, **to verify**).
- **No design is blocked or required by it.** What keeps the door open at near-zero cost: the library's core is portable C and already builds on a host (the evaluation harness uses it); the v2 chain API takes `ref` as optional (`apx_chain_process(chain, mic, ref, outs, n, info)`); the policy schema may carry a `placement` field later. Nothing in the phases below depends on it.
- **Harness rows for it** (`test_harness_impact.md` rows 15-17) are deferred with it.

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
- **Where it lives:** a separate shared object or add-on package; the base `.so` and its footprint gate do not change. Frame-synchronous models run on the CPU (M1); event models and anything on the NPU go through the NN daemon (M2) and are **not part of this library**.
- **What it replaces first:** the **estimator** behind the rules (speech presence / noise PSD for NS, possibly the residual-echo estimate for AEC), not the chain; a bad or missing model degrades to the classical estimator.
- **Add-on admission:** manifest (RAM, flash, licence, version, hash), size limit, bounds-checked loader, refusal if it does not fit (BirdNET V2.4 is about 36.4 MB FP32, more than a T41 camera has free; `resources.md`).
- **Constraints inherited from the NN stack:** no GRU/state tensors in the NN API, uint8 activations, a serialized non-preemptible NPU. M1 models stay private to a plugin until that changes; any model needs a **quantised-path equivalence gate** and fresh held-out data (`related_raptor_hal_nn_api.md` §5, `test_harness_impact.md` row 6).
- **Classifier taps are not ours** on a camera (`related_raptor_hal_nn_api.md` §4).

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
| H8 | The `environment` profile removes hum, thumps and wind while preserving events and ambience; single-channel wind/thump detectors are accurate enough to gate the reduction | Mode 1 rows (`test_harness_impact.md` rows 10-11) on the R4 corpus | Needs the corpus |
| H9 | The governor degrades without audible glitches under a budget cut, and admission control protects the protected stages | `test_harness_impact.md` row 13 | New axis |
| H10 | (Deferred, NVR out of scope) An NVR stream processor would give better recordings than edge-only at lower camera cost | NVR rows 15-17 if ever pursued | Limited by the RTSP codec; most users have no NVR step |
| H11 | v2 `info` metrics find regressions earlier | harness stage reading `info` | Report-only |

Footprint baseline for all comparisons: gate §8b and the current CI baseline; the target is "no growth without a measured gain".

## 10. Build, packaging, test and CI
- **Flavours:** `core` for cameras (default, one object for all SoCs) and add-ons outside it. A host build already exists for the harness; an NVR flavour is deferred (section 5.2). No per-SoC builds. Module opt-out for size is a Thingino packaging choice and must keep the 19/27-name contract each target's `libimp` needs.
- **Symbol versioning:** keep the version script; add an `APX_1` node for v2 symbols.
- **Harness:** the stages and rows in `test_harness_impact.md` plus a **scenario test per rule** and a **capability-matrix job** running unit and golden-vector tests under each kernel tier available in QEMU.
- **Perf model gap:** only XBurstR2/howvec exists. Before any K1/K2 kernel merges, extend the QEMU model (SIMD weights defined and justified) or require an on-camera measurement; report-only until pre-registered.
- **Risk of the scene layer:** a shared implementation changes what each stage sees; v1 output of NS/AGC/AEC stays within tolerance of today's on golden vectors until a deliberate, gated change says otherwise.

## 11. Phases (each ships alone, gated by existing rules)

| Phase | Content | Gate |
|---|---|---|
| P0 | Close v1 gaps: parser keys (item 22), NULL-`far` guard (25), AGC modes (24), HPF rate/cutoff (26), 27-name ABI check, caller-shape conformance stage; **streamer-neutral JSON policy schema and reference parser; Natural/Voice preset table and the talkback auto-switch in the Raptor and Prudynt adapters** | unit tests + new harness stages; gate rows unchanged |
| P1 | `tunables.h`, rule template, registry generator; move one stage's guards into tables with scenario tests; no output change | bit-identical on golden vectors; F/P rows no worse |
| P2 | `scene.c` shared feature code, per stage; NS and AGC first | output within tolerance; F2/P1 improve or stay |
| P3 | Capability probe and kernel table, K0 only | bit-identical; P rows no worse |
| P4 | v2 chain API (`apx_*`, `APX_1`): profiles, ordering, `info` (`ref` optional) | dlsym-surface test; v1 untouched |
| P5 | Governor, admission control, implementation registry (fallback, add-on manifest, budget refusal) | budget-cut and add-on rows |
| P6 | `environment` profile candidate (hum, thump and wind detectors and reduction) | R4 corpus (dev and sealed), pre-registered Mode 1 rule |
| P7 | (Reserved) | NVR packaging is out of scope (D7); phase number kept so references stay stable |
| P8 | AEC 32/48 kHz candidate (H3) | fresh held-out sets, pre-registered rule |
| P9 | K2 SIMD kernels | pre-registered perf rule, SIMD perf model |
| P10 | CPU-ML estimator plugin (M1) | sealed sets once, quantised-path gate, CPU budget row |

## 12. Decisions needed
Decided so far: D1-D9 (`product_requirements.md` §3), including edge-first placement (D7), standard RTSP codecs (D8) and JSON policy (D9). Still open:
1. **Policy details:** the JSON schema, its fixed path, and ownership of the reference parser.
2. Is the **scene-feature layer** wanted (it changes every stage's internals), or only the rule tables?
3. **v2 chain API and governor:** now or after P0-P3? Who consumes the chain first (OpenIMP or a streamer)?
4. **SoC scope for optimisation** (T10 unexamined; T20 3.9.0 has no API) and who fills the capability matrix.
5. **Fixed point (K1) and SIMD (K2):** measure first (extend the perf model or measure on cameras)?
6. **ML plugin (M1):** now, or after the NN stack has state tensors and an audio lane?
7. **Pre-registration:** which rows of `test_harness_impact.md` become gates, and how Mode 1 is defined as a measurable clause.
8. **Source of truth and the OpenIMP branch (opened 2026-12-10).** The local OpenIMP branch `audio-fx-layer` embeds a renamed copy of this repository's algorithms and stops loading `libaudioProcess.so`; the 2026-12-09 proposal froze this repository. The maintainer constraint (works under the vendor `libimp` or OpenIMP; OpenIMP lacks T32, T33, ZRT) makes that a fork risk. **Confirmed 2026-12-10 (user, for the maintainers): some cameras will not use OpenIMP at all**, so the library must keep receiving the improvements; freezing it is ruled out and option (a) follows. **Direction (user, 2026-12-10: "I would imagine OpenIMP starts to call this library"): OpenIMP loads `libaudioProcess.so` again instead of embedding a copy**, as it did before the `audio-fx-layer` branch; that branch's embedded `src/audio/fx` copy would then be retired, not synced. Consequences: there is one code path for every caller; everything OpenIMP needs beyond today's exports (stream-rate HPF, one effect chain, any hum stage) becomes an **additive export found with `dlsym`** (OpenIMP already probes `audio_process_drc_create`), so the additive-export mechanism is the main path, not a side option; AGC `mode` 4 (fixed gain) is a library-side value the vendor `libimp` never passes. **Proposed shape (user, 2026-12-10: "or we expand this library to have two ABIs"): two ABIs in one library.** **v1** is the frozen vendor ABI (`src/libaudioProcess.map`, the names and call shapes the vendor `libimp` and today's OpenIMP use; `scripts/check_abi.sh` keeps it exact). **v2** is a native ABI for OpenIMP and streamers: explicit sample rate, one chain handle, modes and profiles, no 10 ms/80-160-sample or state-pointer conventions; it is the `architecture_v2.md` chain API. Both are thin layers over **one shared algorithm core**, so there is still a single home and the `fx-equiv`-style parity question disappears. Recommended packaging: **the same `libaudioProcess.so`** (Thingino packages one build for all SoCs, N1; the vendor `libimp` never looks up v2 names; a separate `.so` would be loaded only by new callers and would duplicate or link the core), with v2 symbols in their own version node in the linker map. Constraints it must meet: OpenIMP must detect v2 with `dlsym` and **fall back to v1 (or its own code) when the installed library is older**, because Thingino currently packages the oracle `475278e`; v1 behaviour never depends on v2 state; footprint and cycles are measured per ABI (gate F and P rows). Not yet a formal maintainer decision; open: whether OpenIMP keeps its own AEC (before the branch it bundled the WebRTC AECM and only the DMIC path loaded the library's AEC) and which exports it needs first. Options: (a) this repo is the single home and OpenIMP's copy is synced from it or loads it; (b) two homes with a parity test (`fx-equiv`) as the only link. Recommended: (a). Backport list in `HANDOFF_next_session.md` step 6 (superseded: see section 14, the v2 proposal for the maintainer). v2 exports stay additive and `dlsym`-detected, which also serves vendor-`libimp` cameras once a streamer or OpenIMP calls them.
8. **Add-ons:** signatures required? Location?

## 13. Non-goals and risks
- Not replacing the NN stack, owning an accelerator, publishing rings, or changing the video side; not re-litigating spent splits or the pre-registered metrics.
- **Risks:** scene-layer coupling; heuristics growing again without the template; a governor that cannot see the classifier under the vendor `libimp`; SIMD kernels no one can measure; ML quality at 8-bit unproven; add-on RAM exceeding what small cameras have; blank capability cells (T10 in particular).

## 14. Proposal for maintainer review: the v2 ABI, and OpenIMP calling it (written 2026-12-10; not decided)
**Status.** A proposal from the project owner's direction ("OpenIMP will pair with the second ABI shape, so it won't need v1; it should call the second ABI"). The maintainer has not approved it. Nothing below is released; the code that exists is the shared core (item 1, done).

**What exists now (gate 3s, `14a1ccf`).** Every effect is a core in `src/` that takes the sample rate and its configuration as arguments (`src/core.h`): `hpf_core_*`, `lpf_core_*`, `ns_core_*`, `agc_core_*`, `hs_core_*`, `aec_core_*` (any chunk length), `drc_*`/`drc_eq_core_*`. The v1 exports are thin wrappers in `src/abi_v1.c` (vendor state overlays, 10 ms/byte-count shapes, 300 Hz at 16 kHz HPF, vendor defaults). Proven bit-identical to the commit before, host and MIPS (gate 3s result).

**Proposal.**
1. **One `libaudioProcess.so`, two ABIs.** v1 = today's `audio_process_*` names, frozen (`scripts/check_abi.sh`). v2 = new `apx_*` names (the sketch in section 4 item 8) in their own version node `APX_1` of `src/libaudioProcess.map`, implemented in a new `src/abi_v2.c` over the same core. The vendor `libimp` never looks up v2 names; v1 never depends on v2 state; Thingino still packages one build for all SoCs.
2. **What v2 takes from the caller:** explicit sample rate (8/16/32/48 kHz), any chunk length, one chain handle holding the stages, per-stage config structs with a size field (so fields can be added), the optional far-end reference. No state-pointer overlays, no 10 ms or 80/160-sample rule, no handle magic.
3. **First exports (sketch, to be fixed by the maintainer):** `apx_abi_version()`, `apx_caps()`, `apx_chain_create(cfg)`, `apx_chain_set_config(chain, stage, cfg)`, `apx_chain_process(chain, mic, ref, out, n)`, `apx_chain_free(chain)`; stages HPF, NS, AGC, howling, AEC in the order of OpenIMP's `openimp_fx_chain_process`. The hum stage is not in the list (gate 3m amendment 3: not kept as built).
4. **What this gives OpenIMP, with no change to v1:** AGC `mode` honoured, including the fixed-gain mode 4 (`compressionGaindB`, never passed by the vendor `libimp`; gate 3o); a stream-rate HPF with a default of 80 Hz (gate 3n; v1 keeps its fixed 300 Hz at 16 kHz design, §4.6 item 26); one chain call instead of per-stage calls. The neo AEC and howling are already bit-identical to OpenIMP's embedded copy (`fx-equiv`).
5. **OpenIMP side:** it calls v2 when `dlsym("apx_abi_version")` resolves, and **falls back to its own code (or v1) when it does not**, because Thingino currently packages the oracle `475278e`. The embedded `src/audio/fx` copy on `audio-fx-layer` is retired once v2 ships, not synced. OpenIMP does not use v1.
6. **Cameras that never use OpenIMP** keep the vendor `libimp` and v1, unchanged; they get the core's bug fixes and measured improvements that fit v1's call shapes, and v2 only if a streamer calls it.

**What each step must prove (rules go into `quality_gate_proposal.md` before the code):** v1 table unchanged (`tests/v1_golden.c`, `scripts/check_abi.sh`); a v2 table against OpenIMP's embedded copy for the same config (bit-identical where the algorithms are the same); footprint and cycles per ABI (gate F and P rows; v2 adds only the chain layer); a dlsym-surface test that an old library without `APX_1` makes the caller fall back.

**Questions for the maintainer.**
1. Approve two ABIs in one `.so` with v2 in its own version node, or prefer a separate `.so` for v2?
2. Is the `apx_` prefix and the chain-handle shape acceptable, or should v2 keep per-stage handles like v1 but rate-explicit?
3. Does OpenIMP keep its own AEC (before the branch it bundled the WebRTC AECM; only the DMIC path used this library's AEC)? The measured choice for the neo AEC is gate 3l.
4. Which stages and config fields must the first release contain (the list in item 3 is a proposal)?
5. May the hum stage be dropped from the chain for now (gate 3m amendment 3)?
6. Release and versioning: who tags a library that carries v2, and how does OpenIMP's build record the minimum version it needs?
