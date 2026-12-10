# Field corpus: recording raw camera audio to benchmark this branch against the original

**Status: plan (2026-12-09), proposed by the maintainer's question "should we save raw audio samples as FLAC to see how this branch (and future) performs against the original?"**
Answer: yes. Owner of: what to capture, how, in which format, where it may live, and how it is used. Nothing here is a gate; metrics derived from it are report-only until
pre-registered (`test_harness_impact.md`, `product_requirements.md` R4-R7).

## 1. Why
- **Replay instead of live toggling.** The experiments so far (`field_observations.md` §9-§13) switched effects on the camera and recorded each condition separately, so the
  stimulus differed between clips and each run disturbed a live camera. With the **same input saved once**, the oracle (`475278e`, what Thingino ships), this branch and every
  later candidate can be run **offline and deterministically** on the host (the gate already builds both libraries there) and compared sample for sample.
- It supplies the missing material of R4 (real camera self-noise, hum, comb, wind, ambience) and a way to check S12 (events survive) and Mode 1 (environment preserved).
- Offline-first workflow (R7): daily iteration on stored clips, chamber/studio recordings only at milestones.

## 2. What "raw" must mean
- **The clips captured so far are not raw.** They are the camera's **AAC-LC stream decoded** (16 kHz mono, about 90-128 kbit/s) pulled through go2rtc: lossy, band-limited, with
  coding noise, and the legacy effects were off. FLAC stores them losslessly but cannot undo the AAC step. They are good for **relative comparisons** and for the
  hum/comb work (stationary lines survive AAC), **not** for judging fine DSP behaviour.
- **True raw is pre-encoder PCM.** Raptor's `rad` can publish extra encodings of the same capture (`[audio2]`/`[audio3]` rings); an **`l16`** ring (raw 16-bit PCM at the capture rate)
  with all camera effects off is the lossless tap. How to read that ring off the camera (a ring reader on the camera, or RTSP with credentials) is **to be settled**; the RTSP
  endpoint needs the camera's credentials, which were deliberately not read from its configuration. For wideband material the capture rate (`sample_rate`) can be raised
  (needs a `rad` restart); the camera stream used so far is fixed at 16 kHz.
- For **AEC tests** the far-end must be captured too: the `speaker` ring (what the camera plays) next to the microphone ring, time-aligned.

## 3. Format and metadata
- **FLAC**, 16-bit mono at the capture rate (lossless, about 2:1 here), one file per clip, **sidecar metadata** per clip (JSON): camera model and SoC, firmware, date, stream path and codec chain,
  `lossless_source` (true only for pre-encoder PCM), sample rate, effects state on the camera (`rad status`), frame rates, stimulus description and licence, room/mounting/conditions,
  duration, SHA-256, `publishable` and the reason. A staging manifest in this format was produced for the 19 clips of section 4 of `field_observations.md` (kept outside the repository).
- Naming and fields should follow `scripts/holdout_manifest.json`, so the existing fetch/verify tooling pattern (`scripts/fetch_holdout.py`, CI cache) can be reused.

## 4. Where it lives
- **Not in git.** Binary audio does not belong in the repository (also the rule for vendor material). The repository holds the **manifest with hashes**, the capture protocol and the
  replay scripts; the audio sits in an external store (release assets, a dataset host or a CI cache), **location to be decided by the maintainer**.
- **Two tiers:** a **private** set (home recordings, speech, anything with unknown licence) used only locally, and a **public** set that is safe to share.

## 5. Privacy and licensing (blocking for anything public)
- Recordings of a home contain speech and ambience of people who have not consented to publication: **publish only noise-only clips** (no intelligible speech) and only with the owner's consent.
- **Stimuli:** the music and the audiobook played for the tests so far are copyrighted for all anyone here knows: **their captures are not publishable**. Future stimuli for a
  public set should be **public-domain or CC0/CC-BY** (for example public-domain LibriVox-style speech, openly licensed music or noise), played through a speaker near the camera.
- Model weights, third-party datasets and their licences: `resources.md`.

