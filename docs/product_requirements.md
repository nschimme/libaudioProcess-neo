# Product requirements (user input), and how the current work meets them

**Owner of:** requirements that come from users and maintainers of cameras running this library. Each requirement has an id, its source, and a
status against the current documents and code. **This page records input; it does not change any gate.** A requirement becomes a gate only by a
pre-registered rule in `quality_gate_proposal.md`. Written 2026-12-09.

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

## 2. Consequences for the existing documents
- **Metrics.** The quality rule is speech-centric: Zimtohrli on speech plus noise (TCD-VoIP, VoiceBank+DEMAND) against the oracle's attenuation, and NS policy floors set equal to the oracle's. Mode 2 is what is measured today. Mode 1 needs its own rows (R4, R6a): hum/self-noise removal depth, preservation of non-speech events and ambience (band-wise energy and onset retention), no pumping. These are **proposals** until pre-registered (`test_harness_impact.md` row 9 is the first step).
- **Defaults.** Raptor leaves HPF, NS and AGC off, so on a default camera Mode 1 already holds by omission; the requirement matters when a user enables NS for recordings.
- **Wind.** Not handled by any stage. Candidate approaches (low-frequency coherence or spectral-slope detection, a dedicated filter) are hypotheses, to be scoped against R4 data.
- **Ordering (R3).** Options inside constraints: (1) in v1, the library cannot reorder the caller's chain; an HPF *inside* the NS stage (a front-end filter on its input, with matching delay compensation) is possible without an ABI change but changes NS output and latency, so it needs a gated candidate; (2) the application enables the existing HPF and accepts that it runs after NS (the camera's own order); (3) a v2 chain (`architecture_v2.md`) can order stages freely and is the clean answer.
- **Mode switch (R2).** In v1 the library sees only the calls it is given: a mode could be expressed as the NS policy plus HPF/AGC enables set by the application, with a documented preset table (a documentation and Raptor-config change, no code). A true profile (NS floors, time constants, AEC aggressiveness per mode) is a v2 feature.

## 3. Open questions for the maintainer and the user community
1. Which behaviours define Mode 1 as a measurable clause: hum/self-noise removal depth, event preservation, no speech loss, wind reduction? Thresholds?
2. Is wind in scope for the first Mode 1 candidate, or only self-noise?
3. Who can record camera self-noise and wind (which cameras and SoCs, which conditions), under which licence, so the corpus can be published?
4. Should the first HPF/NS ordering change be an in-stage front-end filter (v1) or wait for the v2 chain?
5. Do the application and the daemon (Raptor, OpenIMP) want a per-mode preset or a library-level profile?
