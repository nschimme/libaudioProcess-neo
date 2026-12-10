# Documentation index

Start with `design_and_interface.md`. Each kind of fact has **one owner**; other documents link to it instead of repeating it. If you find a fact stated
in two places, fix the owner and cut the other to a link.

## Ownership

| Kind of fact | Owner |
|---|---|
| Current contract (exported symbols, call shapes, status per module, data-set status) | [design_and_interface.md](design_and_interface.md) |
| Defects and behavioural divergences (numbered, **never renumber**) | [modern_replacement_architecture.md](modern_replacement_architecture.md) §4.6 |
| Original design proposals, oracle criteria (§4.2-§4.4 frozen), per-module evaluation records | [modern_replacement_architecture.md](modern_replacement_architecture.md) |
| Pass rules, round records, held-out set definitions, CI rules (**do not rename or renumber**: scripts cite sections) | [quality_gate_proposal.md](quality_gate_proposal.md) (contents list at its top) |
| Early NS evaluation method | [evaluation_setup.md](evaluation_setup.md) (the gate document wins where they differ) |
| How `libimp` and OpenIMP call us: method, evidence, open questions | [caller_side_reverse_engineering.md](caller_side_reverse_engineering.md) |
| User and maintainer requirements, decisions D1-D10, status | [product_requirements.md](product_requirements.md) |
| Forward-looking architecture proposal | [architecture_v2.md](architecture_v2.md) |
| Harness and metric consequences of new findings (proposals, nothing pre-registered) | [test_harness_impact.md](test_harness_impact.md) |
| Measurements on real cameras (noise, hum, comb, effects, speech and music preservation) | [field_observations.md](field_observations.md) |
| The corpus of field recordings: capture, format, storage, privacy, replay | [field_corpus.md](field_corpus.md) |
| Shared NPU, NN runner, audio taps, classifiers | [related_raptor_hal_nn_api.md](related_raptor_hal_nn_api.md) §1-§5 |
| SoC hardware facts with vendor citations (codec front end, microphone paths, gain APIs, accelerators, RAM; read from `../ingenic-docs`) | [related_raptor_hal_nn_api.md](related_raptor_hal_nn_api.md) §6 |
| External open-source projects and datasets, with licences and evidence level | [resources.md](resources.md) |
| Vendor SDK material (Tassadar 2.1.0: VOXA, MERT, the INI guide) | [vendor/](vendor/) |
| Next-session working note | [HANDOFF_next_session.md](HANDOFF_next_session.md) (working note, not reference) |
| First ABI brief | [thingino_ground_truth_brief.md](thingino_ground_truth_brief.md) (historical; superseded by the RE document) |

## Documents

| Document | What it is | Status |
|---|---|---|
| [design_and_interface.md](design_and_interface.md) | Current design and public interface | reference, current |
| [caller_side_reverse_engineering.md](caller_side_reverse_engineering.md) | Vendor `libimp` and OpenIMP call sites, 38-build sweep, 2.1.0 `libimp` | reference |
| [modern_replacement_architecture.md](modern_replacement_architecture.md) | The record of the modernisation and the defect list | record + defect list |
| [quality_gate_proposal.md](quality_gate_proposal.md) | The release gate (in force, wired into CI) and the dated round records | rules + records |
| [evaluation_setup.md](evaluation_setup.md) | How the early NS numbers were produced | reference, partly superseded |
| [product_requirements.md](product_requirements.md) | Requirements (modes, HPF ordering, corpus, selectable NN algorithms with priority, add-ons on SD, placement) and decisions | requirements + decisions |
| [architecture_v2.md](architecture_v2.md) | Forward architecture: profiles, governor, registry, policy, edge-first placement, phases | proposal |
| [test_harness_impact.md](test_harness_impact.md) | Proposed harness stages and report-only rows (1-20) | proposal |
| [field_observations.md](field_observations.md) | Measurements from the maintainer's cameras: sections 1-10 **invalidated** (faulty microphone on the first unit), sections 11-18 valid (Noorio T110): hum, sensor-rate comb, effects A/B, music and speech preservation, lossless tap, scripted take, host replay of the take through the oracle and this branch | measurements |
| [field_corpus.md](field_corpus.md) | Capture, format, storage, privacy and use of raw camera audio (FLAC) for oracle-vs-candidate replay; the local corpus and the verified lossless tap | plan + status |
| [related_raptor_hal_nn_api.md](related_raptor_hal_nn_api.md) | Summary of the NN API threads, OGX, `rai`, `rad` taps; **§6 SoC hardware facts with vendor citations** | external context + hardware-fact owner |
| [resources.md](resources.md) | Open-source projects and datasets that could help, each tagged checked or from memory | reference (unverified items marked) |
| [vendor/tassadar_2.1.0_audio_analysis.md](vendor/tassadar_2.1.0_audio_analysis.md) | What the vendor does in the 2.1.0 SDK | analysis |
| [vendor/ingenic_voxa_vs_audioprocess_vs_mert.md](vendor/ingenic_voxa_vs_audioprocess_vs_mert.md) | One-page comparison, each fact tagged by how it is known | summary |
| [route_evaluation.md](route_evaluation.md) | Criteria, evidence and decision rule: keep the ABI route or move the processing into OpenIMP (written before any route measurement) | proposal |
| [HANDOFF_next_session.md](HANDOFF_next_session.md) | Working note: start here for the next session (OpenIMP route, rules, next steps); older notes below it | working note |
| [thingino_ground_truth_brief.md](thingino_ground_truth_brief.md) | First brief | historical |

## Where the loose findings went
Items found while writing these documents live with their owner, not here:
- Code defects and divergences: architecture doc §4.6 items 22 (vendor `set_suppression_level` names not parsed), 24 (AGC `mode` ignored), 25 (`aec_process` does not check `far` for NULL), 26 (HPF fixed 300 Hz/16 kHz design that ignores the caller's cutoff); item 29 (vendor says AEC includes an HPF; checked against the open-source oracle only: its AEC has none, the vendor HPF is in `libimp`; Ingenic's own `libaudioProcess.so` not run), item 23 (profile path) is closed as not a defect; items 27 (branch NS stuck at unity gain after a leading digital-silence lead-in) and 28 (branch AGC differs from the oracle on transients and after them; kept, judged against the requirements).
- Call-site questions (the `hs_process` build list, `drc_eq_set_config` on 2.1.0, AO-side AGC, T10 and the shipped `libimp`): `caller_side_reverse_engineering.md` §8.
- Stale source-header comments in `src/ns.c` and `src/aec.c` (earlier designs): noted in `design_and_interface.md` §3; update with the next functional change to those files.
- Harness additions: `test_harness_impact.md`. Shared-NPU, tap-point and classifier questions: `related_raptor_hal_nn_api.md` §4-§5.
- Raptor's `raptor.conf` template shows `true` in the commented `ns_enabled`/`hpf_enabled`/`agc_enabled` examples while the code defaults are false: `field_observations.md` §6 (worth reporting upstream).
- Not in this repository and must stay out of it: the Tassadar SDK drop (vendor binaries, 4.2 GB) and the field corpus (`../libaudioProcess-neo-corpus/`, home recordings).
