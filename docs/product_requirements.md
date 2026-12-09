# Product requirements, decisions and their status

**Owner of:** requirements from users and the maintainer, the decisions taken on them, and their status against the current code and documents.
**This page records input; it changes no gate.** A requirement becomes a gate only through a pre-registered rule in `quality_gate_proposal.md`; harness and metric
consequences are listed in `test_harness_impact.md`, the design response in `architecture_v2.md`, external resources in `resources.md`. Written 2026-12-09.

## 1. Sources
- **U1:** one user's synthesis of a community discussion, pasted by the maintainer ("one user, there may be more"). The discussion itself was not read.
- **U2:** the maintainer, in conversation (algorithm variety, priorities, configurability).
- **S1-S13:** suggestions by the documentation author. **Unconfirmed**: accept, edit or strike each (section 4).

## 2. Requirements

| Id | Source | Requirement | Status today |
|---|---|---|---|
| **R1** | U1 | **Two operating modes.** *Mode 1, passive surveillance/recording (environment preservation):* keep ambient and non-speech cues (vehicles, footsteps, alarms); strip hardware artefacts: self-noise (electrical/sensor buzz, Wi-Fi RF transients) and optionally wind. *Mode 2, two-way/intercom (speech isolation):* suppress all non-voice background for intelligibility. | **Not met.** NS policies 0-3 are attenuation levels aimed at speech isolation; evaluation rewards removing environmental sound. |
| **R2** | U1 | A simple **user-facing switch** (profile or flag) between the modes, not only default tuning; later, dynamic switching by the streamer/daemon (e.g. Raptor) when a two-way session starts. | **Not met.** Only the application's per-call settings reach the library. |
| **R3** | U1 | **HPF first:** camera hum can sit 30-50 dB above the wanted signal and overwhelm FFT-based NS; a clean, aggressive HPF must run before spectral estimation. | **Conflicts with v1.** `libimp` fixes the order AEC → NS → AGC → HPF (RE doc §4); the library cannot reorder it. |
| **R4** | U1 | **Evaluation data for surveillance.** Public telephony sets treat environment as noise; build a corpus from clean speech and ambient sources overlaid with recorded camera self-noise and wind; later usable as ML training data. | **Not met.** No self-noise or wind material; H6 mixes ESC-50 events in as noise. Candidate sources: `resources.md`. |
| **R5** | U1 | **Data discipline:** development sets (about 10-12 tuning variants per round) kept apart from sealed single-use held-out sets. | **Met** (gate §3i budget of 12; `design_and_interface.md` §5). Applies to any R4 corpus. |
| **R6** | U1 | **Three non-negotiable gates** for any replacement of the baseline: quality (match/beat on delay-compensated metrics, no catastrophic outliers, clean-speech *and environment* preservation), footprint (static RAM, peak heap, peak stack, `.text` ≤ baseline), CPU (deterministic opcode-cycle estimates backed by on-device checks). | **Mostly met** (gate §3, §3a, §3b). Gaps: environment preservation is not a gated clause; the on-device run is a one-off per release candidate and not yet done; no quality row for hum removal. |
| **R7** | U1 | **Offline-first workflow:** fast offline harness for daily iteration, slow chamber recordings only at milestones. | Offline harness met; no chamber-recording step defined. |
| **R8** | U2 | **Selectable algorithms per function**, classical and NN (noise reduction, echo cancellation, event/species classification, ...). | **Not met.** One fixed implementation per module; no plugin or NN path. |
| **R9** | U2 | **Priority between algorithms**, configurable per user/product (some prioritise BirdNET-class classification, others noise reduction); priority decides who gets the budget and who degrades first. | **Not met.** No budget or scheduler concept in the library; the NN daemon's scheduler is video-only. |
| **R10** | U2 | The choices above are **user-facing settings** with sensible defaults. | **Not met.** |

