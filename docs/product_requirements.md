# Product requirements, decisions and their status

**Owner of:** requirements from users and the maintainer, the decisions taken on them, and their status against the current code and documents.
**This page records input; it changes no gate.** A requirement becomes a gate only through a pre-registered rule in `quality_gate_proposal.md`; harness and metric
consequences are in `test_harness_impact.md`, the design response in `architecture_v2.md`, external resources in `resources.md`. Written 2026-12-09.

## 1. Sources
- **U1:** one user's synthesis of a community discussion, pasted by the maintainer ("one user, there may be more"). The discussion itself was not read.
- **U2:** the maintainer (algorithm variety, priorities, configurability).
- **U3:** the maintainer: other streamers exist (Prudynt, TIMPS), so the solution must be pluggable, not Raptor-specific.
- **U4:** the maintainer: consider running the processing **on an NVR** instead of, or in addition to, the camera. Answered by D7/D8: edge first, NVR out of scope.
- **S1-S14:** suggestions by the documentation author, now decided (D5).

## 2. Requirements

| Id | Source | Requirement | Status today |
|---|---|---|---|
| **R1** | U1 | **Two operating modes.** *Mode 1, passive surveillance/recording (environment preservation):* keep ambient and non-speech cues (vehicles, footsteps, alarms); strip hardware artefacts: self-noise (electrical/sensor buzz and hum, Wi-Fi RF transients, low-frequency thumps) and **wind** (in scope, D10). *Mode 2, two-way/intercom (speech isolation):* suppress all non-voice background for intelligibility. | **Not met.** NS policies 0-3 are attenuation levels aimed at speech isolation; evaluation rewards removing environmental sound. |
| **R2** | U1 | A simple **user-facing switch** between the modes, not only default tuning; later, automatic switching by the streamer when a two-way session starts. | **Not met.** Only the application's per-call settings reach the library. |
| **R3** | U1 | **HPF first:** camera hum can sit 30-50 dB above the wanted signal and overwhelm FFT-based NS; a clean, aggressive HPF must run before spectral estimation. | **Conflicts with v1** (`libimp` fixes the order AEC → NS → AGC → HPF), **and the existing HPF is a fixed 300 Hz design for 16 kHz that ignores the caller's cutoff** (§4.6 item 26): too high for Mode 1 (it strips vehicle and footstep energy), wrong at other rates. |
| **R4** | U1 | **Evaluation data for surveillance:** clean speech and ambient sources overlaid with recorded camera self-noise and wind; later usable as ML training data. | **Partly met.** A private local corpus of lossless camera recordings exists (quiet room, speech, claps; `field_corpus.md`), with measurements in `field_observations.md` (valid ones on the Noorio T110); **no wind, no thump, no publishable set**; H6 still mixes ESC-50 events in as noise. Candidate public sources: `resources.md`. |
| **R5** | U1 | **Data discipline:** development sets (about 10-12 variants per round) apart from sealed single-use held-out sets. | **Met** (gate §3i; `design_and_interface.md` §5). Applies to any R4 corpus. |
| **R6** | U1 | **Three non-negotiable gates** for any replacement of the baseline: quality (match/beat on delay-compensated metrics, no catastrophic outliers, clean speech *and environment* preserved), footprint (static RAM, peak heap, peak stack, `.text` ≤ baseline), CPU (deterministic cycle estimates backed by on-device checks). | **Mostly met** (gate §3, §3a, §3b). Gaps: environment preservation is not a gated clause; on-device run not yet done; no hum-removal quality row. |
| **R7** | U1 | **Offline-first workflow:** fast offline harness daily, slow chamber recordings at milestones. | Offline harness met; no chamber step defined. |
| **R8** | U2 | **Selectable algorithms per function**, classical and NN. | **Not met.** |
| **R9** | U2 | **Priority between algorithms**, configurable (some users prioritise BirdNET-class classification, others noise reduction); priority decides who gets the budget and who degrades first. | **Not met.** |
| **R10** | U2 | The choices are **user-facing settings** with sensible defaults. | **Not met.** |
| **R11** | U3 | **Streamer-neutral:** works with Raptor, Prudynt, TIMPS and future streamers without any one streamer's configuration or daemons being required. | **Partly met in v1** (every streamer reaches the library through IMP: `libimp` or OpenIMP; Prudynt's audio class uses the IMP audio API, TIMPS not read). **Not met for policy** (no streamer-neutral configuration exists). |
| **R12** | U4 | **Placement:** processing runs **on the camera (edge)** (D7). An NVR option is **out of scope** and kept open architecturally. | **Edge: met in principle** (the library is on the camera); NVR: **deferred**. |

