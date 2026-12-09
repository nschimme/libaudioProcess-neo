# Documentation index

| Document | What it is | Status |
|---|---|---|
| [design_and_interface.md](design_and_interface.md) | Current design and public interface (v1 ABI, modules, layout, rules). **Start here.** | reference |
| [caller_side_reverse_engineering.md](caller_side_reverse_engineering.md) | How the vendor `libimp.so` and OpenIMP call this library: method, builds, findings, open items | reference |
| [thingino_ground_truth_brief.md](thingino_ground_truth_brief.md) | First brief on the ABI questions (sources and what was settled); superseded in detail by the RE document | reference |
| [modern_replacement_architecture.md](modern_replacement_architecture.md) | ABI contract §2.1, algorithm designs, oracle criteria, defects §4.6, caller audit §4.7, module evaluations. **Never edit §4.2-§4.4** | reference |
| [quality_gate_proposal.md](quality_gate_proposal.md) | Release gate, held-out sets, AEC development rules, round results | reference; held-out halves recorded as spent |
| [evaluation_setup.md](evaluation_setup.md) | How to set up the evaluation tools and data | reference |
| [HANDOFF_next_session.md](HANDOFF_next_session.md) | Working note for the next session (AEC follow-up) | working note |
| [vendor/tassadar_2.1.0_audio_analysis.md](vendor/tassadar_2.1.0_audio_analysis.md) | What the vendor does in the next SDK (VOXA, MERT, Audio1.0, the INI guide) | analysis from docs only |
| [vendor/ingenic_voxa_vs_audioprocess_vs_mert.md](vendor/ingenic_voxa_vs_audioprocess_vs_mert.md) | Short comparison, with each fact tagged by how it is known | summary |
| [related_raptor_hal_nn_api.md](related_raptor_hal_nn_api.md) | raptor-hal issue #30 (generic NN API, NN daemon, audio models) and what it means for the audio path | summary of an external thread |
| [test_harness_impact.md](test_harness_impact.md) | How the design findings affect the harness and metrics (proposed vs report-only; nothing pre-registered) | proposal |

## Findings log (loose items not yet in §4.6 or a gate document)

Added 2026-12-09 while writing the documents above.

1. **Config parser gap** (logged as architecture doc §4.6 item 22, open): the vendor `set_suppression_level` names are not parsed.
2. **`hs_process` build count:** the sweep log's per-build list sums to 18, §4.6/§4.7 say 19, an earlier note said 17. Quote the list. Re-read the HS call sites.
3. **`aec_process` with a NULL `far`:** the brief says "null = skip"; `src/aec.c` dereferences `far` unconditionally. The 2.1.0 `libimp` never passes it at the sites read (guarded by branches); other builds not re-read. A cheap NULL guard is still advisable.
4. **Stale source comments:** the header comments of `src/ns.c` (minimum statistics, six rates) and `src/aec.c` (16 partitions,
   DTD) describe earlier designs; the code is MCRA/OM-LSA and 32 partitions with a coherence suppressor. Update with the next
   functional change to those files.
5. **Ghidra:** earlier notes say Ghidra was used for the `libimp` sweep; the logs show `llvm-objdump` only.
6. **AO-side AGC in `libimp`** (`IMP_AO_EnableAgc`, `_ao_Agc_Process`) and OpenIMP's AGC/NS on the AO path are not covered by the
   contract audit.
7. **VOXA weak-link claim: verified** in the 2.1.0 `libimp` (four weak hooks, not the VOXA API; `dlopen` fallback intact; no new `audio_process_*` names). `libaudioProcess.so` byte-identity with 2.0.0 is not determinable without a 2.0.0 copy. See `vendor/tassadar_2.1.0_audio_analysis.md` §6a.
8. **The Tassadar drop is not in this repository** and must stay out of it (vendor binaries, 4.2 GB).
9. **raptor-hal #30 (NN API) and NPU sharing:** one accelerator serves audio and video; real-time audio frames (10-40 ms) cannot wait behind a 60-100 ms video run, the op set excludes GRU/LSTM, and `rad`'s ring carries audio after our effects (no raw tap). See `related_raptor_hal_nn_api.md` §4.
10. **OGX (thingino-ai):** the NN runner serializes all models behind one mutex and is non-preemptible (video runs 37-400 ms), has no GRU/state tensors, and has no real-time audio lane; see `related_raptor_hal_nn_api.md` §4a.
11. **NN daemon status:** `thingino-firmware#2367` settled on one runtime in Raptor (`libraptor_hal_nn` + daemon `rai`, raptor #128/#129, video only so far); audio is not scheduled yet. `related_raptor_hal_nn_api.md` §4b.
12. **`profile_path` resolved (§4.6 item 23, not a defect):** `libimp` passes the full `<dir>/webrtc_profile.ini` path; the architecture doc's "directory" wording was wrong and is corrected.
13. **Audio classifiers (BirdNET-class)** read `rad`'s ring after post-processing; they want a raw native-rate tap. `related_raptor_hal_nn_api.md` §4c.
14. **AGC `mode`** is stored but unused in `src/agc.c`; the vendor INI default (`kFixedDigital`) and `libimp`'s default (2 = AdaptiveDigital) do not obviously agree.
