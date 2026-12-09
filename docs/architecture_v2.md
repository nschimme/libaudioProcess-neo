# Forward architecture proposal (v2): one chain that scales across SoCs, with maintainable heuristics and opt-in ML

**Status: proposal (2026-12-09), not decided, nothing implemented.** Every claim of improvement below is a **hypothesis** paired with the gate row or harness stage
that would measure it; none is a result. It builds on `design_and_interface.md` (what exists), `caller_side_reverse_engineering.md` (what callers do),
`related_raptor_hal_nn_api.md` (shared NPU, taps), `test_harness_impact.md` (harness consequences) and the defect history in `modern_replacement_architecture.md` §4.6.
Section 9 lists the decisions the maintainer has to make.

## 1. Needs, and where each comes from

| # | Need | Evidence |
|---|---|---|
| N1 | Keep every v1 caller working unchanged (vendor `libimp` 19/27 names, OpenIMP's 11) | RE doc §4-§6; one build is shipped for all SoCs (`package/libaudioprocess-neo` in thingino-firmware: "supports all Ingenic SoCs with one build", pinned at `475278e`) |
| N2 | Scale across T10, T20, T21, T23, T30, T31, T32, T33, T40, T41 (and A1/C100) without per-SoC forks | the 38-build sweep covers all but **T10**; T20 3.9.0 has no NS/AEC API at all |
| N3 | Better quality: NS is near its classical ceiling; AEC is weak at 32/48 kHz; AGC `mode` is ignored; vendor INI keys not parsed | design doc §3; §4.6 items 22, 24; gate §6 |
| N4 | Lower CPU and footprint; no module slower than the baseline | gate P1/F rules; AEC is the dominant cost (about 7 % of one core at 16 kHz on the reference clock, gate §8b) |
| N5 | Opt-in AI (learned NS or AEC, event classifiers) without taxing cameras that do not use it | shared NPU and CPU budget: `related_raptor_hal_nn_api.md` §2-§3 |
| N6 | Heuristics that stay maintainable: the NS/AEC history is a series of guards added one at a time (§4.6 items 8-21) | the defect list itself |
| N7 | Observability for tuning and regression (levels, ERLE, delay, speech state), as the vendor's VOXA exposes | vendor analysis §2 |
| N8 | Support audio consumers that are not speech calls (event and species classifiers) | `related_raptor_hal_nn_api.md` §4 |
| N10 | **Selectable algorithms (classical and NN) with configurable priority**, several output profiles, degradation under a budget, configurable by users | `product_requirements.md` R8-R10, S1-S13 (maintainer input; not yet reflected in sections 4-8) |
| N9 | **Two operating modes** (environment preservation for recording, speech isolation for intercom) with a simple switch; hum-removing HPF ahead of spectral NS; wind and camera self-noise handling | `product_requirements.md` R1-R4 (one user's input; not yet reflected in the design below) |

## 2. SoC scope and capabilities

**Scope rule:** a SoC is a v1 target only if its `libimp` calls `audio_process_*`. T20 3.9.0 does not (older SDK without the API); T10 is unexamined (no `libimp` read). Design for the
capability tiers below, not for chip names, so that a blank cell never blocks the design.

| SoC family | `libimp` reads | Wired entry points (arch doc §4.7) | SIMD | NPU | FPU | RAM class |
|---|---|---|---|---|---|---|
| T10 | **not read** | ? | ? | none (assumed) | ? | ? |
| T20 | 3.9.0 (no NS/AEC API), 3.12.0 | aec/ns/agc/hpf (3.12.0) | ? | none | ? | ? |
| T21, T23, T30 | read | aec, ns, agc, hpf; **hs on T23** | ? (the vendor VOXA note says MXU2 parts exclude T21/T23, unverified) | none | ? | ? |
| T31 | read (8 builds) | aec, ns, agc, hpf, **drc**; no hs | **MXU2** (`thingino-ai` `ojzdl`) | none (CPU) | ? | 64-128 MB camera |
| T32, T33 | read (incl. 2.1.0) | all incl. **hs, drc_eq, lpf** | MXU2 (T32/T33 toolchain `mxu2`; to confirm) | **TNPU** (Uranus) | ? | ? |
| T40, T41 | read | hs, drc (T41) | **MXU3** (T41, `ojzdl`) | **NNA** (T41); T40: a "1.2.0-NN" `libimp` build exists, meaning not examined | ? | ? |
| A1, C100 | read | aec, ns, agc, hpf | ? | ? | ? | ? |

Blank cells are to be filled from the CPU manuals/toolchains before any tier is hard-coded (action in section 10). Two facts bound the design regardless:
- **Float already ships on every one of these SoCs** (the oracle's NS and AEC are float; this library is float too). "Some SoCs need fixed point" is therefore a **hypothesis to measure**, not a premise. The gate's performance model weights FP instructions 3.70 against 1.35 for others (gate §3b), which says float is expensive, not that it is impossible.
- **The perf gate models one core only** (`qemu-mipsel -cpu XBurstR2` with howvec). No other SoC family is modelled, so any tier-specific kernel would be unmeasured until the harness grows (section 8).

Capability **tiers** (selected at runtime by a probe, with a safe default):

| Tier | Meaning | Kernel set |
|---|---|---|
| K0 | portable C, float | what ships today |
| K1 | portable C, fixed-point hot loops (only if measured to pay off on a no-FPU or slow-FPU core) | optional |
| K2 | SIMD (MXU2/MXU3) FFT, filter and dot-product kernels | optional, behind the same function table |
| M0 | no ML | default |
| M1 | CPU ML (tiny model in the library or a plugin) | opt-in |
| M2 | NPU ML via the NN daemon | opt-in, event lane only (frame-synchronous audio stays on the CPU) |

## 3. Fixed edges (not up for redesign)
- **v1 ABI frozen** (names, argument shapes, 10 ms and 80/160-sample conventions); v2 exports are **additive**, detected with `dlsym` the way OpenIMP already does (`audio_process_drc_create` probe).
- **Clean-room rule** (caller side only), **gate metrics and baseline rule**, **spent splits stay spent**, H6/H7 are the sealed sets for the next NS candidate (design doc §5).
- **The library runs inside the caller's record thread** and transforms the buffer it is given; it cannot publish rings or own the NPU. Taps and the NN daemon live in `rad`/`libimp`/OpenIMP and Raptor.
- One shared object for all SoCs (the packaging reality), so SoC specialisation is by **runtime dispatch**, not by separate builds.

**N10.** What it adds to the design: a **resource governor** (per chain: priorities, budgets, degradation ladder, click-free switching) above the stage adapters, a **registry of selectable implementations per stage** (classical, CPU-ML plugin, NPU via the daemon) with a mandatory classical fallback, and **multiple output profiles per capture** in the v2 chain. The governor only controls what runs in the caller's record thread; cross-consumer NPU priority stays in the daemon (`product_requirements.md` S1).

**N9 and the rest of this proposal.** Sections 4-8 were written from N1-N8 and are speech-centric; they do not yet describe the two modes. What N9 changes: a **profile** (mode) becomes an input to the rule tables (section 5): NS floors, time constants, AEC aggressiveness and AGC behaviour are selected per profile, with `speech_isolation` equal to today's tuning and `environment` a new tuned set measured on the R4 corpus; the v2 chain API (section 4, item 5) takes the profile and can order stages (HPF first). In v1 only the application-side preset is possible (`product_requirements.md` §2). Gate and harness consequences are listed there, not here.

## 4. Proposed architecture

```
 v1 ABI shim (frozen exports)         v2 ABI (additive, versioned, dlsym-probed)
 audio_process_{aec,ns,agc,hpf,...}   apx_*  (chain handle, caps, info/metrics, optional estimator hooks)
          \                                  /
           +--------- stage adapters --------+      each stage: init / process(10 ms or native block) / reset / state size
                         |
              +----------+-----------+
              |  scene features      |   level, noise floor, speech presence, far-end activity, echo state, clip flags
              |  (shared code)       |   computed once per stage instance in v1; shared across stages in a v2 chain
              +----------+-----------+
                         |
          +--------------+---------------+
          |  rules: const tables         |   named tunables, one rule per defect, each with a scenario test
          +--------------+---------------+
                         |
 kernels (function table chosen at init by caps):  fft, biquad, dot/mac, resample, logistic/exp approximations
   K0 float C | K1 fixed C | K2 MXU2/MXU3
                         |
 optional plugins (separate object, dlopen by the caller or by a v2 call):  estimator (speech presence / noise PSD), mask network
```

Components, each small enough to own:

1. **Stage interface.** Every module (HPF, AEC, NS, AGC, HS, DRC/EQ) implements the same four functions behind the v1 shim: `create(caps, cfg)`, `process(state, io)`, `reset`, `state_bytes`. Today each file has its own conventions; one interface lets the chain, the harness and the footprint tools treat them alike.
2. **Scene features (shared code, not shared state, in v1).** Today NS (MCRA noise tracker, presence), AGC (level envelope), AEC (far-end activity, coherence, delay) and HS each compute their own versions of "is there speech / noise level / is the far end active". The proposal is one implementation of these features in `scene.c`, instantiated **per stage** in v1 (the vendor `libimp` calls the stages separately and gives them no common handle, so cross-stage state cannot be assumed) and **shared inside a v2 chain handle**. This is the main footprint and consistency lever (one VAD instead of several look-alikes) and the main risk (section 8).
3. **Rule tables.** The accumulated guards become data plus small functions: `{id, defect_ref, condition(scene), action(params), bounds, scenario_test}`. Section 5.
4. **Kernel layer.** One function-pointer table per module family chosen by a capability probe (`getauxval(AT_HWCAP)`-style or a cheap self-test); K0 is always present. A kernel replaces a K0 kernel only if it is **byte-identical or within a stated tolerance** on the golden vectors and wins the cycle row on the model that measures it.
5. **v2 chain API** (sketch, not a final signature): `apx_abi_version()`, `apx_caps()`, `apx_chain_create(cfg)` with a stage list and rate, `apx_chain_process(chain, mic, ref, out, n, info)` at 10 ms multiples, `info` = the VOXA-style metrics we can produce honestly (input/output level, clipping, AGC gain, ERL/ERLE and delay estimate with a stability flag, speech presence). `apx_chain_set_ref(...)` for a far-end that is not in `aec_frame`. It lets a caller that owns both streams (OpenIMP, a future `rad`) get the shared scene state, metrics and the stage set in one call without touching the frozen shim.
6. **Plugins (opt-in ML).** Section 7.

## 5. A maintainable heuristics framework

The defect list shows how heuristics rot: each guard is a reaction to one failure (e.g. fall target depends on frame type, slow rise above 10x, gate release for low-level loopback, step boost after echo-path collapse), recorded in prose, with its test somewhere else.

- **One tunables header** (`tunables.h`): every threshold, time constant and coefficient has a name, a unit, a range and an owning rule. Magic numbers in `.c` files are removed over time; a lint script fails the build on new numeric literals above a threshold in rule code.
- **Rule template.** A new heuristic is accepted only with: (a) the defect or scenario id it fixes (§4.6 item or harness scenario), (b) the metric row that justified it, (c) a scenario test that fails without it and passes with it (unit test or harness stage), (d) the bound outside which it must switch off. This is the existing process lesson ("run a defect sweep before claiming a pass") made structural.
- **Rule registry document** generated from the tables (id, defect, condition, action, test), kept in `docs/`, so a maintainer can see what exists and delete rules that an ML estimator later makes redundant.
- **Scene features are the only inputs** to rules; rules never read another stage's internals, which keeps stages testable alone and a chain testable in order.
- **Heuristic budget per stage** (count and bytes of state), tracked by the footprint gate; growth needs a reason in the PR.

## 6. Quality, performance and footprint: hypotheses and the row that measures each

| # | Hypothesis | Measured by | Notes |
|---|---|---|---|
| H1 | One shared scene-feature implementation reduces `.text` and per-stage state without changing NS/AGC/AEC output beyond tolerance | gate F1-F4; B1-B3 and A-rows unchanged; bit-compare vs the current stages on golden clips | Largest unknown: stages use different time bases (80/160-sample hop, 64/128-sample blocks) |
| H2 | A shared STFT between NS and HS (same window length family) saves FFT cost | cycles P1/P3 per module and per chain tick (`test_harness_impact.md` row 5) | **Not** assumed for AEC: its overlap-save PBFDAF uses different blocks; evaluate separately |
| H3 | AEC at 32/48 kHz improves if the echo path is modelled in a 16 kHz band and the upper band is gated by the lower band's state | H8/H9-class fresh held-out sets at 48 kHz (new candidate needs new data), gate A-rows, report-only 32/48 kHz M2 | Known weak spot (H9 M2 median 2.7/6.3 dB) |
| H4 | Implementing the AGC modes the oracle has (1, 3) removes a silent divergence | §4.6 item 24 test; AGC gate rows | Mode 2 is the default at 42 of 63 caller sites |
| H5 | K2 SIMD kernels on MXU2/MXU3 cut FFT and filter cycles on T31/T41/T32/T33 | needs a SIMD-capable perf model (section 8) | The gate cannot see it today |
| H6 | K1 fixed-point loops pay off on a slow-FPU core | needs a model or a camera measurement of that core | Premise unproven; do not build before measuring |
| H7 | A small learned speech-presence estimator behind the rule layer beats the classical tracker on impulsive and babble noise | H6/H7 sets (sealed), D1; CPU budget row | The +0.27 D1 spike cost 11x cycles; quantised-path gate required |
| H8 | v2 `info` metrics let the harness and field debugging find regressions earlier | harness stage reading `info` | Report-only |

Footprint baseline for all comparisons: gate §8b and the current CI baseline (`.text` 35 KB, AEC heap about 136-246 KB depending on the round, NS 7.8 KB); the target is "no growth without a measured gain", not a new absolute number.

## 7. Opt-in ML, contained
- **Where it lives:** a separate shared object (`libaudioProcess_ml.so`, name provisional) loaded only if present and requested; the base `.so` and its footprint gate do not change. Frame-synchronous models run on the CPU (M1); event models and anything needing the NPU go through the NN daemon (M2) and are not part of this library.
- **What it replaces first:** the **estimator** behind the rules (speech presence / noise PSD for NS, possibly the residual-echo estimate for AEC), not the whole chain. A bad or missing model degrades to the classical estimator (the rules remain the fallback), which also keeps the heuristic layer useful and testable.
- **Constraints inherited from the NN stack:** no GRU/state tensors in the NN API today, uint8 activations, serialized non-preemptible NPU: so M1 models stay private to this plugin until those change, and any model needs a **quantised-path equivalence gate** and fresh held-out data (`related_raptor_hal_nn_api.md` §5, `test_harness_impact.md` row 6).
- **Classifier taps are not ours:** a raw pre-effects ring is a `rad`/`libimp`/OpenIMP change; this library can only offer a "pass-through/raw-preserving" configuration (all effects off) and the classifier-preservation report.

## 8. Build, packaging, test and CI
- **Flavours:** `core` (today's contents, default, one object for all SoCs), `core+ml` (plugin present). No per-SoC builds. Module opt-out for size (e.g. drop `drc_eq`/`lpf` on cameras that never wire them) is a Thingino packaging choice and must keep the 19/27-name contract that each target's `libimp` needs.
- **Symbol versioning:** keep the current version script; add a `APX_1` node for v2 symbols so they can be probed and evolve without touching v1.
- **Harness changes** (all from `test_harness_impact.md`): caller-shape conformance stage, 27-name ABI check, profile-conformance test, classifier-preservation row, per-chain tick cost; plus **a scenario test per rule** (section 5) and a **capability matrix job** that runs the unit and golden-vector tests under each kernel tier available in QEMU.
- **Perf model gap:** only XBurstR2/howvec exists. Before any K1/K2 kernel is merged, either extend the QEMU model (Thingino's fork already has MXU2 decode; howvec weights for SIMD would need to be defined and justified) or require an on-camera measurement. Report-only until pre-registered.
- **Risk of the scene layer:** a shared implementation changes what each stage sees; the v1 output of NS/AGC/AEC must stay within tolerance of today's on golden vectors until a deliberate, gated change says otherwise.

## 9. Phases (each ships alone, each gated by existing rules)

| Phase | Content | Gate |
|---|---|---|
| P0 | Close documented gaps in v1: parser keys (item 22), NULL-`far` guard (25), AGC modes (24), 27-name ABI check, caller-shape conformance stage | unit tests + new harness stages; gate rows unchanged |
| P1 | `tunables.h`, rule template, rule-registry generator; move one stage's guards (HS or AGC, the smallest) into tables with scenario tests; no output change | bit-identical output on golden vectors; F/P rows no worse |
| P2 | `scene.c` shared feature code instantiated per stage; NS and AGC first | output within tolerance; F2/P1 improve or stay |
| P3 | Capability probe and kernel table; K0 only, behind the table | bit-identical; P rows no worse |
| P4 | v2 chain API (`apx_*`, `APX_1`), metrics `info`; OpenIMP probes it | dlsym-surface test; v1 untouched |
| P5 | AEC 32/48 kHz candidate (H3) | fresh held-out sets, pre-registered rule |
| P6 | K2 SIMD kernels (needs perf model) | pre-registered perf rule |
| P7 | ML plugin M1 (estimator) | H6/H7 once, quantised-path equivalence gate, CPU budget row |

## 10. Decisions needed from the maintainer
0. **Operating modes and the corpus** (`product_requirements.md` §3): which clauses define Mode 1, is wind in scope, who records camera self-noise? Without this no environment-preservation work can be gated.
1. Is the **scene-feature layer** (one implementation, per-stage in v1, shared in a v2 chain) wanted, given that it changes every stage's internals? Or keep stages independent and only add the rule tables?
2. **v2 chain API** (`apx_*`): wanted now, or only after P0-P3? Who consumes it first (OpenIMP, `rad`, a test tool)?
3. **Which SoC families are in scope for v1 optimisation** (T10 is unexamined; T20 3.9.0 has no API): confirm the scope rule in section 2. Who can fill the capability matrix (FPU, SIMD, RAM class per SoC)?
4. **Fixed-point (K1) and SIMD (K2):** commit to measuring first (extend the perf model or measure on cameras) before writing kernels?
5. **ML plugin:** appetite for M1 (CPU estimator plugin) given the compute budget shared with video, or defer until the NN stack has state tensors and an audio lane?
6. **Pre-registration:** which of the proposed harness rows (`test_harness_impact.md`) become gates, and when.
7. Packaging: keep one object for all SoCs (assumed), or allow Thingino to select module subsets per target?

## 11. Non-goals and risks
- Not replacing the NN stack, owning an accelerator, publishing rings, or changing the video side.
- Not re-litigating spent held-out splits or the pre-registered metrics.
- **Risks:** scene-layer coupling (section 8); heuristic count growing again without the template; SIMD kernels no one can measure; ML plugin quality at 8-bit unproven; blank capability cells (T10 in particular) hiding a constraint.