## 3. Decisions (maintainer, 2026-12-09)
- **D1.** There is a **built-in default priority**, and it is **configurable**. A missing or invalid setting falls back to the default, never to "nothing runs".
- **D2.** Optional models (BirdNET and similar) are **add-ons installed separately, for example on an SD card**, not part of the default image. They do not enter the base image, flash budget or base footprint gate.

**Consequences of D2 (proposals, to be confirmed):**
- **Discovery at runtime** by scanning a configured location; the card may be absent at boot, removed or inserted later; absence means the classical path, never an error.
- **RAM is the hard limit, not licence.** BirdNET V2.4 is about **36.4 MB as an FP32 TFLite file** (no INT8 size found; `resources.md`), while a T41 camera has about 13.5-17.5 MB free with the full stack. Therefore the **add-on manifest must declare its RAM** (and flash/NPU needs), and **install or load must refuse a model that does not fit** the budget (S4). "Loaded once into RAM" only holds for models that fit.
- **SD cards are slow and wear out:** load once, never page per inference; logs and PCM dumps do not default to the card; a failed read is a fallback event.
- **Add-on licences** no longer block the image (BirdNET's models are CC BY-NC-SA per its listings; read the upstream licence file), but each add-on carries its licence in the manifest. Add-ons are untrusted input (S11); whether they must be signed is open.
- **Gates:** the base image's gates cover built-in algorithms only; an add-on that claims support is gated by its own rows (S9) and still shares the CPU/NPU budget.

## 4. Suggestions awaiting confirmation (S1-S13)

| Id | Proposal | Why |
|---|---|---|
| **S1** | **Routing and budget priority are separate things.** *Routing* decides which tap a consumer reads (raw, Mode 1, Mode 2); *budget priority* decides who gets CPU/NPU/RAM and who degrades first. "Prioritise BirdNET" is mostly a routing choice (give it the raw pre-NS tap) plus a budget share; it does not mean "degrade NS first". | Conflating them sends users to the wrong mechanism. |
| **S2** | **Priority is enforced in three places**, each by a different component (section 5). | The library cannot schedule the NPU or see video load; the daemon cannot change a stage's internals. |
| **S3** | **Degradation ladder with no glitch:** when the budget is short, the lowest-priority algorithm drops first, in a documented order, with hysteresis and click-free switching; frame-synchronous audio is never delayed by a lower-priority model. | Non-preemptible shared NPU; audio deadlines of 10-40 ms (`related_raptor_hal_nn_api.md`). |
| **S4** | **Resource budgets** (CPU share, RAM, flash, NPU time) per SoC class, defaulted from capabilities, overridable; add-on manifests declare their needs (D2). | One binary serves 64 MB boards and larger SoCs. |
| **S5** | **Configuration model:** profiles plus overrides; runtime switching; validation; a capability query so a UI offers only what exists; compatibility with `webrtc_profile.ini` and the camera's configuration. | R2, R10. |
| **S6** | **Model lifecycle:** package format and version, integrity hash, size budget, update independent of firmware, per-SoC blob, **mandatory classical fallback** if a model is missing, corrupt or too slow. | A failed model must not silence the camera. |
| **S7** | **Licensing:** core stays MIT and clean-room; every shipped model carries its licence; user-supplied models are first-class (relaxed by D2). | |
| **S8** | **Latency per profile:** intercom low, recording tolerant; each algorithm declares its added delay. | NS adds 96 samples at 16 kHz today. |
| **S9** | **Supported-combination matrix and gating:** each algorithm passes its own gate; user combinations are not individually gated, so the supported set is listed and tested. Priority is a degradation order, **not a quality weighting inside the gate**. | Keeps pre-registered metrics meaningful. |
| **S10** | **Observability:** active algorithm, why degraded, per-stage cost, dropped frames; PCM dump for support (not to the SD card by default). | Field debugging. |
| **S11** | **Privacy and security:** audio stays on the device; model files are untrusted input (bounds-checked, fuzzed); no network use. | |
| **S12** | **Do-not-suppress classes** (smoke alarms, sirens, glass break) in every mode, with a preservation test. | A security camera that removes an alarm has failed. |
| **S13** | **Safe defaults:** everything off by default, opt-in features cost nothing when off, v1 callers see no change. | Footprint and compatibility gates. |
| **S14** | **Multiple simultaneous output profiles from one capture** (raw wideband for a classifier, Mode 1 for recording, Mode 2 for intercom). | Different consumers want opposite processing; the raw tap is a `rad`/`libimp`/OpenIMP change, the library side is a v2 multi-profile chain. |

## 5. Where priority is held and enforced (the single configuration)
There must be **one priority configuration** (the default plus user overrides); its owner and storage are open (Thingino config, Raptor config, WebUI). It reaches three enforcement points:

| Layer | What it controls | How it learns its share |
|---|---|---|
| **A. This library** (record thread: HPF, AEC, NS, AGC, HS and, in v2, CPU-ML plugins) | Which stages run and how heavy; degradation order | **v2 callers:** a profile/budget call on the chain (`architecture_v2.md` §4). **Vendor `libimp` (v1):** no priority channel exists; the application translates the priority list into the per-call settings the ABI has (NS on/off and level, AGC, HPF enables). The only library-side alternative is reading a configuration file from a fixed location (the AEC INI path proves file configuration works, but NS and AGC have no path today); that adds **global, process-wide state to the library** and is listed as an option with that trade-off, not a recommendation. |
| **B. NPU and event models** | Which model runs next on the shared accelerator, rates, who is dropped | The daemon's scheduler (`rai`/Raptor, `related_raptor_hal_nn_api.md`); needs a priority and latency budget in the manifest, which the NN stack does not have yet. |
| **C. Routing** | Which consumer reads which tap/profile | `rad`/`libimp`/OpenIMP (raw tap) and the v2 chain (output profiles). |

Layer A cannot see layers B or C: under the vendor `libimp` there is **no input to the library that says "an add-on classifier is running, degrade NS"**. Budget sharing between a classifier and the DSP chain therefore has to be decided where both are visible: the application or daemon, which then sets the library's per-call settings.

**Proposed built-in default priority (for discussion; not decided):** (1) AEC while a two-way session is active; (2) hum/self-noise HPF; (3) noise reduction per the active profile; (4) AGC; (5) howling suppression; (6) installed add-on classifiers. Rationale: frame-synchronous speech and recording quality first, droppable event models last. A user who prioritises BirdNET moves the add-on up and gives it the raw tap. The default list contains only built-in algorithms; an add-on registers itself at the end of the list unless the administrator places it.

## 6. Consequences for the existing work
- **R1/R2 become profiles**, with Mode 1 and Mode 2 as the first two entries; a priority list (R9) decides what a profile may enable under budget pressure.
- **R6 gates apply per algorithm and per supported combination** (S9), plus a budget-behaviour axis (S3: no audio glitch under a simulated budget cut); the three gate axes stay.
- **R4 also serves classifier evaluation:** labelled event audio is needed, not only noise recordings.
- **Harness rows** for all of this are in `test_harness_impact.md` (rows 9-14); none is pre-registered.
- **Raptor leaves HPF, NS and AGC off by default**, so Mode 1 already holds by omission on a default camera.

## 7. Open questions
**For the maintainer**
1. **Confirm or change the proposed default priority order**, and say whether any stage is **non-demotable** (for example AEC during talkback).
2. Which of **S1-S14** to accept, edit or strike.
3. Priority semantics: strict ordered list, weights or named presets? Owner and storage of the single configuration?
4. Do add-ons need signatures? Where is the add-on location (SD mount path)?

**For the user community**
5. Which behaviours define Mode 1 as a measurable clause: hum/self-noise removal depth, event preservation, no speech loss, wind reduction? Thresholds? Is wind in scope for the first candidate?
6. Who can record camera self-noise and wind (cameras, SoCs, conditions), under which licence, so the corpus can be published?
7. Should the first HPF/NS ordering change be an in-stage front-end filter (v1) or wait for the v2 chain?
