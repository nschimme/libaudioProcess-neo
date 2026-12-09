# Forward architecture proposal (v2): profiles, a resource governor, selectable algorithms and opt-in ML on one chain that scales across SoCs

**Status: proposal (2026-12-09), not decided, nothing implemented.** Every claimed improvement is a **hypothesis** paired with the gate row or harness stage that would
measure it. Inputs: `product_requirements.md` (what users and the maintainer asked for, with the decisions D1/D2), `design_and_interface.md` (what exists),
`caller_side_reverse_engineering.md` (what callers do), `related_raptor_hal_nn_api.md` (shared NPU, taps), `resources.md` (external projects and data),
`test_harness_impact.md` (harness consequences), and the defect history in `modern_replacement_architecture.md` §4.6. Decisions needed are in section 11.

## 1. Needs

| # | Need | Source |
|---|---|---|
| N1 | Every v1 caller keeps working (vendor `libimp` 19/27 names, OpenIMP's 11); one build serves all SoCs | RE doc §4-§6; Thingino packages one build "for all Ingenic SoCs" |
| N2 | Scale across T10, T20, T21, T23, T30, T31, T32, T33, T40, T41 (and A1/C100) without per-SoC forks | the 38-build sweep covers all but **T10**; T20 3.9.0 has no NS/AEC API |
| N3 | Better quality: NS near its classical ceiling; AEC weak at 32/48 kHz; AGC `mode` ignored; vendor INI keys not parsed | design doc §3; §4.6 items 22, 24; gate §6 |
| N4 | Lower CPU and footprint; no module slower than the baseline | gate P1/F rules; AEC dominates cost |
| N5 | **Two operating profiles** (Mode 1 environment preservation, Mode 2 speech isolation) with a simple switch; hum-removing HPF ahead of spectral NS; self-noise and wind handling | `product_requirements.md` R1-R4 |
| N6 | **Selectable algorithms (classical and NN) with a configurable priority and a built-in default** | R8-R10, D1 |
| N7 | **Optional models as add-ons** (e.g. on an SD card), absent from the base image | D2 |
| N8 | Maintainable heuristics: the NS/AEC history is a series of guards added one at a time (§4.6 items 8-21) | the defect list |
| N9 | Observability (levels, ERLE, delay, speech state, active algorithm, why degraded) | S10; vendor VOXA exposes metrics |
| N10 | Support audio consumers that are not speech calls (event and species classifiers) and several consumers at once with different processing | `related_raptor_hal_nn_api.md` §4; S14 |

## 2. SoC scope and capabilities

**Scope rule:** a SoC is a v1 target only if its `libimp` calls `audio_process_*`. T20 3.9.0 does not; T10 is unexamined. Design for the capability tiers below, not chip names, so a blank cell never blocks the design.

| SoC family | `libimp` reads | Wired entry points (arch doc §4.7) | SIMD | NPU | FPU | RAM class |
|---|---|---|---|---|---|---|
| T10 | **not read** | ? | ? | none (assumed) | ? | ? |
| T20 | 3.9.0 (no NS/AEC API), 3.12.0 | aec/ns/agc/hpf (3.12.0) | ? | none | ? | ? |
| T21, T23, T30 | read | aec, ns, agc, hpf; **hs on T23** | ? (vendor VOXA note says MXU2 parts exclude T21/T23, unverified) | none | ? | ? |
| T31 | read (8 builds) | aec, ns, agc, hpf, **drc**; no hs | **MXU2** (`ojzdl`) | none (CPU) | ? | 64-128 MB camera |
| T32, T33 | read (incl. 2.1.0) | all incl. **hs, drc_eq, lpf** | MXU2 (to confirm) | **TNPU** (Uranus) | ? | ? |
| T40, T41 | read | hs, drc (T41) | **MXU3** (T41, `ojzdl`) | **NNA** (T41); T40: a "1.2.0-NN" `libimp` build exists, not examined | ? | T41 v4: about 13.5-17.5 MB free with the full stack |
| A1, C100 | read | aec, ns, agc, hpf | ? | ? | ? | ? |

Blank cells are filled from CPU manuals and toolchains before any tier is hard-coded (section 11). Two facts bound the design regardless:
- **Float already ships on every one of these SoCs** (the oracle's NS and AEC are float, and so is this library). "Some SoCs need fixed point" is a **hypothesis to measure**. The gate's model weights FP instructions 3.70 against 1.35 for others (gate §3b): float is expensive, not impossible.
- **The perf gate models one core only** (`qemu-mipsel -cpu XBurstR2` with howvec); any tier-specific kernel is unmeasured until the harness grows (section 9).

Capability **tiers**, selected by a runtime probe with a safe default: **K0** portable float C (today); **K1** fixed-point hot loops (only if measured to pay off); **K2** SIMD (MXU2/MXU3) FFT/filter kernels; **M0** no ML (default); **M1** CPU ML (plugin); **M2** NPU ML through the NN daemon (event lane only).

## 3. Fixed edges
- **v1 ABI frozen** (names, argument shapes, 10 ms and 80/160-sample conventions); v2 exports are **additive**, detected with `dlsym` (OpenIMP already probes `audio_process_drc_create`).
- **Clean-room rule**, **gate metrics and baseline rule**, **spent splits stay spent**; H6/H7 are the sealed NS sets (design doc §5).
- **The library runs inside the caller's record thread** and transforms the buffer it is given. It cannot publish rings, own the NPU, or see video load. Taps and the NN daemon live in `rad`/`libimp`/OpenIMP and Raptor.
- **One shared object for all SoCs**, so specialisation is by runtime dispatch, not separate builds. The base image stays free of add-on models (D2).

## 4. Proposed architecture

```
  Policy (one configuration: default priority + user overrides + profiles + budgets)   owner/storage: open (§11)
       |                       |                                   |
       v                       v                                   v
  Layer A: this library    Layer B: NPU/event scheduler       Layer C: routing / taps
  (record thread)          (daemon: rai/Raptor)               (rad, libimp, OpenIMP; v2 output profiles)

 Inside the library (Layer A):

   v1 ABI shim (frozen)                         v2 ABI (additive, versioned, dlsym-probed): apx_*
   audio_process_{aec,ns,agc,hpf,hs,...}        chain handle, caps, profile/budget, output profiles, info/metrics
              \                                   /
               +-------- stage adapters ---------+      each stage: create / process / reset / state_bytes / declared delay and cost
                              |
                   resource governor (v2 chain only)    applies the priority list: which stages run, how heavy, degradation ladder
                              |
                   implementation registry              per stage: classical (always present), CPU-ML plugin, other add-ons
                              |
                   scene features -> rule tables        level, noise floor, speech presence, far-end activity, echo state; one rule per defect
                              |
                   kernel table (by caps)               fft, biquad, dot/mac, resample, exp/log approximations: K0 / K1 / K2
```

**Components**

1. **Profiles (N5).** A profile is a named set of parameters for the rule tables and stages: `speech_isolation` (today's tuning, Mode 2) and `environment` (Mode 1: hum/self-noise HPF ahead of spectral NS, preservation-oriented NS floors, no pumping AGC). Profiles are data, selectable at runtime without a click (crossfade, hysteresis). In **v1** a profile is only an application-side preset of the per-call settings the ABI has (NS level, AGC and HPF enables), documented as a table. In **v2** the chain takes the profile and may **order the stages freely** (HPF first), which the frozen v1 call order does not allow.
2. **Stage interface.** HPF, AEC, NS, AGC, HS, DRC/EQ implement the same `create / process / reset / state_bytes` plus a **declared added delay and declared cost**, so the governor, the harness and the footprint tools treat them alike.
3. **Implementation registry (N6, N7).** Each stage has a **classical implementation that is always present** and may have alternatives (a CPU-ML estimator in a plugin, or add-on algorithms). Selection follows the priority policy and the capability probe; a missing, corrupt or too-slow add-on **falls back to the classical implementation** (never silence). Add-ons are discovered at runtime from a configured location (e.g. an SD-card mount), may appear or disappear, and carry a **manifest declaring RAM, flash, CPU/NPU need, licence, stage and version**; load is refused if the manifest does not fit the budget (`product_requirements.md` D2).
4. **Resource governor (N6; v2 chain only).** Holds the priority list and budgets and applies them **inside the record thread**: which stages and implementations run, how heavy, and the degradation order when the budget is short (lowest priority first, hysteresis, click-free). Frame-synchronous audio is never delayed by a lower-priority model. The governor controls only what runs in the caller's thread; cross-consumer NPU priority stays with the daemon's scheduler (layer B), and routing with layer C. Under the **vendor `libimp` there is no priority input at all** (v1): the application or daemon, which can see both the classifier and the chain, translates the priority list into the per-call settings; a library-side configuration file at a fixed location is a possible alternative at the price of process-wide state (`product_requirements.md` §5).
5. **Scene features and rule tables (N8).** One implementation of "speech presence / noise floor / far-end activity / level" (`scene.c`), instantiated **per stage in v1** (stages are called separately and share no handle) and **shared inside a v2 chain**. Heuristics become rule tables (section 6).
6. **Output profiles (N10, S14).** A v2 chain can produce several outputs from one capture (e.g. raw wideband for a classifier, `environment` for recording, `speech_isolation` for intercom). Making the raw tap *reachable* by a consumer is a `rad`/`libimp`/OpenIMP change; the library supplies the processing and a raw-preserving pass-through.
7. **Kernel table.** One function-pointer table per module family chosen at init by capability; K0 always present. A faster kernel replaces K0 only if byte-identical or within a stated tolerance on golden vectors and it wins the cycle row on a model that measures it.
8. **v2 chain API (sketch, not a final signature).** `apx_abi_version()`, `apx_caps()`, `apx_chain_create(cfg)` (rate, stage list, profile, budget, output profiles), `apx_chain_set_profile / set_policy`, `apx_chain_process(chain, mic, ref, outs, n, info)` at 10 ms multiples, `apx_chain_set_ref(...)` for a far-end that is not in `aec_frame`; `info` carries the metrics we can produce honestly (levels, clipping, AGC gain, ERL/ERLE and delay with a stability flag, speech presence, active implementations, degradation reason).

**Routing versus budget.** Two different mechanisms, kept apart in the design and the configuration: *routing* (layer C) chooses which tap/profile a consumer reads; *budget priority* (layers A and B) chooses who gets compute and who degrades first. "Prioritise BirdNET" means give it the raw tap (routing) and a share of the budget (priority), not "degrade NS first".

## 5. Default priority and configuration (D1)
The built-in default list is the proposal in `product_requirements.md` §5 ((1) AEC during a two-way session, (2) hum/self-noise HPF, (3) noise reduction per profile, (4) AGC, (5) howling suppression, (6) installed add-on classifiers), **presented as proposed, not decided**. The configuration is a single policy (default plus overrides); an invalid or missing override reverts to the default. Add-ons register at the end of the list unless placed by the administrator. Whether some stages are non-demotable is an open question.

## 6. A maintainable heuristics framework (N8)
The defect list shows how heuristics rot: each guard reacts to one failure (fall target by frame type, slow rise above 10x, gate release for low-level loopback, step boost after echo-path collapse), recorded in prose with its test elsewhere.
- **One tunables header** (`tunables.h`): every threshold, time constant and coefficient has a name, unit, range and owning rule; a lint step fails the build on new numeric literals above a threshold in rule code.
- **Rule template:** a heuristic is accepted only with (a) the defect or scenario id it fixes, (b) the metric row that justified it, (c) a scenario test that fails without it and passes with it, (d) the bound outside which it switches off.
- **Rule registry document** generated from the tables (id, defect, condition, action, test), so a maintainer sees what exists and can delete rules an ML estimator later makes redundant.
- **Scene features are the only inputs** to rules; rules never read another stage's internals.
- **Heuristic budget per stage** (count and bytes of state) tracked by the footprint gate.

## 7. Opt-in ML (N6, N7)
- **Where it lives:** a separate shared object or add-on package; the base `.so` and its footprint gate do not change. Frame-synchronous models run on the CPU (M1); event models and anything on the NPU go through the NN daemon (M2) and are **not part of this library**.
- **What it replaces first:** the **estimator** behind the rules (speech presence / noise PSD for NS, possibly the residual-echo estimate for AEC), not the chain. A bad or missing model degrades to the classical estimator, which keeps the rule layer useful and testable.
- **Add-on admission:** manifest (RAM, flash, licence, version, hash), size limit, bounds-checked loader, refusal if it does not fit. Example of why it matters: BirdNET V2.4 is about 36.4 MB as FP32 TFLite (`resources.md`), more than a T41 camera has free.
- **Constraints inherited from the NN stack:** no GRU/state tensors in the NN API today, uint8 activations, a serialized non-preemptible NPU. So M1 models stay private to a plugin until that changes, and any model needs a **quantised-path equivalence gate** and fresh held-out data (`related_raptor_hal_nn_api.md` §5, `test_harness_impact.md` row 6).
- **Classifier taps are not ours:** a raw pre-effects ring is a `rad`/`libimp`/OpenIMP change (`related_raptor_hal_nn_api.md` §4).

## 8. Quality, performance and footprint: hypotheses and the row that measures each

| # | Hypothesis | Measured by | Notes |
|---|---|---|---|
| H1 | One shared scene-feature implementation reduces `.text` and per-stage state without changing NS/AGC/AEC output beyond tolerance | gate F1-F4; B1-B3 and A-rows unchanged; bit-compare on golden clips | Stages use different time bases (80/160-sample hop, 64/128-sample blocks) |
| H2 | A shared STFT between NS and HS saves FFT cost | cycles P1/P3 per module and per chain tick | **Not** assumed for AEC (overlap-save blocks differ) |
| H3 | AEC at 32/48 kHz improves if the echo path is modelled in a 16 kHz band and the upper band is gated by the lower band's state | fresh 48 kHz held-out sets, gate A-rows, report-only 32/48 kHz M2 | Known weak spot (H9 M2 median 2.7/6.3 dB) |
| H4 | Implementing the AGC modes the oracle has (1, 3) removes a silent divergence | §4.6 item 24 test; AGC gate rows | Mode 2 is the default at 42 of 63 caller sites |
| H5 | K2 SIMD kernels cut FFT and filter cycles on T31/T41/T32/T33 | needs a SIMD-capable perf model | The gate cannot see it today |
| H6 | K1 fixed-point loops pay off on a slow-FPU core | needs a model or camera measurement of that core | Premise unproven |
| H7 | A small learned speech-presence estimator beats the classical tracker on impulsive and babble noise | sealed H6/H7 sets once, D1, CPU budget row | The +0.27 D1 spike cost 11x cycles |
| H8 | The `environment` profile removes hum/self-noise while preserving events and ambience | new Mode 1 rows (`test_harness_impact.md` rows 10-11) on the R4 corpus | Needs the corpus first |
| H9 | The governor degrades without audible glitches under a budget cut | `test_harness_impact.md` row 13 | New axis |
| H10 | v2 `info` metrics find regressions earlier | harness stage reading `info` | Report-only |

Footprint baseline for all comparisons: gate §8b and the current CI baseline; the target is "no growth without a measured gain".

## 9. Build, packaging, test and CI
- **Flavours:** `core` (default, one object for all SoCs) and optional add-ons outside the image. No per-SoC builds. Module opt-out for size is a Thingino packaging choice and must keep the 19/27-name contract each target's `libimp` needs.
- **Symbol versioning:** keep the version script; add an `APX_1` node for v2 symbols.
- **Harness:** the stages and rows in `test_harness_impact.md` (caller-shape conformance, 27-name ABI check, profile-conformance, Mode 1 and preservation rows, budget-cut axis, add-on absence/removal) plus a **scenario test per rule** and a **capability-matrix job** that runs unit and golden-vector tests under each kernel tier available in QEMU.
- **Perf model gap:** only XBurstR2/howvec exists. Before any K1/K2 kernel merges, extend the QEMU model (howvec weights for SIMD defined and justified) or require an on-camera measurement; report-only until pre-registered.
- **Risk of the scene layer:** a shared implementation changes what each stage sees; v1 output of NS/AGC/AEC stays within tolerance of today's on golden vectors until a deliberate, gated change says otherwise.

## 10. Phases (each ships alone, gated by existing rules)

| Phase | Content | Gate |
|---|---|---|
| P0 | Close v1 gaps: parser keys (item 22), NULL-`far` guard (25), AGC modes (24), 27-name ABI check, caller-shape conformance stage; document the Mode 1 / Mode 2 application preset table | unit tests + new harness stages; gate rows unchanged |
| P1 | `tunables.h`, rule template, rule-registry generator; move one stage's guards into tables with scenario tests; no output change | bit-identical on golden vectors; F/P rows no worse |
| P2 | `scene.c` shared feature code, per stage; NS and AGC first | output within tolerance; F2/P1 improve or stay |
| P3 | Capability probe and kernel table, K0 only | bit-identical; P rows no worse |
| P4 | v2 chain API (`apx_*`, `APX_1`): profiles, ordering, `info` metrics; OpenIMP probes it | dlsym-surface test; v1 untouched |
| P5 | Governor and implementation registry (classical fallback, add-on manifest, budget refusal) | budget-cut and add-on-absence rows |
| P6 | `environment` profile candidate (hum/self-noise, preservation) | R4 corpus (dev and sealed sets), pre-registered Mode 1 rule |
| P7 | AEC 32/48 kHz candidate (H3) | fresh held-out sets, pre-registered rule |
| P8 | K2 SIMD kernels | pre-registered perf rule, SIMD perf model |
| P9 | CPU-ML estimator plugin (M1) | sealed sets once, quantised-path equivalence gate, CPU budget row |

## 11. Decisions needed
1. **Default priority order** (`product_requirements.md` §5) and which stages are **non-demotable** (e.g. AEC during talkback): confirm or change.
2. **Which of S1-S14** are accepted.
3. Owner and storage of the **single policy configuration**; priority semantics (ordered list, weights or presets).
4. Is the **scene-feature layer** wanted (it changes every stage's internals), or only the rule tables?
5. **v2 chain API and governor:** now or after P0-P3? Who consumes it first (OpenIMP, `rad`, a test tool)?
6. **SoC scope for optimisation** (T10 unexamined; T20 3.9.0 has no API) and who fills the capability matrix (FPU, SIMD, RAM class per SoC).
7. **Fixed point (K1) and SIMD (K2):** measure first (extend the perf model or camera measurement) before writing kernels?
8. **ML plugin (M1):** appetite given the CPU budget shared with video, or defer until the NN stack has state tensors and an audio lane?
9. **Pre-registration:** which rows of `test_harness_impact.md` become gates, and when; how Mode 1 is defined as a measurable clause.
10. **Add-on policy:** signatures required? Add-on location? Packaging: one object for all SoCs (assumed) or per-target module subsets?

## 12. Non-goals and risks
- Not replacing the NN stack, owning an accelerator, publishing rings, or changing the video side; not re-litigating spent splits or the pre-registered metrics.
- **Risks:** scene-layer coupling; heuristics growing again without the template; a governor that cannot see the classifier under the vendor `libimp`; SIMD kernels no one can measure; ML quality at 8-bit unproven; add-on RAM exceeding what small cameras have; blank capability cells (T10 in particular).
