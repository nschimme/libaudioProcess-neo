# Evaluating the noise suppressor: setup and rules

How the quality numbers in `docs/modern_replacement_architecture.md` §4.5 were produced, so they can be reproduced. This is a
description of the method of the early NS evaluation; the rules in force are in `quality_gate_proposal.md` (the release gate, wired into CI, §3j). Where the two differ the gate document wins (for example, the 8 CI gate clips below are no longer the gate: CI uses the D1 development set and the AEC harness).

## Metric rules
- **Trusted metric: Zimtohrli, full length, delay-compensated.** Zimtohrli does no alignment of its own: a clean clip delayed by 96
  samples drops from 4.96 to 4.34, and the effect is not monotonic. Advance each processed output by its known delay before scoring
  (96 samples at 16 kHz, 48 at 8 kHz, for both this library and the WebRTC oracle) and log the cross-correlation lag between input and
  output as a check; a file whose measured lag disagrees with the known delay by more than 2 samples is suspect.
- `compute_mos` in `scripts/eval_quality_tcd.py` truncates Zimtohrli to 3.5 s and does not compensate delay; do not use it for
  Zimtohrli comparisons. ViSQOL aligns internally and is reported alongside as a second opinion. Never compute a delta across the
  two metrics (their scales differ).
- Score `delta = candidate - oracle` per file; a file passes at `delta >= -0.05`. Report per noise type and overall, and report the
  unprocessed ("raw") score as the zero line.
- Write the pass rule down before scoring a candidate, and do not choose constants on data that is also used to report the result.

## Data and splits
- Dataset: TCD-VoIP (about 265 MB). `scripts/eval_quality_tcd.py` (`ensure_dataset`, `load_test_battery`, `extract_files`) downloads and
  unpacks it. The 76 noise files are babble 16 and car, office, road 20 each, at noise gains 5 to 55.
- The 8 CI gate clips are the first two files of each type (all at gains 45 to 55, the mildest conditions). The other 68 files are split
  by speaker suffix: development = `FA`, `MK`; test = `FG`, `ML`. The test half has been scored once and is spent as a holdout.
- 8 kHz: resample input and reference to 8 kHz, process at 8 kHz, then compare at 8 kHz (Zimtohrli) or upsample both to 16 kHz (ViSQOL).
- The TCD clips carry almost nothing above 8 kHz (the 8-16 kHz band is 13-48 dB down), so they cannot evaluate 32/48 kHz behaviour.

## Building the oracle (the WebRTC NS) on a host
No MIPS cross compiler is needed; leave out the MIPS assembly sources.
```
git worktree add ../oracle 1f0a840          # the WebRTC NS; use 475278e for exactly what Thingino ships
cd ../oracle
SRCS=$(make -n CROSS_COMPILE= | grep -o ' [^ ]*\.c$' | grep -v _mips | sort -u | tr '\n' ' ')
gcc -std=c11 -D_GNU_SOURCE -O2 -fPIC -DWEBRTC_POSIX -Isrc -shared \
    -Wl,--version-script=src/libaudioProcess.map -Wl,--no-as-needed $SRCS -lm -lpthread -o libbase.so
```
Build the candidate from the working tree with the same flags minus `-DWEBRTC_POSIX` and the WebRTC sources.

## Running a library over a file
`tests/process_wav.c` loads a library with `dlopen`, runs the selected module over a WAV file in 10 ms blocks, and writes the result. It
hardcodes NS policy 2; for other policies use a scratch copy that reads the policy from an environment variable. The shipping default
when NS is enabled is policy 1.

## Python environment
Needs `zimtohrli`, `visqol` (speech mode), `soundfile`, `scipy`, `numpy`, `pandas` and `openpyxl` (the dataset spreadsheet). Scoring:
resample both signals to 48 kHz with `scipy.signal.resample_poly` and call `zimtohrli.mos_from_signals(reference, degraded)`.

