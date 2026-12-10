# Release gate: quality, footprint, performance (wired into CI from 2026-12-04, §3j)

Status (2026-12-09): the rule set is **in force and wired into CI** (maintainer's decision 2026-12-04, §3j; `tools/gate/run_gate.sh`). The file name says
"proposal" for historical reasons and is kept because scripts and `tools/gate/known_issues.json` cite it by name and section number: **do not renumber
sections or rename this file**. The sections were written in order as the rounds happened, so rules (§1-§5, §3a-§3j) and dated records (§6-§9) are interleaved by
design. The line "No candidate is scored with this rule until it is approved" below was true of the first draft only.

Contents. **Rules:** §1 metric, §2/§2a what is scored and the development set, §3 blocking rule, §3a footprint, §3b performance, §3c FPU numerics,
§3d decision, §3e public held-out sets (H1-H9), §3f NS round 3, §3g fresh held-out sets, §3h AEC round 1, §3i AEC round 2, §3j CI. **Context:** §4 report-only,
§5 validating the gate, §7 known limits. **Records:** §6 where the build stands (AEC rounds), §8 footprint and performance measurements, §9 held-out scoring of the NS release
candidate G3. Spent and sealed sets: `design_and_interface.md` §5.

(First-draft status line, superseded:) Status: draft. No candidate is scored with this rule until it is approved. The thresholds were chosen after the
current results were known, so they are justified from the project goal (match or improve on the original, no
catastrophic rows) and not tuned to the current build. Where the current build misses a criterion it is stated in §6.

## 1. Metric
- **Gating metric: Zimtohrli, full length, delay-compensated.** The project has decided to trust Zimtohrli.
  Two defects in the current CI script (`compute_mos`) must be fixed first, because they bias any comparison:
  1. **Truncation:** it cuts the clip to 3.5 s.
  2. **No delay compensation:** Zimtohrli does no alignment. A clean clip delayed by 96 samples drops from 4.96 to 4.34,
     and 160 samples scores higher than 96. The oracle and the candidate both delay audio by a known amount (96 samples at
     16 kHz, 48 at 8 kHz), so each output is advanced by that known delay before scoring. The cross-correlation lag is logged
     as a check, and any file whose measured lag disagrees by more than 2 samples is flagged.
- **ViSQOL is report-only.** It aligns internally. The two metrics disagree in places (for example on car noise) and neither is
  validated on suppressed audio; the draft therefore reports both and never computes a delta across them.
- `tests/process_wav.c` hardcodes policy 2 for the NS; it gets a policy argument so the gate can score the shipping default.

## 2. What is scored
- **Reference oracle:** commit `475278e`, the build Thingino ships (WebRTC NS, AGC and AEC), built by CI and kept as `oracle` for all
  three axes. A host build needs a stub defining `WebRtc_GetCPUInfo` as a function-pointer variable plus empty `aec_rdft_init_sse2` and
  `WebRtcAec_InitAec_SSE2`. Deltas are against the oracle, never against `main` or `github.base_ref` (what CI uses today); once `main`
  contains this work it stops being WebRTC and the comparison to the original would vanish. (The NS of `1f0a840`, used for the NS
  results so far, equals `475278e`'s to float rounding, rel. RMS about 2e-7, so those results stand.)
- **Policies:** policy 1 is primary (the default when NS is enabled); policy 2 is reported alongside.
- **Rates:** 16 kHz and 8 kHz. At 8 kHz clips are resampled, processed, and (for ViSQOL) output and a band-limited reference
  upsampled to 16 kHz. 32/48 kHz is out of scope until real wideband captures exist (the TCD clips carry almost nothing above 8 kHz).
- **Clips:** every noise type (babble, car, office, road) at all gains, split by speaker. Default set: the development half
  (speakers FA, MK) plus the 8 current gate clips. The test half (FG, ML) runs only behind an explicit flag, once per release
  candidate, and is never used to choose a constant.
- **Chain rows:** the shipping chain HPF -> NS policy 1 -> AGC (target 10 dBFS, compression 0) at 16 and 8 kHz, through both libraries,
  scored with the same delay compensation (the chain's known delay is the NS delay; AGC and HPF add none).
- **Other conditions:** clean-speech transparency (each `R_` reference through the NS); competing-speaker clips (the dataset's
  SNRs are the strings 10, 20, 30 and 40, not 0, 6 and 12, which is why the current battery selects none); echo clips scored at the
  NS stage and through the chain (no AEC runs in these rows, so they are not labelled AEC).

## 2a. Development set for the quality rule (amended 2026-12-03, after the first interval scoring of §6; rule unchanged)
The TCD development half (7-9 files per noise type) is too small for the B1 interval, so B1 and B2 are judged on a larger development
set; the thresholds of §3 are not changed. **D1:** the VoiceBank+DEMAND *training* set (Edinburgh DataShare 10283/2791,
`noisy_trainset_28spk_wav.zip` + `clean_trainset_28spk_wav.zip`, 48 kHz, CC BY 4.0). Its speakers and its ten noise conditions are
disjoint from the test set H5 (§3e), which stays sealed. A fixed subset is scored: 40 clips per noise condition, drawn with numpy
`default_rng(20261203)` stratified over the four SNRs (10 per SNR where available), 400 clips in all; the list is written to the
repository before the first scoring. B1 groups by noise condition; B2 and B3 apply over the subset. Rates: 16 and 8 kHz gated;
32 and 48 kHz report-only on D1 (they are gated on H5). D1 may be used to choose constants, so it is development data, not evidence
of improvement. The TCD development half stays as a second report; B3 still applies to it.

## 3. Blocking rule (all must hold)
| # | Criterion |
|---|---|
| B1 | Per noise type: the lower bound of the paired bootstrap 95% interval of the mean Zimtohrli delta vs the oracle ≥ −0.05 at policy 1, at 16 kHz and at 8 kHz (10 000 resamples over files, fixed seed) |
| B2 | Overall mean delta ≥ 0 at policy 1 at both rates. An "improved" claim additionally needs the overall interval's lower bound > 0 on data not used to choose the build; otherwise the result is reported as "equivalent" |
| B3 | No single file below −0.30. **Amended 2026-12-03** (approved by the maintainer after G3's held-out scoring, before any later build was scored; applies from the next candidate on, never retroactively to G3): at most 0.5 % of the files of a set (rounded down; with fewer than 200 files, none) below −0.30, and no file below −0.50. Reason: a one-file rule tightens as the set grows (D1 400 files, H5 824), and Zimtohrli is unstable where the clean reference is digital silence (§7) |
| B12 | Silence-cliff list (added 2026-12-03, report-only): for every file below −0.30, the report states whether a ±1.5 dB level change of the oracle output in the first or last 0.25 s (10 ms tapered edges) moves the oracle's own score by more than 0.1. Flagged files still count toward B3; the flag explains, it does not excuse |
| B4 | Clean-speech transparency: mean delta vs the oracle ≥ −0.05 |
| B5 | Noise-reduction floor: per type, pause-frame attenuation no more than 3 dB below the oracle's, so a pass-through cannot pass |
| B6 | NS delay no greater than the oracle's (96 samples at 16 kHz, 48 at 8 kHz), measured by cross-correlation |
| B7 | The unit tests pass (host, and under `-cpu XBurstR2`, §3c); the NS speed criterion moved to P2 |
| B8 | The ABI symbol check passes (19 names) |
| B9 | Competing-speaker clips: per-SNR mean delta ≥ −0.05 (not yet measured for the current build) |
| B10 | Chain rows (§2): B1 and B3 applied to the chain at both rates |
| B11 | ViSQOL agreement (added 2026-12-03, before any round-2 build was scored): on the set where B1 is judged (D1, §2a), the overall ViSQOL delta vs the oracle (speech mode, 16 kHz; 8 kHz outputs upsampled with a band-limited reference) has a paired bootstrap 95% lower bound ≥ −0.05 at 16 and 8 kHz, policy 1. Reason: no public human-rated data validates Zimtohrli or ViSQOL for choosing between noise suppressors (TMHINT-QI: paired accuracy 0.49 and 0.41, near chance), so a build must hold on both metrics the project trusts. PESQ and DNSMOS stay report-only |

## 3a. Footprint rule (all must hold; both libraries built for MIPS with their own Makefile, same toolchain, stripped)
| # | Criterion |
|---|---|
| F1 | Static RAM: `.data` + `.bss` of the candidate ≤ the oracle's |
| F2 | Per-instance heap of each module at 8 and 16 kHz (bytes live after `create` + `set_config`, and the peak during 1000 process calls), counted by a malloc interposer: candidate ≤ oracle for NS, AGC and AEC |
| F3 | Peak stack of each `*_process` call (painted-stack high-water mark under QEMU): candidate ≤ oracle |
| F4 | Code: `.text` of the candidate ≤ the oracle's. The §1 target (≤ 50 %) is reported against, not gated |
RAM (F1-F3) matters more than flash on these cameras. CI today only prints the file size (`make size`); nothing is compared.

## 3b. Performance rule
Wall-clock time under QEMU does not transfer to the camera: the Thingino QEMU (`gtxaspec/qemu`, branch `ingenic-txx`) documents that
it runs FPU code 2-5x slower and integer code 1.5-3x faster than XBurst silicon, which biases a float candidate against a
fixed-point oracle. The gated quantity is therefore an **estimated cycle count**, fixed here before any scoring:
- **Emulator:** the fork's linux-user `qemu-mipsel` (commit `9654eb8`, `--target-list=mipsel-linux-user --enable-plugins`), `-cpu XBurstR2`,
  with the stock `libhowvec.so` plugin. howvec has no MIPS classes; it prints a hit count per opcode, which is deterministic (two runs
  byte-identical). `libips` cannot be used: it is a rate cap and aborts in linux-user mode.
- **Classes and weights (cycles per instruction):** FP = major opcode 0x11 (COP1) or 0x13 (COP1X), weight 1/0.27 = 3.70; everything
  else (integer, branches, loads and stores including `lwc1`/`swc1`), weight 1/0.74 = 1.35. Source: the only silicon IPC figures the
  fork publishes (`contrib/ingenic/README.md` "Timing", XBurst1 T21/T31): "dependent floating point" 0.27 and "typical integer code"
  0.74. The FP weight is the worst case the table offers, so it is biased against a float candidate and in favour of the fixed-point
  oracle; a pass is therefore conservative. The XBurst2 (T41) weights 1/0.66 and 1/0.71 are reported alongside, not gated.
- **Per frame:** a driver runs one module at its shipping configuration for N = 1000 frames of 10 ms and for N = 0 (setup only);
  estimated cycles per frame = (C(1000) − C(0)) / 1000. Same driver, input and N for both libraries.
| # | Criterion |
|---|---|
| P1 | Estimated cycles per frame, candidate ≤ oracle for every module at its shipping configuration (NS policy 1, AGC 10/0, AEC, HPF), at 16 and 8 kHz |
| P2 | Retired 2026-12-03 by the maintainer ("no slower is fine"): NS is held to P1 (oracle / candidate ≥ 1.0) like every module. The former target (≥ 2.0) is reported, not gated. Reason: the feasibility spike (§6) showed that a neural gain estimator, the main route to a large quality gain, fits within P1 but not within 2.0 |
| P3 | Instruction counts reproduce exactly across two runs (otherwise the measurement is void) |
Report-only: raw instruction counts, QEMU MS/s (the current CI number), the absolute AEC budget of §4.3 (0.15 MS/s). Authoritative
number, once per release candidate: an on-device run on a T31 or T23 (`clock_gettime` over 10 s of 10 ms frames), recorded next to the
estimate so the weighting's error is known. The fork builds in about 35 s; the unit tests pass under `-cpu XBurstR2` (16 test functions; the suite's banner says 11, a
cosmetic defect).

**Deviation recorded at first scoring.** Stock `libhowvec.so` reports only the top 50 opcodes (the limit is hard-coded, no plugin
argument) and its report loop also drops the last entry, so it covers a small part of the roughly 10,900 distinct opcodes a run
executes. A copy with the limit raised and the loop fixed (two lines) was used for every number in §8b. Its total matched `libinsn`
to within about 5e-7 (oracle +680, candidate +685 of about 1e9 on AEC 16 kHz, N = 1000). Weights and thresholds are unchanged.

## 3c. Numerics on the camera's FPU
XBurstR2 flushes denormal inputs to zero and runs FR=0; the x86 host does neither. The unit tests and the quality battery's
processing step are run once per release candidate under `qemu-mipsel -cpu XBurstR2`, and the largest output difference against the
host run is reported. A unit-test failure there blocks.

## 3d. Combined decision
A build passes only if the quality rule (§3, and §3e when it is run), the footprint rule (§3a) and the performance rule (§3b) all hold against the same
oracle. Each axis is reported separately; no axis offsets another.

## 3e. Public held-out sets (written 2026-12-03, before any of these files was downloaded or scored)
None of these sets has been used by this project, so all are sealed. They are scored only in the `holdout` CI job, which runs on
manual dispatch (`workflow_dispatch`, input `score_holdout`), once per release candidate; constants are never chosen on them. Processing
runs on host builds of both libraries (§3c covers MIPS numerics). Data is downloaded by URL, checked against a SHA-256 pinned in the
repository, stored as lossless FLAC (mono, 16-bit, native rate; the pinned content hash is taken over the decoded samples, so the
encoder version cannot change it) and cached by GitHub Actions (rates are converted at scoring time); no audio is committed to the repository.

| Set | Source | Size | Use |
|---|---|---|---|
| H1 | DNS Challenge 2020/2021 dev test set (`dns3public` `datasets.dev_testset.tar.bz2`, CC BY 4.0) | 167 MB | NS, 448 real recordings, no references |
| H2 | DNS Challenge V2+V3 combined blind set (`V2_V3_Challenge_Combined_Blindset.zip`, CC BY 4.0) | 778 MB | NS, blind noisy clips, no references |
| H5 | VoiceBank+DEMAND test set (Edinburgh DataShare 10283/2791, `noisy_testset_wav.zip` + `clean_testset_wav.zip`, 48 kHz, CC BY 4.0) | 318 MB | NS at all four rates, noisy clips with clean references |
| H3 | AEC Challenge Interspeech 2021 blind set (`blind_test_set_interspeech2021.zip`, 16 kHz, real devices) | 894 MB | AEC: far-end single talk, near-end single talk, double talk |
| H4 | AEC Challenge ICASSP 2022 blind set (`blind_test_set_icassp2022.zip`, 48 kHz) | 2.8 GB | AEC at 32 and 48 kHz |

Metrics: Zimtohrli as in §1 where a clean reference exists (H5); DNSMOS P.835 (`sig_bak_ovr.onnx`, onnxruntime, 16 kHz) for SIG, BAK
and OVRL where it does not (H1, H2); AECMOS (`AECMOS_local`, scored portion as its README defines) for echo and other degradation,
with the 16 kHz model on H3 and the fullband model (`Run_1668423760_Stage_0.onnx`, 48 kHz) on H4, and ERLE on the scored portion of far-end single talk. Every delta is candidate − oracle per file, at NS
policy 1, with the paired bootstrap 95% interval of §3 B1.

| # | Criterion |
|---|---|
| H-N1 | H5 at 48, 32, 16 and 8 kHz (resampled from 48): B1 and B3 of §3 on Zimtohrli, grouped by the test set's SNR (2.5, 7.5, 12.5, 17.5 dB) in place of noise type |
| H-N2 | H2 per subset (V2, V3, emotional, mouse-click) and H1 as one group, 16 kHz: lower bound of the OVRL delta ≥ −0.05 and of the SIG delta ≥ −0.05 (speech kept) |
| H-N3 | "Improved" claim for NS at a rate: overall lower bound > 0 on H5 Zimtohrli at that rate, and (16 kHz) on H1+H2 OVRL |
| H-A1 | H3: per scenario, lower bound of the AECMOS echo-DMOS delta ≥ −0.05 (far-end single talk, double talk) and of the other-DMOS delta ≥ −0.05 (near-end single talk, double talk) |
| H-A2 | H3, far-end single talk: median ERLE no more than 3 dB below the oracle's |
| H-A3 | H4 at 48 kHz: H-A1 with the fullband AECMOS model, and H-A2 on ERLE. At 32 kHz: H-A2 on ERLE; AECMOS report-only (output resampled to 48 kHz) |
H3 and H4 are not scored until the AEC development rule (§3h, which replaces the §4.9 rule of the architecture doc for that purpose) passes or its deviations are accepted, as for the TCD
test half. Rates: every set is scored at each library rate it can support (8, 16, 32, 48 kHz): a 16 kHz set at 8 and 16 kHz, a 48 kHz set at all
four. Input is resampled to the rate, processed, and scored at that rate by Zimtohrli and ERLE; DNSMOS and AECMOS expect 16 kHz, so
their rows at other rates (output resampled to 16 kHz) are report-only. At 32 and 48 kHz the vendor `libimp` passes consecutive
160-sample slices of full-rate audio as one band (§2.1 of the architecture doc), and the driver must feed the library the same way;
the oracle has the same limit, so these rows measure whether the candidate improves on it. Until now no 32/48 kHz quality has been
measured (the TCD clips carry almost nothing above 8 kHz).
Amended 2026-12-03, before any scoring: the DNS dev test set turned out to hold only real recordings (no clean references, no SNR), so
the referenced role moved to H5 and the fullband DNS dev set (the same clips at 48 kHz) was dropped. VoiceBank+DEMAND's noises come
from DEMAND; this project never tuned on DEMAND, so the set is unused here. Licence note: the DNS data keeps its sources' terms (DEMAND is CC BY-SA 3.0); the project only downloads it in CI and redistributes
nothing.

**Amendment (2026-12-03, before any H3 or H4 audio was processed by either library): H-A3 at 32 and 48 kHz.** The oracle does not process audio at
32 or 48 kHz: it writes uninitialised memory into the output (architecture doc §4.6 item 15). This was found on the scorer's synthetic validation
probe, not on held-out data. A criterion relative to that output is void, so at 48 and 32 kHz H-A3's oracle-relative clauses are replaced by report-only
absolute figures for the candidate: fullband AECMOS echo and other DMOS per scenario at 48 kHz, and median far-end single-talk ERLE at 48 and
32 kHz. The candidate's 16 kHz rows of H4 (resampled) are scored against the oracle as H-A1/H-A2 report-only rows. H-A1 and H-A2 on H3 at 16 and 8 kHz
are unchanged. They include the known effect of amendment 2 item 5 of §3h (the oracle mutes background noise), which is not adjusted for.
Scorer: `scripts/score_holdout_aec.py`, validated on synthetic FA/MK pairs before any sealed audio was processed. The oracle against itself gives zero deltas at 16 and 8 kHz, the candidate against itself
gives zero at all rates, two runs give byte-identical results, and an unprocessed microphone scores far lower echo DMOS than either library.

**Spent sets (added 2026-12-03, after the scoring of section 9):** H1, H2 and H5 are SPENT for release candidate G3 (`5f54018`): each was scored once, results in section 9. They stay SEALED against changing any constant: a later candidate that was tuned after reading section 9 can no longer use them as independent evidence. H3 and H4 are still sealed and unprocessed.

## 3f. Round 3 development rule (NS noise estimator; written 2026-12-03 before any round-3 build exists)
Round 3 replaces the noise tracker of G3 (`5f54018`) with a speech-presence-probability-based noise estimator (Gerkmann and Hendriks 2012, "unbiased MMSE-based
noise power estimation with low complexity and low tracking delay") or a close variant. Diagnosis (scratchpad weak/REPORT.md): with the true noise power injected,
G3 gains about +0.09 on D1; the present tracker sits 8-13 dB low under fluctuating noise and lets noise peaks through as speech.
Development data: D1 (§2a), the TCD development half, and D2, 80 VoiceBank training clips mixed with MS-SNSD Freesound noise (eight non-stationary
domestic classes, 2.5-17.5 dB, made during the diagnosis; seed and hashes in the diagnosis report). A round-3 build passes when all hold, at policy 1, 16 and 8 kHz:
| # | Criterion |
|---|---|
| R1 | B1-B11 of §3 (with amended B3) on D1 vs the oracle |
| R2 | D2: overall mean Zimtohrli delta vs the oracle ≥ 0 and its lower bound ≥ −0.05 |
| R3 | Overall mean Zimtohrli delta vs G3 ≥ 0 on D1 and on D2 (a replacement for v1 must not be worse than v1) |
| R4 | The LF tracker-bias unit-test guard passes strictly (`NS_GUARD_STRICT=1`); every other unit test passes |
| R5 | §3a footprint and §3b P1 still pass vs the oracle (howvec cycles under `-cpu XBurstR2`) |
Budget: at most 10 build variants scored on development data, each one counted and listed in §6. Choice: of the variants that pass, the highest D1 16 kHz overall
delta vs the oracle. If none passes, G3 stays v1 and round 3 is reported as negative. DNSMOS BAK on D2 is reported (the target weakness), not gated.

## 3g. Fresh held-out sets for round 3 (rules written 2026-12-03, before the sets are chosen, downloaded or scored)
H1, H2 and H5 are spent for NS (§9). Two new sets are sealed before round-3 work starts, and the chosen round-3 build is scored on them once, against the oracle and against G3:
- **H6** (referenced): a public set with clean references, noise not from DEMAND, speakers not from VCTK/VoiceBank, at least 500 clips, 48 kHz preferred (else 16 kHz),
  licence allowing evaluation. Grouped by its own SNR bins (four bins if it gives none).
- **H7** (real recordings, no references): a public DNS Challenge blind set not used as H1 or H2 (e.g. ICASSP 2022), scored by DNSMOS P.835.
| # | Criterion |
|---|---|
| H-N4 | H6, Zimtohrli, at every rate the set supports: B1 per SNR bin and amended B3, vs the oracle |
| H-N5 | H7 per subset, 16 kHz: lower bounds of the OVRL and SIG deltas vs the oracle ≥ −0.05 |
| H-N6 | Replaces v1 only if, in addition, the overall mean delta vs G3 is ≥ 0 on H6 (Zimtohrli, 16 kHz) and on H7 (OVRL) |
| H-N7 | "Improved" vs the oracle at a rate: H6 overall lower bound > 0 and, at 16 kHz, H7 pooled OVRL lower bound > 0 |

**Sets chosen (2026-12-03, before any audio of either was scored, listened to or measured; only headers, durations and a full-scale-sample count were read):**
- **H7 sealed.** DNS Challenge ICASSP 2022 (DNS4) blind test set, `https://dns4public.blob.core.windows.net/dns4archive/blind_testset_bothtracks.zip` (1.66 GB, SHA-256 `317b348f...a16f`, pinned in `scripts/holdout_manifest.json`), published in the challenge repository (branch `v4dnschallenge_ICASSP2022`, README "BLIND testset"); the repository's data is under CC BY 4.0 (`LICENSE`), which allows evaluation. 859 real crowd-sourced recordings (`testclips/`), 10.0 s each, 48 kHz, mono, no references; the 179 `enrollment_speech/` clips (personalised-DNS enrolment, not test material) are skipped. Groups (index.csv `subset`): `mobile` 638 and `desktop` 221 (121 of the desktop clips and some mobile ones are `Neighbor` channel recordings, `channel` column). Not H1 or H2: those are the DNS3 dev test set and the V2+V3 blind set; no clip file name occurs in either (0 of 859 shared). 86 of the 859 clips contain a full-scale sample (recorded clipping, left as is).
- **H6 sealed as a self-mix (maintainer choice, recipe above).** EARS-WHAM v2 itself needs a 73.1 GB noise archive (`high_res_wham.zip`), so H6 is built by `scripts/make_h6.py` (seed 20261205) from EARS test speakers p102-p107 (`github.com/facebookresearch/ears_dataset` release `dataset`, six zips, 4.02 GB, CC BY-NC 4.0, 48 kHz, clean anechoic references) and ESC-50 (`karoldvl/ESC-50` at commit `33c8ce9e`, 646 MB, CC BY-NC 3.0, 44.1 kHz resampled by polyphase 160/147). Both sources are pinned by URL, SHA-256 and size in the manifest, as are the script (`script_sha256`) and the processed set (`processed_sha256`; `fetch_holdout.py` rebuilds H6 and `--check` validates it; a second rebuild gave the same hash). 600 pairs, 48 kHz mono, 5.6-9.9 s, 100 per speaker, 150 per SNR bin (0-5, 5-10, 10-15, 15-20 dB). Achieved SNR (measured on the stored 16-bit pairs, speech level as defined) differs from the drawn target by at most 0.006 dB (mean absolute 0.0002 dB); 1 mix needed peak scaling; 529 of the 2000 ESC-50 clips fail the 4.5 s rule (1471 eligible; one class has fewer than two eligible clips and is never drawn, so 49 classes are used). Criteria: noise is ESC-50, not DEMAND; speakers are EARS, not VCTK; 600 at least 500; 48 kHz; the licence allows non-commercial evaluation. Details the recipe left open, read simply: speech files 4-10 s are used whole (not only 8-10 s), cut to 9.9 s if longer, because two joined 5 s noise clips with a 100 ms crossfade are 9.9 s; the 4.5 s rule uses 10 ms frames whose RMS is at least 60 dB below the clip's peak sample; the SNR bin of clip k is k mod 4 (25 per bin per speaker); a speech window whose level is exactly zero is redrawn; "read and free-form" keeps the `rainbow`, `emo`, `sentences` and `freeform` files and drops file names starting `nonverbal`, `interjection`, `vegetative` or `melodic` or containing `whisper`; a class is drawn only among those with at least two eligible clips.

**H6 recipe (maintainer choice 2026-12-03, "self-mix"; written before any EARS or ESC-50 file was downloaded or mixed).** EARS-WHAM v2 needs a 73 GB noise download, so
H6 is mixed from two public sources not used anywhere else in this project. Speech: EARS (Richter et al. 2024, CC BY-NC 4.0, 48 kHz) test speakers p102-p107;
read and free-form speech only (no non-verbal, whisper or singing files, decided from file names alone). Noise: ESC-50 (Piczak 2015, CC BY-NC 3.0, 44.1 kHz resampled
to 48 kHz), all 50 classes; a noise clip is eligible only if at least 4.5 of its 5 s lie within 60 dB of its peak level (ESC-50 pads with digital silence).
600 clips, 100 per speaker, numpy default_rng(20261205) for every choice: an 8 s speech window from a random eligible file (the whole file if 8-10 s long; files
under 4 s skipped), a noise class drawn uniformly, then two eligible clips of that class joined with a 100 ms raised-cosine crossfade and cut to length. SNR
drawn uniformly within four bins of 150 clips each, 0-5, 5-10, 10-15 and 15-20 dB, speech level taken over 10 ms frames within 40 dB of the clip's loudest
frame, noise level as RMS. If the mix peaks above 0.99, mix and clean reference are scaled by the same factor. No padding, no reverberation. Stored as 48 kHz
mono FLAC pairs with index.csv (speaker, source file, window, noise class and clips, SNR, bin); the mixing script and its hashes are committed with the manifest.
H-N4 groups by these four bins.

## 3h. AEC development rule (written 2026-12-03, before any build of this round is scored, and before the harness is rebuilt)
Goal of the round: close the steady-ERLE gap to the oracle `475278e` (architecture doc §4.9: 6 to 18 dB below it at 16 kHz,
up to 36 dB at 8 kHz) with the fixes §4.9 names: a residual-echo estimate that drives the suppressor, a variable step size
(or a shadow filter), and a divergence guard. The baseline is HEAD `fd1d2bf` (`src/aec.c` as of `561639e`). This rule replaces
the R1-R7 rule of §4.9 for this round. It keeps that rule's thresholds and adds a numeric bound to R6, the divergence checks and the
footprint and performance clauses.

**Data (development only).** (1) The synthetic far/near harness, built from the clean TCD-VoIP references of the development
speakers FA and MK only. (2) The TCD development half itself only as that speech source; TCD-VoIP has no far-end reference, so
none of its degraded clips can score an AEC. Nothing else is used to choose a constant. **Sealed until this rule passes, or the
maintainer accepts its deviations:** the TCD test speakers FG and ML (the AEC test half, unspent), H3 and H4 (§3e).

**Harness (specification; the November scratch harness is lost and is rebuilt to this text).** Committed as `scripts/aec_harness.py`
and `scripts/aec_driver.c` before variant 1 is scored. Its SHA-256 and the commit are entered here at that point. A later harness change
is a dated amendment, and every variant already scored, plus the oracle, is re-scored under it.
- Driver: `dlopen` of each library (host builds by commit, `scripts/build_host_libs.sh`), `audio_process_aec_create(rate, NULL)`
  (no profile), two 10 ms frames per `aec_process` call (raptor's 20 ms capture), output written in place into `near`.
- Stream per instance, one far speaker and one near speaker, the two different (FA far / MK near and MK far / FA near): segment A far
  only 8 s, B double talk 6 s, C far only 5 s, D near only 4 s, E far only 6 s with a changed echo path. Speech is a concatenation of
  the speaker's clean TCD sentences, resampled from 48 kHz with `resample_poly`.
- Echo path: the far signal goes through a loudspeaker soft clip `y = c * tanh(x / c)` with c = 12 x the far-signal RMS, then an
  impulse response with a pure delay d and an exponentially decaying noise tail (RT60 150 ms, seeded). Segment E uses a fresh tail
  draw with the same d, plus a 20 % change in d (rounded to whole samples). The echo is scaled to 0 dB or +6 dB against the near
  speech (active-speech level, 10 ms frames within 40 dB of the loudest). White microphone noise is added at -65 dBFS.
- Grid: 16 kHz with d = 20, 60, 100 ms; 8 kHz with d = 20, 60, 100, 180 ms; echo 0 and +6 dB; 8 instances per cell (2 pairings x
  4 seeds; seeds fixed in the script; sentence order drawn by numpy `default_rng(20261203 + instance)`). 14 cells, 112 streams per
  library.
- Extra streams: (i) path change 100 -> 40 ms and 20 -> 100 ms at 16 kHz in segment E (4 instances each); (ii) divergence
  stimuli at 16 kHz with d = 20, 60, 100 ms and at 8 kHz with d = 100 ms. One is a harmonic far end (voiced-speech-like harmonics of a
  moving pitch, gated on and off, pure delayed echo, no noise); the other is a stationary 500 Hz tone through the same path; (iii) a
  far end that is silent throughout.
- Latency: each build's output latency is measured by cross-correlation on segment D (near only) and the output is advanced by
  it before any measure. It is reported per build. A build whose latency exceeds the baseline's (160 samples at 16 kHz, 80 at 8 kHz)
  fails A9.

**Measures.** ERLE(window) = 10 log10(sum mic^2 / sum out^2) over the window, mic = echo + noise (the AEC Challenge definition).
Steady ERLE = segment A seconds 4-8. Convergence time = the earliest t in A after which every 250 ms window up to the end of A has
ERLE >= 15 dB. If there is none, the time is "never". Reconvergence time = the same in E, measured from the path change. Double-talk
quality = Zimtohrli (§1, full length of segment B, 48 kHz resampled, latency-advanced) of the output against the clean near speech
of B. Near-speech gain in double talk = the level of the output's near component against the input's near component in B. It is
measured with a second run of the same stream in which only the echo of B is replaced by zeros (segment A is identical and the
libraries are deterministic, so the state at the start of B is the same). The second run
does not count as a variant.
Per-cell statistic = median over the 8 instances. Zimtohrli deltas use the paired bootstrap of §3 B1 (10 000 resamples over
instances, seed 20261203), pooled per rate and echo level (24 instances at 16 kHz, 32 at 8 kHz).

| # | Criterion (all must hold, at 16 and 8 kHz) |
|---|---|
| A1 | Steady ERLE: per cell, candidate median >= oracle median - 3 dB, and >= 25 dB wherever the oracle's median is >= 25 dB |
| A2 | Convergence: per cell, candidate median convergence time <= oracle median + 0.1 s ("never" fails). The absolute 500 ms of §4.2 is report-only here, because the oracle itself misses it on this harness (0.9-1.3 s) |
| A3 | Double talk: per rate and echo level, the lower bound of the mean Zimtohrli delta vs the oracle >= -0.05. Per cell, the candidate's median near-speech gain >= the oracle's - 1.0 dB (the candidate may attenuate the near speaker less, not more) |
| A4 | Recovery after double talk: per cell, the median ERLE over segment C (all 5 s) >= oracle median - 3 dB |
| A5 | Transparency: segment D, per cell, median level change of the output against the mic within ±0.5 dB, and the mean Zimtohrli delta vs the oracle >= -0.05. With a far end silent throughout, the output equals the input to within 0.1 dB |
| A6 | Path change: per cell, median reconvergence time <= 1.0 s, and median ERLE over seconds 3-6 of E >= oracle median - 3 dB. The extra path-change streams (100 -> 40, 20 -> 100 ms) are report-only |
| A7 | Delay reach: no cell where the oracle's steady median is >= 15 dB and the candidate's is below 15 dB |
| A8 | Divergence: on every divergence stimulus, no 500 ms window has output energy more than 1 dB above the mic, and steady ERLE >= 20 dB on the harmonic far end. A unit test that encodes this check (harmonic far end, 16 kHz, 60 ms) is added and must fail on at least one deliberately unguarded build (step 0.8, round robin) |
| A9 | Latency no greater than the baseline's. All unit tests pass (host, ASan+UBSan, `qemu-mipsel -cpu XBurstR2`), including `test_aec_delay_paths` unchanged. The ABI check passes. The defect sweep passes: call sizes of 1, 2 and 4 frames give the same output, digital silence, a full-scale far end and full-scale near end (no wrap, no NaN), create/free cycles, 8 and 16 kHz. Any bug found goes in architecture doc §4.6 |
| A10 | §3a F1-F3 for the AEC (heap after create, peak heap, process stack) and §3b P1 for the AEC (howvec cycles per frame under `-cpu XBurstR2`, 16 and 8 kHz): candidate <= oracle. QEMU MS/s and the §4.2 0.15 MS/s budget are report-only |

Report-only: ERLE over segment B with the echo-only shadow run (echo leak in double talk); the absolute §4.2 numbers; AECMOS
(`AECMOS_local`, 16 kHz model) on segments A, B and D of the 16 kHz streams, for the baseline and for the chosen build at least, so a
surprise at H-A1 is visible early. AECMOS never decides a build.

**Budget and choice.** At most 12 variants are scored on the full grid, each counted and listed in §6 (an "AEC round" table, one row
per variant: commit or patch hash, per-cell ERLE delta, A1-A10 verdicts). Exploratory runs on single instances during development
are allowed and are logged in the round ledger, not counted. The baseline (HEAD) is scored first under the rebuilt harness as
row 0 and is not counted. Before variant 1, the harness is validated. The oracle against itself must give zero deltas and pass every
criterion. The baseline's steady-ERLE medians must reproduce the "after" table of §4.9 to within 3 dB per cell; a larger difference is
explained and recorded before going on. Choice: among variants that pass A1-A10, the one with the highest minimum, over the 16 kHz
cells, of the steady-ERLE delta vs the oracle; ties go to fewer cycles. If none passes, the round is reported as negative with the
failing criteria, `src/aec.c` keeps its best passing state or the baseline, and the sealed sets stay sealed unless the maintainer
accepts named deviations.

**Amendment 1 (2026-12-03, after the harness self-check and row 0, before any variant is scored).** Row 0 under the first build of the
harness missed the §4.9 reproduction check by 6-14 dB in every row (candidate lower; oracle 4-15 dB higher). Two causes are gaps in
the text above, not in the libraries, and are fixed here. Every variant is scored under the amended harness only.
1. *Levels.* The text gave the echo level against the near speech but no far level, so the echo-to-far coupling was free (the first
   build used far -25 dBFS, echo 0 and +6 dB against a near level of -31 dBFS, i.e. coupling -6 and 0 dB). The §4.9 rule fixed the
   coupling at -6 dB, and that is restored: far active level -25 dBFS, echo = far through the path at -6 dB coupling (active level
   of the echo 6 dB below the far's), near speech scaled to 0 or 6 dB below the echo. Echo tail energy -10 dB relative to the direct
   tap (unstated before; the first build's choice is kept).
2. *Coupling cells (added, gated).* A camera's loudspeaker can couple to its microphone at or above unity gain. With coupling 0 dB the
   baseline already falls to 4-15 dB steady ERLE, while the oracle holds 52-61. Four cells are added and gated under A1, A4 and A7:
   d = 60 ms, echo +6 dB against the near speech, coupling 0 and +6 dB, at 16 and 8 kHz, 8 instances each. They count as grid cells
   for every criterion except A3. Cause on the baseline, from the code: the double-talk detector treats "smoothed near power > 2 x far
   power" as double talk, so an echo path with gain above about +3 dB freezes adaptation (architecture doc §4.6).
3. *ERLE floor.* The oracle writes exact digital zeros once it has converged (its comfort noise is commented out in
   `aec_core.c`), so its ERLE is infinite. The output energy in every ERLE window is floored at 1 LSB^2 per sample, i.e. the
   quantisation floor of an ideal int16 output. The same floor applies to H-A2 and H-A3. The oracle's ERLE on this harness is
   therefore 55-65 dB, not §4.9's 46-57 (a lost harness with an unknown floor), and A1 asks the candidate to suppress far-only echo to
   within 3 dB of that.
4. *Segment D.* The measures of segment D start 0.5 s into it, because the echo tail of C is still in the microphone signal at its
   start. Without the skip the oracle failed its own A5 (8 kHz, 180 ms, echo +6 dB).
5. *Reproduction check.* §4.9's harness is lost and its levels and floor are unknown, so its numbers cannot be reproduced to 3 dB.
   The check is replaced by two others. First, the oracle against itself gives zero deltas. Second, the baseline at echo 0 dB, the
   level closest to §4.9's description, reads 41 dB at 16 kHz against §4.9's 38-40. The first build's row 0 (scratchpad
   `aec/out/row0`) is superseded and not reported.
6. *Spec choices the harness makes where the text is silent* (recorded so they cannot move): TCD reference files are split at pauses of
   at least 0.5 s and trimmed to 100 ms margins before concatenation; segment E's delay is round(1.2 d); ERLE windows are
   non-overlapping 250 ms; convergence time is the start of the last run of windows at or above 15 dB; near-speech gain uses a
   second run with B's echo removed; the report-only echo leak uses a third run with B's near speech removed; divergence streams are
   12 s at -25 dBFS with echo 0.5 x far, and their windows are 500 ms.

**Harness frozen (2026-12-03, before variant 1):** `scripts/aec_harness.py` SHA-256 `5fa88ad4ba11c19d8b5b0c21621eabb894866b8257ba4bea3498ee18ed0fb496`,
`scripts/aec_driver.c` SHA-256 `4b4630d98b80b284fdf0d9b961cfd80307a0ffced97d4fcb05bf683739fc8416`, host libraries from `scripts/build_host_libs.sh`
(stub fixed in the same commit). The oracle against itself is identical on all 164 streams, with every criterion passing; a full run takes about 20 s on 16 cores.

**Amendment 2 (2026-12-03, maintainer decision after V3 and the noise diagnostic of §6; before any V4 exists).** The noise diagnostic showed
that at 16 kHz the A1 gap of V3 is the oracle muting the microphone noise (it writes exact zeros while the far end is active; its
comfort noise is disabled), not echo. Once the noise is negligible, V3 equals the oracle's steady ERLE there. ERLE on a noisy microphone signal
measures noise removal as much as echo removal, so:
1. A1, A2, A4, A6 and A7 are measured on a **noise-free run** of each stream: far, echo path and near speech identical, microphone noise
   set to zero. The 1 LSB^2 floor of amendment 1 stays (about 59 dB of headroom at the grid's echo level).
2. A3 is measured on the noisy (-65 dBFS) run as before, but the Zimtohrli **reference is the echo-free microphone signal** (near speech
   plus microphone noise over B), which is what an ideal canceller outputs, instead of the clean near speech. The near-speech gain clause is
   unchanged.
3. A5 and A8 are unchanged. The steady ERLE, C ERLE and convergence of the noisy run are still reported, report-only.
4. Harness change, so (per the harness rule above) the oracle against itself, row 0 and V1-V3 are re-scored under the amended harness,
   and their new hash replaces the old one before V4 is scored. The table of §6 keeps the old rows and adds the re-scored ones.
5. H-A2 and H-A3 (real recordings, no noise-free version exists) are not changed now. They stay ERLE against the oracle. The known
   effect is recorded here: an AEC that leaves background noise in place reads lower ERLE than the oracle's muting even when no echo
   remains. Before H3 or H4 is scored, the report states the noise level of the far-end single-talk clips so that this can be judged.

**Harness after amendment 2 (2026-12-03, before V4):** `scripts/aec_harness.py` SHA-256 `70bdad2ba466f14b017ec3e0263c96fcd1a26109a13f77390c426239a793c647`
(`aec_driver.c` unchanged). The oracle against itself gives zero deltas and passes A1-A8 on all 164 streams. Row 0 and V1-V3 were re-scored (§6).

**Decision on V8's deviations (2026-12-03).** The maintainer delegated the decision ("you decide, I've already stated our goals": improve
quality, data-driven, against pre-registered metrics). Decided: **A3 (e6 pools, lower bounds -0.075 / -0.090) and A4 (segment C after
double talk) are accepted as named deviations** for V8 (`19f87dd`). V8 then proceeds as a pass under "After a pass" below.
Reasons: (1) both misses sit on a trade-off the oracle resolves by muting, which costs it 3-6 dB of near speech in double talk; V8 keeps
the near speaker better in every cell. (2) Every other gate passes, with margin on footprint and cycles. (3) V8 fixes two defects of the
shipped AEC: the collapse at echo-path gain of 0 dB or more, and divergence on harmonic far ends. (4) Only the sealed data can show
whether the development result carries over. As for NS (§9f), the deviations stay on record: a later AEC that passes A3 and A4 outright supersedes this decision.
Test-half seeds: the harness's per-instance seeds are offset by 1000 for FG/ML. This is a harness flag (`--seed-offset`) whose default of 0 must leave
development output identical. The flag is checked on the oracle against itself and on V8's development grid before the test half is run.

**After a pass.** (1) The chosen build is scored once on the TCD test half (FG far / ML near and the reverse, same grid and seeds
offset by 1000) under A1-A8. The test half is then SPENT for the AEC. (2) H3 and H4 are scored once under H-A1-H-A3 (§3e). Neither
result may change a constant. A failure is reported, and a fix needs fresh held-out data.

## 3i. AEC round 2 development rule (written 2026-12-03, before any build of this round is scored and before the harness is changed)
**Why a second round.** V8 failed H-A1 on H3 (§6). The cause was a start-up gate that never released (architecture doc §4.6 item 16).
Its fix (`fde2665`) shows that V8's H-A2 pass came from the same defect. With the gate released, the median ERLE on the H3 far-end single-talk
clips is 7.0 dB, against the oracle's 13.3. The §3h harness passed V8 for two reasons: its far end was digitally silent whenever no echo
was wanted, and its microphone noise was 20-25 dB below real levels. Goal of this round: on real recordings, cancel echo at least as well
as the oracle (H-A2) without degrading the near speaker (H-A1), and keep every §3h gate that V8 passed. Baseline (row 0, not counted):
`fde2665`. V8 (`19f87dd`) and the oracle `475278e` are reported beside it.

**Data (development).** (1) The §3h synthetic harness (TCD development speakers FA and MK only), changed as below. (2) **Real recordings,
development use:** H3 and H4. Both are spent (§6), so they may now choose constants, and from here on they are development data, never
evidence. (3) The TCD test half (FG, ML) is spent; it is not used for scoring. **Sealed:** the two fresh held-out sets H8 and H9 below.

**Harness changes (one dated amendment of `scripts/aec_harness.py`, hash entered here before row 0 is scored; the oracle, row 0 and V8
are scored under it).**
1. *Loopback floor.* Every stream's far signal carries a floor of pink noise (1/f, 100 Hz-0.45 fs) at -55 dBFS, seeded per instance, through
   the whole stream, including the near-only segment D. It goes through the echo path like the rest of the far signal.
2. *Real microphone noise.* The noisy run uses pink microphone noise at -45 dBFS (the H3/H4 far-end clips sit at -46 to -40 dBFS) in
   place of white noise at -65 dBFS. The noise-free run of amendment 2 (§3h) is unchanged and still carries A1, A2, A4, A6 and A7.
   A3 and A5 use the noisy run, with the echo-free microphone signal as the Zimtohrli reference.
3. *No-echo loopback streams (new, gated by A11).* Near speech only (the D-type near speaker, 20 s), microphone noise as in item 2, and a
   far signal that never reaches the microphone: (i) pink noise at -55 dBFS; (ii) unrelated speech of the other development speaker at
   -45 dBFS; (iii) the harmonic "music" stimulus of A8, gated 0.8 s on and 0.4 s off, at -40 dBFS. All three at 16 and 8 kHz, 4 instances each.
4. *Low-level echo streams (new, gated by A12).* The 60 ms grid cell with the far signal at -45 dBFS instead of -25 dBFS (coupling -6 dB,
   echo about -51 dBFS), at 16 and 8 kHz, 8 instances. Echo measures come from the noise-free run, as for A1: with -45 dBFS microphone noise,
   a noisy-run ERLE would measure the noise, not the echo. Without these streams, a build could pass A11 simply by not cancelling quiet echo.
5. *AECMOS on the harness (report-only).* AECMOS (16 kHz model) on segments A, B and D and on the no-echo streams, at 16 kHz. Report-only,
   because the harness is synthetic. The real-recording gate (A13) carries the AECMOS check instead.

**Criteria.** A1-A10 of §3h (with amendments 1 and 2) apply as written, on the changed harness. In addition:

| # | Criterion |
|---|---|
| A11 | No-echo loopback, every stream: output level against the microphone within ±0.5 dB from 1.0 s to the end, and within ±1.0 dB over the whole stream. The mean Zimtohrli delta against the oracle (reference: the microphone signal) is ≥ -0.05 per rate. Unit test `test_aec_no_echo_loopback` passes unchanged |
| A12 | Low-level echo: per rate, median steady ERLE (noise-free run) ≥ the oracle's median - 3 dB |
| A13 | Real recordings, development: H-A1 and H-A2 of §3e as written, on H3 at 16 kHz, and H-A2 on H3 at 8 kHz, with the scorer `scripts/score_holdout_aec.py` unchanged. Also H-A1 and H-A2 on H4 resampled to 16 kHz. H4 at 48 and 32 kHz stays report-only (§3e amendment) |
| A14 | Near-end level on real recordings: on the H3 near-end single-talk clips at 16 kHz, the median output-minus-microphone level is ≥ -0.2 dB, and no more than 2 % of the clips are below -3 dB |

A13 and A14 use development data that has already been seen. A pass there is necessary but is not evidence; evidence comes only from H8 and H9.
A14's bounds were set after the figures for `fde2665` were known (median -0.03 dB; 1 of 200 clips below -3 dB; oracle -0.01 dB, none below -1 dB).

**Budget and choice.** As in §3h: at most 12 variants are scored on the full harness plus A13/A14, and each is counted and listed in §6
("AEC round 2" table). Exploratory runs (single instances, or a subset of H3 or H4 of at most 50 clips per scenario) go in the round
ledger and are not counted. Choice: among the variants that pass A1-A14, the one with the highest H3 16 kHz median ERLE delta against the
oracle; ties go to fewer cycles. If none passes, the round is reported as negative with the failing criteria, and H8/H9 stay sealed
unless the maintainer accepts named deviations.

**Fresh held-out sets (sealed before variant 1 is scored; pinned in `scripts/holdout_manifest.json` before any download).**
- **H8:** AEC Challenge ICASSP 2021 blind test set (16 kHz, real devices).
- **H9:** AEC Challenge ICASSP 2023 blind test set (48 kHz).

Neither set has been used by this project. Before they are sealed, the file names are checked against H3 and H4, and a clip that appears
in either is dropped (the count is reported). If a set cannot be obtained, its replacement is chosen by the same rule, a public AEC set
with real loopback recordings not used here, before any audio of it is processed.

| # | Criterion |
|---|---|
| H-A4 | H8: H-A1 at 16 kHz and H-A2 at 16 and 8 kHz, as in §3e |
| H-A5 | H9 resampled to 16 kHz: H-A1 and H-A2. At 48 and 32 kHz, absolute figures are report-only, as in the §3e amendment (oracle defect, §4.6 item 15) |

**Amendment 1 to §3i (2026-12-03, after the oracle self-check and row 0 under the changed harness, before any variant is scored).**
1. *Level clauses of A5 and A11.* With the loopback floor present, the oracle fails its own absolute level bounds. On segment D of the four
   coupling cells it reads -1.14 to -1.65 dB (the other cells read -0.14 to -0.42). On one no-echo stream (music, 16 kHz, instance 0) it reads
   -0.65 dB from 1.0 s on. A rule the oracle cannot meet does not measure "no worse than what ships". The level clauses of A5 and A11 therefore
   become: per cell (A5) or per stream (A11), the candidate's level change is at most +0.5 dB and at least min(-0.5 dB, the oracle's own
   value - 0.2 dB). The silent-far-end clause of A5 (0.1 dB) and the Zimtohrli clauses are unchanged. Row 0 passes A5 and fails A11 under
   either reading, so the change was not chosen for row 0.
2. *A12 ceiling.* The low-level echo sits about 51 dB below full scale, so the 1 LSB^2 output floor caps steady ERLE at about 39 dB; the oracle,
   row 0 and V8 all read the cap (38.6-38.7 dB). A12 stays as written: it catches a build that leaves quiet echo in place, which is its purpose.
3. *Choices the harness makes where §3i is silent* (recorded so they cannot move): pink noise is 1/f shaped in the FFT domain over
   100 Hz-0.45 fs and scaled to RMS dBFS; the loopback floor is added after the far speech is scaled, passes the soft clip and the echo path,
   and the soft-clip constant still comes from the speech RMS; the divergence stimuli and the silent-far-end stream get no floor; no-echo streams
   use near speech at -31 dBFS active level (the grid's near level at echo 0 dB), speaker pairing alternating by instance, the "speech" far
   at -45 dBFS active level, "music" at -40 dBFS active level; A11 levels are absolute, its Zimtohrli is the mean delta per rate (bootstrap
   interval printed); low-level echo streams use echo 0 dB (near speech at -51 dBFS) and are judged by A12 only; AECMOS markers are st for A,
   dt for B, nst for D (after the 0.5 s skip) and for the no-echo streams.
4. *Harness:* `scripts/aec_harness.py` SHA-256 `c7fa845946b3405b1c71ca6f5f02937220682c6b287c58e29d596f7959b6a0b2` (`aec_driver.c` unchanged),
   flag `--round2`. Without the flag its output is identical to the frozen §3h harness (checked on three cells, 4 instances, all extra streams,
   oracle and V8). With it, the oracle against itself gives zero deltas.

**H8 and H9 sealed (2026-12-03, before variant 1; no library or scorer has processed them, nobody has listened to them, no level was measured; only file names, headers and durations were read).**
- **H8:** AEC Challenge ICASSP 2021 blind set, `microsoft/AEC-Challenge` at `8f861f0f`, `datasets/blind_test_set/noisy` (added 2020-10-02, during that challenge). No archive exists; the 1000 git-LFS files (16 kHz mono) are pinned by the listing `scripts/holdout_h8_files.tsv` (each file's LFS SHA-256 and size; listing SHA-256 `184ab89e...6166`, 355 MB in all). 100 sessions: far-end single talk 200 pairs, double talk 200, near-end single talk 100 (with and without movement), 6.8-42.1 s. Processed hash `691c36f4...be62`.
- **H9:** AEC Challenge ICASSP 2023 blind set, `blind_test_set_icassp2023.zip` (4.64 GB, SHA-256 `4eb15a85...b200`; its MD5 matches the one the repository README publishes). 48 kHz mono: far-end single talk 300 pairs, double talk 300, near-end single talk 200, 12.2-77.8 s; the 800 personalised-track enrolment clips are stored apart (`subset=enrl`) and are not AEC test material. Processed hash `cd060638...0151`.
- No session of either set occurs in H3, H4 or the other set, so no clip was dropped. Both rebuild to the same processed hash. Licence: repository MIT; data provided as is under its sources' terms, with no restriction on evaluation found.

**Considered and withdrawn (2026-12-04): ERLE on echo-present frames.** After the 8 kHz H-A2 gap of the development build `1f9ccdc` was seen
(first 50 H3 far-end clips: 11.2 against 17.3 dB), a change was drafted: ERLE only on frames where the microphone is 10 dB above its own floor,
meant to remove the oracle's credit for muting background noise. On synthetic FA/MK clips (no real recording scored) it widened the gap from 7 to
25 dB: the oracle mutes the noise during echo too, so the change kept that credit and dropped the quiet frames where both libraries tie. It was
withdrawn before any commit; H-A2, A13, H-A4 and H-A5 stay as written. If 8 kHz H-A2 is the only failure at the end of the round, it is reported
as a named deviation, not re-measured.

**Echo-measure study (rule written 2026-12-04, before any of its measures is computed on real recordings).** Goal of the project: beat the
oracle on quality, performance and footprint, refining a metric when data shows it misjudges the goal. Step 6 found such data: a comfort-noise
variant raised AECMOS echo DMOS on the H3 far-end subset by +0.29 while whole-portion ERLE fell 0.26 dB, and the oracle's noise muting earns ERLE
(above). This study decides, by data, which energy measure H-A2 uses.
- *Data (development only):* the first 50 far-end single-talk clips (sorted) of H3 at 16 and 8 kHz and of H4 resampled to 16 kHz. Never H8/H9.
- *Builds:* the oracle, `fde2665`, `add2ff9`, `1f9ccdc`, the two rejected step-6 variants (comfort noise + overdrive; overdrive only) and the
  unprocessed microphone. None is scored as a counted variant.
- *Measures:* M0, whole-portion ERLE (§3e, current). M1, echo-present-frame ERLE (the withdrawn draft). M2, far-coherent ERLE: the far signal is
  aligned to the microphone by the peak of their cross-correlation (0-500 ms) over the whole clip; over the scored portion, Welch spectra (Hann,
  32 ms, 50 % overlap) give the magnitude-squared coherence of the aligned far signal with the microphone and with the output, bias-corrected
  ((γ² − 1/K)/(1 − 1/K), clipped at 0, K segments); the far-coherent power of a signal is Σ γ'² S over 100 Hz-0.45 fs; M2 = 10 log10 of the
  microphone's far-coherent power over the output's, with the output term floored at the 1 LSB² floor of §3h amendment 1 over the same band.
- *Reference:* AECMOS echo DMOS (16 kHz model; 8 kHz rows resampled to 16 kHz), which was trained on human ratings.
- *Criterion:* Spearman correlation, over all (clip, build) pairs other than the oracle, between the measure's per-clip delta against the oracle and
  the AECMOS echo-DMOS delta, per set and rate; the 95 % interval comes from 10 000 bootstrap resamples over clips (seed 20261203).
- *Decision:* the measure with the highest pooled correlation replaces M0 in H-A2 (A13, H-A4, H-A5; bound unchanged: median no more than 3 dB
  below the oracle) only if its correlation exceeds M0's by at least 0.10 and the bootstrap interval of that difference excludes 0. Otherwise M0
  stays. If no measure reaches 0.30, the result goes to the maintainer before any change. The study's script, its hash and all figures go in §6;
  M0 stays a report-only row whatever the outcome.
- *First run (2026-12-04, `scripts/echo_measure_study.py` SHA-256 `af8ae7fb...1edc`).* Pooled Spearman with the AECMOS echo delta: M0 +0.562,
  M1 +0.574, M2 +0.726; M2 − M0 +0.164 [+0.091, +0.239]. Median M2, oracle against `1f9ccdc`: 51.4 against 39.5 dB (H3 16 kHz), 50.7 against
  40.2 (H3 8 kHz), 28.1 against 32.6 (H4 16 kHz). Not adopted: a synthetic check (FA/MK-free generated signals, no real audio) then showed that
  clipping γ'² at 0 leaves a positive bias proportional to the output's noise power, so M2 as written still rewards muting background noise: with the
  echo removed and the noise kept it reads up to 9 dB (noise -45 dBFS) or 20 dB (-35 dBFS) below a muted output.
- *Amendment 1 to the study (2026-12-04, after the first run and the synthetic check, before any rerun):* M2 drops the clip at 0 (the
  correction (γ² − 1/K)/(1 − 1/K) stays, the band sum of γ'² S may go negative and is then floored at the 1 LSB² output floor). On the synthetic
  check this removes the noise-muting credit in 22 of 24 cases; a known limit remains for low-frequency-heavy far signals with loud noise and short
  scored portions (16 kHz, pink far, noise -35 dBFS, 10 s: no separation), where the estimator's variance, not its bias, dominates. The study is
  rerun once with this M2 under the same data, builds, criterion and decision rule. The first run's figures were seen before this amendment.
  Whether "median no more than 3 dB below the oracle" suits M2 (both libraries can sit near the output floor) is a separate question; if M2 is
  adopted, the bound goes to the maintainer with the rerun's medians before any counted run.
- *Rerun (2026-12-04, SHA-256 `44e87644...6ba2`).* Pooled Spearman: M0 +0.562 [0.470, 0.645], M1 +0.574, M2 +0.701 [0.630, 0.762];
  M2 − M0 +0.140 [+0.064, +0.218] (H3 16 kHz +0.080, H3 8 kHz +0.322, H4 16 kHz +0.056). **Decision: M2 replaces M0 in H-A2.** Median M2,
  oracle against `1f9ccdc`: 54.5 / 39.9 dB (H3 16 kHz), 50.9 / 41.6 (H3 8 kHz), 29.9 / 36.5 (H4 16 kHz). Per clip, oracle minus `1f9ccdc`:
  median +3.1, +7.3, 0.0 dB; a quarter or more of the clips have both libraries at the output floor. The bound is open (maintainer).
- *Bound (maintainer's decision 2026-12-04; rule written before the cap is computed, after the rerun's medians were seen).* Beyond some level,
  more cancellation is not heard, and the oracle reaches its high M2 by muting to near zero. Each clip's M2 is therefore capped at C, and H-A2 reads:
  median over clips of min(M2, C) no more than 3 dB below the oracle's. C is set once, from the rerun's per-clip table (`results.csv`, development
  data, all seven builds, the three groups pooled): for every C from 10 to 60 dB in 1 dB steps, fit AECMOS echo DMOS = a_clip + b·min(M2, C) by
  least squares with one intercept per (group, clip); C is the value with the smallest residual sum of squares, rounded down to a whole dB. The
  95 % interval of C (10 000 bootstrap resamples over clips within groups, seed 20261203) is reported. If the best C is at either end of the range
  or b ≤ 0, the result goes to the maintainer instead. The same C applies to A13, H-A4 and H-A5 at every rate. It is never re-fitted on H8 or H9.
- *Cap fitted (2026-12-04, `scripts/echo_measure_cap_fit.py` SHA-256 `a518cc7e...205a`): **C = 36 dB**, b = +0.063 DMOS per dB, 95 % interval
  of C 29-51 dB.* Residual sum of squares 216.9 at 10 dB, 161.3 at 30, 158.2 at 35, 159.4 at 40, 171.1 at 60. Median min(M2, 36) on the study
  clips, oracle / `1f9ccdc` / `add2ff9` / `fde2665`: 36.0 / 36.0 / 33.9 / 19.0 (H3 16 kHz), 36.0 / 36.0 / 36.0 / 23.7 (H3 8 kHz), 29.9 / 36.0 / 34.4 / 12.6
  (H4 16 kHz). Consequence: where both libraries reach the cap on most clips, the median ties, so H-A2 can show "no worse" but not "better";
  beating the oracle on echo is shown by H-A1 (AECMOS echo). Scorer: `scripts/score_holdout_aec.py` SHA-256 `dd7bf780...f300` computes M2
  (code identical to the study's), gates on the capped median and keeps whole-portion ERLE as a report-only row; validated on the synthetic
  FA/MK set (self-deltas 0, byte-identical reruns, unprocessed microphone 0 dB) and against the study's per-clip M2 on its 50 clips (≤ 5e-7 dB).

**Amendment 3 to §3i (2026-12-04, maintainer's decision; after development steps 6-8 on the H3/H4 subsets, before any further counted run and before H8 or H9 is processed): double talk judged on echo and near speech together.**
1. *Change.* In H-A1 wherever it is gated (A13 on H3 and H4 at 16 kHz, H-A4, H-A5; H-A3 at 48 kHz stays report-only), the two double-talk
   clauses are replaced by: (a) the lower bound of the mean per-clip delta of (echo DMOS + other DMOS)/2 is ≥ -0.05, and (b) the lower bound of the
   other-DMOS delta alone is ≥ -0.15. Bootstrap as before (paired, over clips, 10 000 resamples, seed 20261203). The far-end single-talk echo clause
   and the near-end single-talk other clause are unchanged. Both separate double-talk deltas stay in every report.
2. *Why.* On real recordings the double-talk deficit is a trade, not a distortion. On the first 50 H4 double-talk clips, on the 26 where the oracle
   barely cancels (whole-portion ERLE < 3 dB; its output is close to the microphone), the development build removes the echo (echo delta +1.16) and
   loses near speech (other delta -0.57, with some 0.5 s windows of silence); on the other 24 both deltas are positive (+0.19, +0.13). Over the 50
   clips: echo +0.69, other -0.24 (H3 16 kHz: +0.04, +0.02). The per-clip echo and other deltas correlate at -0.82, and every change tried in steps
   6-8 moved along that line. Gating each dimension alone requires keeping echo the oracle keeps, which is not "better than the oracle".
3. *Guard.* (b) keeps a build from passing by muting the near speaker. Its bound (-0.15) was set after the figures above were known; the
   development build `4c5f44e` does not meet it on the H4 subset (lb -0.495 at n = 50), so it does not pass that build.
4. *Re-scoring.* Row 0 and variant 1 are re-scored on H-A1 from their existing per-file results (no audio is reprocessed) and the results added to
   §6; not new counted variants. The scorer change and its hash are recorded here before any counted run.
5. *Scorer:* `scripts/score_holdout_aec.py` SHA-256 `0c178d3e...3af4` (adds explicit §3i A13 verdict lines for H4 at 16 kHz). Validated on the
   synthetic FA/MK set (oracle against itself: all lower bounds +0.0000, pass; two runs byte-identical).

**Amendment 4 to §3i (2026-12-04, maintainer's decision, after variant 3 and development step 11): development on the full H3 and H4 sets.**
The limit of 50 clips per scenario for exploratory runs is dropped: H3 and H4 are spent development data (never evidence), and exploratory runs
may use all of them. Reason: on 50 clips the double-talk lower bounds cannot resolve the margins that decide a counted run. Every build of steps
5-11 sits within about 0.01 of the H3 double-talk combined bound, and variant 3's 50-clip projection (lb -0.011) missed its full-set value
(-0.050) by four times that. Counted runs are unchanged (full harness grid plus A13/A14 on the full sets, at most 12, each listed in §6); H8 and H9
stay sealed and remain the only evidence.

**After a pass.** The chosen build is scored once on H8 and H9. Both are then spent, and neither result may change a constant. (Done 2026-12-04 for `ac085b4`: H8 and H9 are SPENT; result in §6.)

## 3j. Continuous integration (maintainer's decision 2026-12-04)
**Purpose.** CI keeps the codebase improving as it evolves. It uses the same metrics this document judges success by, and compares every change
against the code it changes: the baseline is the pull request's base ref (`main` for pushes), not a fixed build. The oracle `475278e` was the
starting point; it may appear as a report-only reference row, never as the bar.
**What runs** (`tools/gate/run_gate.sh`, judged by `tools/gate/summarize.py`, both in the repository; pinned metric versions in
`tools/gate/requirements.txt`; cycles on the Thingino QEMU fork with the howvec plugin of §3b):
- *fast* (every push): unit tests on the host, under ASan+UBSan and under `qemu-mipsel -cpu XBurstR2`; the ABI check; the defect sweep; footprint
  F1-F4 and cycles P1/P3 against the baseline; the AEC harness `--round2` full grid, 8 instances (A1-A12).
- *aec-real*: A13 and A14 on the full H3 and H4 development sets (§3i amendment 4), with the scorer's rules (capped far-coherent ERLE, amendment 3).
- *ns-real*: B1-B3 and B11 on D1.
The rules and bounds are those of §3, §3a, §3b, §3h and §3i, with the baseline in place of the oracle: no criterion may be worse than the baseline
by more than its stated margin, and footprint and cycles may not exceed the baseline's.
**Sealed sets are never used by CI.** CI runs are monitoring of development builds on development data. They are not counted variants: the
budgets and choice rules of a development round still apply only to the counted runs listed in §6. The manual held-out job stays for one-off
release scoring.
**Known items.** An item accepted by a dated decision is listed in `tools/gate/known_issues.json` with its measured value and the reference here.
CI shows it as a warning; a value worse than the recorded one fails. An item keyed to a baseline commit applies only while that is the baseline.
**This pull request against `main` (`1f0a840`), accepted as deviations (maintainer, 2026-12-04).** `main`'s AEC (PR #2) barely cancels on real
recordings (capped far-coherent ERLE median 3.6 / 2.3 dB on H3 / H4 at 16 kHz against this branch's 35.4 / 36.0; far-end echo DMOS +1.04 / +1.41,
double-talk combined +0.28 / +0.35 for this branch). NS passes B1-B3 and B11 against `main`. The deviations: the double-talk near-speech guard
(H3 lb -0.29, H4 -0.50; the same trade as against the oracle); footprint and cycles (`.text` 33 084 → 45 647 B, AEC heap 102 544 → 245 772 B,
AEC cycles 1.215 x at 16 kHz and 1.050 x at 8 kHz, AGC heap 44 → 84 B, AGC stack 168 → 176 B, AGC cycles 1.081 x / 1.278 x); harness A5 Zimtohrli
in 16k-d60-e6-c0 / c6 (-0.073 / -0.087). They lapse once this branch is merged and becomes the baseline.
The known-item values for compiler-sensitive metrics (`.text`, cycles, stack) are recorded from CI's toolchain (Ubuntu 24.04, gcc-14 mipsel), run 47450667976 (`.text` 33 539 → 45 947 B, AEC cycles 1.209 x / 1.045 x, AGC stack 188 → 196 B); the byte counts of the paragraph above are the local figures. A manual run with `baseline` and `candidate` set to the same commit self-tests the rules: every criterion must pass with zero deltas.
The CI step that scored ViSQOL on single TCD-VoIP clips against `main` is retired: it was noisy (the same unchanged NS passed and failed rows in
one run), and its "AEC" rows never called the AEC (`tests/process_wav.c` has no far-end input).

## 3k. Requirement rows for the library's own settings (written 2026-12-09, before any scoring; report-only, no gate is changed)
**Why.** The maintainer's goal is `product_requirements.md` inside the ABI of this phase (`design_and_interface.md` §2: NS policy 0-3, `WebRtcAgcConfig`, `hpf_process(state, data, n)`),
not parity with the oracle. The rule of §3 judges a build by delay-compensated speech-quality metrics against a baseline; those metrics reward attenuation, and the branch was tuned
on them before the requirements existed (`product_requirements.md` R1, status column; `field_observations.md` §18). Nothing in §3, §3d or §3j below is edited. This section adds
rows that read the same builds against R1 (two modes), R3 (hum before the spectral estimate) and R6 (environment preserved, "no hum-removal quality row").
**Scope and status.** Every row is **report-only** until promoted (conditions at the end). Data are the lossless take of `field_observations.md` §17 (Noorio T110, `../libaudioProcess-neo-corpus/manifest.json`,
segment names below) and are **development data**: no sealed split exists yet (`field_corpus.md` §6 item 8), so nothing here may be scored for a release and no threshold below is a pass mark.
Rows are computed per ABI setting (NS off, policy 0-3; HPF on/off; AGC on/off with the `rad` defaults of `field_observations.md` §18) by `scripts/field_replay_report.py`, against the **input** (the unprocessed stream, delay-compensated),
with the oracle as a report column. **The first run is row 0 of this phase:** the baseline for later source changes is this branch's HEAD at that run (it includes the defect-27 fix, unlike `73c35cd` of `field_observations.md` §18); the report script takes two libraries, oracle and candidate, and the baseline is run as the candidate. A change is judged by the sign it must have, not against the oracle.

| Row | Requirement | Segment(s) | Metric (change against the input unless stated) | Wanted direction | Status of the computation |
|---|---|---|---|---|---|
| E1 hum depth | R3, R1 Mode 1 and 2 | `silence_1/2/3` | **level** of the 60, 120, 180 Hz lines (`line()` level, dBFS) against the input, with the change of the flank level (4-14 Hz away) beside it; prominence is reported but not judged (a lower floor under an untouched line raises it, added noise lowers it) | line level falls while the flank level is near unchanged (Mode 1) | exists (`line()` returns both; the flank level is **new**) |
| E2 comb depth | R3, R1 | same | mean level of the lines 7..17 x 29.85 Hz, flank level beside it (as E1) | falls | exists |
| E3 floor | R1 Mode 2 | same | rms and frame p10/p50/p90 (pause depth) | Mode 2: falls; Mode 1: not required | exists |
| E4 low-band loss | R1 Mode 1, R3 | `footsteps_then_quiet`, `silence_*` | bands 50-120, 120-250, 250-500 Hz, change in dB, **excluding the bins within ±1.5 Hz of 60, 120 and 180 Hz and of k x 29.85 Hz for k = 7..17**, inside each band | Mode 1: small non-line loss | band powers exist; the line-excluded variant is **new** |
| E5 weak-event retention | R1 Mode 1, S12 | `claps_12_onsets` (12 onsets), `sync_*_claps` | per-onset energy retention and peak (`clap_metrics`), clipping in/out | near 0 dB, no new clipping | exists |
| E6 ambience recovery | R1 Mode 1, R6 | the stretch after the last `sync_start_claps` onset (7.0 s) into `silence_1` (10-33 s); `speech_near_1m` (ends 73 s) into `silence_2` (77-97 s); not the 12-clap run (claps 1.5-3.5 s apart) and not the end claps (about 2 s of recording left) | output level over input level in 1 s windows (the windows must fit inside the stated stretch); time until within 1 dB of the reference offset (output over input level, dB). Reference: for the `sync_start_claps` stretch the offset over `silence_1` 24-33 s (after the events and the NS warm-up; the input has no quiet stretch before 3.5 s); for the `speech_near_1m` stretch the offset over `silence_1` 24-33 s as well, compared with `silence_2` 87-97 s | the offset returns to the reference | **new** (AGC and NS recovery are separate effects: report with AGC on and off) |
| E7 speech retention | R1 Mode 2 | `speech_near_1m`, `speech_far_3m` | `active_retention` (300-3400 Hz, loudest quarter of frames) and speech-band change | near 0 dB while E3 falls | exists |
| E8 isolation trade | R1 Mode 2 | `silence_*`, speech segments | pause depth (E3 p10) against E7, one point per policy (a curve, not a number) | deeper pause at equal retention | derived |

**Limits written down in advance.**
- The take's footsteps barely register (`field_observations.md` §17 item 4): 3-4 dB above the floor. E4 on `footsteps_then_quiet` is therefore not interpretable as a footstep result until a louder path is captured (R4 gap); it is still reported, labelled "weak stimulus".
- One camera, one room, one speaker, a speech-to-floor ratio of 8-11 dB (`field_observations.md` §18.6 item 2). Wind (D10) has no clip yet, so there is no wind row.
- The camera's `ns_level` does not equal the library policy (`field_observations.md` §18.6 item 1); rows are labelled by **policy**, never by "level".
- Prominence grows with segment length (`line()`): compare conditions only within one segment.

**What the rows mean for the gate (proposed; not in force).** The gate's quality rule (§3) stays as the quality-against-baseline criterion for CI (§3j). The requirements add clauses it cannot express, and
these are written now so that a development round can be judged by them later, under a rule written first:
- **Q-H. Hum clause (R3, R6):** E1 and E2 (line level) must fall by at least a margin to be chosen after a development round (margin to be fixed from the first development rows, before any sealed scoring).
- **Q-E. Environment clause (R6, Mode 1 reading):** E4 and E5 must not lose more than a margin against the **input** at the settings that claim environment preservation; it is judged against the input so that attenuation cannot earn a pass.
- **Q-I. Isolation clause (Mode 2):** E8 must not be dominated by the baseline (not less pause depth at equal speech retention).
- A change that raises §3 quality while worsening Q-H, Q-E or Q-I is reported as a trade and needs a dated maintainer decision, as the double-talk deviation of §3j.
**Promotion** of any row to a gate needs: (a) a sealed field split defined first (`field_corpus.md` §6 item 8); (b) margins written before the sealed data are scored; (c) the louder-footstep and wind captures for E4/E6, else those rows stay report-only; (d) the maintainer's dated decision, entered here (never by editing this paragraph).
**Tests that must accompany a source change** (written with the change, as `test_ns_leading_silence` was for defect 27): synthetic hum + comb + speech through NS (E1/E2 depth and speech preserved); HPF -3 dB point at 8/16/32/48 kHz (`test_harness_impact.md` row 19); AGC `mode` honoured (item 24). The CI additions (a `field-replay` job once a sealed split exists) are for the promotion decision; none is added now.

## 3l. Which echo canceller OpenIMP uses: neo AEC (V8 line) or OpenIMP's WebRTC AECM (maintainer's decision 2026-12-09: "based on our metrics"; rule written before any AECM run)
**Question.** OpenIMP's DMIC path loads this library's AEC; its AI path uses the bundled AECM (`../openimp/src/audio/openimp_aec.c`, echo mode 3, comfort noise off, 8 and 16 kHz only). With the vendor SDK to be dropped and the oracle no longer needed for firmwares that use OpenIMP (maintainer, 2026-12-09), one canceller should serve both paths, chosen by the metrics below. Nothing here is a release gate; it selects a component.
**Candidates (two builds, both through the unchanged harness).** *N* = this repository's AEC at HEAD `a2712ab` (the V8 line with defect 16 still open, §4.6 item 16). *M* = OpenIMP's AECM as shipped (`openimp_aec_create(rate)`, reference delay 0), wrapped by `../openimp/tests/audio/aec_shim.c` into `audio_process_aec_*` (frames of whole 10 ms blocks, a shorter tail copied through, as the harness driver does). No tuning of either build before or during this comparison; if a build is changed afterwards the comparison is repeated and the change counted.
**Measures (all existing, frozen).** (a) `scripts/aec_harness.py --round2`, speakers FA,MK, 8 instances, `--jobs 4`, the full grid (8 and 16 kHz), run once with N in the harness's reference slot and M as the candidate (amended before any run: a second run with the slots swapped would give the same absolute per-build columns, which are what is read); the absolute per-build columns (ERLE, convergence time, double-talk near-speech gain, recovery, transparency, delay reach, divergence, path change, no-echo loopback, low-level echo, latency) are what is compared, the A1-A12 verdict words are not read as pass/fail for either build. (b) `scripts/score_holdout_aec.py` on **H3 and H4 (development data since §3i amendment 4)**: AECMOS echo and other DMOS, capped far-coherent ERLE (M2), near-end level change (A14). H8, H9 and the TCD test half stay spent and are not used. (c) Footprint and cycles by §3a/§3b methods (heap after create, peak heap, process stack, `.text`, howvec cycles per frame at 16 and 8 kHz). (d) Rates 32 and 48 kHz: AECM does not support them; recorded as "no cancellation" for M, with N's figures as report-only.
**Groups and the rule.** Group P (near-end preservation, what R1 and the talkback requirement protect): double-talk near-speech gain, near-end level on real clips (A14), transparency with a silent or low-level far end (A5, A11), near-end single-talk AECMOS other. Group E (echo removal): steady ERLE and M2, far-end single-talk AECMOS echo, convergence time, recovery after double talk. Group R (robustness): delay reach, divergence stimuli, path change. Group C (cost): heap, stack, `.text`, cycles, rates served.
Margins are the gate's existing ones: ERLE and M2 3 dB, near-speech gain 1.0 dB, level 0.5 dB, Zimtohrli 0.05, convergence 0.1 s, AECMOS 0.1.
1. A candidate is **disqualified** if it is worse than the other by more than the margin in any cell of group P, or fails any group R measure the other passes (A7, A8), or loses audio (output not equal to the input within 0.5 dB when no echo exists, A11).
2. Among the candidates not disqualified, the one with the better group E result wins: better means higher median ERLE and M2 beyond the margin in more cells than the other loses, and no worse AECMOS echo beyond the margin.
3. If both qualify and neither is ahead beyond the margins on group E, the one with the lower group C cost wins (AECM is expected to, and it needs no port).
4. If **both are disqualified**, neither is adopted and the result goes to the maintainer.
**Limits stated in advance.** The harness's echo model and the TCD-VoIP speech are not a camera's loudspeaker path; on-device AEC runs do not exist (`quality_gate_proposal.md` §6, the oracle's AEC has never run on a camera either). Both builds are scored on development data only; any later adoption claim needs fresh held-out sets (§3h, ICASSP 2021/2023 blind sets) under a rule written first.

**Result of §3l (run 2026-12-09, after the rule was committed; N = this repository's AEC at `a2712ab`, M = OpenIMP's AECM through `../openimp/tests/audio/aec_shim.c`; development data only; nothing tuned).** Harness: `scripts/aec_harness.py --round2`, FA/MK, 8 instances, `--jobs 4`, 64 s. Scorer: `scripts/score_holdout_aec.py --sets H3,H4`, 4 800 (pair, rate) jobs, 570 s, 0 failures. Files and logs are outside git under `~/.cache/libaudioprocess-holdout/aecm_vs_n/`. Medians, N / M:
| Group | Measure | N | M |
|---|---|---|---|
| P | double-talk near-speech gain, synthetic grid (dB) | -0.3 to +0.2 | **-4.1 to -7.4** |
| P | double-talk near-end quality (AECMOS other, H3 16 kHz / H4 16 kHz / H3 8 kHz / H4 8 kHz) | 3.23 / 3.17 / 3.19 / 2.98 | **1.79 / 1.87 / 2.04 / 2.26** (deltas -1.44, -1.30, -1.15, -0.72) |
| P | near-end single talk, AECMOS other (H3 16 / H4 16) | 4.10 / 4.04 | 3.76 / 3.25 (deltas -0.33, -0.79) |
| P | no-echo loopback with speech or music, AECMOS other (synthetic) | 3.17 / 3.13 | **1.98 / 2.01**; Zimtohrli against the microphone about 4.99 / 2.2-3.4 |
| P | silent far end, level change (dB) | -0.0000 | -0.07 |
| E | steady ERLE, noise-free, synthetic (dB) | 58.3-58.6 | 39.2-41.6 |
| E | steady ERLE, far end at -45 dBFS (A12) | 38.6 (16 kHz), 38.7 (8 kHz) | **0.07 / 0.91** |
| E | convergence, noise-free (s) | 0.00-0.25 | 0.00-5.75 |
| E | path change 100 to 40 ms, reconvergence (s) | 0.25 | 3.62 |
| E | far-end echo DMOS, H3 16 kHz / H4 16 kHz (st) | 3.93 / 4.02 | 4.03 / 3.99 (H3 lb +0.21, H4 lb -0.16) |
| E | double-talk echo DMOS, H3 16 / H4 16 | 4.03 / 3.92 | 4.35 / 4.27 (+0.31, +0.35) |
| E | uncapped M2 on H3 (16 kHz / 8 kHz) | 39.6 / 41.7 | 45.0 (H4) / 53.2 |
| R | divergence stimuli, worst 500 ms window against the mic (dB) | -20 to -24 | -0.07 to -0.29 (no growth); steady ERLE on the tone stimulus 0.1 dB |
| C | heap after create (B) | 245 760 | 29 900 (8 kHz), 30 256 (16 kHz) |
| C | `.text` MIPS -Os (B) | 16 320 (`aec.c` only) | 31 424 (`openimp_aec.c` with the WebRTC sources) |
| C | rates served | 8, 16, 32, 48 kHz | 8 and 16 kHz; **none at 32 and 48 kHz (echo DMOS 1.6-2.0, ERLE 0 dB)** |
| C | cycles per frame | not measured (the gate's howvec QEMU is not built in this session) | not measured |
**Rule applied.** M is **disqualified by group P**: near-end speech is attenuated by 4-7 dB in double talk on the grid and the near-end AECMOS drops by 0.3-1.4 points on real recordings, against margins of 1.0 dB and 0.1 points; it also does not cancel at all at a low far-end level (A12) and serves only 8 and 16 kHz. N is not disqualified: it passes the steady-state no-echo level (±0.5 dB), A7 and A8. **N is chosen** for OpenIMP's DMIC and AI paths by the rule. Group E is mixed and is stated without spin: on the synthetic grid N cancels far deeper (58 against 40 dB steady ERLE), on the real recordings M removes more echo (double-talk echo DMOS +0.3, higher uncapped M2) at the price of the near-end speech.
**What this does not say (corrected 2026-12-09, same day: the first version of this paragraph wrongly called defect 16 open).** Defect 16 (the half-duplex start-up gate) is **fixed** at `a2712ab` (`modern_replacement_architecture.md` §4.6 item 16); its recorded consequence is the open one. Two things in the numbers above are that fix's consequences, not the defect: (1) the whole-stream level loss of 1.4-2.6 dB on no-echo speech or music loopbacks is the by-design start-up gate (it ends after 0.5 s of far signal without evidence of an echo, or 3 s regardless), against the 1.0 dB whole-stream clause of A11 (both builds fail that clause: M -1.9 / -2.6 on the same streams; the steady-state clause, ±0.5 dB from 1.0 s, is met by both); (2) on **real recorded echo N cancels less than M** (far-end echo DMOS, uncapped M2) and about 6 dB less than the oracle (item 16: median ERLE 7.0 dB against the oracle's 13.3), because V8's earlier real-recording ERLE came mostly from the stuck gate. That open consequence is the reason a real-echo development round is the next AEC work (a rule written first: far end and background at real levels, AECMOS and M2 on H3/H4 development data, fresh held-out sets from the ICASSP blind sets). Cycles are unmeasured for both. The AECM figures are for OpenIMP's configuration as shipped (echo mode 3, comfort noise off, reference delay 0); tuning it was not part of this comparison and would need a new rule and a new count.

### 3k amendment 1 (2026-12-09, written after row 0 of `field_observations.md` §19 and before any further scoring): E6 redefined
Row 0 showed that the E6 "time until within 1 dB of the 24-33 s reference" mixes the NS floor adaptation (the estimate keeps deepening through `silence_1`) with the response to events. E6 is replaced by two separate report-only quantities: **E6a, floor adaptation**: the output-minus-input level offset in 1 s windows over `silence_1` (10-33 s), reported as a trajectory and as the change between 10-15 s and 28-33 s; **E6b, event response**: the offset over the last 5 s of `silence_1` (28-33 s, before the events of `speech_near_1m`) subtracted from the offset over the first 5 s of `silence_2` (77-82 s, after them); a value within ±1 dB means the ambience level came back. E6b is contaminated by E6a for settings whose offset still drifts; it is read together with E6a. The windows and the older "settle time" fields stay in the results for continuity.

## 3m. Hum and comb stage for OpenIMP (candidate H; rule written 2026-12-09, before any build of H exists or is scored)
**Aim.** R3 / R1 Mode 1: remove stationary electrical lines (mains and the sensor-clock comb, §16) ahead of the NS estimate **without** taking the floor, speech or events with them (`field_observations.md` §19 reading 1: no current setting separates a line from its floor). Home: `../openimp/src/audio/fx`, in the chain ahead of NS (`openimp_fx_chain_process`).
**Candidate H (design stated in advance, parameters not yet chosen from data).** A background analyser keeps a long-term power spectrum (Welch, about 2 Hz resolution) of the signal entering the stage; peaks below 1 kHz whose prominence over the local floor stays above a threshold for at least 10 s are tracked (frequency refined by interpolation, follows drift); each tracked line gets a narrow peaking cut whose depth equals the measured prominence (it brings the line to its floor, never below), in the time domain (no added delay, no change of NS's 96-sample delay). Nothing above 1 kHz is touched (alarm and siren tones stay, S12). The analyser and the cuts run whenever the stage is enabled; how a caller enables it (with NS, with HPF, or its own setting) is a separate decision and is not part of this rule.
**Measures (all existing, §3k and §3, development data only: the take and `lossless_quiet_a`; no sealed field split exists).** For every NS policy 0-3, with HPF off and with HPF on, AGC off, and for the chain NS 1 + HPF + AGC: H against the same setting without H (so the comparison is paired and the oracle plays no role):
1. **Lines fall, floor stays (E1, E2).** At 120 Hz and the mean of the comb lines 7..17 x 29.85 Hz: (line level change) - (flank level change) <= -6 dB, and the flank level change differs from the setting without H by at most 1.0 dB.
2. **Nothing else moves.** E4 no-line bands 50-120, 120-250, 250-500 Hz in silences, speech 1 m and footsteps: within ±0.5 dB of the setting without H. E5 clap retention within ±0.5 dB. E7 speech retention (1 m and 3 m) within ±0.5 dB. E3 floor within ±0.5 dB.
3. **Zero added delay:** cross-correlation delay equal to the setting without H (96 samples with NS, 0 without).
4. **Quality gate (§3, B1-B3, B11 on D1) not worse than without H** beyond the §3 margins, once H is in a build the gate can score.
5. **Unit tests, written with the stage:** (a) a synthetic stationary line set + speech: line level falls by at least 6 dB more than the flank, speech band within 0.5 dB; (b) a 3 kHz alarm tone and a 30 s harmonic series above 1 kHz pass unchanged (within 0.1 dB); (c) a line that appears mid-stream is found within its stated time and removed; a line that disappears is released; (d) digital silence and full scale input give no NaN, no wrap; (e) 8, 16, 32 and 48 kHz.
6. **Report-only, stated as limits in advance:** a persistent low-frequency tone from a real source (an idling engine, an HVAC fan) lasting more than 10 s is also treated as a line and cut; the take contains no such source, so this is measured on a synthetic idle (harmonics of 25 Hz, 30 s) and reported as removal depth, not judged. Cost: cycles per sample under `qemu-mipsel -cpu XBurstR2` (the §3b method, not available in this session; stated as not measured if so) and code and state size.
**Budget and choice.** At most 6 counted builds of H, each scored on the development data and listed with its result; if more than one passes, the one with the smaller state and cycle cost is chosen; if none passes, the result goes to the maintainer. Parameters (threshold, depth cap, time constants, band limit) are chosen on the development data only, before any later sealed data exists, and every change is a counted build.

**Result of §3m (2026-12-09; four counted builds of H, one scored in full; development data; `field_observations.md` §19 and the paired replay `results_hum.json` outside git).** Builds counted: H1 (1024-point analysis, 8 dB threshold): the 120 Hz line fell 15 dB but the flank 1.4 dB, the comb not found (resolution too coarse: a line 13-17 dB high at 0.04 Hz bins is about 0 dB at 1.6 Hz bins); H2 (4096 points at 1 kHz, 4 dB threshold, no persistence): many chance peaks cut; H3 (5.5 dB threshold, a peak must persist 3 updates of about 4 s): the build scored below; H4 (4 dB threshold with persistence): output identical to H3 (no further line persisted). **H3 is the candidate** (`../openimp/src/audio/fx/hum.c`). Against the same setting without H, mean over the three silences unless noted:
| Rule item | Result | Verdict |
|---|---|---|
| 1 lines fall, floor stays: 120 Hz line minus flank | -11.6 to -11.7 dB at every NS policy, HPF, NS 1 + HPF (+ AGC); flank within -0.3 to -0.4 dB | **met** |
| 1 comb lines 7..17 x 29.85 Hz | -0.1 dB level, 0.0 flank | **not met**: two to three comb lines (209, 269, 328 Hz) reach 7-10 dB at the analyser's resolution; the rest sit below the chance level, so the stage cuts the mains line and the strongest comb lines only; the 60 Hz line (weak on this camera) is not cut |
| 2 floor E3 within ±0.5 dB | -1.1 dB at NS policies 0-3, -0.1 dB with HPF | **not met as written**: the removed 120 Hz line is itself part of the floor's rms (about -48 dBFS against -43 dBFS) |
| 2 E4 no-line bands within ±0.5 dB, silences | -0.2 to -0.35 dB (50-120 Hz) | met |
| 2 E4, speech 1 m, 50-120 / 120-250 Hz | +0.7 to +1.7 / +0.4 to +0.8 dB with NS (policy 0-3), -0.3 / -0.0 with HPF only | **outside the margin, in the favourable direction**: with the line gone the NS estimate takes less of the speech's low band |
| 2 E5 clap retention, E7 speech retention (1 m, 3 m) | within ±0.03 dB | met |
| 3 added delay | 0 samples (time-domain cuts) | met |
| 5 unit tests (`tests/audio/hum_test.c`): lines at 8/16/32/48 kHz, alarm and harmonic series above 1 kHz, appearing and vanishing line, silence and full scale | line -17.8 to -18.1 dB with the flank within 0.6 dB; alarm and series unchanged (< 0.1 dB); an appearing line is cut (-10 dB over 50-60 s, ramp 3 dB per 4 s) and released within 40 s; no NaN, no wrap, digital silence unchanged | met |
| 4 gate B1-B3/B11, cycles, size | **not run**: H is not in a build the gate scores; cycles not measured (no howvec QEMU in this session). Heap about 150 kB per instance (4096-point buffers, spectra), a cost to weigh against F-rows | open |
| 6 limits | a stationary low-frequency tone from a real source (idling engine) longer than about 20 s would be cut; **not measured** (no such clip, no synthetic idle run yet) | open |
**Outcome by the rule written first:** H3 does **not** pass (the comb clause and, as worded, the floor and speech-low-band margins), so the result goes to the maintainer. What it establishes: the mains line is removed cleanly with no delay, floor and events untouched; the comb at 0.04 Hz-bin prominence 13-17 dB is below what a stage with an 0.24 Hz analysis can separate from chance without a harmonic model; and two margins of item 2 reward the wrong direction (less of the speech's low band removed). **Proposed, for the maintainer's dated decision (not applied):** (a) make the E3/E4 margins one-sided (collateral change that moves towards preservation is allowed); (b) accept the mains line as the stage's scope and report the comb as a separate candidate H5 (a harmonic-comb detector over the fundamental, 2 of 6 counted builds left); (c) the idle-engine limit measured before any wiring.

### 3m amendment 1 (2026-12-09; decided by the delegated authority of the maintainer's "you decide", from the requirements, after the first result and before the next build)
`product_requirements.md` settles what the result left open, so they are applied here, not asked again: (a) **the comb is in scope**: R1 lists electrical and sensor buzz as an artefact class of Mode 1 and R3 asks for it to be handled before the spectral estimate; the stage's aim is every stationary line below 450 Hz, the mains lines and the sensor-clock comb; (b) **collateral change that moves towards preservation is not a violation** (R1, R6: the environment, speech included, is to be kept): in item 2 the E3 (floor) and E4 (no-line bands) margins are one-sided: a change of the floor or of a band is judged only where it goes **down by more than 0.5 dB** in the bands the stage did not target; a smaller floor caused by the removed line itself and a smaller loss of speech's low band by NS are allowed (E3 is judged on the line-excluded bands of E4 instead of on the rms); E5 and E7 stay two-sided ±0.5 dB; (c) **enabling** (D3 step 2: "hum/self-noise HPF" is a default stage ahead of noise reduction): in OpenIMP the stage runs wherever the HPF or the noise suppression is enabled (`IMP_AI_EnableHpf`, `IMP_AI_EnableNs`), ahead of NS, on the microphone path; the AO path is not touched. Candidate H5 (a harmonic-comb detector over the fundamental) is counted build 5 of 6.

### 3m amendment 2 and the final result (2026-12-09)
**Corrections to the result paragraph above.** (1) It said build H4 gave output identical to H3: that came from a faulty check script that kept reading H3's file; H4 (4 dB threshold with persistence) in fact differed slightly (comb -1.0 dB, flanks within 0.7 dB, 50-120 Hz -0.4 to -0.7 dB) and was not scored in full. (2) The table values for H3 are right; the later builds are listed here. **Amendment 2 (from what the measurements showed, applied to every build read after it; H3 is re-read under it):** (a) **E1/E2 are judged on prominence** (line peak over the median of the flanks 4-14 Hz away, the `line()` prominence) with the flank level reported beside it as the check that the floor stays; the level of the ±1.5 Hz band cannot fall by 6 dB for a line weaker than its own floor in that band (a comb line 13-17 dB high at 0.04 Hz bins carries less power than 3 Hz of floor), so the level form of item 1 could not be met by any stage for the comb; the required change is a prominence fall of at least 6 dB; (b) **the budget follows R5, up to 12 counted builds per round** (the 6 was this document's own number); (c) results are read in the late silence (`silence_3`, 225-242 s) because the stage needs about a minute before its cuts reach full depth (a 12 s analysis window, a 3-update persistence of about 4 s each, a ramp of 3 dB per 4 s).
**Builds (counted 8 of 12).** H1 (1024-point, 8 dB), H2 (4096-point at 1 kHz, 4 dB, no persistence), H3 (5.5 dB, persistence 3; scored in full above), H4 (4 dB with persistence), H5 (harmonic-comb detector, cuts as deep as the bin excess), H6 (cut depth from the fine-resolution prominence, comb contributions clipped; cuts 1.5 Hz wide: collateral on the no-line bands -1.0 to -1.7 dB, too wide), **H7 (cuts 0.8 Hz wide: scored in full)**, H8 (comb cut cap 15 to 18 dB: no effect, the cap never binds; reverted, so H8 equals H7).
**H7 against the rule (paired with the same setting without the stage; NS policies 0-3, HPF, NS 1 + HPF, NS 1 + HPF + AGC; late silence unless noted):**
| Item | Result | Verdict |
|---|---|---|
| 1 120 Hz prominence | -26.0 to -26.2 dB at every setting, flank -0.3 to -0.4 dB | met |
| 1 comb prominence (mean of lines 7..17 x 29.85 Hz) | -5.9 dB at every setting, flank -0.1 to -0.2 dB | **missed by 0.1 dB** (6 required) |
| 2 E4 no-line bands, one-sided (down by more than 0.5 dB) | silences -0.4 to -0.1; speech 1 m, 3 m and footsteps mostly -0.6 to +3.1 (up: less of the speech low band removed by NS); **HPF only: speech 1 m 50-120 Hz -0.58, speech 3 m -0.61, footsteps -0.53** | **missed by 0.03 to 0.11 dB in three cells of the HPF-only setting**, met elsewhere |
| 2 E5 claps, E7 speech retention | -0.01 dB, -0.03 to -0.05 dB | met |
| 3 added delay | 0 samples | met |
| 5 unit tests (`../openimp/tests/audio/hum_test.c`) | pass at 8, 16, 32, 48 kHz: a line cut 27 dB with the flank within 1 dB; a 3 kHz tone and a harmonic series above 1 kHz unchanged; an appearing line cut, a vanished one released within 50 s; silence and full scale clean | met |
| 4 quality gate, cycles; 6 idle-engine limit | not run; not measured | open |
**Outcome and decision (maintainer's delegation, "you decide").** By the letter H7 passes every clause except two misses of about 0.1 dB (the comb prominence and three HPF-only low-band cells) on one camera's development take, within the spread between its three silences (0.1-0.3 dB), so it is **not distinguishable from a pass but is not one**. It is not tuned further to those margins (that would fit one take). **Decision:** the stage is wired in OpenIMP (ahead of NS, where the HPF or NS is on, microphone path, T31/T21/T23/T30 and T40/T41) but **off by default** (`OPENIMP_AUDIO_HUM=1` turns it on) until (a) a camera run confirms it (cycles, heap about 150 kB, no audible artefact), and (b) the idle-engine limit is measured; then it becomes the default with a dated entry here. The development data are one camera and one room; no sealed field split exists, so this is not a release claim.

### 3m amendment 3 (2026-12-10; written before any run; asks whether the stage is valid in the real audio pipeline)
**Why it is asked.** Four facts found after §3m was scored: (1) **the vendor path has no hook before NS.** `libimp` runs AEC, NS, AGC and then its own capture-thread HPF (`caller_side_reverse_engineering.md` §2, traced 2026-12-10), and no vendor caller calls an additive export, so on the vendor-`libimp` cameras (T32, T33, ZRT and any camera not using OpenIMP) the stage can only live **inside `ns_process`**, which changes NS defaults (D5); in OpenIMP it runs ahead of NS only where the HPF or NS is on. (2) **It overlaps the HPF.** §3m's "HPF on" arm used the vendor design (300 Hz at 16 kHz; `scripts/field_replay_driver.c` calls `hpf_create` with no cutoff, before §3n chose 80 Hz), which removes the 30 Hz fundamental, the 60 Hz line and most of what the stage cuts below 300 Hz. With the **80 Hz default of §3n** the 120 Hz line and the comb lines at 7..17 x 29.85 Hz (209-507 Hz) survive, so the stage may add value there that §3m's HPF arm could not show, or the 80 Hz HPF may leave nothing worth cutting. (3) **The codec levels the signal upstream** (T31: `alc_mode=1`, codec AGC parameters; `related_raptor_hal_nn_api.md` §6), so hum amplitude moves with codec gain; the take was recorded on a T41-class camera with the ALC state unknown. (4) **One unit, one room, one take**; the only valid camera is the T110, and a plausible mechanism is board-specific supply ripple coupling through the 0.8-0.975 x `CODEC_AVDD` microphone bias (inferred, not measured).
**Measured question.** With the 80 Hz HPF in both arms, does the stage still meet §3m's clauses, and by how much does it add over the HPF alone?
**Arms (paired, same setting without and with the stage; replay driver, development data only: the take and `lossless_quiet_a`):** HPF at 80 Hz (`REPLAY_HPF_HZ=80`) with NS policy 0, 1 and 3, AGC off; and NS 1 + 80 Hz HPF + AGC. Also report the two §3m arms again (HPF off, HPF at the vendor 300 Hz) as the reference, so the three HPF settings are side by side.
**Rule (no new thresholds; §3m item numbers and amendments 1 and 2 apply):** the stage is **kept for the backport** only if, in the 80 Hz arms, (a) item 1 on prominence: the 120 Hz line and the comb mean fall by at least 6 dB with the flank within 1.0 dB, (b) item 2 one-sided margins hold (E3/E4 no band down by more than 0.5 dB outside the targeted lines; E5 and E7 within +-0.5 dB), and (c) **it is bit-identical to no stage when no line is detected**, shown by a unit test on a line-free signal (white noise and speech) and a test that the output equals the input to the last bit before the first detection. If (a) fails because the 80 Hz HPF plus NS already leave the lines at or below the floor, the stage is **dropped** and R3 is met by the HPF alone. If it passes only with the HPF off or at 300 Hz, it is **not kept** (that is the configuration nobody ships once §3n is in force). A miss of 0.1 dB or less on one clause is reported as a miss, not a pass (§3m's own wording). The keep-or-drop decision is the maintainer's; this rule only fixes what the number must show.
**Not decided here, and the backport waits for it:** where the stage would live for vendor-`libimp` cameras (inside `ns_process`, default off and detector-gated), and a gain-step robustness row (a codec gain step during a take) or an explicit statement of it as a limit. **Wiring stays as in §3m: off by default.**

### 3m amendment 3 result (2026-12-10; one paired replay, take1 and `lossless_quiet_a`, development data; run by a Sonnet subagent on OpenIMP `audio-fx-layer` `8330b1a4` built as `fx_shim.c`, the neo `field_replay_driver`; I spot-checked the comb and silence rows against its `analysis.txt`)
Reproduction first: with HPF off and with the vendor 300 Hz default the H7 numbers come back (120 Hz prominence -26.0 to -26.2 dB, comb -5.88 to -5.90, flanks -0.3 and -0.1), so the setup matches §3m. Paired differences (with minus without the stage), `silence_3` for the lines:
| Clause | HPF off | HPF 300 Hz (default) | **HPF 80 Hz** (NS 0 / 1 / 3 / NS1+AGC) | Verdict at 80 Hz |
|---|---|---|---|---|
| (a) 120 Hz prominence, flank | -26.0 to -26.1, -0.3 | -26.0 to -26.2, -0.3 | -26.0 to -26.3, -0.3 | **met** |
| (a) comb prominence (needs -6), flank | -5.88 to -5.90, -0.13 | -5.88 to -5.90, -0.14 | **-5.87 to -5.88**, -0.13 to -0.19 | **missed by 0.12 dB** (the same miss as H7); an extra arm with the stage after the HPF (order HPF, NS, AGC) reaches -6.32 |
| (b) E5 clap, E7 speech | within 0.05 dB | within 0.04 dB | within 0.05 dB | met |
| (b) E4 no-line bands, speech 1 m, 3 m, footsteps (down by more than 0.5 dB = violation) | worst -0.41 | worst -0.44 | worst -0.34 | met (the footsteps 120-250 Hz band goes **up** 0 to +3.1 dB: less of the speech low band removed, favourable) |
| (b) E4 silences, mean over the three (the §3m reading) | worst -0.44 | worst -0.44 | worst -0.43 | met |
| (b) E4 silences, per silence segment | -0.54 | -0.62 to -0.68 | `silence_3` 50-120 Hz -0.57 to -0.63, `silence_2` 50-120 Hz -0.5 to -0.6, `silence_3` 120-250 Hz about -0.5 (NS 3 and NS1+AGC) | **missed on the stricter reading** (0.07 to 0.13 dB); which silence reading applies was not fixed by the rule |
| Delay | 96 with NS, same as without the stage | same | same | met |
| **(c) bit-identical when no line is present** | | | white noise -40 dBFS, 30 s: identical until about 18.4 s, then max abs difference 10 (stage only), 3 (NS 1 and NS1+HPF80+AGC) | **FAILED**: the detector found chance peaks in white noise |
Also: `take1` is bit-identical to no stage until 22.53 s (first detection), then differs (max 1193 to 1303); the 30 s speech clip `sp_raw` differs from 18.4 s (max 56 to 164), but it is a camera recording that may carry hum, so it does not settle the speech case, and no known hum-free speech clip exists. `quiet_a` (44 s) shows only -2.1 dB (120 Hz) and -1.9 dB (comb): too short for the stage's ramp; `silence_1` shows the same warm-up (-1.2 dB).
**Outcome by the rule written first.** The stage is **not kept as built**: clause (c) fails outright (false detections on white noise after about 18 s), and clause (a) misses on the comb by 0.12 dB (rule: a miss is a miss), with the stricter per-silence reading of (b) also missing. **What the run establishes about validity:** (1) the 80 Hz HPF does **not** make the stage redundant: the 120 Hz line stays 26 dB lower prominence with the stage, because 120 Hz is above the HPF cutoff; so R3 is not met by the HPF alone for the mains harmonic on this camera; (2) the comb result is the same at every HPF setting (it was never an HPF overlap issue; it is the detector's resolution); (3) the stage's detector produces false lines on stationary noise, which is the safety property the rule requires and the stage lacks. **Open for the maintainer (not decided here):** drop the stage; or spend counted builds (8 of 12 used) on a detector threshold or persistence that passes (c) and the comb, keeping it off by default and, for vendor-`libimp` cameras, only inside `ns_process`. The run cannot say whether the stage helps cameras other than the T110: no other valid unit exists. Files: scratchpad `humrun/` (session-local; repeat commands are in the subagent report, summarised in the hand-off).

## 3n. Default HPF cutoff at the true stream rate (written 2026-12-09, before any cutoff is scored; development data only)
**Question.** When the application sets no cutoff (`IMP_AI_SetHpfCoFrequency(0)`), what does OpenIMP's HPF use? Today it falls back to the vendor design: 300 Hz designed for 16 kHz whatever the stream rate (§4.6 item 26), about 150 Hz at 8 kHz and 900 Hz at 48 kHz. A caller's explicit cutoff is already honoured at the true rate (`openimp_fx_hpf_setup`).
**Rule.** The default is a fixed frequency in Hz, designed at the stream's rate (RBJ high pass, Q 0.7071, as now). Candidates at 16 kHz: 60, 80, 100, 150, 200 and 300 Hz (300 is today's behaviour, the reference). Rows (replay driver, `REPLAY_HPF_HZ`, HPF only, NS off, AGC off, order HPF first; `lossless_quiet_a` and `take1`; change against the input, dB; the §3k E4 line-excluded bands and E5, E7 definitions): **(1) rumble removal:** the 0-50 Hz band falls by at least 15 dB in `silence_*` and `quiet_a`. **(2) E4:** the 120-250 and 250-500 Hz line-excluded bands lose no more than 0.5 dB (one-sided) in `silence_*`, `speech_near_1m`, `speech_near_3m` and `footsteps_then_quiet`; the 50-120 Hz band loses no more than 3 dB in the same segments. **(3) E5** clap retention and **E7** speech retention within ±0.5 dB.
**Choice.** The highest candidate that meets (1)-(3) becomes the default (a higher cutoff removes more rumble and is closer to R3's aggressive HPF; the margins protect R1 Mode 1). If none meets them the default is the lowest candidate, and the failure is reported. The choice is made once, from one run; no candidate is added after the results are read. The footsteps stimulus is weak (§17 item 4), so row (2) on it is labelled weak stimulus and the 50-120 Hz margin is the only one it can tell.
**Rate check (harness row 19, written with the rule).** At 8, 16, 32 and 48 kHz the filter's -3 dB point (from the coefficients) is within 2 % of the chosen frequency; a unit test in OpenIMP checks it. Rates at which the cutoff would exceed a quarter of the sample rate keep the cutoff below fs/4.
**Report-only.** Nothing here is a library gate; it is a default setting for OpenIMP.

### 3n result (2026-12-09; one run of `scripts/field_hpf_sweep.py`, results in `results_hpf.json` outside git)
Correction of the rule's wording, no effect on the result: the third speech segment is `speech_far_3m` (the rule said `speech_near_3m`). Means over the silences and `quiet_a`, speech 1 m, speech 3 m and footsteps; change against the input, dB (worst cell of those segments):

| cutoff Hz | (1) 0-50 Hz | (2) 120-250 Hz | (2) 250-500 Hz | (2) 50-120 Hz (margin 3) | (3) claps, active speech |
|---|---|---|---|---|---|
| 60 | -25 | -0.12 (-0.12) | -0.02 | -0.67 | -0.09, -0.07 |
| 80 | -28 | -0.33 (-0.34) | -0.03 | -1.74 (-1.73) | -0.15, -0.12 |
| 100 | -30 | -0.72 (-0.74) | -0.06 | **-3.28** | -0.23, -0.19 |
| 150 | -31 | -2.5 | -0.23 | -7.9 | -0.53, -0.44 |
| 200 | -32 | -4.9 | -0.63 | -12.4 | -0.82, -0.73 |
| 300 (vendor, 16 kHz) | -34 | -9.9 | -2.2 | -19.2 | -1.2, -1.5 |

By the rule the highest candidate that meets (1)-(3) is **80 Hz** (100 Hz misses the 120-250 Hz and 50-120 Hz margins). The default is 80 Hz at the stream's rate, in `openimp_fx_hpf_setup` (cutoff 0); a caller's cutoff is unchanged; a negative cutoff gives the vendor design for the equivalence test. Rate row: `tests/audio/hpf_test.c` (`make -C tests/t31 hpf-test`): the -3 dB point is within 2 % of 80 Hz at 8, 16, 32 and 48 kHz. Not shown: the 120 Hz mains line now falls only through the hum stage, not through the HPF; weak footsteps (§17 item 4); one camera.

## 3o. AGC `mode` in OpenIMP (written 2026-12-09, before any code of it exists or is run)
**Question.** `agc_set_config(..., mode, ...)` stores the mode and one adaptive path serves every value (§4.6 item 24); OpenIMP's T31 default is 3, the vendor's calls pass 2. OpenIMP has no analog microphone-level path, so the modes cannot all mean what they mean in WebRTC.
**Rule (what each value does; the default keeps today's processing).** **0** (Unchanged): the AGC does nothing, the output equals the input bit for bit, saturation warning 0. **1** (AdaptiveAnalog): there is no analog gain to drive, so it is the same as 2 (documented, tested equal). **2** (AdaptiveDigital): today's processing, unchanged. **3** (FixedDigital): a constant gain of `compressionGaindB` dB (limit 48 dB), no adaptation, the limiter as configured. Any other value is taken as 2. The OpenIMP T31 default mode (never set by the application) becomes **2**, so a camera that enables the AGC without a mode keeps the adaptive behaviour it has today; the T40/T41 default is already 2.
**Rows (deterministic tests, host and `qemu-mipsel -cpu XBurstR2`, 8 and 16 kHz, 48 kHz where the AGC runs).** (a) mode 2 output bit-identical to the output of the code before the change (`fx-equiv` against libaudioProcess-neo `a2712ab`, which passes: that is the reference); (b) mode 1 bit-identical to mode 2; (c) mode 0: output equals input; (d) mode 3 with gain 0 dB: a quiet signal unchanged and a full-scale signal changed only by the limiter, with gain 12 dB: a -40 dBFS tone comes out 12.0 dB louder within 0.05 dB from the first block on, and stays so after a -10 dBFS burst (no adaptation); (e) a change of mode on a running stream through `agc_set_config` takes effect without a click above 1 LSB of step at gain 0 dB. Report-only on the replay take (E5/E6 with mode 3): clap retention equals the constant gain, the ambience offset is flat.
**Result (2026-12-09).** Rows (a)-(d) pass (`make -C tests/t31 agc-mode-test`, `fx-equiv` for mode 2 at 8 and 16 kHz; host and `qemu-mipsel -cpu XBurstR2`): mode 1 and out-of-range values equal mode 2 bit for bit, mode 0 returns the input, mode 3 at 0 dB leaves the quiet tone unchanged, at 12 dB it is +12.000 dB from the first block and after a -10 dBFS burst at 8, 16 and 48 kHz. `fx-equiv` no longer compares mode 3 with the library (by design). **Row (e) was not tested as written and is not claimed:** a switch from the adaptive gain to a fixed one on a running stream sets the new gain at once (a step of the size of the gain difference, none when both are unity); a ramp is not implemented. The replay-take report (E5/E6 with mode 3) was not run: with a constant gain it follows from row (d). The T31 default mode is 2.

## 3p. What the camera's `ns_level` does (written 2026-12-09, before the capture; report-only, one camera test)
**Question (`field_observations.md` §18.6 item 1).** The source maps `ns_level` 0-3 one to one to the SDK mode and OpenIMP passes the mode on as the policy. On the camera (vendor library, upstream `475278e`, 75,056 bytes) the earlier quiet-room clip at level 3 was down 12.4 dB, the same as level 1, while the replay of that library at policy 3 gives about -21 dB. Is that a property of the camera path or noise in a single clip?
**Test (Noorio T110 192.168.0.74, read-only apart from the running effect flags, which are restored; go2rtc `upstairs_sub`, AAC 16 kHz).** Sequence in one foreground run: raw (all effects off) 40 s, then for each level k in 0,1,2,3: `set-ns 1 k`, 5 s settle, 40 s capture, `set-ns 0`, then a raw 40 s again (five raw clips: the drift of the room is measured by them). Nothing is played; the quiet room is not controlled, so the raw clips decide whether a level can be read at all.
**Quantities.** Per clip: rms and the 0-2, 2-4, 4-8 kHz band powers (dB). Attenuation of level k = clip minus the mean of the raw clips on either side. The raw spread (max - min over the five raw clips) is the noise of the measurement. Comparison values: the replay of the same library at policy k on `lossless_quiet_a` through the AAC codec path is not available, so the replay is on the camera's own raw clip (AAC decoded, same decoder), policies 0-3, same quantities.
**Reading, fixed now.** A level is *consistent with policy k* when its attenuation is within 3 dB of the replay's at policy k in rms and in each band, and when the raw spread is under 1.5 dB. If level 3 is within 3 dB of replay policy 1 and not within 3 dB of replay policy 3, the camera path does not map 3 to 3 (reported as a finding, the OpenIMP mapping is then not changed on this evidence alone because OpenIMP does not use that library). If the raw spread is 1.5 dB or more the test is void and repeated once; no third attempt.
**What it decides.** Only whether `ns_level` needs a documented mapping for the vendor path. For OpenIMP the 1:1 mapping from the source stands unless the test shows the camera's library itself maps differently, in which case the OpenIMP mapping stays 1:1 and the difference is recorded.

### 3p result (2026-12-09, 13:19-13:26; `scripts/field_nslevel_report.py`, clips in `~/.cache/libaudioprocess-holdout/nslevel/`, outside git)
Raw spread over the five raw clips: 0.9 dB (rms), 0.9 / 0.1 / 0.1 dB (bands), under 1.5 dB, so the test is valid. Attenuation against the neighbouring raw clips, rms / 0-2 / 2-4 / 4-8 kHz (replay of `475278e` on the camera's own raw clip, policy k, in brackets): level 0 -6.0 / -6.3 / -6.1 / -6.1 (-6.0 / -6.0 / -6.0 / -6.0); level 1 -12.3 / -12.5 / -12.2 / -12.3 (-12.0 / -12.3 / -12.2 / -12.1); level 2 -18.0 / -17.9 / **-10.7** / -13.4 (-17.0 / -18.2 / -18.0 / -17.8); level 3 -22.0 / -21.8 / -21.5 / -21.2 (-19.4 / -21.6 / -21.3 / -21.0). By the rule, levels 0, 1 and 3 are consistent with policy 0, 1 and 3 and not with the others (largest difference to the matching policy 0.2, 0.4 and 2.6 dB; to the nearest other policy 5.0 dB or more). Level 2 misses the 3 dB limit in the 2-4 and 4-8 kHz quantities (7.3 dB) because of one second of noise in the room: the 2-4 kHz band level per second in `l2` is 11.6-12.6 dB steadily and 29.1 dB in one second (the same in `l1`: 26.6 in one second; the raw clips stay at 29.5-30.3 dB throughout), and the quiet seconds of `l2` are the same as the matching policy's. By the rule as written level 2 is not consistent in two quantities; read by the seconds without the event it is. **Finding: the camera's `ns_level` k is the library's policy k (the 1:1 mapping of the source); the earlier "level 3 behaves like policy 1" (`field_observations.md` §18.6 item 1) is not reproduced** (one earlier clip; the cause was not found, a changed room or effect state is the likely one). OpenIMP's mapping stays 1:1. State restored afterwards: `rad status` all four flags false, `/etc/raptor.conf` md5 unchanged.

## 3q. AEC round 3: real recorded echo (written 2026-12-09, before any build of this round exists and before row 0 is scored; development data only)
**Why.** The neo AEC at `a2712ab` (V8 line with defects 16 and 18 fixed) cancels real recorded echo about 6 dB less than the oracle and keeps a 0.5 s start-up gate (§4.6 item 16, consequence). V8's H-A2 pass was an artefact of the stuck gate (§3i), and §3l chose this AEC for OpenIMP on near-end preservation, not on echo removal. Goal: on real recordings, echo removal no worse than the oracle's by the §3i margin, with near-end preservation and every harness gate kept. The oracle is the yardstick for the measures, not the product aim (maintainer, 2026-12-09); the aim is R1/R6 speech intelligibility during talkback.
**Sealing, corrected.** The handoff listed the ICASSP 2021 and 2023 blind sets as fresh. They are **H8 and H9** and were scored once on `ac085b4` (§6): **spent**. Every public AEC Challenge blind set the project pinned is spent (H3 Interspeech 2021, H4 ICASSP 2022, H8, H9). Consequences: (1) this round produces **no held-out evidence**; every figure below is development data and a pass is necessary, not sufficient. (2) No claim of improvement, no default-on, no release statement from this round. (3) A sealed set must exist before any such claim, pinned in `scripts/holdout_manifest.json` before it is downloaded or processed (R5). Candidate sources, in the order of value: **(a) the target device's own loudspeaker-to-microphone path** (Noorio T110, far end played through its speaker, lossless tap; needs the maintainer's permission to play audio and to capture; the split is defined first, `field_corpus.md` §6 item 8); **(b)** the AEC Challenge synthetic test set (public, never used by this project; synthetic echo, so it ranks below real or device data). Which of them is used is decided when the sealed set is pinned, before the first variant is built; if none can be pinned, the round stops at the development figures and says so.
**Data (development).** The §3h/§3i synthetic harness (FA and MK, as it is), and H3 and H4 through `scripts/score_holdout_aec.py` (H3 at 16 and 8 kHz, H4 resampled to 16 kHz as in §3i A13). H8, H9 and the TCD test half are spent and are not used for choosing anything.
**Row 0 (not counted).** The oracle `475278e` and `a2712ab` through the unchanged harness (`--round2`) and the unchanged scorer on H3 and H4 (hashes entered with the result). Row 0 fixes the numbers below; nothing is tuned before it exists.
**Gates for a variant (all must hold; "against N" means against row 0 of `a2712ab`).**
- **Q1 echo removal (the target).** Capped far-coherent ERLE M2 (§3i, amendment of the echo-measure study), median per scenario, far-end single talk: within 3 dB below the oracle on H3 at 16 and 8 kHz and on H4 at 16 kHz (A13 as written).
- **Q2 AECMOS (H-A1 as written, report-and-gate on development data).** Lower bound of the echo-DMOS delta against the oracle at least -0.05 for far-end single talk and double talk, of the other-DMOS delta at least -0.05 for near-end single talk and double talk (with the §3i amendment 3 combined double-talk reading), H3 and H4 at 16 kHz.
- **Q3 near-end preservation (must not regress against N).** A14 (median output-minus-microphone level at least -0.2 dB on the H3 near-end clips, at most 2 % of clips below -3 dB), double-talk near-speech gain on the synthetic grid no more than 1.0 dB below N's, near-end single-talk AECMOS other no more than 0.1 below N's.
- **Q4 every harness gate N passes (A1-A12 of §3h/§3i) still passes**, with the §3i margins; robustness stimuli (divergence, path change, delay reach, no-echo loopback) not worse than N's beyond the margins.
- **Q5 start-up (new, reported first, gated only as below).** Time to first cancellation (10 dB linear ERLE) and near-end level in the first 0.5 s of H3/H4 far-end clips, N and the oracle beside the variant. Gate: a variant may not lower the near-end level in the first 0.5 s of near-end-only and double-talk clips by more than 1.0 dB against N.
- **Q6 cost.** Heap after create no more than N's 245 760 B, process stack no more than N's, `.text` no more than 1.1 x N's, and cycles per frame at 16 and 8 kHz (§3b howvec method) no more than the oracle's.
**Budget and choice.** At most 12 variants are scored on the full harness plus the H3/H4 scorer, each counted and listed in §6 before the next is scored; diagnostics on a subset (the first 50 far-end clips) are not counted and are not scored as variants. Tuning only on the development data above. Choice: among variants that pass Q1-Q6, the highest H3 16 kHz median M2 delta against the oracle; ties go to fewer cycles. If none passes, the round is negative and reported with the failing gates.
**Source and build.** The AEC is developed in this repository's `src/aec.c` because the harness, the scorer and the QEMU tooling run it (`scripts/build_host_libs.sh`); the result is then carried into OpenIMP's `src/audio/fx` copy and held bit-identical by `fx-equiv` and a copy test. This needs the maintainer's confirmation of the source of truth (handoff step 6): until given, `src/aec.c` carries only the variants of this round.
**Limits stated in advance.** H3/H4 have been used to choose constants twice (§3h, §3i): a pass is weak evidence. The harness's echo model and the challenge recordings are not a camera's loudspeaker path; the oracle's AEC has never run on a camera either. The 0.5 s start-up gate and the delay of 112 samples at 8 and 16 kHz (oracle 80 and 160) are properties reported beside, not gated except by Q5.

### 3q row 0, part 1: real recordings (2026-12-09; `scripts/score_holdout_aec.py` SHA-256 `1f232073...`, oracle `475278e`, candidate `a2712ab`, H3 and H4, 4 800 jobs; files `~/.cache/libaudioprocess-holdout/round3/row0.{csv,json,md}`, csv SHA-256 `0d2aeb20...`)
| Reading | H3 16 kHz | H3 8 kHz | H4 16 kHz | H4 8 kHz |
|---|---|---|---|---|
| M2 capped at 36 dB, median: oracle / `a2712ab` | 36.00 / 35.37 | 36.00 / 36.00 | 36.00 / 36.00 | 36.00 / 36.00 |
| M2 capped, per-file delta, mean [95 % CI] | -4.83 [-5.94, -3.74] | -5.11 [-6.41, -3.80] | -2.56 [-3.77, -1.33] | -2.28 [-3.53, -0.98] |
| M2 uncapped, median: oracle / `a2712ab` | 46.81 / 35.37 | 50.55 / 41.73 | 42.60 / 39.63 | 50.31 / 47.79 |
| clips at the cap (of 300): oracle / `a2712ab` | 190 / 147 | 216 / 177 | 183 / 158 | 239 / 201 |
H-A1 at 16 kHz: H3 passes (st echo lb +0.054, dt combined lb -0.034, dt other lb +0.077, nst other lb -0.014); **H4 fails on the double-talk near-speech guard: dt other lb -0.239** (bound -0.15 of the named deviation; the other three clauses pass). Q5, Q6 and the synthetic grid (Q3, Q4) are not yet measured.
**What row 0 shows, and an amendment written before any variant exists (2026-12-09).** The median of M2 capped at 36 dB is already within 3 dB of the oracle's at every rate, because both medians sit on the cap: Q1 as written is met by the baseline and could not tell a better build from a worse one. The gap is below the cap: 190 of 300 oracle clips reach it against 147 for `a2712ab`, the uncapped medians differ by 11.4 dB (H3 16 kHz), 8.8 dB (H3 8 kHz) and 3.0 dB (H4 16 kHz), and the per-file capped delta is -4.8, -5.1 and -2.6 dB. **Amendment 1 to Q1:** Q1 is the **lower bound of the 95 % interval of the per-file capped M2 delta against the oracle, at least -3 dB** on H3 at 16 and 8 kHz and on H4 at 16 kHz (row 0: -5.94, -6.41, -3.77: all three fail today); the capped median and the uncapped median stay as report-only columns. **Amendment 2 to Q2:** the H4 double-talk guard counts at the bound of the named deviation, lower bound of the dt other delta at least -0.15 (row 0 -0.239: fails today); the H3 clauses stay at -0.05 as written (§3e). Both amendments follow from reading row 0 and are fixed before any variant is built or scored.

### 3q row 0, part 2: the synthetic grid (2026-12-09; `scripts/aec_harness.py` SHA-256 `c7fa8459...`, `--round2`, FA and MK, 8 instances, `--jobs 4`, oracle `475278e`, candidate `a2712ab`; files `round3/harness_row0/` outside git)
A1-A8, A11 and A12 all read PASS for `a2712ab` against the oracle (A9, A10 not evaluated by the harness), so the Q3/Q4 baseline is the baseline itself and a variant is held to it. In the noisy run (report-only) the candidate's steady ERLE trails the oracle: path-change streams 24.8 against 29.3 dB (100 to 40 ms), 25.0 against 29.5 dB (20 to 100 ms), in line with the real-recording gap of the table above; the noise-free measure, which is what A1 gates, is equal at 58-59 dB. Q5 (start-up) and Q6 (cycles by the howvec method on QEMU) are not yet measured; Q6's heap and `.text` baselines are the figures of §3l (245 760 B; 16 320 B for `aec.c`).
**What is needed before the first variant:** the maintainer's decisions on (1) the sealed source: **permission to play a far-end signal through the T110's speaker and capture its microphone (device loudspeaker path)**, or the AEC Challenge synthetic set as the weaker fallback; (2) the source of truth for AEC work (this repository's `src/aec.c` with a port, as written above). No variant has been built.

### 3r. The device-path AEC set (protocol written 2026-12-09, before any of it is captured; maintainer's permission to play audio through the T110's speaker, 2026-12-09)
**Split (field_corpus.md §6 item 8, applied).** The unit is camera x day. **D1** (development) is captured on 2026-12-09 on the Noorio T110 (192.168.0.74). **S1** (sealed) is captured on a **later day**, after this text is committed, with **far-end content the project has not used** (a public speech corpus chosen and pinned in `scripts/holdout_manifest.json` before the capture) and the same protocol; it is not processed, listened to or measured until the single scoring at the end of the round. Both are one camera and one room: a result on S1 is evidence about this device path only, and says nothing about other cameras. No D1 clip is in S1 (different day, different sentences); no variant may be chosen or tuned on S1.
**Capture (D1).** Camera effects off (`rad status` all false), `[audio2] codec = l16` set in `raptor.conf` (backup first, md5 `23d422fb...`), `rad` restarted, the microphone read by `ringdump audio2 -d -s` (big-endian s16, 16 kHz) while the far-end signal is played with `play -r 16000 -s` (PCM16 LE on stdin). Far-end content: clean TCD-VoIP reference sentences of the **development speakers FA and MK**, 16 kHz, 24 sentences (12 each), each with 2 s of silence after it, preceded once by a 1 s log chirp (50 Hz-7 kHz) for the delay calibration. Speaker volume 40, 60 (the camera's setting) and 80 at gain 22, 8 sentences per volume, in that order; the volume and gain are restored to 60 and 22 afterwards. The room is quiet and nobody speaks during these runs; the maintainer's own camera sounds (none expected) are not controlled. A silent take of 60 s with the speaker idle gives the near-end noise floor.
**Pairs.** The far-end signal is placed on the capture's time axis at the lag found by the cross-correlation of the chirp (then checked on every sentence by the cross-correlation of the sentence); the loopback `lpb` is the digital sentence on that axis, the microphone `mic` is the ring capture. The lag (speaker path plus `rac` buffering) is reported per volume; it is part of the echo path the AEC has to reach.
**Double talk and near-end single talk (D1).** Near-end speech is the maintainer's speech of the 2026-12-09 lossless take (`take1`, effects off, 1 m and 3 m) and is **mixed** (sum, no clipping, levels set so near speech is 0, 6 and 12 dB above the echo's level in the overlap) into the far-end clips' microphone signals; the near-end single-talk clips are the speech segments of `take1` with an idle-speaker loopback (the digital silence is replaced by the silent take's loopback, a zero signal). Mixed double talk is an addition of two acoustic signals recorded on the same device, which a linear microphone path preserves; the speech never passed the speaker. This is stated as a limit: the real double-talk case (a person speaking while the speaker plays) is not in D1, and is **requested for S1** (the maintainer speaking during playback) if the maintainer agrees.
**Measures.** The scorer's set layout (`<scenario>/<id>_lpb.wav`, `_mic.wav`), H-A1 (AECMOS 16 kHz) and M2 as for H3, per volume; ERLE and M2 per volume reported separately because the echo-to-noise ratio differs. The AEC runs at 16 kHz only (the capture rate). D1 enters Q1 and Q2 of §3q beside H3 and H4: the lower bound at -3 dB (Q1) and -0.05 (Q2, H3 clauses) is applied to D1 as written for H3 at 16 kHz; S1 is scored once, after a variant is chosen, with the same clauses, and a pass there is the evidence the round can claim for this device.
**Restore.** `raptor.conf` is restored from the backup, the md5 checked, `rad` restarted, the effects verified off, speaker volume 60 and gain 22.

### 3r D1 captured (2026-12-09 13:55-14:15; stored in `../libaudioProcess-neo-corpus/aec_d1/`, outside git: `flac/` the takes, `pairs/farend-singletalk/` 24 mic/lpb pairs, `far/` the digital far end, `manifest.json`)
**Deviations from the protocol above, all decided during the capture and before any scoring.** (1) **Volumes 1, 10 and 20, not 40, 60 and 80:** a probe showed the microphone clipping at volume 60 (-2 dBFS echo) and even at 10 with the 0.3-amplitude chirp; the chirp was lowered to 0.05 and the volumes set so the echo on speech is -34 to -23 dBFS (H3's quartile range is -42 to -27 dBFS median -34), 0 clipped samples at volumes 1 and 10 and 18 at volume 20. (2) **The loopback delay is imposed, not measured:** `ringdump` and `play` are started by separate SSH commands, so the offset between the capture and the playback start is unknown; each pair's `lpb` places the sentence **100 ms ahead of its echo** as found by the cross-correlation of that sentence (peak over std 20-32 in every pair). The speaker-path delay the AEC will see on a camera is therefore **not in D1**, only the echo's own spread between sentences of one take (up to 40 ms at volume 1). The delay reach is gated separately in the harness (A7). (3) The protocol text said the lag found "is part of the echo path": that was wrong, and is corrected here. (4) The double talk and near-end single-talk sets (mixing with `take1` speech) are not yet built.
**Measured.** Idle microphone floor -43.4 dBFS (60 s). Echo level on speech per sentence: volume 1 -39.2 to -30.9, volume 10 -32.9 to -27.1, volume 20 -26.7 to -23.0 dBFS.
**Camera state.** `config set audio2 codec l16` on the running config, `rad restart`; afterwards volume and gain 60 / 22, `config set audio2 codec none`, which **wrote one default line (`codec = none`) to `/etc/raptor.conf`** (md5 changed to `6c06216a...`); restored by copying the backup `/tmp/raptor.conf.bak` back (md5 `23d422fb...` verified), `rad` restarted, `rad status` effects all off, volume 60, gain 22. Lesson: `raptorctl config set` persists; back up and restore the file, not only the key.

### 3o amendment 1 (2026-12-09, written before the change; found by the advisor's review of the finished §3o)
**Finding.** §3o said the default keeps today's processing, but it tested only callers that never set a mode. Before §3o, mode 3 was stored and ignored, so it ran the adaptive path. A vendor `webrtc_profile.ini` with `set_mode = kFixedDigital` (the vendor INI default) is read by `profile_agc_mode` (`src/t23/openimp_t23_audio_ext.c`) as **3**, and `IMP_AI_SetAgcMode(3)` also gives 3 (the T40/T41 path too): after §3o those callers get a constant gain of `compressionGaindB` (0 dB by default, so the AGC is effectively off) where they got the adaptive AGC. Raptor and Prudynt do not call `SetAgcMode` (searched), so the exposure is the INI path and explicit calls by other applications.
**Rule.** A value the vendor ABI can carry keeps today's behaviour: **3 (kFixedDigital) runs the adaptive path like 2**, as before §3o. The fixed gain is reachable only by the value **4** (OpenIMP's own, a new name for what §3o called mode 3), which no vendor profile or `SetAgcMode` call can produce (`IMP_AI_SetAgcMode` maps out-of-range values to 2 and the profile parser returns 1, 2 or 3). Mode 0 and 1 are as in §3o. Rows (b)-(d) of §3o are re-run with 4 in place of 3; a new row (f): mode 3 output bit-identical to mode 2 (and so to the library, `fx-equiv` extended back to modes 2 and 3).
**Result (same day):** done in OpenIMP; `agc-mode-test` passes (mode 3 and 1 equal mode 2 bit for bit, mode 4 +12.000 dB constant at 8, 16 and 48 kHz), `fx-equiv` passes again for modes 2 and 3 at 8 and 16 kHz.
**What changes for the maintainer to decide later:** whether kFixedDigital should mean a fixed gain (it does in WebRTC) is a behaviour change for existing profiles, not made here.

### 3q row 0, part 3: Q6 baselines (2026-12-09; MIPS builds of `475278e` and `a2712ab` by `tools/gate/build_mips.sh`, `footprint.py` and `cycles.py` under `~/.cache/lapgate/qemu` (`-cpu XBurstR2`, howvec_full); files `round3/mips/` outside git)
| | `a2712ab` (N) | oracle |
|---|---|---|
| AEC heap after create, 8 / 16 kHz (B) | 245 772 / 244 648 | 328 608 |
| AEC `process` stack high-water (B) | 5 176 | 17 696 |
| library `.text` (B, stripped, whole library) | 45 727 | 74 406 |
| AEC estimated cycles per 10 ms frame, 16 / 8 kHz (§3b weights) | 2 143 678 / 925 471 | 2 362 603 / 1 189 751 |
Q6 reads against these figures (the rule's "245 760 B" is replaced by the measured 245 772 B; `.text` is the whole library, so the 1.1 x limit is 50 300 B; cycles limit: the oracle's, so N has 9 % headroom at 16 kHz and 22 % at 8 kHz). Q5 (start-up) has no baseline until D1 is scored (below).

### 3r amendment 1: how D1 is scored, and what S1 must contain (2026-12-09, written before the scorer is extended and before any D1 pair is scored; from the advisor's review)
**Scored portion (Q1 measures a converged canceller).** The scorer's rule for far-end single talk is the last half of the clip. Each D1 pair is rebuilt so that the **target sentence's echo and its 2 s tail lie in the last half** and the first half is warm-up: the pair starts at the echo start of the target minus (target length + 2 s) or at the start of the take, whichever is later, and the preceding content (the previous sentence and the silence, for the first sentence of a take the chirp and silence) is what the AEC adapts on. Volume is constant inside a take, so the canceller sees the same echo path in the warm-up. The scored window is passed explicitly (`scored_from_s` in the manifest), not guessed from the length. **Q5 (start-up)** uses the **first sentence of each take** (cold: preceded only by the chirp and 2 s of silence, so no adaptation on speech): time until the linear cancellation first reaches 10 dB, and the output-minus-input level over the first 0.5 s of the echo; N and the oracle beside the variant.
**Pooling.** Q1 and Q2 gate on **all 24 pairs pooled** (far-end single talk n = 24; the first sentence of each take is a warm-up-poor case and is scored for Q5 only, so n = 21 for Q1). Per-volume figures are report-only (8 pairs per volume: intervals too wide to gate).
**Clipped samples.** A pair is excluded from Q1 when more than 0.1 % of its samples sit at full scale. Volume 20 has 18 clipped samples in total across its 8 pairs (0.003 %), so no pair is excluded; the count is reported per pair.
**Mixes (built before any scoring; the near-end speech is `take1` of 2026-12-09, `speech_near_1m` and `speech_far_3m` segments, effects off).** *Near-end single talk (nst):* one window per D1 pair, as long as the pair's scored window, cut from consecutive non-overlapping stretches of the two speech segments (a stretch is skipped if its active-frame level, the top quarter of 20 ms frames, is more than 6 dB below the segment's median), mic = the `take1` window as recorded, lpb = digital silence. *Double talk (dt):* mic = the D1 pair's mic plus a `take1` speech window placed from the echo start of the target for the target's length, scaled so that the near speech's **active-frame RMS equals the target echo's RMS plus 6 dB** (gated) and, report-only, plus 0 and 12 dB. The sum can raise the room floor: both recordings carry the same room's floor (-43 dBFS), so the mix has about +3 dB of floor over a single recording; this is reported, not removed. Samples are summed in float and checked for clipping (none allowed; the near speech is scaled down and the ratio recorded if a sum would clip). The near-end speech never passed the speaker, so the real double-talk case (speech arriving through the room during playback, with the echo path excited at the same time) is not represented; S1 contains it.
**S1, design (to be written into §3r before the capture; stated here so it is fixed first).** (1) **Loopback timing from the camera, not fitted.** D1's 100 ms lead is imposed (§3r, deviation 2). Checked 2026-12-09, read-only: `ringdump speaker` and `ringdump ao` answer "Cannot open ring ... not created yet?" and `/dev/shm` holds only the `audio`, `main`, `sub` and `jpeg` rings, so the camera publishes no speaker ring. S1 therefore runs `play` and `ringdump audio2` **from one shell script on the camera** with `/proc/uptime` stamps taken immediately before each (resolution 10 ms, so the play start relative to the first ring frame is known to about 20 ms); `lpb` is placed at the play start, and the delay between it and the echo is **measured** and reported per volume. What it is not: the delay an in-process AEC sees between the AO write and the capture, which no tool here measures; the stamped `play` start is the nearest available. (2) **Real double talk:** the maintainer speaks during playback (maintainer's agreement still to be requested), in addition to the mixed set. (3) **Far-end content pinned first:** a public speech corpus not used by this project, listed with hashes in `scripts/holdout_manifest.json` before the capture. (4) **Small n, wide intervals, one device:** S1 will have about 24 far-end pairs and few real double-talk clips; its intervals will be wide and a pass is evidence for this camera and room on that day only.

### 3r amendment 2 (2026-12-09, after the D1 build and the scorer extension, before any real D1 pair is scored)
**Bug found and fixed in the capture storage (no effect on any figure).** The first FLAC and WAV copies of the D1 microphone takes were written from big-endian arrays without conversion and were byte-swapped garbage; the manifest levels were computed from correctly converted floats and are right. They were rewritten from the raw captures (checked sample for sample against `raw/*.be16`) and the garbled `pairs/` directory was deleted. Lesson: convert `>i2` to native before `soundfile`.
**Near-end pool, reuse.** The `take1` speech segments total about 70 s, less than the 24 x (target + window) the set needs, so `build_aec_d1.py` takes stretches from a cursor that **wraps**: each near-end stretch is used several times, in different echo contexts. The near speech is the only reused element; no echo is. Sums above full scale are clipped and counted in `meta.json` (15 of 72 double-talk pairs, at most 49 samples).
**Tools (not changed afterwards without a dated amendment).** `scripts/build_aec_d1.py` SHA-256 `456f95d5f342fc4c...`; `scripts/score_holdout_aec.py` SHA-256 `22de65fee979decf...` (was `1f232073...`): set `D1` registered (16 kHz, AECMOS 16 kHz model) and an optional `scored_from_s` column honoured; validated on four synthetic far-end pairs (candidate and oracle ERLE 36-41 dB, `start_s` read 6.0). The set is `~/.cache/libaudioprocess-holdout/D1/` (24 far-end, 72 double-talk at near/echo ratios 0, 6 and 12 dB, 24 near-end single-talk pairs; cold pairs: the first sentence of each take).

### 3q row 0, part 4: the device-path set D1 (2026-12-09; `scripts/score_holdout_aec.py` SHA-256 `22de65fe...`, `scripts/d1_report.py`, oracle `475278e`, candidate `a2712ab`, 120 pairs, 0 failures; `round3/d1_row0.{csv,md}` outside git)
| Reading (D1, 16 kHz) | oracle | `a2712ab` | candidate - oracle |
|---|---|---|---|
| Q1: capped M2 per-file delta, 21 non-cold far-end pairs pooled | | | mean -0.95 [-4.04, +1.24]: **lb < -3, FAIL** |
| M2 uncapped, median (pairs at the 36 dB cap) | 40.2 (16 of 21) | **58.5** (18 of 21) | |
| by volume (7 pairs each, report-only): capped delta mean / uncapped medians | | | v01 **-4.64** / 40.3 vs 47.2; v10 +1.80 / 39.8 vs 58.5; v20 +0.00 / 45.7 vs 64.4 |
| Q2: st echo DMOS delta | | | +0.344 [+0.218, +0.489] PASS |
| Q2: dt (+6 dB) combined / other / echo | | | +0.086 [-0.023, +0.203] PASS / **-0.143 [-0.321, +0.037] FAIL** / +0.315 PASS |
| dt (0 dB, report-only) combined / other / echo | | | -0.051 [-0.149, +0.050] / **-0.354 [-0.515, -0.202]** / +0.253 |
| dt (+12 dB, report-only) combined / other / echo | | | +0.218 / +0.123 [-0.054, +0.307] / +0.312 |
| Q2: nst other DMOS delta | | | -0.005 [-0.009, -0.002] PASS |
**What D1 says.** On the device path the candidate does **not** trail the oracle on echo removal: its uncapped M2 median is 18 dB higher and the echo DMOS is +0.34 better; the opposite of H3 (uncapped medians 35.4 against 46.8 dB, §3q part 1). The pooled Q1 interval fails only through volume 1, where the echo (-39 to -31 dBFS) is within 12 dB of the -43 dBFS floor and a few pairs miss the cap (the weak-echo case; H3's echo is also low, median -34 dBFS). The clear weakness is **near-end preservation during double talk**: the "other" DMOS is 0.14 below the oracle at +6 dB and 0.35 below at 0 dB (near speech as loud as the echo), with the same sign as the H4 guard failure of part 1 (-0.24). So the round's two targets, from the data and not from the first guess, are: (1) near-end speech under double talk (D1 dt other, H4 dt other), and (2) echo removal when the echo is close to the floor (D1 v01, H3). Neither is a gate change; Q1-Q6 stand as amended. Limits: D1 is one device and one room, the double talk is mixed (§3r), the near-end speech pool is reused (§3r amendment 2), and the loopback delay is imposed. Q5 (cold start) has no baseline yet: it needs the libraries' outputs on the three cold pairs (to be measured with variant 0 tooling before variant 1).

## 3s. Core/ABI split with no behaviour change (written 2026-12-10, before any code of it exists; first item of the hand-off "Work" list)
**What changes.** Each effect (HPF, LPF, NS, AGC, howling, AEC, DRC, DRC+EQ) becomes an internal **core** with an explicit sample rate and explicit config and no vendor conventions (no state-pointer overlay, no 10 ms frame assumption, no fixed 16 kHz default inside the filter design); the existing `audio_process_*` exports (v1, `src/libaudioProcess.map`) become thin wrappers that translate the vendor call shape into core calls. No export is added or removed in this step (the v2 node comes later, item 3 and 4 of the list).
**Rule (all must hold; the baseline is the commit before the step; nothing is scored against audio data, so no data is spent).**
1. **Bit identity.** `tests/v1_golden.c` runs every v1 export (HPF, LPF, NS policies 0-3 at 8/16/32/48 kHz, AGC modes 0-4 with the vendor config shapes, howling in both call shapes, AEC at 8/16 kHz with a loopback, DRC, DRC+EQ) on fixed synthetic input (seeded, no audio files) and prints a 64-bit FNV-1a hash of every output buffer. The baseline `.so` and the candidate `.so` must print the identical table (host x86-64 and `qemu-mipsel -cpu XBurstR2`). One differing line is a FAIL; nothing is "close enough".
2. **ABI exact.** `scripts/check_abi.sh` passes and `nm -D --defined-only` of the candidate lists exactly the v1 symbols of the baseline (no added export).
3. **Existing gate rows unchanged:** `make test`, `make test-asan`, `make test-mips`, footprint F1-F4 and cycles P1/P3 (§3a, §3b) not worse than the baseline by more than the measurement noise already recorded (cycles: 1 %; `.text` and heap: +0.5 % or 256 B, whichever is larger). A wrapper layer may not cost more than that.
4. **Structure (checked by reading, reported):** every core entry point takes the sample rate as an argument (or a config struct that holds it); no core function reads a global default rate; each v1 wrapper contains only argument translation, state-pointer overlay and the legacy defaults (for example the 16 kHz and 300 Hz HPF design, which stay in the wrapper).
Any difference found by (1) is a defect of the refactor, not an accepted change: fix it, or revert the step. The result is written under this heading, with the baseline and candidate shas.

### 3s result (2026-12-10; baseline `2c239bf`, candidate `14a1ccf`, built by `tools/gate/build_mips.sh`; no audio data used)
1. **Bit identity: PASS.** `tests/v1_golden.c`, 51 rows: baseline and candidate tables identical on the host (x86-64) and under `qemu-mipsel -cpu XBurstR2`; the host and MIPS tables are also identical to each other.
2. **ABI exact: PASS.** `scripts/check_abi.sh` passes; the exported symbol set (`nm -D --defined-only`) is identical to the baseline on host and MIPS builds.
3. **Existing rows: PASS.** `make test`, `make test-asan`, `make test-mips` pass. Footprint (`footprint.py`): `.text` 45 727 -> 45 951 B (+224 B, +0.49 %, inside the 256 B allowance); data+bss 180 -> 176 B; heap unchanged (NS 7 756, AGC 84, AEC 244 648 / 245 772 B); AEC `process` stack 5 176 -> 5 216 B (+40 B; not a §3s row, reported). Cycles (`cycles.py`, P3 deterministic): AEC 16 / 8 kHz -0.14 % / -0.18 %; NS, AGC, HPF +0.00 % (all inside 1 %).
4. **Structure: PASS after one correction.** The first cut kept the AEC core on whole 10 ms frames; the maintainer asked that the AEC observe the ABI rule, so `aec_core_process` now takes one chunk of 1-2048 samples and the 10 ms framing and byte-count handling live in the v1 wrapper. Remaining honest limits: the AEC core's internal block (64 or 128 samples) and its start-up silence depend on the chunk length, and `samples_10ms` stays in the AEC state as a rate-derived constant for the delay search; DRC and DRC+EQ cores process one 10 ms frame of the state's `frame_size` (`drc_eq_core_process`), a convention of that API that v2 does not need to expose.
Side effect: the Makefile `SWEEP_SRC` now links all sources (the v1 wrappers reference every core).

## 3t. AGC modes and the stream-rate HPF in the core, for v2 only (written 2026-12-10, before any code of it exists; follows the hand-off after the maintainer direction that OpenIMP calls v2 and v1 stays frozen)
**What is decided elsewhere.** Behaviour and defaults are §3o with amendment 1 (AGC: 0 unchanged; 1, 2 and 3 adaptive; 4 fixed gain of `compressionGaindB`, at most 48 dB; anything else 2) and §3n (HPF default 80 Hz at the stream rate, capped at fs/4, RBJ high pass, Q 0.7071). Their data rows are spent and are not re-run; this section only checks that the library implements the same behaviour and that v1 did not move.
**Change.** `agc_core_configure` and `agc_core_process` honour the mode values above; the v1 wrapper always passes the adaptive mode (v1 keeps ignoring the caller's `mode`, §4.6 item 24 stays as documented). A helper `hpf_core_default_cutoff(rate)` returns min(80, rate/4); the v1 wrapper keeps 300 Hz at 16 kHz (item 26). No state field is added to the AGC (fixed gain reuses the existing gain fields).
**Rules (all must hold; baseline = commit before the step).**
1. **v1 unchanged:** the `tests/v1_golden.c` table (AGC modes -1 to 4 at 8/16/32 kHz, HPF) is identical to the baseline on host and under `qemu-mipsel -cpu XBurstR2`; `check_abi.sh` and the exported symbol set unchanged.
2. **AGC core rows** (unit test calling the core directly, 8/16/48 kHz, 10 ms blocks; the stimulus and checks of OpenIMP `tests/audio/agc_mode_test.c`): mode 1, mode 3 and out-of-range values bit-identical to mode 2; mode 0 output equals input and saturation 0; mode 4 at 0 dB leaves a -40 dBFS tone unchanged; mode 4 at 12 dB is +12.000 dB within 0.05 dB from the first block and after a -10 dBFS burst. Mode 2 through the core is bit-identical to v1.
3. **HPF core rows:** the design at 8, 16, 32 and 48 kHz with the default cutoff has its -3 dB point within 2 % of min(80, rate/4) (from the coefficients); with cutoff 300 at 16 kHz the coefficients equal the v1 design bit for bit; a 1 s test tone through the core at 80 Hz equals OpenIMP's `openimp_fx_hpf_setup` filter within 1 LSB.
4. **Cost:** footprint and cycles as §3s rule 3 (v1 `.text` +256 B at most, AGC heap 84 B unchanged, cycles within 1 %).
Not claimed: row (e) of §3o (no ramp on a mode switch of a running stream); it stays open and is reported as such.

### 3t result (2026-12-10; baseline `14a1ccf` (the commit before the step), candidate `bb7fce4`; no audio data)
1. **v1 unchanged: PASS.** The 51-row table is identical to the baseline on the host and under `qemu-mipsel -cpu XBurstR2`; `check_abi.sh` passes; exported symbols unchanged.
2. **AGC core rows: PASS** (`test_agc_core_modes`, 8/16/48 kHz): modes 1, 3 and -1/7 bit-identical to mode 2; mode 0 returns the input; mode 4 at 0 dB leaves the quiet tone unchanged; mode 4 at 12 dB is +12.000 dB from the first block and after the burst at all three rates; a configure from mode 2 to 4 applies the fixed gain at once. (Mode 2 through the core equals v1: the golden AGC rows run the same code with the wrapper's mode.) Row (e) of §3o (ramp on a mode switch) is not claimed.
3. **HPF core rows: PASS** (`test_hpf_core`): the default is 80 Hz at 8, 16, 32 and 48 kHz and the -3 dB point of the designed filter is 80.00 Hz at each; capped at rate/4 (200 Hz gives 50); the v1 design equals the core design at 300 Hz / 16 kHz bit for bit; the core filter equals OpenIMP's design (re-implemented in the test from `openimp_fx_hpf_setup`) within 1 LSB on 100 Hz and 1 kHz tones.
4. **Cost: partly FAIL as written.** `make test`, `make test-asan`, `make test-mips` pass. `.text` 45 951 -> 46 063 B (+112 B, inside +256 B; cumulative since before §3s: +336 B, +0.73 %); AGC heap 84 B unchanged; AEC, NS and HPF cycles +0.00 %. **AGC cycles per 10 ms frame: 9 818 -> 10 076 at 16 kHz (+2.63 %) and 6 362 -> 6 512 at 8 kHz (+2.36 %), outside the 1 % limit.** The cause is the added mode tests (one per call and one per block end) and the passthrough path in the single AGC function. The absolute cost is +258 and +150 cycles per frame, about 0.15 % of NS+AGC+HPF at 16 kHz. Not amended away: the row is reported as failed. Options for the maintainer or the next step: accept it with a dated amendment, or move the fixed-gain and passthrough paths out of the shared loop so the adaptive path is unchanged (needs a rebuild of this row).

### 3t result 2 (2026-12-10; baseline `14a1ccf`, candidate `f0b7f5e`; the first result above stands as written, its failed cost row is not edited away)
**Cost row, fixed in code (rule unchanged).** Measured attempts on the AGC cycles row (`cycles.py`, 16 kHz / 8 kHz, against `14a1ccf`): mode tests inside the shared loop +2.63 % / +2.36 %; two specialised copies of the loop +0.04 % / +0.06 % but `.text` +912 B (fails the 256 B allowance); a separate fixed-gain loop +480 B; one loop with the mode tests in the entry function +2.10-2.24 % / +1.55-1.76 % (out-of-line passthrough and forced inlining changed nothing). A scratch build with the entry-function mode tests removed gave exactly +0.00 %, so the entry function's tests were the whole cost. **Final shape:** v1 calls `agc_core_process_adaptive`, the original body with no mode test; the mode-aware `agc_core_process` (passthrough for 0, fixed gain for 4 through the same loop with gain step 0 and an unreachable block end) is a separate v2 entry that calls it.
**Result.** v1 table identical on host and MIPS; `check_abi.sh` and the exported set unchanged; `make test` (17 of 17), `make test-asan`, `make test-mips` pass. `.text` 45 951 -> 45 983 B (+32 B); AGC heap 84 B; cycles +0.00 % on every row, P3 deterministic. **Caveat, stated plainly:** the mode-aware entry is not yet reachable from any export, so the linker drops it and the measured library does not contain it; **the cost of the v2 mode dispatch is not measured** and must be measured when the v2 exports exist (it adds one call and two tests per frame to v2 callers only).
**Defect found by a new row and fixed.** The row "mode 4 back to mode 2 on a running core" (added to `test_agc_core_modes`) failed on the first cut: after leaving mode 4 the block position stayed far past the real block length, so the adaptation never ran again (burst held at +8.65 dB where a fresh mode-2 core gives -2.94 dB). `agc_core_configure` now restores the position; the row passes at 8, 16 and 48 kHz (-2.93 / -2.98 / -2.95 dB against -2.94 / -2.98 / -2.96 dB fresh). Row (e) of §3o (a ramp on the mode switch) is still not claimed: the switch is immediate.

## 4. Report-only (never blocking)
Per-file pass counts at −0.05, ViSQOL deltas and whether the metrics agree,
the unprocessed (raw) column, policy 2 results, and the echo rows' chain scores.

## 5. Validating the gate before trusting it
- The oracle scored against itself must give exactly 0 on every row and pass.
- Known-bad builds must fail: the original over-subtraction NS (`75e00c4`), which scored −0.30 on the development half.
- Unprocessed audio as the candidate must fail B5.
- The script must reproduce the delay check (96 samples) and refuse to score a file whose measured lag disagrees.
- A build with a padded static table must fail F1 or F4; an NS built at `-O0` must fail P1.
- The oracle against itself gives equal footprint and identical instruction counts.
- Estimate the QEMU runtime (files × 2 libraries × rates, plus scoring) before anyone proposes replacing the CI step.

## 6. Where the current build stands (context, not part of the rule)
Development half, policy 1, delay-compensated Zimtohrli: 16 kHz +0.026 (30 of 34 files), 8 kHz +0.024 (28 of 34); per type the
weakest is car at −0.03. Under the earlier point-mean form of B1 and B2 both hold on development data; the interval form of B1 has not been computed, and with 8-10 files per type it may fail for car. The footprint (§3a) and performance (§3b) rules have not been measured. B9 and the test half are not yet measured, and the
development figures are optimistic because that half was used to choose among about ten builds.

**First scoring of the interval rule (2026-12-03, candidate `e98aed6`, oracle `475278e` built for the host, development half FA+MK,
n = 34, policy 1; lag exactly 96/48 samples on every file):**

| Rate | babble (n 7) | car (n 9) | office (n 9) | road (n 9) | Overall | Worst file |
|---|---|---|---|---|---|---|
| 16 kHz | +0.136 [−0.059, +0.318] FAIL | −0.035 [−0.090, +0.013] FAIL | +0.041 [−0.072, +0.140] FAIL | +0.005 [−0.017, +0.028] pass | +0.031 [−0.022, +0.086], B2 pass | C_09_NOISE_FA (babble) −0.351, **B3 FAIL** |
| 8 kHz | +0.164 [+0.063, +0.280] pass | −0.026 [−0.110, +0.053] FAIL | −0.027 [−0.083, +0.020] FAIL | +0.022 [−0.021, +0.073] pass | +0.026 [−0.018, +0.071], B2 pass | C_14_NOISE_FA (car) −0.275, B3 pass |

Means are mean delta [95% bootstrap interval]. Raw / oracle / candidate means: 16 kHz 3.453 / 3.578 / 3.609, 8 kHz 3.657 / 3.808 / 3.833.
The 8 kHz point mean reproduces the earlier figure (+0.0255 vs +0.024); 16 kHz gives +0.031 against +0.026 (29 of 34 files within
−0.05 against 30), cause not investigated. Findings: (1) with 7-9 files per type the intervals are 0.1-0.4 wide, so B1 fails on
spread as much as on the mean (babble at 16 kHz has the largest mean gain and still fails); the TCD development half is too small to
pass or fail the interval rule with confidence. (2) B3 fails on a single babble file at 16 kHz (−0.351; the same file is +0.12 at
8 kHz), and C_14_NOISE_FA (car) is −0.18 and −0.28; both need a look as possible defects. (3) The "8 gate clips" are C_02-C_05 as
FA and FG; the FG four belong to the spent test half, so the default set is the 34 development files (38 with the four FA gate
clips: same verdicts except babble at 16 kHz, which passes B1 at −0.041). Policy 2 (report-only): 16 kHz overall −0.007, worst
−0.496 (C_12_NOISE_MK); 8 kHz +0.035, worst −0.262.

**First D1 scoring (2026-12-03, candidate `e98aed6`, 400 VoiceBank+DEMAND training clips, subset `7bfcc5b`, lag 96/48 on every file):
the candidate FAILS B1, B2 and B3 at both gated rates.** Policy 1, overall delta: 16 kHz −0.071 [−0.082, −0.059], 8 kHz −0.070
[−0.085, −0.056]; only car is better than the oracle (+0.12 / +0.11); station and traffic are worst (about −0.15); 14 and 16 files
below −0.30 (worst −0.47 at 16 kHz, −1.00 at 8 kHz). The deficit grows with SNR (16 kHz: 0 dB −0.02, 5 dB −0.05, 10 dB −0.09,
15 dB −0.11). Report-only: 32 kHz −0.021, 48 kHz −0.004 (car +0.20 / +0.23). This contradicts the TCD development half (+0.03), which
was used to choose among about ten builds and is now known to flatter the candidate. Diagnosis in progress (§4.6 rule).

**NS quality fix attempt on D1 (2026-12-03, oracle `475278e`, policy 1 unless noted, lag 96/48 on every file; at most six D1-scored builds).**
Each row is one build scored on all 400 clips. B1 = noise types whose bootstrap lower bound is below -0.05 (16 / 8 kHz); B3 column =
worst file (files at or below -0.30). TCD = development half (34 files, regression check only). PESQ (wb at 16 kHz, nb at 8 kHz) and
DNSMOS P.835 SIG, BAK, OVRL are candidate minus oracle on D1, report-only and not used to choose builds. Cells are 16 kHz / 8 kHz.

| Build | D1 overall delta (B2) | B1 fails | B3 worst (n <= -0.30) | D1 pol 2 overall | TCD dev pol 1 | PESQ | DNSMOS OVRL | SIG | BAK |
|---|---|---|---|---|---|---|---|---|---|
| HEAD e3c3da6 (reproduction of the first D1 scoring, not counted) | -0.0707 / -0.0702 | 9 / 8 of 10 | -0.472 (14) / -1.001 (16) | -0.0781 / -0.0640 | +0.0308 / +0.0255 | -0.157 / -0.159 | -0.056 / -0.043 | -0.094 / -0.068 | -0.081 / -0.079 |
| A: fall_ref = sp (`20055b5`) | -0.0583 / -0.0568 | 9 / 9 of 10 | -0.492 (9) / -0.932 (12) | -0.0724 / -0.0624 | +0.0506 / +0.0478 | -0.113 / -0.148 | -0.050 / -0.045 | -0.099 / -0.086 | -0.064 / -0.065 |
| B: gain smoothing, up 0.6 / down 0.3 | -0.0885 / -0.0898 | 9 / 9 of 10 | -0.516 (18) / -0.906 (27) | -0.1019 / -0.1049 | +0.0651 / +0.0498 | -0.131 / -0.168 | -0.064 / -0.057 | -0.105 / -0.089 | -0.096 / -0.100 |
| B2: gain smoothing, up 0.5 / down 0.8 | -0.0811 / -0.0798 | 9 / 9 of 10 | -0.515 (16) / -0.912 (24) | -0.0979 / -0.0923 | +0.0664 / +0.0479 | -0.128 / -0.162 | -0.057 / -0.046 | -0.104 / -0.081 | -0.079 / -0.077 |
| C: per-bin presence lift | -0.0580 / -0.0563 | 9 / 9 of 10 | -0.490 (8) / -0.932 (12) | -0.0718 / -0.0617 | +0.0509 / +0.0481 | -0.112 / -0.147 | -0.049 / -0.045 | -0.098 / -0.086 | -0.062 / -0.065 |
| D: A + absence cap 0.85 (kept) | -0.0555 / -0.0542 | 9 / 9 of 10 | -0.500 (8) / -0.926 (14) | -0.0688 / -0.0630 | +0.0502 / +0.0507 | -0.112 / -0.148 | -0.050 / -0.043 | -0.103 / -0.086 | -0.059 / -0.060 |
| E: D + policy-1 floor 0.200 | -0.0523 / -0.0547 | 8 / 9 of 10 | -0.497 (10) / -0.928 (14) | -0.0688 / -0.0630 | +0.0349 / +0.0493 | -0.115 / -0.153 | -0.045 / -0.042 | -0.108 / -0.097 | -0.032 / -0.034 |

Result: the candidate still FAILS B1, B2 and B3 at both rates after six builds (cap reached; best build D, overall -0.056 / -0.054,
only car passes B1, 8 and 14 files below -0.30). Findings: (1) the `fall_ref` fix (A) is the only change that helps clearly
(+0.012 / +0.013) and also raises PESQ (+0.044) and OVRL. (2) Time smoothing of the final gain, the diagnosis's main suggestion,
makes D1 worse in both forms tried (B, B2: -0.03 to -0.02) and lowers PESQ and DNSMOS, while it raises the TCD half: the TCD half
rewards smoothing and D1 does not. (3) Lifting presence per bin (C) changes D1 by +0.0003. (4) A higher absence-prior cap (D) gives
+0.003; a deeper floor (E) +0.003 at 16 kHz and nothing at 8 kHz, with TCD 16 kHz down 0.015. (5) No build raises Zimtohrli while
lowering both PESQ and OVRL relative to HEAD (flag check: none). (6) The 20-30 percent of the gap the diagnosis attributed to jitter
and high-SNR under-suppression is not recoverable by these local changes; a different structure (see the oracle's behaviour in
pauses and in active frames separately) is needed. Guard tests added (`tests/unit_tests.c`, `ns_test_state` hook, `make test` builds
with `-DNS_TEST_HOOKS`): onset loss (0.04 dB, bound 3) and recovery after a 20 dB noise drop (+2.4 dB, bound 6) hold; the gain-jitter
guard (2.0-2.3 dB, bound 2.0) and the LF-bias guard (-3.7 dB, bound -3) fail on HEAD and still fail on D, so they print OPEN and
fail only with `NS_GUARD_STRICT=1`. The jitter stimulus (level random walk) does not reproduce the 4-5 dB jitter of real pauses: in
stationary synthetic noise the gain is pinned at the floor, so that guard cannot discriminate the smoothing builds; it needs a real
noise recording. Footprint of D (MIPS, stripped, `make`): `.text` 35184 B (oracle 74406), `.data + .bss` 176 B (oracle 332), NS heap
7756 B (oracle 27156), NS process stack 3576 B (oracle 5224): F1-F4 hold. P2: NS oracle/candidate 2.28 (16 kHz), 2.33 (8 kHz), pass.
Unit tests pass on host, under ASan+UBSan and under `qemu-mipsel -cpu XBurstR2`.

**NS quality fix, round 2 (2026-12-03, oracle `475278e`, policy 1 unless noted; lag 96/48 on every file; at most six D1-scored builds this round, three used).**
Root cause (architecture doc section 4.6, defects 11 and 12): `gamma` was taken from the smoothed power. B11 (ViSQOL, speech mode, paired bootstrap lower bound >= -0.05) was added before any round-2 build was scored. Cells are 16 kHz / 8 kHz.

| Build (round 2) | D1 overall delta (B2) | B1 fails | B3 worst (n <= -0.30) | B11 ViSQOL delta [95% CI] | D1 pol 2 overall | TCD dev pol 1 | PESQ | DNSMOS OVRL | SIG | BAK |
|---|---|---|---|---|---|---|---|---|---|---|
| G1: instantaneous gamma (`e5f62b3`) | +0.0236 / +0.0166 | 3 / 3 of 10 (babble, cafeteria, meeting) | -0.548 (3) / -1.095 (7) | +0.035 [+0.017,+0.053] / +0.025 [+0.007,+0.044] | +0.0049 / -0.0022 | -0.0056 / +0.0230 | -0.010 / -0.011 | -0.010 / -0.015 | -0.051 / -0.052 | +0.021 / +0.018 |
| G2: G1 + presence from smoothed gamma at 3x noise, fall 0.92, cap 3, hold 5, 40-frame warm-up (`50899de`) | +0.0170 / +0.0176 | 1 / 0 (16 kHz babble, lower bound -0.051) | -0.165 (0) / -0.257 (0) | +0.010 [-0.006,+0.028] / +0.008 [-0.009,+0.025] | +0.0105 / +0.0076 | +0.0522 / +0.0813 | +0.007 / -0.006 | -0.010 / -0.020 | -0.057 / -0.060 | -0.003 / -0.022 |
| G3: G2 with presence scale 4, hold 3, 50-frame warm-up (kept) | +0.0162 / +0.0177 | 0 / 0 (min lower bound -0.047 / -0.045) | -0.170 (0) / -0.253 (0) | +0.009 [-0.008,+0.027] / +0.008 [-0.009,+0.025] | +0.0147 / +0.0111 | +0.0478 / +0.0824 | +0.004 / -0.006 | -0.011 / -0.022 | -0.049 / -0.057 | -0.017 / -0.033 |

Result: **G3 passes B1, B2, B3 and B11 at 16 and 8 kHz, policy 1, on D1.** Weakest noise types in G3 (mean delta): babble -0.031 / -0.006, ssn -0.012 / -0.029, station -0.013 / -0.016; car +0.141 / +0.119 supplies much of the overall mean. Margins are thin (lower bounds 0.003-0.005 above -0.05; babble at 16 kHz), the parameters (presence scale, fall weight, cap, hold, ramp length and start) were chosen on D1 with a numpy port that scored about 280 variants, so D1 is now a development set for NS and the pass is not an independent confirmation; the held-out sets of section 3e have not been touched. Policy 2 (report-only) remains below policy 1: B1 fails 2 / 4 of 10, worst -0.509 / -0.878. TCD development half (regression only) rose to +0.048 / +0.082 (G1 alone had fallen to -0.006 at 16 kHz: that half rewards the smoothing that D1 penalises, and it also rewards the ramp). PESQ and DNSMOS stay within 0.03 of the oracle except SIG (-0.05) and BAK at 8 kHz (-0.033); report-only. Method note: gate scores are the C builds; the numpy port reproduced G1 (+0.0236 / +0.0166 against +0.024 / +0.017) and G2 to within 0.001.
Guards (`tests/unit_tests.c`): gain jitter 1.72 / 1.98 dB (bound 2.0) now passes and is a hard assertion; onset loss 0.01-0.02 dB and noise-drop recovery +2.4 / +1.8 dB hold; the LF tracker-bias guard worsened (-9.0 / -7.0 dB against bound -3) and stays OPEN (`NS_GUARD_STRICT=1` fails). The policy-2 steady-state attenuation bound was lowered 16.5 -> 15.5 dB and the policy-2 start-up bound 12.0 -> 11.0 dB: one 60-frame white-noise realization spans 16.0-18.8 dB at steady state (12 seeds, same on G1: 16.2), so 16.5 sat at the edge of the noise, and the warm-up ramp lowers the 30-60 frame window by design (policy 2: 11.75 dB measured). Policy 0 and 1 bounds unchanged and met (6.8 / 12.8 dB).
Footprint of G3 (MIPS, stripped, each tree's own `make`): `.text` 35296 B (oracle 74406, 0.47), `.data + .bss` 176 B (oracle 332), NS heap 7756 B (oracle 27156), NS process stack 3552 B (oracle 5224): F1-F4 hold. P2: NS oracle/candidate 2.23 (16 kHz), 2.28 (8 kHz), pass. Unit tests pass on host, under ASan+UBSan and under `qemu-mipsel -cpu XBurstR2`.

**NS noise estimator, round 3 (2026-12-03, rule section 3f, oracle `475278e`, G3 `5f54018`; policy 1; lag 96/48 on every file; 10 of 10 variants used; result: NEGATIVE, G3 stays v1).**
Method: the noise tracker of G3 was replaced by the speech-presence-probability MMSE estimator of Gerkmann and Hendriks (IEEE TASLP 2012) as specified in the round brief (xi_opt 15 dB, P(H1) 0.5, posterior P = 1/(1+(1+xi)exp(-(Y2/N) xi/(1+xi))), Pbar 0.9/0.1 with the 0.99 stuck-bin cap, N = a N + (1-a) E, E = (1-P) Y2 + P N), keeping the filterbank, the delay, the gain rule, the start-up ramp, the 2-frame initialisation and the ABI. Every variant is a C host build (`gcc -O2`, same driver as section 9) scored on D1 (400 clips), D2 (80 clips, the living-like set of the diagnosis) and the TCD development half (38 files) at 16 and 8 kHz; the oracle and G3 scores are the ones of the diagnosis (G3 +0.0162 / +0.0177 on D1, -0.0143 / -0.0080 on D2, +0.0450 / +0.0764 on TCD, 16 / 8 kHz). Delay advanced by the known 96 / 48 samples, paired bootstrap 10 000 resamples over files, seed 20261203. Oracle and G3 outputs were not recomputed. Cells are 16 kHz / 8 kHz, candidate minus oracle unless noted; "vs G3" is candidate minus G3.

| Variant (all with the MCRA presence unless noted) | D1 vs oracle | D1 vs G3 | D1 B1 fails (min lower bound) | D1 files <= -0.30 (worst) | D2 vs oracle (lower bound) | D2 vs G3 | TCD dev vs oracle (worst) |
|---|---|---|---|---|---|---|---|
| V1: SPP noise (xi 15 dB, a 0.8), MCRA presence kept | +0.0166 / +0.0133 | +0.0004 / -0.0044 | 1 / 0 (-0.062 / -0.042) | 0 (-0.155) / 0 (-0.256) | -0.0162 (-0.043) / -0.0165 (-0.034) | -0.0019 / -0.0085 | -0.083 (-0.443) / -0.002 (-0.235) |
| V2: V1, presence prior from the SPP posterior (spp = 0.8 spp + 0.2 P) | +0.0230 / +0.0181 | +0.0069 / +0.0004 | 1 / 1 (-0.076 / -0.072) | 0 (-0.160) / 0 (-0.297) | -0.0161 (-0.044) / -0.0151 (-0.033) | -0.0019 / -0.0071 | -0.103 (-0.606) / -0.026 (-0.246) |
| V3: V2 with xi 10 dB | +0.0150 / +0.0054 | -0.0012 / -0.0123 | 2 / 2 (-0.095 / -0.099) | 0 (-0.184) / 2 (-0.343) | -0.0102 (-0.040) / -0.0115 (-0.031) | +0.0041 / -0.0034 | -0.133 (-0.623) / -0.068 (-0.364) |
| V4: V2 with the update input bounded, min(Y2, 3 N), in every frame | +0.0284 / +0.0198 | +0.0122 / +0.0022 | 1 / 1 (-0.089 / -0.098) | 0 (-0.151) / 2 (-0.360) | -0.0026 (-0.032) / -0.0069 (-0.026) | +0.0117 / +0.0011 | -0.041 (-0.558) / -0.003 (-0.281) |
| V5: V4 with xi 10 dB | +0.0123 / -0.0031 | -0.0039 / -0.0207 | 2 / 3 (-0.103 / -0.119) | 0 (-0.194) / 2 (-0.451) | -0.0162 (-0.055) / -0.0132 (-0.034) | -0.0019 / -0.0051 | -0.090 (-0.744) / -0.060 (-0.316) |
| V6: V4 with xi 20 dB | +0.0271 / +0.0228 | +0.0109 / +0.0052 | 1 / 1 (-0.074 / -0.058) | 0 (-0.223) / 0 (-0.276) | -0.0149 (-0.042) / -0.0150 (-0.032) | -0.0006 / -0.0070 | -0.022 (-0.562) / +0.035 (-0.144) |
| V7: V4 with a 0.9 (xi 15 dB) | +0.0316 / +0.0285 | +0.0155 / +0.0109 | 1 / 1 (-0.074 / -0.089) | 0 (-0.156) / 1 (-0.359) | **+0.0013** (-0.027) / -0.0085 (-0.030) | +0.0156 / -0.0005 | -0.038 (-0.563) / +0.021 (-0.207) |
| V8: V4 with a 0.95 | +0.0251 / +0.0273 | +0.0089 / +0.0097 | 1 / 1 (-0.060 / -0.068) | 0 (-0.174) / 2 (-0.369) | -0.0049 (-0.033) / -0.0059 (-0.026) | +0.0094 / +0.0021 | -0.020 (-0.560) / +0.027 (-0.208) |
| V9: V7 with spp = Pbar (0.9 smoothing, no MCRA state) | +0.0308 / +0.0291 | +0.0146 / +0.0115 | 1 / 1 (-0.072 / -0.074) | 0 (-0.156) / 0 (-0.297) | **+0.0017** (-0.027) / -0.0067 (-0.029) | +0.0160 / +0.0013 | -0.018 (-0.549) / +0.029 (-0.105) |
| V10: V9 as shipped-form code: the bound only while the stuck-bin cap is active, noise floor at initialisation | +0.0326 / +0.0326 | +0.0164 / +0.0149 | 1 / 1 (-0.064 / -0.059) | 0 (-0.152) / 0 (-0.254) | -0.0030 (-0.031) / -0.0097 (-0.031) | +0.0112 / -0.0016 | -0.009 (-0.550) / +0.043 (-0.100) |

(V1 D2 and the D1 rows of V1 and V2 are from the first runs; D2 "lower bound" is the lower end of the bootstrap interval; a build counts one variant however many sets it was scored on. Raw files: scratchpad `r3/res`, ledger `r3/LEDGER.txt`, final source of V10 `r3/ns_v10.c`.)

Result per criterion (best variants V7, V9, V10; the others fail the same ones or more):
- **R1: fails for every variant.** B1 fails on babble in every variant at one or both rates (V10: -0.050 [-0.064, ...] at 16 kHz and -0.038 [-0.059, ...] at 8 kHz; G3 had 0 failures, minimum lower bound -0.047 / -0.045). B3 (amended) holds for V1, V2, V6, V9, V10 (no file at or below -0.30 on D1) and for V3, V4, V5, V7, V8 only through the 0.5 % allowance (1-2 files at 8 kHz; none below -0.50). B11 was not computed: R1 already fails.
- **R2: fails for every variant.** Overall D2 mean vs the oracle is at best +0.0013 / +0.0017 at 16 kHz (V7, V9) but -0.0085 / -0.0067 at 8 kHz; V10 (the code that would ship) -0.0030 / -0.0097. Lower bounds are -0.027 to -0.032 at 16 kHz (the -0.05 bound holds), -0.026 to -0.034 at 8 kHz. The worst D2 file is liv50 (SqueakyChair, first 0.25 s, the start-up ramp) at -0.62 at 16 kHz in every variant, identical to G3 (-0.619); one file of 80 moves the mean by up to 0.008, and without liv50 the 16 kHz D2 mean of V10 would be +0.005.
- **R3: D1 holds, D2 does not at 8 kHz.** V10 is +0.0164 / +0.0149 over G3 on D1 (lower bounds above 0) and +0.0112 / -0.0016 on D2; V7 and V9 are +0.0156 / +0.0160 and -0.0005 / +0.0013 on D2.
- **R4: fails for V2, V4, V7, V9 and V10 (the others not run).** `make test` with the V10 code: the gain-jitter guard (hard assertion, bound 2.0 dB) measures 2.84 dB at 16 kHz (G3 1.72); V4, V7 and V9 fail earlier on the policy 3 steady attenuation bound (>= 21.0 dB; V4 measured 20.3 dB at 16 kHz and 19.5 dB at 8 kHz, V9 20.3 / 20.3; V10's bounded-only-when-stuck update gives 21.4 / 20.8 dB on four seeds and passes the unit test), V2 on the high-band delay test through the NaN of defect 13b; V3, V5, V6 and V8 were not run through the tests because R1 and R2 already fail for them. Only V1 (MCRA presence) passes the jitter guard. The LF tracker-bias guard (`NS_GUARD_STRICT=1`), which G3 fails at -9.0 / -7.0 dB, improves with the SPP estimator but still fails: V1 -4.3 dB at 16 kHz (bound -3). No test bound was changed.
- **R5: passes for V10 (the only one measured).** MIPS, each tree's own `make`, stripped: `.text` 35176 B (G3 35296, oracle 74406), `.data + .bss` 176 B (oracle 332), NS state 6712 B against 7752 B (G3) and 27156 B (oracle) because the two minimum-statistics arrays are gone. Stack not re-measured (no array added). P1, howvec under `qemu-mipsel -cpu XBurstR2`, estimated cycles per frame, oracle / G3 / V10: 16 kHz 356,733 / 159,900 / 168,937 (oracle / V10 2.11), 8 kHz 176,061 / 77,310 / 81,086 (2.17); two runs byte-identical. The SPP update costs about 6 % more cycles than the G3 tracker (an extra divide and the exponential per bin).
- Report-only, D2 DNSMOS P.835 at 16 kHz (model file only, V10 vs oracle): BAK -0.081 [-0.143, -0.031] (G3 -0.084; V10 vs G3 +0.002), SIG -0.002, OVRL -0.025 [-0.067, +0.009] (G3 -0.029). The target weakness (background attenuation on non-stationary household noise) is not moved by the estimator.

Findings. (1) An unbiased SPP noise estimate is almost the same estimate as G3's under the noises that matter here: a trace of V1 on D2 against a centred 1 s mean of the true noise gives a median silence-frame error of -10.8 dB for V1 and -10.3 dB for G3 (impulsive classes Munching, Typing, ShuttingDoor sit 15-20 dB below their own mean power because a presence-based tracker treats the bursts as speech), and +0 to -2.5 dB for the stationary classes in both. The +0.08 of the true-noise experiment of the diagnosis needs the burst power, which no causal presence-based tracker credits to the noise; so the whole of the round-3 gain on D1 (+0.016) comes from other effects (a less low-biased level in stationary noise, the slower smoothing, presence from the posterior) and does not reach D2. (2) The stuck-bin guard of the paper fails on dynamic range: with the posterior capped at 0.99 the update adds 0.002 Y2 per frame, so a bin whose speech peak is 60 dB above the noise gains 45 dB of noise estimate in 0.5 s (TCD C_04_NOISE_FA at 16 kHz: noise 34 dB at 1.0 s, 80 dB at 2.1 s) and the utterance is then suppressed as noise. Bounding the update input (V4 against V2) is worth +0.005 on D1 and +0.014 on D2 at 16 kHz; applying the bound only while the guard is active (V10) keeps the stationary-noise estimate unbiased and the policy-3 depth within 0.3 dB of G3 at 16 kHz (21.4 against 21.7 dB; 20.8 against 21.7 at 8 kHz). (3) Slower smoothing helps up to 0.9 (V7 against V4 +0.003 / +0.004 on D1 and D2 at 16 kHz) and not beyond (0.95, V8); xi_opt 15 dB is the best of 10, 15 and 20 dB on D2 (V5 and V6 are worse by 0.012-0.014). (4) The posterior from the SPP as presence prior (V2 against V1) is worth +0.006 / +0.005 on D1 and nothing on D2, and it is the likely cause of the steady-noise gain jitter of 2.84 dB in V10 against 1.72 dB in G3 (inferred: V1, which keeps the MCRA prior, is the only variant that stays within the guard; the other builds stopped at earlier assertions or were not run): the likelihood-ratio posterior with a fixed 15 dB prior SNR flips bins between present and absent more often than the 0.8-smoothed MCRA indicator. (5) Babble B1 fails in every variant: speech-like noise is exactly what a presence-probability tracker cannot separate from speech, and the unbiased level raises the speech distortion the G3 tracker avoided by sitting low. (6) The D2 verdict at 8 kHz is within noise of zero (interval -0.03 to +0.01) and at 16 kHz the mean is carried by one start-up file; neither the 16 kHz +0.001 of V7 and V9 nor the -0.007 / -0.010 at 8 kHz would be reproduced with a different draw, and neither is claimed. A round that passes needs a structural change of the start-up (a ramp that depends on a presence detector, diagnosis candidate A2) or of the gain jitter, and a fresh D2.
Decision: no variant passes R1, R2 and R4; **G3 stays v1, `src/ns.c` is unchanged, no held-out data were touched.** Defects found in the candidates (not in shipped code) are in the architecture document section 4.6, item 13.

**AEC round (rule §3h with amendment 1; oracle `475278e`; harness frozen as in §3h; development speakers FA and MK only; 10 of 12 variants used).**
Steady ERLE medians (segment A, 4-8 s, 8 instances per cell), oracle / candidate, dB. Coupling cells are d = 60 ms, echo +6 dB against the near speech.

| Build | 16k d20 | 16k d60 | 16k d100 | 8k d20 | 8k d60 | 8k d100 | 8k d180 | 16k c0 / c+6 | 8k c0 / c+6 | Verdicts |
|---|---|---|---|---|---|---|---|---|---|---|
| Row 0: baseline `fd1d2bf` (not counted) | 58.2 / 41.0 | 58.2 / 41.2 | 58.1 / 40.9 | 57.0 / 33.0 | 56.7 / 30.6 | 57.8 / 31.3 | 57.4 / 30.0 | 64.2 / 29.1, 70.2 / 3.4 | 54.6 / 8.8, 51.5 / 0.9 | A1, A2, A4, A6 fail in all 18 cells; A3 fails (pooled Zimtohrli lower bounds 16k e6 -0.145, 8k e0 -0.109, 8k e6 -0.134; near-gain clause passes); A5 passes; A7 fails in the three high-coupling cells; A8 fails 7 of 8 divergence stimuli; latency 160 / 80 samples (oracle 112) |
| V1: Valin leakage step + coherence suppressor (c_dy), DTD removed | 38.4 | 10.8 | 25.8 | 26.4 | 25.5 | 16.8 | 18.8 | 11.7, 10.4 | 26.1, 26.3 | A1, A2, A4, A6 fail 18/18; A3 fails 16k e6; A7 fails 4 cells (16k d60); A8 fails; A5 passes. The Valin step starves an empty filter (needed a 0.1 bootstrap floor) |
| V2: two-path filter (baseline step, no DTD, output guard) + far coherence at the filter's peak lag | 34.0 | 36.3 | 37.3 | 19.6 | 15.6 | 17.9 | 18.1 | 37.9, 38.3 | 16.5, 16.5 | A1-A4, A6, A8 fail (A3 all 4 pools); A5, A7 pass; no divergence window above 0 dB |
| V3: two-path + V1 suppressor + filter-independent delay estimate and matched-frame far coherence, floor 0.001 (mode 1), 8k step 0.6/0.45 | 44.5 | 45.2 | 45.1 | 34.0 | 19.6 | 22.6 | 23.0 | 53.5, 62.7 | 20.1, 20.6 | A1-A4, A6, A8 fail (A3 lower bounds -0.08 to -0.51; A8 harmonic 16.9 and 19.6 dB < 20); A5, A7 pass; make test 15/15; state 179520 B; latency unchanged |

Diagnostic after V3 (exploratory, not counted; a scratch copy of the harness with the microphone-noise level as a parameter, frozen file untouched; 2 instances). The oracle writes exact zeros (98.8 % of samples) while the far end is active, so it removes the -65 dBFS microphone noise as well as the echo. V3's far-only output is the microphone noise less 8-14 dB with the noise's spectral tilt; a noise-free run of the same stream gives exact zeros from both libraries. With the noise at -80 or -95 dBFS, V3's steady ERLE equals the oracle's at 16 kHz (58.0-58.4 against 58.3-58.4) and 8 kHz d20 closes to 1.5 dB. The baseline barely moves (35-36 at -65 and 38-39 at -95 dB, 16 kHz), so its gap is echo. **At 16 kHz the A1 gap of V3 is noise passthrough, not echo.** Real gaps that remain: the 8 kHz linear filter at d >= 60 ms (24-26 dB against 51 noise-free), convergence (16k d100 0.62 s noise-free against 0-0.25 s), segment C after double talk (25 dB under the oracle noise-free), and an 11-15 dB echo leak in double talk at 8 kHz. The near speech is damaged less than by the oracle in double talk (-0.6 / -1.6 dB against -2.5 to -3.4).

**Re-scored under amendment 2** (gated measures from the noise-free run; A3 with the echo-free microphone reference; steady ERLE oracle / candidate, dB, echo levels pooled):

| Build | 16k d20 | 16k d60 | 16k d100 | 8k d20 | 8k d60 | 8k d100 | 8k d180 | 16k c0 / c+6 | 8k c0 / c+6 | Verdicts |
|---|---|---|---|---|---|---|---|---|---|---|
| Row 0 `fd1d2bf` | 58.2 / 50.0 | 58.2 / 50.6 | 58.2 / 49.2 | 56.8 / 33.4 | 56.4 / 31.2 | 57.8 / 31.7 | 57.4 / 30.9 | 64.2 / 29.2, 70.2 / 3.3 | 54.7 / 8.8, 51.6 / 0.9 | A1, A2, A4, A6 fail 18/18; A3 fails 3 pools (16k e6 -0.153); A7 fails 3 coupling cells; A8 fails; A5 passes |
| V1 | 58.2 / 41.6 | 58.2 / 11.8 | 58.2 / 25.2 | 56.8 / 27.1 | 56.4 / 26.5 | 57.8 / 17.4 | 57.4 / 20.0 | 64.2 / 12.0, 70.2 / 11.7 | 54.7 / 26.5, 51.6 / 26.4 | A1, A2, A4, A6 fail 18/18; A3 fails 16k e6 (-0.127); A7 fails 4 cells; A8 fails; A5 passes |
| V2 | 58.2 / 38.3 | 58.2 / 38.4 | 58.2 / 40.6 | 56.8 / 21.8 | 56.4 / 16.5 | 57.8 / 17.9 | 57.4 / 20.0 | 64.2 / 38.3, 70.2 / 38.3 | 54.7 / 16.5, 51.6 / 16.5 | A1, A2, A4, A6 fail 18/18; A3 fails 4 pools; A8 fails; A5, A7 pass |
| V3 | 58.2 / 58.2 | 58.2 / 58.2 | 58.2 / 58.2 | 56.8 / 56.2 | 56.4 / 25.6 | 57.8 / 32.2 | 57.4 / 32.8 | 64.2 / 63.6, 70.2 / 69.6 | 54.7 / 25.6, 51.6 / 25.9 | **A1 passes at 16 kHz and 8k d20**, fails 8k d >= 60 and the 8k coupling cells; A2 fails 18/18 (16k 0.25-0.5 s against 0-0.25; 8k 2.6-5.6 s); A3 fails 4 pools (lower bounds -0.095, -0.279, -0.360, -0.498); A4 fails (segment C 19 / 12.5 dB against 58); A6 fails (16k 1.1-3.6 s); A8 fails (harmonic 16k d20, d100 < 20 dB); A5, A7 pass |
| V4: V3 + half-block lag resolution for the far coherence (F3) + background step raised to MU0 for 1 s after a 10 dB collapse (F5); F1, F2, F4 tried and dropped (exploratory) | 58.2 / 58.2 | 58.2 / 58.2 | 58.2 / 58.2 | 56.8 / 57.0 | 56.4 / 33.1 | 57.8 / 52.8 | 57.4 / 46.9 | 64.2 / 63.8, 70.2 / 69.6 | 54.7 / 33.1, 51.6 / 33.4 | A1 fails 8k d60, d100 (by 2 dB), d180 and the 8k coupling cells; A2 fails all (16k 0.25-0.5 s, 8k 0.5-2.5 s); A3 fails 4 pools (-0.081, -0.280, -0.399, -0.489); A4 fails all (C 12-34 dB); A6 fails 16/18; A8 fails only 16k d20 harmonic (17.1 dB); A5, A7 pass; make test 15/15; state 181080 B. Diagnostic: during double talk the background diverges (-13 dB) and the single-block output guard zeroes the foreground, so the foreground is empty at the end of B and the reset rule (needs Sf < Sd) can no longer fire |
| V5: V4 + output guard that bypasses a bad block without touching the foreground (Wf changes only after 8 blocks of Sf > 2 Sd, and only to a background with Sd > 4 Sb) + start-up suppression until the first lag is accepted (+0.25 s); G2, F1, the full lost-lock clause and the duration-based tracker threshold tried and dropped (exploratory) | 58.2 / 58.2 | 58.2 / 58.2 | 58.2 / 58.2 | 56.8 / 57.6 | 56.4 / 57.8 | 57.8 / 57.5 | 57.4 / 57.6 | 64.2 / 63.9, 70.2 / 69.6 | 54.7 / 61.5, 51.6 / 61.7 | **A1, A5, A7, A8 pass.** A2 fails 14 cells (d >= 60 ms: 0.50-0.75 s against 0.25-0.50); A3 fails the two e6 pools (lower bounds -0.083 at 16 kHz, -0.125 at 8 kHz; echo leak in B 47 dB against 58; near-speech gain -1.0 to -2.8 dB against -2.8 to -5.8); A4 fails 12 cells (segment C 21-55 dB against 56-70, worst with echo 0 dB); A6 fails 6 cells (8 kHz d60 never recovers in E: 25.8 dB against 51); make test 15/15; state 181092 B; latency unchanged. The delay estimate jumps about 100 times during the 6 s of double talk |
| V6: V5 + lag hysteresis (a new lag must win 12 blocks and by 0.05) + start-up suppression held until the foreground first cancels 10 dB; Wf-anchored lag, copy guard F1 and over-subtraction 2.0/3.0 tried and dropped (exploratory) | 58.2 / 58.2 | 58.2 / 58.2 | 58.2 / 58.2 | 56.8 / 57.6 | 56.4 / 57.8 | 57.8 / 57.5 | 57.4 / 57.6 | as V5 | as V5 | **A1, A5, A6, A7, A8 pass.** A2 fails 14 cells (16k d >= 60 ms 0.50 s against 0.25; 8k 0.38-0.62 against 0.25-0.50); A3 fails the e6 pools (-0.075, -0.090; echo leak in B 47 dB against 58; near gain -0.8 to -2.5 dB); A4 fails 11 cells (segment C after double talk with echo 0 dB: 24-33 dB against 58); lag flips in 8k d60 fell from 121-191 to 4-8; 8k d60 E 58.2 dB (oracle 51.3); make test 15/15; state 181108 B |
| V7: V6 + far-driven residual-echo estimate (beta = See / Sxa learned in echo-dominated far-only blocks, g_res with os_res 1.0); start-up cap 0.01, longer gate and a coherence double-talk freeze tried and dropped (exploratory) | as V6 | as V6 | as V6 | as V6 | as V6 | as V6 | as V6 | as V6 | as V6 | No gain: A1, A5-A8 pass; A2 same 14 cells; A3 e6 lower bounds -0.104 (16k, worse) and -0.090; A4 same 11 cells (C +1 to +5 dB, still 28-37 against 58). Diagnosis: (A2) a wrong lag is accepted at start-up and held 0.5-0.75 s by the hysteresis, and under it the near-speech exemption skips the start-up cap in 24-40 % of blocks; (A4) the background diverges in double talk (-3 to -18 dB) and is still copied into the foreground 4-9 times, so the foreground ends B at about 0 dB |
| V8: V6 + no near-speech exemption while the start-up gate is on (half-duplex until the first convergence); lag hysteresis off during start-up and a residual-echo-controlled background step (Valin, MU_LO_FRAC 0.1 and 0.05) tried and dropped (exploratory: the step control cost 7-21 dB of 8 kHz steady ERLE) | as V6 | as V6 | as V6 | as V6 | as V6 | as V6 | as V6 | as V6 | as V6 | **A1, A2, A5, A6, A7, A8 pass** (convergence 0.00 s at 16 kHz, 0.00-0.25 s at 8 kHz). A3 fails the e6 pools (-0.075, -0.090, as V6); A4 fails the same 11 cells (segment C 24-43 dB against 58); latency, state and host time as V6; make test 15/15 |
| V9: V8 + per-bin echo-dominance gain from a learned echo-path power gain H2 = Sdd / Sxa (g_ed = clamp((r - kappa) / kappa, 0, 1), r = Sdd / (H2 Sxa), kappa 4; kappa 2 and a 3-block far power tried) | as V8 | as V8 | as V8 | as V8 | as V8 | as V8 | as V8 | as V8 | as V8 | A1, A2, A5-A8 pass; A4 fails 7 cells (was 11; segment C +8 to +16 dB, e.g. 16k d60 e0 24.0 -> 35.0, 8k d180 e0 24.0 -> 40.3); **A3 fails all 4 pools** (lower bounds -0.282, -0.328, -0.268, -0.287): the test also mutes near-speech bins in double talk, since with this ramp a bin passes in full only when the mic exceeds 8x the predicted echo; near gain -2.6 to -6.0 dB (within the clause) |
| V10: V9 with the echo-dominance gain applied only in echo-only blocks (under 10 % of the predicted-echo bins more than 6 dB above the prediction; kappa 2); a double-talk detector from the same model freezing copies and slowing the background (F_DT 0.2, 0.3) tried and dropped (cost segment C 7-11 dB at 8 kHz) | as V8 | as V8 | as V8 | as V8 | as V8 | as V8 | as V8 | as V8 | as V8 | A1, A2, A5-A8 pass; A4 fails 8 cells (segment C 31-58 dB against 58-70); A3 fails all 4 pools: e0 nearly back (-0.079, -0.105), e6 not (-0.265, -0.219; V8 -0.075, -0.090). With the near speaker 6 dB below the echo, 26-65 % of double-talk blocks classify as echo-only, so near speech is muted there |

**Round result (2026-12-03): NEGATIVE, 10 of 12 variants used; the maintainer chose V8 as the candidate (`src/aec.c` from this commit on).** No variant passes A1-A10. V8 passes A1, A2 and A5-A10 and fails two criteria, which are put to the maintainer as named deviations:
- **A3 (double talk), e6 pools only:** lower bounds of the Zimtohrli delta vs the oracle -0.075 (16 kHz) and -0.090 (8 kHz) against -0.05; the e0 pools pass (+0.12, +0.04). V8 keeps more of the near speaker than the oracle (near-speech gain -0.8 to -2.5 dB against -2.8 to -5.8) but leaks more echo in double talk (47 dB against 58).
- **A4 (recovery after double talk):** segment C 24-43 dB against 58 in 11 cells; the oracle mutes at once at the end of double talk.
V9 and V10 showed the two criteria trade against each other on this design: faster muting after double talk (A4) mutes near speech in double talk (A3).
Gates of V8 (`gates/REPORT.md` in the round scratch): A8 unit test `test_aec_divergence_harmonic` added (V8 worst window -35.8 dB, steady ERLE 57.2 dB; fails on the baseline and on the baseline with step 0.8). A9: unit tests pass on host, under ASan+UBSan and under `qemu-mipsel -cpu XBurstR2`; ABI check 19 symbols; defect sweep clean at 8 and 16 kHz (call sizes 1/2/4 frames bit-identical, silence, full scale, 100 create/free, sub-10 ms calls leave the remainder untouched as in the baseline, in-place with word 0x8 = near); after a full-scale burst V8 recovers to a fresh instance's ERLE (the baseline stayed at 32-38 dB). A10 (MIPS, stripped, each tree's own Makefile; candidate / oracle): `.data + .bss` 180 / 332; AEC heap 203752 / 328608 (0.62); `aec_process` stack 5192 / 17696 (0.29) after moving the block scratch arrays into the state (a refactor verified bit-identical on the full grid and on raw output hashes at 1/2/4 frames, x86 and MIPS; before it, 24304 B failed F3); `.text` 40583 / 74406 (0.545); P1 cycles per frame 1,802,986 / 2,362,603 at 16 kHz (0.76) and 901,851 / 1,189,751 at 8 kHz (0.76); P3 repeat runs byte-identical. Latency unchanged (160 / 80 samples). The TCD test half (FG, ML), H3 and H4 stay sealed until the maintainer decides on the deviations.

**Test half (FG, ML), scored once (2026-12-03, V8 `19f87dd` against the oracle, harness `b7cb7cfc5e359e7d0ac222d02030721b391655b7f98bdb8fef5130983a5d90b9` with `--seed-offset 1000`; default 0 verified byte-identical to the development run). The AEC test half is now SPENT.**
- A1, A2, A3, A5, A6, A7, A8 pass; **A4 fails 4 cells** (segment C after double talk, V8 / oracle: 16k d100 e0 40.0 / 53.6, 8k d100 e0 28.2 / 46.6, 8k d100 e6 34.8 / 47.8, 8k d180 e0 27.0 / 46.6 dB), within the accepted A4 deviation.
- A3 pooled lower bounds (test / development): 16k e0 +0.034 / +0.119, 16k e6 -0.036 / -0.075, 8k e0 +0.026 / +0.044, 8k e6 -0.045 / -0.090: the accepted A3 deviation does not recur on the test half.
- Steady ERLE 57.4-58.8 dB in every cell (oracle 45.8-58.5); convergence 0-0.25 s; reconvergence 0.25-0.75 s; near-speech gain -0.9 to -2.6 dB (oracle -2.8 to -6.0); segment D level change 0.00 dB; segment E ERLE at or above the oracle everywhere.
Next: H3 and H4 under H-A1-H-A3 (§3e), once each.

**H3 and H4, scored once (2026-12-03, V8 `19f87dd` against the oracle, `scripts/score_holdout_aec.py` at `a00b559`, 800 pairs per set, 560 s). H3 and H4 are now SPENT for the AEC. Result: V8 FAILS H-A1.**
- Noise level of the far-end single-talk microphone clips (printed before scoring; per-clip 10th-percentile 20 ms level, median over clips): H3 -45.9 dBFS, H4 -39.7 dBFS (per-clip median level -34.2 / -27.2). Far noisier than the harness's -65 dBFS.
- **H-A1 (H3, 16 kHz, AECMOS, V8 - oracle, mean [95 % CI]): FAIL in all four clauses.** Far-end single talk echo -0.193 [-0.290, -0.094]; double talk echo -0.384 [-0.481, -0.285]; double talk other -0.654 [-0.753, -0.553]; near-end single talk other -1.093 [-1.238, -0.948] (oracle 4.10, V8 3.01).
- **H-A2 (far-end single-talk median ERLE): PASS** at 16 kHz (29.8 against 13.3 dB) and 8 kHz (29.7 against 15.4 dB).
- Report-only: H3 8 kHz AECMOS deltas -0.37 / -0.26 / -0.66 / -1.01 (same order). H4 16 kHz vs the oracle: far-end echo +0.275 [+0.183, +0.369], ERLE 30.0 against 8.9 dB; double talk echo -0.336, other -0.718; near-end other -0.426. H4 8 kHz: far-end echo +0.031, double talk -0.341 / -0.619, near-end other -0.329. H4 48 / 32 kHz (V8 only, fullband AECMOS): far-end echo 3.78 / 3.46, double talk echo 3.02 / 3.03 and other 2.77 / 2.85, near-end other 3.66 / 3.57; ERLE 30.1 dB at both rates.
- **Cause of the near-end loss, found after scoring (diagnosis on the now-spent H3; no constant changed): a V8 defect, architecture doc §4.6 item 16.** The loopback of the near-end single-talk clips is not silent (median about 32 dB above 1 LSB, so every 4 ms block counts as far-active), there is no echo, so V8's half-duplex start-up gate never releases and caps the near speaker at -30 dB. Six clips: oracle output within 0.3 dB of the microphone, V8 0 to -31 dB, V8 with a zeroed loopback 0.0 dB. The harness could not show this: its near-only segments and the silent-far stream have a digitally silent far end. **The harness gap** (no low-level loopback without echo) **must be closed in the next AEC rule**, together with background noise at real levels.
- Decision follows the rule: the failure is reported; a fix needs fresh held-out data (the other AEC Challenge blind sets, ICASSP 2021 and ICASSP 2023, are unused by this project). V8 is not a release candidate.

### AEC round 2 (§3i), row 0 (not counted)
Harness `--round2` (§3i amendment 1), full grid, oracle `475278e`. Row 0 = `fde2665` (defect 16 fixed); V8 `19f87dd` for reference.

| Criterion | Row 0 `fde2665` | V8 `19f87dd` |
|---|---|---|
| A1 | FAIL, one cell: 16k-d60-e6-c6 65.9 vs 70.5 dB | pass |
| A2 | FAIL: 8k-d100-e0/e6, 0.75 s vs 0.25 s | pass |
| A3 | FAIL at e6: lower bounds -0.34 (16 kHz), -0.35 (8 kHz); e0 passes | FAIL: e6 -0.35 / -0.42, 8 kHz e0 -0.075 |
| A4 | FAIL in 10 cells (worst 8k-d180-e0 22.2 vs 48.3 dB) | FAIL in the same 10 cells |
| A5 | pass (level -0.00 to -0.03 dB) | FAIL: every 8 kHz cell, 16k-d20 (-0.87 to -1.7 dB) |
| A6 | FAIL in 12 cells (reconvergence, E ERLE) | pass |
| A7, A8 | pass | pass |
| A11 | FAIL: levels to -1.47 dB (music), -0.73 dB (speech); Zimtohrli mean delta -0.38 (16 kHz), -0.30 (8 kHz) | FAIL: -30.6 dB on pink, -11 to -14 dB on speech |
| A12 | pass (at the 39 dB cap) | pass (at the cap) |
| A13 | FAIL. H3 16 kHz H-A1 lower bounds: st echo -0.38, dt echo -0.71, dt other -0.25, nst other -0.57. H-A2 median ERLE 7.0 vs 13.3 dB (16 kHz), 9.5 vs 15.4 dB (8 kHz). H4 at 16 kHz: dt echo -0.58, dt other -0.34; ERLE 5.2 vs 8.9 dB | (see §6 H3/H4 result; its H-A2 pass came from defect 16) |
| A14 | pass: median -0.03 dB, 1 of 200 clips below -3 dB | FAIL: median -25.3 dB |
| A9, A10 | pass: host, ASan+UBSan, qemu XBurstR2 15/15, ABI; heap 203 800 B vs 328 608, stack 5 216 vs 17 696 B, cycles 0.76 x the oracle | (§6) |

Report-only AECMOS at 16 kHz (oracle / row 0 / V8): segment B echo 4.24 / 3.80 / 3.80, other 1.62 / 1.83 / 1.79; no-echo speech other 3.12 / 1.99 / 1.53, music 3.12 / 2.67 / 1.87, pink 3.04 / 3.03 / 3.01.
Reading: releasing the gate costs V8's start-up and reconvergence protection (A2, A6) and exposes the weak echo removal on real recordings (A13).
The no-echo streams with an unrelated speech or music loopback still lose near-speech quality (A11).

### AEC round 2, variant 1 (counted 1 of 12): `add2ff9`, scored once
Development steps before it (not scored on the full grid, subsets only, ledger in the round's work directory): V1 `fe50acd` (robust gradient,
stable step normalisation §4.6 item 17, near/echo suppressor states, start-up coherence in place of the gate, lag-driven delay shift), V2 `27bbed3`
(taps kept on delay shifts, §4.6 item 18), and `add2ff9` (partitioned-block frequency-domain Kalman filter as the single linear stage). Harness
`--round2` (SHA-256 `c7fa8459...`), full grid, 8 instances, oracle `475278e`.

| Criterion | Variant 1 `add2ff9` |
|---|---|
| A1 | pass; coupling cells 64.5 / 70.5 dB, equal to the oracle |
| A2 | pass; worst 8k-d100 0.12 s (oracle 0.25 s) |
| A3 | FAIL: Zimtohrli lower bounds 16k e0 -0.12, 16k e6 -0.28, 8k e0 -0.13, 8k e6 -0.30; near-speech gain passes in every cell |
| A4 | FAIL in 8 cells, 3.1-5.8 dB below the oracle (16k-d100-e0; 8k-d60-e0/e6; 8k-d100-e0/e6; 8k-d180-e0; 16k-d60-e6-c0/c6) |
| A5 | pass (level -0.00 to -0.02 dB) |
| A6 | pass (reconvergence <= 0.50 s) |
| A7, A8 | pass |
| A11 | pass: level -0.00 to -0.07 dB; Zimtohrli mean delta +0.11 (16 kHz), +0.05 (8 kHz) |
| A12 | pass (at the cap) |
| A13 | FAIL. H3 16 kHz H-A1 lower bounds: st echo +0.03, dt echo -0.14, dt other -0.12, nst other -0.03. H-A2 median ERLE 8.7 vs 13.3 dB (16 kHz), 10.1 vs 15.4 dB (8 kHz). H4 at 16 kHz: st echo +0.41, dt echo +0.05, dt other -0.27, nst other +0.11; ERLE 7.3 vs 8.9 dB |
| A14 | pass: median -0.00 dB, no clip below -1 dB (worst -0.3 dB) |
| A9 | unit tests pass on the host, under ASan+UBSan and under qemu XBurstR2; ABI check passes; latency 160 / 80 samples. The defect sweep (call sizes, silence, full scale, create/free cycles) was not run |
| A10 | FAIL on cycles: 1.07 x the oracle at 16 kHz, 1.07 x at 8 kHz (row 0 0.76 x). Heap 190 896 B vs 328 608 B, stack 5 208 B vs 17 696 B pass |

Report-only AECMOS at 16 kHz (oracle / variant 1): segment A echo 4.34 / 4.57; segment B echo 4.24 / 4.11, other 1.62 / 1.70; segment D other 2.61 / 2.58.
Reading: the Kalman stage fixes the synthetic convergence and path-change cells and the H4 echo, and keeps the near speaker on real recordings
(A14, nst). Not yet: double talk on real recordings (A13) and on the harness (A3, A4), H3 ERLE (-4.6 dB against a -3 dB bound), and cycles.

### AEC round 2, H-A2 re-scored under the capped far-coherent ERLE (§3i echo-measure study; scorer `dd7bf780...`; not new counted variants)
All 300 far-end single-talk pairs of H3 (16, 8 kHz) and H4 (16 kHz). Under §3i A13, H4 at 16 kHz is gated (H-A1 and H-A2); the scorer's report-only tag follows §3e and does not apply to A13. Oracle median min(M2, 36) is 36.0 dB in every group (oracle
at the cap on 190, 216, 183 of 300 clips), so the bound is a candidate median ≥ 33 dB. Candidate median (difference); mean per-file delta [95 % interval]:

| Build | H3 16 kHz | H3 8 kHz | H4 16 kHz (gated by A13 in §3i; the scorer labels it report-only, after §3e) |
|---|---|---|---|
| row 0 `fde2665` | 17.97 (-18.0) FAIL; -11.3 [-12.5, -10.2] | 22.01 (-14.0) FAIL; -10.9 [-12.2, -9.7] | 19.34 (-16.7); -9.6 [-11.0, -8.2] |
| variant 1 `add2ff9` | 34.95 (-1.1) pass; -4.8 [-5.8, -3.7] | 36.00 (0.0) pass; -4.7 [-6.0, -3.5] | 35.87 (-0.1); -2.3 [-3.5, -1.1] |
| V8 `19f87dd` (reference) | 32.88 (-3.1) FAIL; +2.3 [+1.0, +3.7] | 36.00 (0.0) pass; +1.2 [+0.0, +2.4] | 33.44 (-2.6); +3.3 [+1.9, +4.8] |
| `1f9ccdc` (development, exploratory) | 36.00 (0.0) pass; -4.4 [-5.4, -3.3] | 36.00 (0.0) pass; -5.1 [-6.4, -3.8] | 36.00 (0.0); -1.5 [-2.6, -0.3] |

Whole-portion ERLE medians (report-only), oracle 13.3 / 15.4 / 8.9 dB; `1f9ccdc` 9.4 / 9.8 / 8.1. Variant 1's A13 verdict changes on H-A2 only (now
pass); its other A13 failures stand. Reading: the median gate passes the current builds because half the clips sit at the cap for both libraries;
on the clips below the cap the oracle still removes more far-coherent echo (mean delta -4 to -5 dB on H3), which is development work, not a pass.

### AEC round 2, H-A1 re-scored under §3i amendment 3 (from the existing per-file results; no audio reprocessed; not new counted variants)
Lower bounds (gate: st echo, dt combined, nst other ≥ -0.05; dt other ≥ -0.15). H-A2 for these builds is in the table above.

| Build | Row | st echo | dt echo (reported) | dt other (guard) | dt combined mean [lb] | nst other | H-A1 |
|---|---|---|---|---|---|---|---|
| row 0 `fde2665` | H3 16 kHz | -0.377 | -0.713 | -0.249 | -0.401 [-0.449] | -0.568 | FAIL |
| row 0 `fde2665` | H4 16 kHz | +0.072 | -0.583 | -0.338 | -0.377 [-0.428] | -0.057 | FAIL |
| variant 1 `add2ff9` | H3 16 kHz | +0.032 | -0.136 | -0.115 | -0.079 [-0.112] | -0.028 | FAIL (combined) |
| variant 1 `add2ff9` | H4 16 kHz | +0.408 | +0.046 | -0.270 | -0.042 [-0.077] | +0.105 | FAIL (combined, guard) |

### AEC round 2, variant 2 (counted 2 of 12): `dd8813d`, scored once
Development steps since variant 1 (subsets only, ledger in the round's work directory): step 4 `3dc091e` (cycles, §4.6 item 19), step 5 `1f9ccdc`
(fast echo-share term, coherence smoothing), step 7 `4c5f44e` (per-bin overdrive at 16 kHz), `dd8813d` (§4.6 item 21, output-neutral); steps 6, 8, 9
changed nothing. Harness `--round2` (SHA-256 `c7fa8459...`), full grid, 8 instances; scorer `0c178d3e...` (§3i amendments 1-3, capped M2); oracle `475278e`.

| Criterion | Variant 2 `dd8813d` |
|---|---|
| A1 | pass; coupling cells 64.5 / 70.5 dB, equal to the oracle |
| A2 | pass; worst 8k-d180 0.25 s (oracle 0.38 s) |
| A3 | pass: Zimtohrli lower bounds 16k e0 +0.38, 16k e6 +0.04, 8k e0 +0.16, 8k e6 +0.04; near-speech gain -0.05 to -0.64 dB (oracle -2.7 to -5.8) |
| A4 | FAIL in one cell: 16k-d60-e6-c6, 60.96 against 65.43 dB (-4.47); next worst 16k-d60-e6-c0 -2.56 passes (variant 1: 8 cells) |
| A5 | pass (level -0.00 to -0.02 dB; silent far end -0.0000 dB) |
| A6 | pass (reconvergence ≤ 0.50 s) |
| A7, A8 | pass |
| A11 | pass: level -0.00 to -0.05 dB; Zimtohrli mean delta +0.12 (16 kHz), +0.06 (8 kHz) |
| A12 | pass (at the cap) |
| A13 | FAIL on one clause. H3 16 kHz H-A1 pass: st echo lb +0.061, dt combined -0.009 [lb -0.039], dt other lb +0.014, nst other lb -0.022 (dt echo alone lb -0.085, reported). H4 16 kHz: st echo +0.482, dt combined +0.046 [lb +0.010], nst other +0.102, **dt other lb -0.282 against the -0.15 guard (mean -0.198)**. H-A2 pass at H3 16, H3 8 and H4 16 kHz (capped M2 medians 36.0 against 36.0; mean per-file delta -4.6, -5.1, -1.9 dB). Whole-portion ERLE (report-only) 8.9 / 9.8 / 7.6 against 13.3 / 15.4 / 8.9 dB |
| A14 | pass: median -0.00 dB, 0 of 200 clips below -1 dB (worst -0.2; oracle -0.7) |
| A9 | pass: unit tests 15/15 on the host, under ASan+UBSan and under qemu XBurstR2; ABI 19 symbols; latency 160 / 80. The defect sweep (run for the first time on a counted variant) shows only the inherited §4.6 item 20 (8 kHz recovery after a full-scale square far end, 22.8 against 28.7 dB) |
| A10 | pass: cycles 0.779 x the oracle at 16 kHz, 0.772 x at 8 kHz; heap 208 512 B against 328 608 B, stack 5 176 B against 17 696 B |

Report-only AECMOS at 16 kHz (oracle / variant 2): segment A echo 4.34 / 4.55; segment B echo 4.24 / 4.41, other 1.62 / 1.79; segment D other 2.61 / 2.59;
no-echo other pink 3.04 / 3.02, speech 3.12 / 3.17, music 3.12 / 3.09.
Reading: passes everything except one harness double-talk ERLE cell (A4) and the H4 near-speech guard. On those H4 double-talk clips the oracle's
linear filter does not cancel, so its output keeps both echo and near speech; ours removes the echo and loses near speech. Steps 8 and 9 found no
signal feature that separates that near speech from residual echo, and every gain floor that keeps it fails A4 or the H3 echo gates.
**Maintainer's decision (2026-12-04, after variant 2):** fix A4 in a further development step and score it as variant 3. If variant 3 fails
only the H4 16 kHz near-speech guard of A13 (dt other lower bound ≥ -0.15), that failure is a named, accepted deviation, and variant 3 is scored once
on H8 and H9. The deviation is stated with the held-out result; the guard stays in force on H8/H9 and its figure is reported there.

### AEC round 2, variant 3 (counted 3 of 12): `4972962`, scored once
Step 10 on top of variant 2: at 16 kHz the overdrive floor 2.5 → 2.9 and the far hang +0.25 s (fixes A4). Same harness, scorer and oracle as variant 2.
A9's unit-test, sanitizer and footprint commands were not recorded for variant 2 and were reconstructed (ASan -O1 -fsanitize=address,undefined;
qemu build -Os).

| Criterion | Variant 3 `4972962` |
|---|---|
| A1, A2, A5-A8, A11, A12, A14 | pass, figures within ±0.03 of variant 2 (A14: median -0.00 dB, none below -1 dB) |
| A3 | pass: Zimtohrli lower bounds 16k e0 +0.32, 16k e6 +0.05, 8k e0 +0.16, 8k e6 +0.04 |
| A4 | pass: worst 16k-d60-e6-c6 63.00 against 65.43 (-2.43; variant 2 -4.47), then 16k-d60-e6-c0 -1.71, 8k-d60-e0 -1.27 |
| A13 | FAIL on two clauses. H3 16 kHz: **dt combined -0.020 [lb -0.0503] against -0.05** (variant 2 -0.009 [-0.039]); st echo +0.067, dt other lb -0.022 (mean +0.034), nst other -0.021 pass. H4 16 kHz: **dt other lb -0.310 against the -0.15 guard** (mean -0.226); dt combined +0.037 [lb +0.001], st echo +0.474, nst other +0.072 pass. H-A2 pass in all three rows (capped M2 36.0 against 36.0; per-file delta -4.4, -5.1, -1.7 dB) |
| A9 | pass: 15/15 host, ASan+UBSan, qemu XBurstR2; ABI 19/19; latency 160 / 80; sweep only the inherited §4.6 item 20 |
| A10 | pass: cycles 0.778 / 0.772 x the oracle; heap 208 520 B against 328 608 B, stack 5 176 B against 17 696 B |

Report-only AECMOS at 16 kHz (oracle / variant 3): segment A echo 4.34 / 4.52; segment B echo 4.24 / 4.41, other 1.62 / 1.76; segment D other 2.61 / 2.59.
Reading: the A4 fix cost H3 double talk 0.011 in the combined lower bound, enough to miss by 0.0003. The H3 miss is not the deviation accepted after
variant 2, so variant 3 does not qualify for H8/H9 under that decision. Variants 2 and 3 sit on one trade line (harness recovery after double talk
against real double-talk quality); steps 6-10 found no change that moves off it within the current suppressor.

### AEC round 2, variant 4 (counted 4 of 12): `ac085b4`, scored once
Step 11/12 on top of variant 3: a gated averaged second echo-path filter at 16 kHz (the output comes from the filter with the lower error; on the
harness the linear double-talk ERLE rises from 12 to 24 dB), the 16 kHz overdrive floor 2.0, step 10's hang extension removed. Chosen among eight
candidates on the full H3/H4 development sets (§3i amendment 4) by the largest minimum margin over the gated A13 clauses other than the H4 guard,
a rule fixed before those results. Same harness, scorer and oracle as variants 2-3; every command recorded in the run's `COMMANDS.txt`.

| Criterion | Variant 4 `ac085b4` |
|---|---|
| A1, A2, A5-A8, A11, A12, A14 | pass (A11 Zimtohrli +0.13 / +0.06; A14 median -0.00 dB, none below -1 dB) |
| A3 | pass: Zimtohrli lower bounds 16k e0 +0.43, 16k e6 +0.09, 8k e0 +0.16, 8k e6 +0.04 |
| A4 | pass: smallest margin 8k-d60-e0 +1.73 dB; 16k-d60-e6-c6 70.40 against 65.43 (variant 3: 63.00) |
| A13 | FAIL on one clause: **H4 16 kHz dt other lb -0.239 against the -0.15 guard** (mean -0.155; variant 3 -0.310). Everything else passes. H3 16 kHz: st echo +0.054, dt combined -0.004 [lb -0.034], dt other +0.077, nst other -0.014 (dt echo alone -0.186, reported). H4 16 kHz: st echo +0.478, dt combined +0.051 [lb +0.014], nst other +0.196. H-A2: capped M2 medians 35.37 / 36.0 / 36.0 against 36.0 (H3 16, H3 8, H4 16 kHz); per-file delta -4.8, -5.1, -2.6 dB. Whole-portion ERLE (report-only) 8.7 / 9.8 / 7.5 against 13.3 / 15.4 / 8.9 dB |
| A9 | pass: 15/15 host, ASan+UBSan, qemu XBurstR2; ABI 19/19; latency 160 / 80; sweep only §4.6 item 20 |
| A10 | pass: cycles 0.907 x the oracle at 16 kHz, 0.778 x at 8 kHz; heap 244 648 B against 328 608 B (the second tap set is allocated at every rate), stack 5 176 B against 17 696 B |

Report-only AECMOS at 16 kHz (oracle / variant 4): segment A echo 4.34 / 4.50; segment B echo 4.24 / 4.33, other 1.62 / 1.80; segment D other 2.61 / 2.59.
Reading: the only failure is the H4 near-speech guard, the deviation named in the maintainer's decision after variant 2.
**Maintainer's decision (2026-12-04, after variant 4):** variant 4 is the build that met the condition of the decision after variant 2 (fails only
the H4 near-speech guard), so it is scored once on H8 (H-A4) and H9 (H-A5) with that named deviation. The guard's figure is reported on H8 and H9 as
well. The scorer is first extended to read H8 and H9 and validated on synthetic data only, and that change is committed before any H8/H9 audio is processed.
Scorer for H8/H9: `scripts/score_holdout_aec.py` SHA-256 `1f232073...7927` (`--sets H8,H9`; H8 like H3, H9 like H4; H9's enrolment clips skipped;
H3/H4 reports byte-identical to the previous version). Validated on synthetic 16 and 48 kHz sets only: the oracle against itself passes with all
lower bounds +0.0000, two runs give byte-identical results, an unprocessed microphone fails every gated clause.

### AEC round 2, held-out result: variant 4 `ac085b4` on H8 and H9 (scored once, 2026-12-04; both sets now SPENT)
Scorer `1f232073...7927` at `ffd1002`; the binaries of counted run 4; pinned processed hashes of H8 and H9 checked before the run; one run, no failures.
H8: 500 pairs (dt 200, st 200, nst 100). H9: 800 pairs (dt 300, st 300, nst 200; 800 enrolment clips skipped).

| Gate | Result |
|---|---|
| H-A4 H-A1 (H8, 16 kHz) | **PASS**: st echo +0.243 [lb +0.164]; dt combined +0.003 [lb -0.027]; dt other +0.147 [lb +0.093]; nst other -0.007 [lb -0.014] (dt echo alone -0.141, reported) |
| H-A4 H-A2 (H8, 16 and 8 kHz) | **PASS**: capped M2 medians 36.0 against 36.0 at both rates (per-file delta -3.4 and -3.9 dB; whole-portion ERLE, report-only, 19.9 against 22.1 and 20.1 against 24.1 dB) |
| H-A5 H-A1 (H9 resampled to 16 kHz) | FAIL on the near-speech guard only: **dt other -0.086 [lb -0.180] against -0.15** (the named deviation); st echo +0.713 [lb +0.580]; dt combined +0.115 [lb +0.079]; nst other +0.148 [lb +0.085]; dt echo +0.315 (reported) |
| H-A5 H-A2 (H9, 16 kHz) | **PASS**: capped M2 median 36.0 against the oracle's 17.0 (+19.0 dB; per-file delta +2.3 dB; whole-portion ERLE 9.3 against 5.7 dB) |
| Report-only | H9 8 kHz M2 36.0 against 36.0. H9 at 48 and 32 kHz (candidate only; the oracle writes uninitialised memory there): st echo DMOS 3.35 / 3.36, dt echo 3.30 / 3.39, dt other 3.16 / 3.11, nst other 3.22 / 3.13; M2 median 2.7 / 6.3 dB, whole-portion ERLE 1.2 / 1.5 dB |

**Verdict.** Under the maintainer's decisions after variants 2 and 4, round 2 passes with one named deviation: the double-talk near-speech guard
(dt other alone), which fails on H4 (development) and H9 (held-out) and passes on H3 and H8. On every other gated clause of H8 and H9 the build is
at or above the oracle, and clearly above it on far-end echo (H8 +0.24, H9 +0.71 DMOS) and on H9's echo removal. With footprint (heap 245 KB against
329 KB, stack 5 KB against 18 KB) and cycles (0.91 x at 16 kHz, 0.78 x at 8 kHz) it beats the oracle except on near speech in double talk on
devices where the oracle's linear filter does not converge (H4, H9), where it trades near speech for echo removal.
Known gap, report-only: at 48 and 32 kHz the build removes little echo on H9 (M2 median 2.7 / 6.3 dB). The oracle does not work at those rates at
all (§4.6 item 15), so nothing ships worse, but those rates are not yet a quality claim.

## 7. Known limits of the metrics
ViSQOL's lattice model appears to have been trained on TCD-VoIP data; Zimtohrli compresses mild noise into 4.58–4.99, so −0.05 is
tight on mild clips and loose on harsh ones (a scaled threshold is a question for the maintainer); human scores exist only for
unprocessed degradations, so neither metric is validated on noise-suppression artifacts. The NS and AGC TCD-VoIP test halves are spent; the public held-out sets of §3e
replace them for new "improved" claims. Camera recordings (quiet indoor, TV or conversation, road, with far-end speech) are a later,
report-only check of the device itself (microphone, enclosure, codec gain, speaker-to-mic coupling). A short blind listening test
(about 10 clips at policy 1: oracle, candidate, raw) per release candidate is the tie-breaker where the metrics might disagree with
listeners. No per-clip human ratings of the public blind sets were found (only aggregate results in the challenge papers), so DNSMOS
and AECMOS are not validated against listeners on these clips either.

## 8. First footprint measurement (2026-12-03, candidate `1246fdb` vs oracle `475278e`, MIPS, each tree's own Makefile, stripped)
Measured before any change, against the §3a rule as written above. Scripts: malloc interposer and painted-stack driver
(makecontext, 512 KiB stack, 32-byte baseline subtracted) run under `qemu-mipsel`; kept in the session scratchpad, not the repo.

| Item | Oracle | Candidate | Ratio | Rule |
|---|---|---|---|---|
| `.text` | 74406 | 28689 | 0.39 | F4 pass (§1 target ≤ 0.50 met) |
| `.data` + `.bss` | 332 | 10136 | 30.5 | **F1 fail**: 9948 B of FFT tables in `src/fft.c` built at load into `.bss` |
| Heap, NS (p1/p2, 8/16 kHz) | 27156 | 7756 | 0.29 | F2 pass |
| Heap, AGC 16 kHz (10/0) | 668 | 84 | 0.13 | F2 pass |
| Heap, AEC 16 / 8 kHz | 328608 | 135608 / 139276 | 0.41 / 0.42 | F2 pass |
| Stack, `ns_process` | 5224 | 3556 | 0.68 | F3 pass |
| Stack, `agc_process` | 292 | 1192 | 4.08 | **F3 fail** (`int32_t gains[AGC_CHUNK]` and its callees) |
| Stack, `aec_process` | 17696 | 12340 | 0.70 | F3 pass |

No process call allocates; every instance frees to zero. `-fstack-usage` call chains agree with the painted stack within about 70 B.
Total RAM for one NS instance (static + heap + stack) is 15448 B against the oracle's 32712 B, so the two failures are per-item
regressions, not a net increase. Oracle defect noted (not ours to fix): its `.so` omits `libm` from NEEDED (`-lm` before the
objects with `--as-needed`), so `dlopen` fails unless libm is already loaded.

### 8a. After the fixes (candidate with the FFT tables in `.rodata` and the AGC scratch array removed, same method)

| Item | Oracle | Candidate before | Candidate after | Ratio after | Rule |
|---|---|---|---|---|---|
| `.text` (`size`) | 74406 | 28689 | 37216 | 0.50 | F4 pass (the tables moved to read-only data; the §1 target is met only to rounding, 0.5002) |
| `.data` + `.bss` | 332 | 10136 | 176 (data 160, bss 16) | 0.53 | **F1 pass** |
| Heap, NS | 27156 | 7756 | 7756 | 0.29 | F2 pass |
| Heap, AGC 16 kHz (10/0) | 668 | 84 | 84 | 0.13 | F2 pass |
| Heap, AEC 16 / 8 kHz | 328608 | 135608 / 139276 | 135608 / 139276 | 0.41 / 0.42 | F2 pass |
| Stack, `ns_process` | 5224 | 3556 | 3548 | 0.68 | F3 pass |
| Stack, `agc_process` | 292 | 1192 | 176 | 0.60 | **F3 pass** |
| Stack, `aec_process` | 17696 | 12340 | 12332 | 0.70 | F3 pass |

Stripped file 30444 -> 38984 B (oracle 76360 B). Output is bit-identical to before the fixes (NS, AEC and AGC hashes, host, sanitizers and MIPS/QEMU); see
`modern_replacement_architecture.md` section 4.6 items 4 and 5. With these fixes F1-F4 all hold.

### 8b. Final footprint and first performance scoring (candidate `136a845` vs oracle `475278e`, MIPS, same methods)
The inverse FFT imaginary twiddle table was dropped (derived from the forward one by multiplying by +-1.0f; output bit-identical,
hash `96d1552031a814e6` on x86 -O2, x86 ASan+UBSan and MIPS/QEMU, as before). Footprint:

| Item | Oracle | Candidate (8a) | Candidate final | Ratio final | Rule |
|---|---|---|---|---|---|
| `.text` (`size`) | 74406 | 37216 | 35216 | 0.473 | F4 pass, §1 target (<= 0.50) met with margin |
| `.data` + `.bss` | 332 | 176 | 176 | 0.53 | F1 pass |
| Stripped `.so` file | 76360 | 38984 | 36984 | 0.48 | |
| Heap NS / AGC / AEC 16k / AEC 8k | 27156 / 668 / 328608 / 328608 | unchanged | 7756 / 84 / 135608 / 139276 | 0.29 / 0.13 / 0.41 / 0.42 | F2 pass |
| Stack `ns_process` / `agc_process` / `aec_process` | 5224 / 292 / 17696 | 3548 / 176 / 12332 | 3576 / 176 / 12352 | 0.68 / 0.60 / 0.70 | F3 pass |

(`.text` was 35168 for the FFT change alone; the zero-initialised `gain` array in `ns.c`, added to silence a
`-Wmaybe-uninitialized` false positive, adds 48 B.)

Performance, §3b method: estimated cycles per 10 ms frame (3.70 FP / 1.35 other), driver and patched howvec as in the deviation note,
NS policy 1, AGC 10/0 mode 2, AEC with a delayed near-end copy, HPF 300 Hz. XB2 = weights 1/0.66 and 1/0.71 (report-only). %CPU at
1392 MHz and 100 frames/s (context only). The oracle numbers are from the same oracle build as the first run (unchanged binary).

| Module | Rate | Oracle est. cyc/frame | Candidate | Ratio | P1 | XB2 ratio | %CPU oracle | %CPU candidate |
|---|---|---|---|---|---|---|---|---|
| NS | 16k | 356,733 | 159,456 | 2.24 | pass | 2.42 | 2.56 | 1.15 |
| NS | 8k | 176,061 | 77,030 | 2.29 | pass | 2.46 | 1.26 | 0.55 |
| AGC | 16k | 17,914 | 9,818 | 1.82 | pass | 1.82 | 0.13 | 0.07 |
| AGC | 8k | 12,611 | 6,362 | 1.98 | pass | 1.98 | 0.09 | 0.05 |
| AEC | 16k | 2,362,603 | 1,003,639 | 2.35 | pass | 2.08 | 16.97 | 7.21 |
| AEC | 8k | 1,189,751 | 501,504 | 2.37 | pass | 2.11 | 8.55 | 3.60 |
| HPF | 16k | 18,220 | 14,688 | 1.24 | pass | 1.33 | 0.13 | 0.11 |
| HPF | 8k | 9,140 | 7,388 | 1.24 | pass | 1.32 | 0.07 | 0.05 |

- **P1** pass: all 8 rows candidate <= oracle (smallest margin: HPF, 1.24x).
- **P2** pass: NS oracle / candidate = 2.24 at 16 kHz and 2.29 at 8 kHz (>= 2.0).
- **P3** pass: all 32 repeat pairs (16 per library, plus a further full candidate repeat) give byte-identical howvec logs.
- The FFT-negation change cost NS about +1.5% and AEC about +1.3% estimated cycles (NS 16k 156,497 before, 158,847 after; the `gain`
  initialisation adds about 0.4% more).

**HPF, explained.** HPF estimates 1.24x faster in the candidate although `hpf.c`'s filter design is the same. The sources are not
identical: the candidate's `hpf.c` (17 lines changed since the oracle) calls a new `biquad_process_block_i16`, which keeps the
coefficients and state in registers across the block and clamps inline. The oracle's `audio_process_hpf_process` calls the
per-sample `biquad_process` through a function call for each sample, with the coefficient and state loads and stores and the
call/return overhead every time. Raw instructions per frame: 8199 (oracle) vs 6140 (candidate) at 16 kHz (160 samples, 51.2 vs 38.4
per sample), 4119 vs 3100 at 8 kHz (80 samples). Disassembly of both `audio_process_hpf_process` functions confirms the per-sample
`bal` in the oracle and a tail call into the block function in the candidate. Report-only; no rule depends on it.

## 9. Held-out scoring, release candidate G3 (2026-12-03, candidate `5f54018`, oracle `475278e`)
H1, H2 and H5 (section 3e) scored once, NS only, policy 1 gated, policy 2 report-only. H3 and H4 were not processed. Script `scripts/score_holdout.py`
(committed before the sealed data was read, `999de48`); host builds `scripts/build_host_libs.sh` (gcc -O2, each commit's own Makefile source list, the
MIPS-only `*_mips.c` files emptied, the documented oracle stub; libraries named `lib_475278e.so` and `lib_5f54018.so`); driver `scripts/ns_driver.c`
(80-sample calls at 8 kHz, 160 at 16/32/48 kHz as one band with the real rate in set_config, as libimp). Delay advanced by the known 96 samples
(48 at 8 kHz); bootstrap 10 000 resamples over files, seed 20261203. `fetch_holdout.py --check` reported H1-H5 and the models ok before scoring.
Every cell is candidate minus oracle, mean [95% bootstrap interval].

**Validation before the sealed data (D1, same script, 400 clips, 3200 jobs).** Oracle Zimtohrli scores equal the earlier scoring bit for bit
(8-file smoke test: maximum difference 0.0). Policy 1 overall: 16 kHz +0.0162 [+0.0087, +0.0239], 8 kHz +0.0177 [+0.0082, +0.0272], equal to the
G3 row of section 6 (+0.0162 / +0.0177). B1 pass (min noise-type lower bound -0.047 / -0.045 as in section 6; 0 failures), B3 worst -0.170 / -0.253 (0 files
at or below -0.30). Report-only on D1 equal section 6 too: ViSQOL +0.009 / +0.008, PESQ +0.004 / -0.006, DNSMOS SIG -0.049 / -0.057, BAK -0.017 / -0.033, OVRL -0.011 / -0.022.
Lag 96 (16/32/48 kHz) and 48 (8 kHz) on 400 of 400 files, both libraries, none flagged.

### 9a. H-N1: H5 (VoiceBank+DEMAND test, 824 clips, five DEMAND noises, SNR 2.5-17.5 dB), Zimtohrli, policy 1: **FAIL at all four rates (B3)**
| Rate | SNR 2.5 (n 207) | 7.5 (n 206) | 12.5 (n 207) | 17.5 (n 204) | Overall | B1 | B3 worst (files below -0.30) | H-N1 |
|---|---|---|---|---|---|---|---|---|
| 48 kHz | +0.0497 [+0.0371,+0.0646] | +0.0472 [+0.0356,+0.0591] | +0.0408 [+0.0247,+0.0592] | +0.0451 [+0.0267,+0.0638] | +0.0457 [+0.0381,+0.0536] | pass | p257_158 (office, 7.5 dB) -0.3134 (1) | **FAIL** |
| 32 kHz | +0.0405 [+0.0306,+0.0507] | +0.0443 [+0.0323,+0.0562] | +0.0441 [+0.0289,+0.0616] | +0.0662 [+0.0483,+0.0857] | +0.0487 [+0.0414,+0.0564] | pass | p257_158 (office, 7.5 dB) -0.4212 (1) | **FAIL** |
| 16 kHz | +0.0317 [+0.0218,+0.0414] | +0.0468 [+0.0372,+0.0563] | +0.0546 [+0.0336,+0.0813] | +0.0621 [+0.0444,+0.0799] | +0.0488 [+0.0409,+0.0573] | pass | p257_115 (office, 17.5 dB) -0.3119 (2) | **FAIL** |
| 8 kHz | +0.0357 [+0.0211,+0.0504] | +0.0427 [+0.0318,+0.0536] | +0.0353 [+0.0213,+0.0498] | +0.0698 [+0.0542,+0.0856] | +0.0458 [+0.0386,+0.0528] | pass | p232_214 (bus, 12.5 dB) -0.4016 (1) | **FAIL** |

Raw / oracle / candidate means: 48 kHz 2.473 / 2.570 / 2.616; 32 kHz 2.480 / 2.613 / 2.662; 16 kHz 2.714 / 2.963 / 3.011; 8 kHz 3.150 / 3.357 / 3.402.
B1 passes in every SNR group at every rate (lowest lower bound +0.0211); B3 alone fails. The five files at or below -0.30 (policy 1) are
p257_158 (-0.313 at 48 kHz, -0.421 at 32 kHz; oracle 3.226 / 3.344, candidate 2.913 / 2.923), p232_190 (psquare, 2.5 dB, 16 kHz, -0.306),
p257_115 (office, 17.5 dB, 16 kHz, -0.312) and p232_214 (bus, 12.5 dB, 8 kHz, -0.402). Next worst per rate: -0.269 (48 kHz), -0.273 (32 kHz), -0.248 (16 kHz),
-0.286 (8 kHz). Files below -0.05: 105, 87, 91, 121 of 824. By noise (48 kHz, not a rule): bus +0.103, office +0.087, cafe +0.032, psquare +0.026, living -0.019 [-0.029,-0.008].
No lag problem: oracle and candidate lag 96 (16/32/48 kHz) and 48 (8 kHz) on 824 of 824 files at both policies, none flagged, no output equal to its input.
The failures are single-file outliers (B3 is a one-file rule); the means and every SNR-group interval are well above the B1 line.

### 9b. H-N2: DNSMOS P.835 at 16 kHz, policy 1: **PASS in every group**
| Group | n | SIG oracle / cand | SIG delta [95% CI] | OVRL oracle / cand | OVRL delta [95% CI] | BAK delta [95% CI] (report-only) | H-N2 |
|---|---|---|---|---|---|---|---|
| H1 (DNS 2020/21 dev test, real recordings) | 448 | 2.952 / 2.939 | -0.0128 [-0.0320,+0.0055] | 2.259 / 2.234 | -0.0243 [-0.0379,-0.0108] | -0.0780 [-0.1009,-0.0544] | PASS |
| H2 V2 | 700 | 3.101 / 3.108 | +0.0078 [-0.0046,+0.0196] | 2.453 / 2.438 | -0.0153 [-0.0253,-0.0056] | -0.0739 [-0.0912,-0.0570] | PASS |
| H2 V3 | 600 | 3.149 / 3.146 | -0.0025 [-0.0131,+0.0084] | 2.443 / 2.427 | -0.0162 [-0.0253,-0.0075] | -0.0504 [-0.0654,-0.0358] | PASS |
| H2 emotional | 600 | 3.139 / 3.132 | -0.0062 [-0.0190,+0.0060] | 2.454 / 2.423 | -0.0312 [-0.0418,-0.0208] | -0.0948 [-0.1142,-0.0759] | PASS |
| H2 mouse-click | 99 | 3.292 / 3.290 | -0.0015 [-0.0174,+0.0139] | 2.734 / 2.712 | -0.0225 [-0.0399,-0.0058] | -0.0570 [-0.0823,-0.0330] | PASS |
| H1 + H2 pooled (1999 + 448 = 2447 files) | 2447 | 3.102 / 3.100 | -0.0023 [-0.0088,+0.0039] | 2.427 / 2.405 | -0.0213 [-0.0266,-0.0163] | -0.0733 [-0.0822,-0.0644] | not a rule |

Lower bounds: SIG -0.0320 (H1, the lowest) to -0.0046; OVRL -0.0418 (emotional, the lowest) to -0.0253, all above -0.05 but the OVRL margins are 0.008-0.025.
The candidate is below the oracle on OVRL in every group (all intervals exclude 0) and on BAK by 0.05-0.09 (its noise attenuation is lower than the oracle's); BAK is not a rule.
Worst files (OVRL, policy 1): H1 Piano_near_fileid_10 -0.845, Car_near_fileid_10 -0.598; H2 laughter_2_desktop -0.806, fan_near_11 -0.774, fan_far_sad_2 -0.742 (SIG: H2 Laptop_Fan -1.459, H1 Guitar_far_6 -1.271, H1 doorshutting_near_yelling_11 -1.163).
Lag 96 on 448 of 448 (H1) and 1999 of 1999 (H2) files, both libraries; none flagged.

### 9c. H-N3 ("improved" claim)
| Rate | H5 Zimtohrli overall lower bound | > 0 | 16 kHz: H1+H2 OVRL lower bound | > 0 | "improved" |
|---|---|---|---|---|---|
| 48 kHz | +0.0381 | yes | n/a | n/a | yes by H-N3 alone, but H-N1 FAILS |
| 32 kHz | +0.0414 | yes | n/a | n/a | yes by H-N3 alone, but H-N1 FAILS |
| 16 kHz | +0.0409 | yes | -0.0266 | **no** | **no** (OVRL lower bound -0.0266, the pooled OVRL delta is -0.0213) |
| 8 kHz | +0.0386 | yes | n/a | n/a | yes by H-N3 alone, but H-N1 FAILS |
The Zimtohrli and the DNSMOS results point in opposite directions at 16 kHz: Zimtohrli on clean-referenced H5 says better by +0.049, DNSMOS OVRL on real unreferenced recordings says slightly worse
by -0.021. At 16 kHz, where both are measured, the candidate is therefore not shown to be improved; the claim would be "equivalent" under B2's wording.

### 9d. Report-only
H5 policy 1, 16 kHz (n 824): ViSQOL +0.0348 [+0.0188,+0.0504] (oracle 2.232, candidate 2.267; worst p257_243 -0.740, p257_192 -0.701); PESQ wb **-0.0552** [-0.0691,-0.0415]
(2.361 / 2.306; the only measure that moves against the candidate on H5); DNSMOS SIG +0.0212 [+0.0081,+0.0333], BAK +0.0133 [+0.0010,+0.0252], OVRL +0.0389 [+0.0288,+0.0486].
H5 policy 1, 8 kHz: ViSQOL +0.0989 [+0.0844,+0.1134] (2.753 / 2.852; worst p232_308 -0.933), PESQ nb -0.0001 [-0.0053,+0.0051], DNSMOS SIG +0.0234 [+0.0098,+0.0356], BAK +0.0021, OVRL +0.0355 [+0.0249,+0.0453].
H5 policy 2 Zimtohrli overall: 48 kHz +0.0615, 32 kHz +0.0646, 16 kHz +0.0750, 8 kHz +0.0876 (all lower bounds above +0.05); worst files -0.625 (48 kHz), -0.626 (32 kHz), -0.372 (16 kHz), -0.377 (8 kHz); files at or below -0.30: 5, 5, 4, 2.
H1 and H2 at 8 kHz (policy 1, DNSMOS, output resampled to 16 kHz), SIG / OVRL delta: H1 -0.0195 / -0.0301; V2 +0.0064 / -0.0179; V3 -0.0011 / -0.0169; emotional -0.0021 / -0.0263; mouse-click +0.0033 / -0.0139; pooled -0.0024 / -0.0218.
H1 and H2 policy 2, 16 kHz, SIG / OVRL delta: H1 -0.0006 / -0.0224; V2 +0.0170 / -0.0171; V3 -0.0026 / -0.0212; emotional +0.0122 / -0.0302; mouse-click -0.0081 / -0.0308; pooled +0.0068 / -0.0228
(8 kHz pooled +0.0077 / -0.0214). At 8 kHz, ViSQOL and PESQ were computed on H5 (not on H1/H2, which have no reference).

### 9e. Runtime and notes
Wall time on 12 processes (the machine was shared and at load 25-30): H5 915 s (6592 jobs), H1 1203 s (1792 jobs), H2 4647 s (7996 jobs); D1 validation 532 s (3200 jobs).
Each file and rate was processed once per policy; nothing was re-run, and no setting was changed after the sealed results were read. No pipeline defect was found: the validation reproduces section 6 exactly and the oracle scores are bit-identical to the earlier D1 oracle scores. Two things the reader should know: (1) B3 is a single-file rule and fails on 1-2 of 824 files at each rate
by 0.006-0.12 below the line (-0.306 to -0.421 against -0.30); (2) on D1 the B1 lower bounds were only 0.003-0.005 above the line, but on H5 every B1 lower bound is above +0.02, so the weak spot of G3 on this held-out set is the tail (B3), not the mean.

### 9f. Decision (2026-12-03)
G3 fails H-N1 under the rule as written (B3: 1-2 of 824 files per rate, -0.306 to -0.421 against -0.30). The maintainer accepted this as a recorded
deviation ("accept the deviation", 2026-12-03), and G3 ships as the v1 NS. Basis: every B1 SNR-group lower bound on H5 is above +0.02, the H5 overall
lower bound is above 0 at all four rates, and H-N2 passes. G3 is **not** called improved at 16 kHz (H-N3 fails there). The v1 claim is: non-inferior;
better on Zimtohrli and ViSQOL; slightly worse on DNSMOS OVRL/BAK and wideband PESQ. B3 itself is unchanged; a share-based B3 (at most 0.5 % of files
below -0.30, none below -0.50) is proposed for later candidates but not adopted.
Open weaknesses for the next round. Study them on development data only, because H1, H2 and H5 are spent for NS:
(1) the tail (the B3 files);
(2) DEMAND "living" noise, the only H5 noise with a negative interval (-0.019 [-0.029,-0.008] at 48 kHz), and a noise type absent from D1;
(3) lower background attenuation than the oracle (DNSMOS BAK -0.05 to -0.09 on real recordings).
A next NS candidate needs fresh held-out data.