## 3. Decisions
Maintainer decisions are marked M; **delegated** decisions were handed to the documentation author with the advisor's recommendation or a stated principle, and stay open to community feedback.

| Id | Decision |
|---|---|
| **D1** (M) | There is a **built-in default priority**, and it is **configurable**. A missing or invalid setting falls back to the default, never to "nothing runs". |
| **D2** (M) | Optional models (BirdNET and similar) are **add-ons installed separately, for example on an SD card**, not part of the default image. |
| **D3** (M) | The **proposed default order is accepted**: (1) AEC while a two-way session is active; (2) hum/self-noise HPF; (3) noise reduction per the active profile; (4) AGC; (5) howling suppression; (6) installed add-on classifiers. "Protected" (D4) is a separate attribute and changes the effect of the order slightly. |
| **D4** (delegated; advisor's recommendation adopted) | **Protected stages (never demoted at runtime):** AEC while the speaker plays; HS while the speaker plays (where wired); HPF and AGC (about 0.1 % of a core each at 16 kHz, so demoting saves nothing and audibly changes the sound; they change only with the profile). **Demotable:** NS (step the policy down with a ramp, never cut hard) and add-on models (always first). **Alarm preservation (S12) is a constraint on NS in every profile, not a stage.** **Enforced by admission, not at runtime:** the protected stages' budget is reserved when an add-on is enabled or loaded, and the add-on is refused or paused rather than a protected stage demoted; during talkback on small SoCs add-ons will often pause, and the status says so (S10). Under the vendor `libimp` the streamer adapter enforces it. |
| **D5** (delegated; chosen by the best-security-camera-experience principles) | **S1-S14 are all accepted**, with the edits in section 4. Principles: correct with zero configuration; recordings are evidence (never lose events or alarms); talkback just works (no echo, no squeal, automatic switching); never fail silently; one simple control, everything else under Advanced; no regression on a firmware update. |
| **D6** (M) | The **policy is streamer-neutral and pluggable** (R11): one schema owned at firmware level by Thingino, not in any streamer's configuration, with a small dependency-free C reference parser that any streamer links; each streamer writes an adapter (section 5). Share libraries, not cross-streamer daemons (the precedent of raptor-hal #30). |
| **D7** (M) | **Edge first; the NVR option is out of scope** but is kept open in the architecture. Reasons: most users use **go2rtc and WebRTC** or proprietary ecosystems (**HomeKit, Matter**), where no NVR-side processing exists; an NVR integration would be a **secondary integration (LightNVR, Frigate)**, reasonable only if the software can be packaged for an NVR. The recommended split (edge: AEC, HS, HPF, talkback; NVR: heavy NS, classifiers, reprocessing) is therefore **not adopted** now. |
| **D8** (M) | **Transport is standard RTSP with the codecs the cameras already offer (AAC, Opus, G.711 and others).** No special audio transport (for example raw L16) is added for any purpose. |
| **D9** (M) | **The policy format is JSON.** |
| **D10** (M) | **Wind noise is in scope for Mode 1, alongside electronic hum and thumping** (low-frequency thumps; the exact thump sources, for example camera mechanics or electronics, are to be defined from recordings). All three are **artefact classes** to reduce while preserving vehicles, footsteps, alarms and speech. |

**Maintainer constraint (relayed and confirmed 2026-12-10, not yet a numbered decision):** keep everything compatible with the vendor libraries. This library must work under **either** caller: the vendor `libimp` with our `libaudioProcess.so`, or OpenIMP, which bundles part of the chain itself. OpenIMP does not support all SoCs (not yet at parity on T32, T33, ZRT and others), so on those cameras the vendor `libimp` plus this library has to keep working. Consequence: where the vendor documents describe behaviour of the vendor path (for example the AEC's built-in HPF, §4.6 item 29), parity under the vendor `libimp` is checked before a new behaviour is added.

**Consequences of D2:** discovery at runtime by scanning a configured location (the card may be absent at boot, removed or inserted later; absence means the classical path); **RAM is the hard limit** (BirdNET V2.4 is about 36.4 MB as an FP32 TFLite file against 13.5-17.5 MB free on a T41 camera; `resources.md`), so the **add-on manifest declares RAM, flash, NPU/CPU need, licence and version, and install or load is refused if it does not fit**; SD cards are slow and wear out (load once, never page per inference; logs and PCM dumps do not default to the card); add-ons carry their licence (BirdNET models are CC BY-NC-SA per its listings, read the upstream file), are untrusted input (S11), and are gated by their own rows when they claim support (S9). Whether add-ons must be signed is open.

## 4. Suggestions S1-S14: status and the edits that apply (D5)

| Id | Proposal | Status and edit |
|---|---|---|
| **S1** | **Routing and budget priority are separate.** *Routing* decides which tap a consumer reads; *budget priority* decides who gets CPU/NPU/RAM and who degrades first. "Prioritise BirdNET" is mostly routing (the raw tap) plus a budget share, not "degrade NS first". | accepted |
| **S2** | Priority is enforced in three places by different components (section 5). | accepted |
| **S3** | **Degradation ladder with no glitch**: lowest priority drops first with hysteresis and click-free switching; frame-synchronous audio is never delayed by a lower-priority model. | accepted; a requirement for the v2 chain (phases P4/P5), not near-term work |
| **S4** | Resource budgets (CPU share, RAM, flash, NPU time) per SoC class; add-on manifests declare needs. | accepted; **budgets are automatic, not a user setting** |
| **S5** | Configuration model: profiles plus overrides, runtime switching, validation, capability query, compatibility with `webrtc_profile.ini` and the camera's configuration. | accepted; **user-facing: one setting "Audio: Natural (default) / Voice / Custom"**; priority list, budgets and overrides under Advanced; add-ons appear only when installed |
| **S6** | Model lifecycle: package, version, integrity hash, size budget, update independent of firmware, per-SoC blob, **mandatory classical fallback**. | accepted |
| **S7** | Licensing: core stays MIT and clean-room; every shipped model carries its licence; user-supplied models first-class. | accepted (relaxed by D2) |
| **S8** | Latency per profile: intercom low, recording tolerant; each algorithm declares added delay. | accepted |
| **S9** | Supported-combination matrix; priority is a degradation order, **not a quality weighting inside the gate**. | accepted; **the UI offers only supported combinations** |
| **S10** | Observability: active algorithm, why degraded, per-stage cost, dropped frames; PCM dump not to the SD card by default. | accepted; **status visible to the user**, for example "bird detection paused: talkback active" |
| **S11** | Privacy and security: audio stays on the device, model files untrusted (bounds-checked, fuzzed), no network use by the library. | accepted |
| **S12** | **Do-not-suppress classes** (smoke alarms, sirens, glass break) in every mode, with a preservation test. | accepted (a constraint on NS, D4) |
| **S13** | Safe defaults: everything off, opt-in costs nothing when off, v1 callers unchanged. | accepted, **split**: *library:* no behaviour change for v1 callers; *product default:* **Natural (Mode 1) for recording and live view, with an automatic switch to Voice while talkback is active** |
| **S14** | Several simultaneous output profiles from one capture. | accepted as an **internal capability, never a user setting** |

**Shippable in v1 with no new DSP:** until a Mode 1 candidate passes the gates, "Natural" means today's effects-off chain (about Mode 1 by omission); talkback turns on the existing AEC/NS/AGC through IMP calls and turns them off afterwards. Both Raptor (`rad` ties AEC to the speaker) and Prudynt (`IMPBackchannel`) already know when talkback is on. This needs a test that **the pre-talkback settings are restored**.

## 5. Where priority and placement are held and enforced

One **streamer-neutral policy** (D6) holds: profiles, the default order and protected set (D3, D4), the add-on location and budgets. Its owner is Thingino at firmware level; storage and format (JSON, D9; the fixed path is open). It reaches these enforcement points:

| Layer | What it controls | How it learns its share |
|---|---|---|
| **A. This library** (camera record thread) | Which stages run and how heavy; degradation order | **v2 callers:** a profile/budget call on the chain (`architecture_v2.md`). **Vendor `libimp` (v1):** no priority channel exists; the **streamer adapter** translates the policy into the per-call settings the ABI has (NS on/off and level, AGC, HPF enables) and signals talkback with the IMP enable/disable calls. **The library never overrides explicit caller settings.** Reading the policy file itself is possible only for parameters the v1 ABI cannot carry, or in v2, and adds process-wide state (a trade-off, not a default). |
| **B. NPU and event models** | Which model runs next on the shared accelerator | The NN scheduler (`rai` for Raptor; other streamers link `libraptor_hal_nn`); needs a priority and latency budget in the manifest, which the NN stack does not have yet. |
| **C. Routing** | Which consumer reads which tap/profile | `rad`/`libimp`/OpenIMP and the streamers (raw tap, extra audio tracks). |

**Adapter duties per streamer:** map its UI/config onto the schema; signal talkback (IMP calls in v1, a profile call in v2); read the same schema for its NN host. **To verify before claiming support:** which `IMP_AI_Enable*` calls Prudynt's `IMPAudio` makes; TIMPS's audio path is unread (an earlier repository search returned an unrelated project, so TIMPS is not cited).

Under the vendor `libimp` there is **no input to the library that says "an add-on classifier is running, degrade NS"**: budget sharing between a classifier and the DSP chain is decided where both are visible (the streamer adapter or the daemon).

## 6. Placement (U4, D7, D8)
Processing runs on the camera. The NVR idea (cameras send unfiltered audio, the NVR decodes, processes and re-encodes) is **out of scope for now**: most users go through go2rtc/WebRTC or HomeKit/Matter, where nothing downstream can process the audio, and an NVR integration (LightNVR, Frigate) would be secondary. Because the stream is standard RTSP with the cameras' normal codecs (D8), an NVR would receive lossy, sometimes narrowband audio and could not take over echo cancellation (no speaker reference). The architecture keeps the option open at near-zero cost (`architecture_v2.md` §5.2); it consequently makes the **camera's own defaults (Natural, Voice during talkback) the product**.

## 7. Consequences for the existing work
- **R1/R2 become profiles**; the priority list (R9) decides what a profile may enable under budget pressure.
- **R6 gates apply per algorithm and per supported combination** (S9), plus a budget-behaviour axis (S3); the three axes stay.
- **R4 also serves classifier evaluation:** labelled event audio is needed.
- **Harness rows** for all of this are in `test_harness_impact.md` (rows 9-20; 15-17 deferred with the NVR option); none is pre-registered.
- **D10 consequences:** wind and low-frequency thumps overlap the band where vehicles and footsteps live, so they cannot be handled by a fixed high-pass (which is also wrong for Mode 1, §4.6 item 26): they need **detectors** (wind-like and thump-like statistics) that gate the reduction, with the preservation rows as the counterweight. With one microphone there is no inter-microphone coherence to use, so detection relies on single-channel statistics (low-frequency energy ratio and fluctuation, non-tonal character, short high-crest low-frequency bursts); this is a hypothesis to test on the R4 corpus.
- **R3:** the HPF finding (§4.6 item 26) means the v1 preset table cannot claim a hum-removing HPF for Mode 1; Mode 1 needs a profile-dependent low cutoff plus a mains-hum notch (v2), or an NVR-side filter.
- Raptor leaves HPF, NS and AGC off by default, so Mode 1 holds by omission on a default camera.

## 8. Open questions
**For the maintainer**
1. Policy JSON schema, fixed path, and ownership of the reference parser.
2. Do add-ons need signatures? Add-on location (SD mount path)?
3. Does the community accept D4/D5 (delegated decisions)?

**For the user community**
4. Which behaviours define Mode 1 as a measurable clause (hum, thump and wind reduction depth, event preservation, no speech loss)? Thresholds? What are the thump sources?
5. Who can record camera self-noise, thumps and wind (cameras, SoCs, mounting, conditions) under which licence? Are the cameras single-microphone (assumed, unverified)?
6. Should the first HPF/NS ordering change be an in-stage front-end filter (v1) or wait for the v2 chain?