## Regression tests that guard the behaviour
`make test` runs synthetic-signal guards that need no dataset: oracle attenuation in steady state (frames 200 to 259 of white noise),
speech transparency in light noise at 16 and 8 kHz, speech after digital silence, scale independence, in-place equality, re-convergence
after a 20 dB noise rise, an int16-range output, state reset, and the accepted rates and policies. Each was checked to fail on an earlier
build that had the defect it guards against.

## Held-out sets (sealed)
The public sets of `docs/quality_gate_proposal.md` section 3e (H1 DNS dev test set, H2 DNS V2+V3 blind set, H3 and H4 AEC
Challenge 2021 and 2022 blind sets, H5 VoiceBank+DEMAND test set) plus the DNSMOS and AECMOS models are fetched by `scripts/fetch_holdout.py`, never committed.
`scripts/holdout_manifest.json` pins each archive and model by URL (models by commit SHA), SHA-256 and size, and each processed set by
`processed_sha256`. The script streams with retries and resume, verifies the archive, reads it member by member, stores every clip as mono
16-bit FLAC at its native rate (no resampling; scoring converts), writes `index.csv` per set (duration, original rate, subset, SNR for
H2, mic/lpb pair id, scenario and movement flag for H3 and H4), verifies each FLAC decodes bit-identical to the int16 source, and
deletes the archive. Layout: `H1/`, `H2/<subset>/`, `H3/<scenario>/`, `H4/<scenario>/`, `H5/noisy/`, `H5/clean/`, `models/`. `--check` recomputes
`processed_sha256` (hash over sorted path plus content hash, where a FLAC's content hash covers the sample rate and decoded samples, so
the encoder version cannot change it). The CI `holdout` job (manual `workflow_dispatch`, input `score_holdout`) caches the output
directory under a key from the manifest and script hashes, fetches on a miss, always runs `--check`, and currently stops at a
placeholder; scoring is not yet implemented.

Sealing rule: until the scoring step is written and the dev rules (section 3e) pass, nobody runs either library or any metric on these
files, and nobody listens to them. Downloading, checksums, listing files and reading headers or index metadata is allowed. Constants are
never tuned on them. The index shows H1 carries no SNR and no clean reference (real recordings only); H2 carries SNR in the file
name.

H7 (round 3, `docs/quality_gate_proposal.md` section 3g) is the DNS Challenge ICASSP 2022 blind set (`blind_testset_bothtracks.zip`, CC BY 4.0): 859 real 10 s clips at 48 kHz, stored as `H7/mobile/` (638) and `H7/desktop/` (221) with `channel` (primary or neighbor) in `index.csv`; the enrolment clips are skipped through the manifest's `only_members` filter. H6 (round 3, referenced) is a self-mix built by `scripts/make_h6.py` (seed 20261205; run by `fetch_holdout.py`) from EARS speakers p102-p107 and ESC-50, both pinned in the manifest (4.7 GB of archives, deleted after the build): 600 noisy/clean pairs at 48 kHz in `H6/noisy/` and `H6/clean/`, 150 per SNR bin, `index.csv` giving speaker, source file, window, noise class and clips, target and achieved SNR, bin and peak scale. It is sealed like H1-H5.

H5 (Edinburgh DataShare 10283/2791, CC BY 4.0; licence text at bitstream 7e7bc32f-e94a-436a-8e97-416a972c7e1a, first line "Creative Commons License: Attribution 4.0 International") is built from three pinned archives: `noisy_testset_wav.zip`, `clean_testset_wav.zip` and `logfiles.zip` (`log_testset.txt` gives each clip's noise type and SNR). It holds 824 clips at 48 kHz, mono 16-bit, stored as `H5/noisy/<id>.flac` and `H5/clean/<id>.flac`; `index.csv` pairs them by id with `noise` (bus, cafe, living, office, psquare) and `snr_db` (2.5, 7.5, 12.5, 17.5). Noisy and clean clips have equal lengths.