## 6. Capture protocol (scenarios)
Per camera and per scenario: 60 s minimum, effects off first, then optional effect A/B for comparison with the replay; record the camera state and the room.
1. **Quiet room** (hum, comb, floor), day and night (IR-cut), Wi-Fi idle and loaded.
2. **Speech** (audiobook or a person), at two distances, with and without background noise.
3. **Music or wideband programme**, moderate level (avoid clipping; the loud test clipped 0.04 % of samples).
4. **Transients and ambience:** claps, footsteps, doors, a vehicle, rain; for S12 also an alarm tone (smoke/siren recording played back).
5. **Wind** (outdoor cameras, windy day), per D10.
6. **Talkback/echo:** the camera's speaker playing a far-end signal while someone speaks (double talk), with the far-end ring captured.
7. **Several cameras and SoCs:** Wyze Cam v3 (T31, GC2053), Noorio T110 (T41-class, XBurst2) and others; the same scenarios so camera-to-camera differences (comb frequency follows each unit's frame clock) are visible.
8. A **development set** for tuning and a **sealed set** for one-time scoring (R5); recordings of the same camera and day must not straddle the split.
   **Proposal (2026-12-09, for the maintainer's decision; nothing sealed yet).** Every clip is development data today. The split unit is **camera x day**: the Noorio T110 take of 2026-12-09 stays development; sealed data must come from a **different camera or a later day** and be captured *after* the rows of `quality_gate_proposal.md` §3k and their margins are written. Minimum sealed capture: the §3k scenarios (quiet room day and night, speech at 1 m and 3 m, claps, a **louder footstep path**, a vehicle) and **wind** on an outdoor camera, with the camera and day logged in the manifest. A sealed clip is scored once, then moves to spent, as for the held-out sets.

## 7. How it will be used
1. **Replay** each clip through the oracle (`475278e`), this branch and later builds with the same settings the camera would use (NS levels 0-3, HPF, AGC, AEC with the far-end ring); host builds, no MIPS (the gate's host oracle build already exists).
2. **No clean reference exists**, so use **reference-free and relative metrics**: band energies and their change against the input, stationary-line prominence (mains, comb), noise-floor and dynamic-range percentiles (as in `field_observations.md` §12), onset and energy retention of transients and alarms, DNSMOS/AECMOS-style blind scores where valid. The speech/music/noise triples above give the "what each effect removes" picture: for example the upstream NS keeps the speech bands and removes 9-17 dB of low-frequency music.
3. **Do-no-harm check:** a candidate must not reduce the preservation measures of the unprocessed input beyond a stated margin in Mode 1; Mode 2 rows reward speech-to-noise improvement. Both report-only until pre-registered.
4. **Regression:** the same clips and manifest are re-run for every candidate; results go next to the gate summary, not into it.

## 7a. Decisions and findings since the first version (2026-12-09)
- **Storage (maintainer: "here is fine"):** the corpus lives **locally**, in `../libaudioProcess-neo-corpus/` (next to the repository, **outside git**), with `manifest.json` and a `flac/` directory; the 19 AAC-decoded clips from the Noorio T110 are there (about 13 MB). **No public tier for now.**
- **The lossless tap exists on the camera:** `ringdump` (installed with Raptor) dumps ring payloads: `ringdump <ring> -d -s -n <frames>` writes raw frame data to stdout. With `[audio2] codec = l16` (default `none`; `on_demand = true` means it encodes only while a reader holds the ring) `rad` publishes **raw 16-bit PCM in network byte order (big-endian, `rad_codec_l16.c`)** at the capture rate, so `ssh camera 'ringdump audio2 -d -s -n N' > clip.raw` followed by `ffmpeg -f s16be -ar 16000 -ac 1 -i clip.raw clip.flac` gives a **lossless pre-encoder capture** without any RTSP credentials. Enabling it means changing the camera's `raptor.conf` (back it up first and restore afterwards) and restarting `rad`.

## 7b. Tap verified (2026-12-09)
The `ringdump audio2` tap was run on the Noorio T110 (44 s, quiet): it yields clean pre-encoder PCM, and **the camera's AAC path matches it within 0.2 dB per band (SNR 21-54 dB per band, 30 dB broadband)**, so AAC-decoded clips are trustworthy for line and band-level analysis; see `field_observations.md` §16. Remaining for the lossless tap: speech, transients, music and far-end (`speaker` ring) captures.

## 7c. First scripted lossless take (2026-12-09)
`take1_lossless_talk_clap_steps.flac` (250 s) was recorded from the `l16` tap with the maintainer talking at 1 m and 3 m, clapping and walking, with a per-segment table in the manifest; findings and caveats (claps clip the front end, footsteps too weak) are in `field_observations.md` §17. It is the first input for the offline replay.

## 8. Next steps
1. Maintainer: choose the storage location and whether a public tier is wanted.
2. Settle the lossless tap: read the `audio2` `l16` ring (or equivalent) from a camera; capture 60 s quiet and speech with effects off, both pre-encoder and via the AAC path, to **quantify what AAC adds** on this noise (a direct test of how far the AAC-decoded clips can be trusted).
3. Fetch public-domain speech and CC0 noise for a publishable stimulus set.
4. ~~Write the replay driver (host) and the report-only metrics~~ **Done 2026-12-09:** `scripts/field_replay_driver.c`, `field_replay_report.py`, `field_replay_xval.py`; results in `field_observations.md` §18.
5. Record on a windy day and with a loud transient set to complete D10.

## 9. AEC device-path set D1 (2026-12-09)
`../libaudioProcess-neo-corpus/aec_d1/` (outside git): the Noorio T110's loudspeaker-to-microphone path with the effects off, 24 TCD-VoIP sentences (speakers FA and MK, development speakers) played at speaker volumes 1, 10 and 20 and captured from the lossless `audio2` ring, plus a 60 s idle floor. Protocol, deviations and levels: `quality_gate_proposal.md` §3r. Development data only; the sealed set S1 is captured on a later day with other far-end content.

