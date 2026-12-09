# Product requirements (user input), and how the current work meets them

**Owner of:** requirements that come from users and maintainers of cameras running this library. Each requirement has an id, its source, and a
status against the current documents and code. **This page records input; it does not change any gate.** A requirement becomes a gate only by a
pre-registered rule in `quality_gate_proposal.md`. Written 2026-12-09; sources U1 (a user's synthesis) and U2 (maintainer), plus unconfirmed suggestions S1-S13 (§1b).

## 1. Source U1 (one user's synthesis of a community discussion; more input may follow)
Provenance: pasted by the maintainer on 2026-12-09, "from one user (there may be more)". The discussion itself was not read.

| Id | Requirement | Status today |
|---|---|---|
| **R1** | **Two operating modes.** *Mode 1, passive surveillance / recording ("environment preservation"):* keep ambient and non-speech cues (vehicles, footsteps, alarms) and strip hardware artefacts: internal self-noise (electrical/sensor buzz, Wi-Fi RF transients) and optionally wind. *Mode 2, two-way audio / intercom ("speech isolation"):* suppress all non-voice background (babble, traffic) for intelligibility. | **Not met, not documented before this page.** NS policies 0-3 are attenuation levels aimed at speech isolation; the evaluation rewards removing environmental sound. |
| **R2** | **A simple user-facing switch** between Mode 1 and Mode 2 (a profile or flag), not only default tuning that users rarely change. Later: dynamic switching by the streamer/daemon (e.g. Raptor) when a two-way talk session starts. | **Not met.** In v1 only the application's own settings reach the library (NS on/off and level, AGC, HPF), per call. No profile concept. |
| **R3** | **HPF first.** Low-frequency camera hum can sit 30-50 dB above the wanted signal and overwhelm FFT-based NS; a clean, aggressive HPF must run before spectral estimation. | **Conflicts with the v1 call order.** `libimp` runs AEC → NS → AGC → HPF (RE doc §4); the order is fixed by the caller. Inside this library NS has no pre-filter of its own. See section 3. |
| **R4** | **Evaluation data for the surveillance case.** Public sets (DNS, VoiceBank+DEMAND, AEC Challenge) are telephony-oriented and treat environment as noise. Build a corpus: clean speech and ambient sources overlaid with recorded camera self-noise (Wi-Fi bursts, board hum) and wind noise; later usable as ML training baseline. | **Not met.** No camera self-noise or wind material exists in the repo or the sets. H6 mixes ESC-50 events as noise (the opposite of preservation). |
| **R5** | **Data discipline:** iterative development sets (about 10-12 tuning variants per round) kept apart from sealed single-use held-out sets. | **Met** (gate §3i variant budget 12; spent/sealed table in `design_and_interface.md` §5). Applies to any new corpus from R4. |
| **R6** | **Three non-negotiable gates** for any replacement of the baseline across NS, AEC, AGC, HPF: (a) quality: match or beat the baseline mean on delay-compensated metrics (Zimtohrli, ViSQOL for referenced audio; DNSMOS/AECMOS for blind captures), no catastrophic outliers, verified clean-speech *and environment* preservation; (b) footprint: stripped MIPS static RAM, peak heap, peak stack, `.text` all ≤ baseline; (c) CPU: deterministic MIPS opcode-cycle estimates, backed by on-device checks, at least as fast. | **Mostly met** (gate §3, §3a, §3b, §3c). Gaps: **environment preservation is not a gated clause**; the on-device run is a one-off per release candidate, listed as not yet done; HPF has a performance row but no quality row for hum removal. |
| **R7** | **Offline-first workflow:** fast repeatable offline harness for daily iteration; slow physical chamber/studio recordings only at milestones. | **Offline harness met.** No chamber-recording step is defined. |

## 1a. Source U2 (maintainer, 2026-12-09)
Stated in conversation: the product must support **various algorithms, including NN models**, with **priority** for some algorithms over less important ones, and
**some of this must be configurable**: for example some users prioritise BirdNET-class classification, others prioritise noise reduction.

| Id | Requirement | Status today |
|---|---|---|
| **R8** | **Selectable algorithms per function**, classical and NN (noise reduction, echo cancellation, event/species classification, ...). A function can have several implementations; the user or product chooses. | **Not met.** One fixed implementation per module; no plugin or NN path (`architecture_v2.md` §7 is a proposal). |
| **R9** | **Priority between algorithms**, configurable per user/product (e.g. classifier first, or noise reduction first). Priority decides who gets the budget and who degrades first when CPU, NPU or memory is short. | **Not met.** No scheduler or budget concept in the library; the NN daemon's scheduler is video-only so far (`related_raptor_hal_nn_api.md` §1). |
| **R10** | **Configurable**: the choices above are user-facing settings, with sensible defaults, not compile-time or developer-only. | **Not met.** Only the application's per-call settings reach the library. |

## 1b. Proposed additions (Claude's suggestions, 2026-12-09; **not confirmed by anyone**: accept, edit or strike)

| Id | Proposed requirement | Why |
|---|---|---|
| **S1** | **Two layers of priority.** *Inside the library* (its record thread): which stages run and how heavy, a degradation ladder from the user's priority list. *Across consumers* (NPU, event models, video): the scheduler in the daemon (`rai`/Raptor). Each requirement states which layer enforces it. | The library cannot schedule the NPU or see video load; the daemon cannot change a stage's internals. |
| **S2** | **Several simultaneous output profiles from one capture**, e.g. raw wideband for a classifier, Mode 1 for recording, Mode 2 for intercom. | Different consumers want opposite processing (R1, BirdNET-class models); today's chain is one in-place pipeline. The raw tap is a `rad`/`libimp`/OpenIMP change; the library side is a v2 multi-profile chain. |
| **S3** | **Degradation ladder with no glitch.** When the budget is short, drop the lowest-priority algorithm first, in a documented order, with hysteresis and click-free switching; frame-synchronous audio is never delayed by a lower-priority model. | The shared NPU is non-preemptible (`related_raptor_hal_nn_api.md` §2-§3); audio deadlines are 10-40 ms. |
| **S4** | **Resource budgets** (CPU share, RAM, flash, NPU time) per SoC class, defaulted from capabilities and overridable by the user. | One binary serves 64 MB boards and larger SoCs (`architecture_v2.md` §2). |
| **S5** | **Configuration model:** profiles plus overrides; runtime switching; validation; a capability query so a UI offers only what exists; compatibility with `webrtc_profile.ini` and the camera's own configuration. | R2, R10; users rarely change defaults, so the preset names and the defaults carry most of the value. |
| **S6** | **Model lifecycle:** package format and version, integrity hash, size budget, update independent of firmware, per-SoC blob, **mandatory fallback to the classical algorithm** when a model is missing, corrupt or too slow. | NN models are separate artefacts (`related_raptor_hal_nn_api.md` §1); a failed model must not silence the camera. |
| **S7** | **Licensing:** the core stays MIT and clean-room; every shipped model carries its licence. Some popular classifiers (BirdNET weights, to be verified) may be non-commercial only: they cannot be a default, so user-supplied models must be first-class. | A priority list is meaningless if the preferred model cannot be redistributed. |
| **S8** | **Latency per profile:** intercom low latency, recording tolerant; each algorithm declares its added delay; the profile has a budget. | NS adds 96 samples at 16 kHz today; models add more. |
| **S9** | **Supported-combination matrix and gating.** Each algorithm passes its own gate; user combinations are not individually gated, so the supported set is listed and tested. Priority is a degradation order, **not a quality weighting inside the gate**. | Combinatorics; keeps the pre-registered metrics meaningful (R6). |
| **S10** | **Observability:** which algorithm is active, why something was degraded, per-stage cost, dropped frames; PCM dump for support. | The vendor's VOXA exposes metrics and dumps; field debugging needs them. |
| **S11** | **Privacy and security:** audio stays on the device; model files are untrusted input (bounds-checked and fuzzed, as OGX does); no network use. | Cameras in homes; classifiers increase the attack surface. |
| **S12** | **Do-not-suppress classes** (e.g. smoke alarms, sirens, glass break) in every mode, with a preservation test. | A security camera that removes an alarm is a failure; ties to R1 and the classifier row in `test_harness_impact.md`. |
| **S13** | **Safe defaults:** everything off by default, opt-in features cost nothing when off, v1 callers see no change. | Footprint and compatibility gates; every effect is off by default today. |

## 1d. Decisions (maintainer, 2026-12-09)
- **D1. There is a built-in default priority, and it is configurable.** The library and product ship with a default ordering; users and integrators can change it (R9, R10). A missing or invalid user setting falls back to the default, never to "nothing runs".
- **D2. Optional models are add-ons, not part of the default image.** A model such as BirdNET is installed separately (for example on an SD card), so it does not enter the base image, the flash budget or the base footprint gate. This relaxes S7: a non-commercial licence no longer blocks the default image, but each add-on still carries its licence and the loader must not assume it is present.

Consequences recorded here (proposals, to be confirmed):
- **Discovery at runtime.** Models are found by scanning a configured location (e.g. an SD-card mount); the card can be absent at boot, removed, or inserted later. Absence means the classical path (S6 fallback), not an error.
- **Priority list entries may name something that is not installed.** The default list contains only built-in algorithms; an add-on registers itself into the list at an administrator-chosen position (or at the end by default), and is skipped silently when missing.
- **SD cards are slow and wear out.** Models are loaded once into RAM (not paged from the card per inference); the logs and PCM dumps (S10) must not default to the card; a failed read is a fallback event, not a crash.
- **Integrity and trust.** An add-on is untrusted input (S11): size limits, integrity hash, bounds-checked parser. Whether add-ons must be signed is open.
- **Footprint and gates.** The base image's gates (F, P rows) cover only built-in algorithms. Add-on models are gated by their own rows when they claim support (S9); the shared NPU/CPU budget still applies when they run (S3, S4).

**Proposed built-in default priority (not confirmed; for discussion).** From highest to lowest: (1) AEC while a two-way session is active (it protects intelligibility and prevents feedback); (2) hum/self-noise HPF; (3) noise reduction per the active profile (Mode 1 or Mode 2); (4) AGC; (5) howling suppression; (6) installed add-on classifiers. Rationale: frame-synchronous speech and recording quality first, droppable event models last, consistent with the shared-NPU rule that real-time audio never waits behind a model. Users who prioritise BirdNET move the add-on up (which, under budget pressure, makes noise reduction degrade first). **Open:** whether some stages are non-demotable (for example AEC during talkback), and what "higher priority" means numerically for budget sharing.

## 1c. Changes to existing requirements that follow
- **S7 is relaxed by D2** (add-on models need not be redistributable with the image); **S6 and S10 gain the SD-card cases** above.
- **R1/R2 become profiles**, not two hard-coded modes: Mode 1 and Mode 2 are the first two entries of a profile list; a user priority list (R9) can reorder or reweight what a profile enables.
- **R6 (gates)** applies **per algorithm and per supported combination** (S9); the three axes stay, and a new axis is needed for **budget behaviour** (S3: no audio glitch under a simulated budget cut).
- **R4 (corpus)** also serves classifier evaluation: preservation and detection rows need labelled event audio, not only noise recordings.

## 2. Consequences for the existing documents
- **Metrics.** The quality rule is speech-centric: Zimtohrli on speech plus noise (TCD-VoIP, VoiceBank+DEMAND) against the oracle's attenuation, and NS policy floors set equal to the oracle's. Mode 2 is what is measured today. Mode 1 needs its own rows (R4, R6a): hum/self-noise removal depth, preservation of non-speech events and ambience (band-wise energy and onset retention), no pumping. These are **proposals** until pre-registered (`test_harness_impact.md` row 9 is the first step).
- **Defaults.** Raptor leaves HPF, NS and AGC off, so on a default camera Mode 1 already holds by omission; the requirement matters when a user enables NS for recordings.
- **Wind.** Not handled by any stage. Candidate approaches (low-frequency coherence or spectral-slope detection, a dedicated filter) are hypotheses, to be scoped against R4 data.
- **Ordering (R3).** Options inside constraints: (1) in v1, the library cannot reorder the caller's chain; an HPF *inside* the NS stage (a front-end filter on its input, with matching delay compensation) is possible without an ABI change but changes NS output and latency, so it needs a gated candidate; (2) the application enables the existing HPF and accepts that it runs after NS (the camera's own order); (3) a v2 chain (`architecture_v2.md`) can order stages freely and is the clean answer.
- **Mode switch (R2).** In v1 the library sees only the calls it is given: a mode could be expressed as the NS policy plus HPF/AGC enables set by the application, with a documented preset table (a documentation and Raptor-config change, no code). A true profile (NS floors, time constants, AEC aggressiveness per mode) is a v2 feature.

## 3. Open questions for the maintainer and the user community
0. **Priority semantics (R9, S1, S3, D1):** the default list is proposed in §1d; is priority an ordered list (strict), weights, or named presets? Are some stages non-demotable? Who owns the user-facing setting (Thingino config, Raptor, the WebUI) and where is it stored?
1. Which behaviours define Mode 1 as a measurable clause: hum/self-noise removal depth, event preservation, no speech loss, wind reduction? Thresholds?
2. Is wind in scope for the first Mode 1 candidate, or only self-noise?
3. Who can record camera self-noise and wind (which cameras and SoCs, which conditions), under which licence, so the corpus can be published?
4. Should the first HPF/NS ordering change be an in-stage front-end filter (v1) or wait for the v2 chain?
5. Do the application and the daemon (Raptor, OpenIMP) want a per-mode preset or a library-level profile?
