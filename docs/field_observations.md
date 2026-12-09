# Field observations: noise in recordings from the maintainer's cameras (legacy chain active)

> **INVALIDATED (maintainer, 2026-12-09): the measurements below are not to be used as findings.** The maintainer reports that the **microphone and speaker of the
> inspected unit (192.168.0.39, the Frigate camera `front_door`) are faulty**, which can by itself explain the camera-specific hum lines, the frame-clock comb and the
> effects A/B results; the multi-camera clips of section 1-2 are also declared invalid for now. The page is kept as a **record of method and of what was tried**, and the
> measurements will be **repeated on 192.168.0.74 (Frigate camera `upstairs`)**, quiet room first, then music. Statements about "raw hardware noise" and the "frame-clock
> comb" in the sections below are **unconfirmed hypotheses**, not conclusions. The method (spectral line search, 5 Hz-grid comb test, effects A/B) remains reusable.

**Owner of:** measurements taken from real camera recordings, their method, caveats and the hypotheses they support. Written 2026-12-09. **Correction (section 7): the recorded camera was running with no libaudioProcess effects at all, so these clips are close to raw (ADC front end and AAC only).** An earlier version of this page treated them as residual noise after the legacy chain, on the maintainer's statement. The analyst cannot
listen: everything below is numeric (spectrum, level, envelope statistics), so perceptual descriptions ("rhythmic", "thumping") are the maintainer's, not confirmed here.
No audio or video from the cameras is stored in the repository.

## 1. Data and method
- **Source:** a Frigate 0.18.3 instance on the LAN (recordings API, no credentials read or printed). Eight cameras are configured, all recording with audio copied (`preset-record-generic-audio-copy`); audio detection is off.
- **Selection:** ten-second recorded segments from the previous 24 hours, chosen by **lowest Frigate motion/object counts, spread over different hours**. This is a proxy: it does **not** verify that the room was quiet. 18 clips of at least 8 s from 6 cameras were analysed (family_room 5, front_door 5, upstairs 3, piano_room 3, driveway 1, backyard 1). The kitchen clip had video only and the garage clip decoded to no audio.
- **Stream format of the recordings:** AAC-LC, mono, **16 kHz**, about 85-93 kbit/s (ffprobe). Audio above 8 kHz does not exist in these recordings.
- **Analysis:** decode to 16 kHz PCM; band powers (dBFS); narrow-band line search 40-500 Hz with 0.01 Hz-interpolated peak frequencies; envelope of the 40-300 Hz band and its modulation spectrum; peak detection on the 40-220 Hz energy at 10 ms resolution. Scripts were kept in a session scratchpad and are not in the repository.

## 2. Findings
1. **Overall level is very low** (rms -47 to -29 dBFS); the quietest clips (front_door, about -47 dBFS) have an almost flat spectrum at -55 to -63 dBFS per band.
2. **Mains hum survives the legacy chain on every camera:** lines at **60 Hz and 120 Hz** (2 x mains, 18-27 dB above the local spectral floor) in all analysed cameras, plus 180 and 240 Hz on several. The cameras are therefore on 60 Hz mains.
3. **front_door has an additional comb at multiples of about 30.02 Hz** (90.06, 150.10, 210.15, 270.18, 300.21 Hz, 15-22 dB above the local floor, up to at least 300 Hz), present in **all five clips spread over about 19 hours** with the same frequencies. The mains lines sit at exactly 60.00/120.0 Hz while this family is offset by about +0.02 Hz per 30 Hz, so it is **not mains**. **Hypothesis (unverified):** it is tied to a camera clock, most plausibly the **video frame rate (about 30 fps)** through sensor readout, ISP or encoder activity. A stationary comb at 30 Hz spacing is a buzz, not a rhythm, but it is the kind of artefact `product_requirements.md` R1 calls "electronic noise".
4. **Low frequencies are not removed by the legacy chain.** Below 50 Hz the clips are 30 dB or more lower (about -86 to -88 dBFS), so something removes DC and very low frequencies, but **the 50-250 Hz band is as loud as the speech band** in most clips (for example upstairs 50-250 Hz at -46 to -52 dBFS against -55 dBFS at 250-500 Hz). If a 300 Hz high-pass were active in the chain as built, this band would be much weaker; which legacy stages were enabled and with what settings is **not known to the analyst**.
5. **No isolated thumps were found** in these 18 clips: the 40-220 Hz energy peaks at most about 6-9 dB above its median (no event more than 3 sigma above for most clips), and the modulation spectrum has no stable repetition rate (peaks at 0.4-10 Hz differ from clip to clip and are weak). **The rhythmic/thumping noise the maintainer describes was not reproduced in these samples.** Either it is intermittent, it is in other clips or cameras or times, or its character is not captured by these statistics.
6. **Two of eight cameras had no usable audio** in the fetched clips (kitchen, garage).

## 3. Caveats that matter
- **The legacy chain is a confounder.** Rhythmic artefacts can be **created** by an NS/AGC/AEC chain (gain pumping on a stationary noise floor, gating, comfort noise), not only by the camera. Without an effects-off recording of the same camera at the same time, the origin of the rhythm cannot be assigned to hardware or to processing.
- **Selection by motion is not selection by quiet.** A truly quiet-room clip with the reported thumping needs a timestamp or a deliberate recording.
- **AAC coding** at about 90 kbit/s can smooth or add low-level structure; it cannot create a stable 30.02 Hz line comb, so finding 3 is more robust than any statement about modulation.

## 4. Consequences for the requirements and the design
- **R4 (corpus):** the three artefact classes of D10 now have a first concrete member: a camera-specific, stationary harmonic comb (front_door) plus mains hum on all cameras. A **raw (effects-off) capture of the same cameras, a short A/B with the legacy chain on, and a capture with this library** are the missing measurements; they are far more informative than more processed clips.
- **Detector design (architecture §4 item 1):** hum and comb lines are **stationary and narrow-band**, so a tracking notch/comb filter or a spectral-line detector (frequency measured from the signal, not assumed) is a better tool than a high-pass; the line frequencies differ per camera (60.00 Hz mains, about 30.02 Hz comb), so they must be estimated at runtime.
- **HPF finding (§4.6 item 26):** consistent with the fixed 300 Hz/16 kHz design not being what these clips show; the effective chain behaviour must be established before any claim.
- **Classifiers (D8, `related_raptor_hal_nn_api.md` §4):** the camera streams are **16 kHz AAC**, so a classifier fed from them sees at most 8 kHz. A wideband model (BirdNET-class, 48 kHz) cannot get its high-frequency content from the stream as configured; capture and stream rates are a configuration question for the camera, not something this library can add.
- **Harness row 10 and row 19:** a recorded-corpus entry now exists to build from; privacy: these are recordings of a home, and publishing any of it needs the owner's explicit consent.

## 5. Questions for the maintainer
1. Which legacy stages were enabled for these recordings (HPF, NS level, AGC, AEC) and with which settings?
2. Which camera and **timestamp** (or live view) has the rhythmic thumping, and does it appear in the recording, the live stream, or both?
3. Can the same camera be recorded with the legacy effects off, and again with this library, for a short A/B?
4. Is the front_door frame rate 30 fps (and the others)? A match would support the frame-rate hypothesis in finding 3.
5. Is the intent to publish any of this audio (consent, licence), or keep it as private development data?

## 6. Answers received (maintainer, 2026-12-09) and what they change
**Camera settings given** (Raptor `[audio]`, shown as the template with every line commented out except `codec = aac`, `ao_enabled = true`, `ao_volume = 60`, `ao_gain = 22`): `input = amic`, `sample_rate = 16000`, `bitrate = 128000`, `volume = 80`, `gain = 25`, and the effects lines `aec_enabled`, `ns_enabled`, `ns_level`, `hpf_enabled`, `agc_enabled`, `agc_target_dbfs = 10`, `agc_compression_db = 0` all **commented out**. **Frame rate: 30 fps.** The library in the recording is **libaudioProcess-neo upstream** (before this branch), that is the WebRTC-wrapping code that Thingino pins (`475278e`), not this branch.

1. **The settings as pasted enable no effect.** In `rad_main.c` the defaults are `ns_enabled`, `hpf_enabled`, `agc_enabled` and `aec_enabled` all **false** (lines 1370-1448), so with those lines commented out the library's NS, HPF, AGC and AEC are **off** and the legacy library would not be filtering at all. This **contradicts** the statement that the legacy chain was filtering. Either the live configuration differs from the pasted template (a line uncommented elsewhere, or a firmware default), or the "filtering" is something else, for example the analog front end or the ADC/codec high-pass that explains the 30 dB drop below 50 Hz (finding 4). **Please confirm with the camera's running state** (`rad` reports its `aec`/`hpf`/`ns` flags through its status command; or the contents of the live `raptor.conf`).
2. **A documentation inconsistency in Raptor's template.** The commented example lines in `config/raptor.conf` read `# ns_enabled = true`, `# hpf_enabled = true`, `# agc_enabled = true` (lines 234-237), but the code defaults are false. A user who only uncomments `[audio]` thinking they are restoring defaults gets the opposite of what the comments suggest. Worth reporting upstream; it also shows why "Raptor leaves the effects off by default" (design doc §2) needs the code as its source, not the template.
3. **If the effects really were off, these clips are close to raw** (ADC front end, then AAC): the hum lines, the flat floor and the absence of pumping all fit that, and the rhythmic character is then **not** a processing artefact of NS/AGC; it would be hardware or the encoder. If they were on, the earlier caveat (section 3) stands.
4. **30 fps supports, but does not prove, the frame-rate hypothesis** for the 30.02 Hz comb (finding 3): the frequency is within 0.07 % of the frame rate. **A cheap decisive test:** change the sensor frame rate (for example to 25 fps) and record again; if the comb moves to multiples of about 25 Hz, the source is the frame-synchronous sensor/ISP/encoder activity; if it stays at 30.02 Hz it is not.
5. **Audio configuration limits for classifiers:** `sample_rate = 16000` (default) and AAC at the configured bitrate mean a 16 kHz stream (consistent with the measured 16 kHz AAC); a classifier needing 48 kHz would need `sample_rate` raised and a codec/bitrate that carries it, which is a camera configuration choice.

**New open questions:** (a) the live effect flags of the recorded camera; (b) a recording after changing the frame rate (test in item 4); (c) the originally requested raw-vs-processed A/B with the effects explicitly set on and off; (d) the timestamp or camera where the thumping is audible.

## 7. Camera inspected over SSH (read-only, maintainer-authorised, 2026-12-09)
Camera `192.168.0.39` is the Frigate camera **front_door** (the one with the 30.02 Hz comb): a **Wyze Cam v3** (`ing-wyze-cam3`, T31, sensor GC2053), Thingino "Figata", kernel 3.10.14 ISVP, audio driver V20-20200426a, Raptor daemons running (`rvd`, `rad`, `rsd`, `rod`, `rhd`, `ric`, `rwd`). Nothing on the camera was changed.
- **`rad status`:** `{"ai_enabled":true,"codec":"aac","sample_rate":16000,"volume":80,"gain":25,"muted":false,"ao_enabled":true,"ao_volume":60,"ao_gain":22,"aec":false,"ns":false,"hpf":false,"agc":false}`. The live `[audio]` section in `/etc/raptor.conf` (modified 2026-12-07) is exactly the four uncommented lines already pasted.
- **`libaudioProcess.so` is not loaded:** `/proc/<rad>/maps` has no `libaudioProcess` (also not in `rvd`, `rsd`). The file exists (75,056 bytes, md5 `49b387fa2f0e4e77752537f18708124f`, dated 2026-12-03; the size is in the range of the WebRTC-wrapping build, not this branch's), but with every effect disabled `libimp` never opens it.
- **Conclusion:** the earlier statement "the legacy library was already filtering" does **not** hold for this camera. The recordings analysed here are effectively **raw**: ADC and audio driver, `libimp`, AAC. The 30 dB cut below 50 Hz (finding 4) is therefore a hardware/driver DC blocker or high-pass, not an effect of this library or the legacy one.
- **Video timing:** `rvd status`: main stream 1920x1080 HEVC at **30 fps, GOP 30** (one keyframe per second), sub stream 1280x720 at **5 fps, GOP 10**; the sensor GC2053 runs the ISP at 30 fps. This confirms the camera's 30 fps for finding 3.
- **Revised reading of the findings:** the 60/120 Hz mains lines and the 30.02 Hz-spaced comb are **raw hardware noise** (power supply and mic bias pick-up, and a frame-synchronous source), not residue of a failed suppression. The rhythm the maintainer hears is, on this camera, hardware or the encoder: **candidate periodicities to check against the sensor/encoder timing: 30 Hz (frame), 1 Hz (keyframe, GOP 30), 5 Hz (sub stream), about 9.8 Hz (Wi-Fi beacon interval 102.4 ms, a classic source of rhythmic RF buzz)**. In the 18 clips the modulation analysis showed no stable rate at 1 or 5 Hz; one clip pair peaked near 10.0-10.3 Hz (weak, 2-4 x the median), which is within the range of the beacon rate but is **not** evidence by itself.
- **Not done (would change the camera's state, so not run without permission):** changing the frame rate to test the comb; switching NS/HPF/AGC on with `raptorctl` for an A/B recording; recording a clean RTSP capture.

## 8. Consequence for the project
- **The reference situation for Mode 1 is "effects off"**, which is also Raptor's code default: the camera's raw noise (hum, comb, the audible rhythm) reaches users **unfiltered today**, so any improvement (hum/comb notch, thump and wind handling) is measured against raw audio, not against the legacy chain. The oracle comparison of the gate (legacy WebRTC NS at policy levels) is a different question: how this library compares when a user switches NS on.
- **The raptor.conf template** (commented `true` examples against `false` code defaults, section 6) misled the discussion; the live camera shows the code defaults.

## 9. Experiments on the camera (maintainer-authorised, 2026-12-09)
**Setup.** The maintainer switched the main stream to **25 fps** and authorised toggling NS, HPF and AGC. Audio was pulled from the live go2rtc sub-stream (the same AAC capture, 16 kHz mono), 40-45 s per condition, quiet room, **no stimulus played**; effects switched with `raptorctl rad set-hpf/set-ns/set-agc` (running state only, nothing saved to the camera's configuration). The library in use is the upstream WebRTC-wrapping build installed on the camera (size 75,056 bytes). **All effects were set back off afterwards** (`rad status`: `aec`, `ns`, `hpf`, `agc` false); `libaudioProcess` stays mapped in `rad` until `rad` restarts, because it was loaded when the first effect was enabled.

**Frame-rate test (finding 3 re-examined).** All comb lines in both recordings sit on a **5.0035 Hz grid**: at 25 fps the fundamentals are 25.018 Hz (50.04, 75.04, 100.07, 150.11 Hz), at 30 fps 30.02 Hz; the same factor 1.0007 shows the camera's frame clock runs about 0.07 % fast. Averaged over several lines, against the local floor:

| Line family | 30 fps (5 clips) | 25 fps |
|---|---|---|
| multiples of 30 Hz, not of 25 (210, 270, 330, 360, 390, 420, 450 Hz) | 16.1 dB | 19.2 dB |
| multiples of 25 Hz, not of 30 (125, 175, 200, 225, 275, ... 475 Hz) | 5.5 dB | 9.5 dB |
| other 5 Hz-grid lines (40, 55, 65, 85 ... 195 Hz) | 6.6 dB | 13.3 dB |

The 25 Hz and other 5 Hz-grid lines **rose** when the main stream changed; the 30 Hz family **did not go away**. **Reading:** the noise is **frame-clock synchronous** (supported), but it is **not isolated to the main stream**: the unchanged 5 fps sub stream (5.0035 Hz and harmonics) and mains hum also land on these frequencies, so the main-stream contribution cannot be separated by this test alone. **Next test:** also change the sub-stream frame rate (for example to 10 fps) or disable the sub stream, then repeat.

**Effects A/B (noise only; levels in dBFS, line prominence in dB against the local floor):**

| Condition | rms | 50-120 Hz | 120-250 Hz | 2-8 kHz floor | 60/120/180 Hz line prominence | comb mean prominence |
|---|---|---|---|---|---|---|
| raw (effects off) | -46.8 | -53 | -60 | -63 | 35/30/19 | 18.3 |
| HPF on | -54.8 | **-76** | -69 | -63 | 36/30/22 | 16.3 |
| NS on, level 1 | -57.9 | -65 | -71 | **-75** | 36/29/21 | 16.8 |
| NS on, level 3 | -58.0 | -67 | -71 | -75 | 32/30/22 | 16.8 |
| AGC on (target 10 dBFS, compression 0) | -48.5 | -54 | -61 | -65 | 38/30/20 | 17.1 |

- **HPF** removes 23 dB around 50-120 Hz and 9 dB at 120-250 Hz, nothing above 250 Hz, and attenuates the hum **by level**, but the narrow lines stay as prominent against the (also lowered) local floor.
- **NS** lowers the whole spectrum by about 12 dB, hum and comb included, and leaves their **prominence unchanged**: a stationary suppressor sees tonal hum as noise and treats it like the floor. **Levels 1 and 3 give nearly the same result in this noise-only case** (the 23 dB floor of policy 3 is not reached; the floor at -75 dBFS may be limited by the AAC encoder or ADC noise, not examined).
- **AGC** changes the level by about 2 dB and nothing else measurable.
- **Not measured:** speech or music preservation, pumping with real content, echo (these need a stimulus; `product_requirements.md` R1, S12). No thumping or periodic bursts were seen in any condition (same statistics as section 2).

**Consequence for the design.** The camera's hum and comb are **narrow-band, stationary and frame/mains related**; neither the legacy HPF nor the legacy NS separates them from the floor. This supports a **tracking line/comb filter with runtime-estimated frequencies** (`architecture_v2.md` §4 item 1, rule tables) rather than a high-pass or more suppression, and it gives harness row 10 its first concrete target: lines on a 5.0035 Hz grid (frame clock) plus mains.

## 10. Where the thumping is heard, and an interrupted music test (2026-12-09)
- **Report (maintainer):** the thumping is heard **on the NVR when Apple receives the stream**, and is **not heard on Frigate** any more. The Apple path was **not examined** (the maintainer asked not to). It is the only path with the symptom, so **a processing or transport step specific to that path is a candidate cause**, alongside the camera's raw noise (which Frigate also carries). No periodic bursts were found in the camera's own audio in any measured condition (sections 2 and 9). On the camera, `rwd` transcodes AAC to Opus (16 kHz) for its WebRTC path; whether Apple's route uses a similar transcode is unknown.
- **Music test, incomplete:** the raw capture with music (30 s) has rms -44.0 dBFS and peak -28.6 dBFS against -46.8/-31.0 dBFS for the quiet baseline, so **the music was barely above the room floor at the microphone** (too quiet or too far). The effects-on captures with music were interrupted and are not usable. The preservation question (R1, S12) therefore remains unmeasured; it needs a louder, closer stimulus.
- **Camera health check after the maintainer reported silence on the NVR:** all effects were set back off and verified (`rad status`: `aec`, `ns`, `hpf`, `agc` false); the sub stream delivers audio through go2rtc (mean -44.5 dB); the kernel log shows only one codec re-initialisation since 2026-12-09 about 09:00 (at the `rad` restart that followed the frame-rate change) and **none caused by the effect toggles** (`raptorctl rad set-hpf/set-ns/set-agc` did not reset the codec). A client that does not renegotiate after the `rad`/`rvd` restart (stream re-created at the frame-rate change) may stay silent until its stream is restarted; not verified for Apple.

## 11. Re-measurement on 192.168.0.74 (Noorio T110, Frigate `upstairs`), quiet room (2026-12-09)
This section is **valid new data**; sections 1-10 stay invalidated (banner at the top).

**Camera (read-only SSH, nothing changed):** `ing-noorio-t110`, Thingino with Raptor, same upstream `libaudioProcess.so` file (75,056 bytes) not loaded into `rad`; `rad status`: `aec`, `ns`, `hpf`, `agc` all **false**; AAC 16 kHz mono, volume 80, gain 25; main stream 2560x1440 HEVC, GOP 30, sub stream 1280x720 at 5 fps. **The recording is raw** (ADC and driver, `libimp`, AAC). Audio pulled from go2rtc (`upstairs_sub`), **60 s, quiet room confirmed by the maintainer**.

| Measurement | Result |
|---|---|
| Overall level | rms **-43.2 dBFS**; floor 2-8 kHz -58 dBFS (higher than the other unit's -63) |
| Band power 0-50 / 50-120 / 120-250 / 250-500 / 0.5-2k / 2-8k Hz | -86 / -52 / -49 / -55 / -57 / -58 dBFS: again a hard cut below 50 Hz (hardware DC/high-pass) and the **low bands above the floor** (50-250 Hz about 8-10 dB over the speech bands) |
| Mains lines (prominence over the local floor) | **120 Hz 36 dB**, 60 Hz 17 dB, 180 Hz 5 dB: the hum is almost entirely the **second harmonic**, typical of a rectifier/supply ripple |
| **A comb with fundamental 29.85 Hz** | lines at 208.95, 238.80, 268.67, 298.52, 328.37, 358.22, 447.77, 477.62 Hz (= 7, 8, 9, 10, 11, 12, 15, 16 x 29.85 Hz), 13-19 dB over the floor |
| Video frame rate measured from packet timestamps (15 s window) | main stream **29.92 fps**, sub stream 5.04 fps |
| Isolated thumps | none: the 40-220 Hz energy peaks at most 7.4 dB over its median, no event above 3 sigma in 60 s; envelope modulation peak 0.6 Hz at only 3x the median (weak) |

**Reading.**
1. A comb near the video frame rate exists on a **second, different camera**, at a **different frequency** (29.85 Hz here, 30.02 Hz on the other unit): each unit's comb follows its own frame clock, which is what a **frame-synchronous noise source** predicts (the unit measured earlier had a faulty microphone, but this camera has a comparable comb, so the comb is not explained by that fault alone). The 29.85 Hz fundamental is within about 0.2 % of the measured packet rate (29.92 fps; the 15 s window cannot resolve better).
2. The camera's **hum is dominated by the 120 Hz line** (mains second harmonic), not 60 Hz.
3. **No thumping is visible** in the raw audio of a quiet room: the effect heard on the NVR may arise on the Apple path or from processing there, or in conditions not yet captured (this is consistent with the maintainer's report that Frigate no longer has it).
4. A stationary comb plus a stationary 120 Hz line are what a **tracked notch/comb filter** would remove; they sit in 120-480 Hz, where speech has low energy but vehicles and footsteps do not, so the filter must be narrow and frequency-tracked, not a band cut (design implication unchanged: `architecture_v2.md` §4 item 1).

**Next measurements on this camera:** music at a higher level (raw, HPF, NS, AGC) to test preservation; effects A/B on the quiet baseline; changing the sub-stream frame rate to separate its contribution; each run in a controlled, foreground sequence with the effects restored to off afterwards.

## 12. Music preservation test on 192.168.0.74 (2026-12-09)
**Setup.** Music played by the maintainer near the camera; each condition 30 s from go2rtc (`upstairs_sub`, AAC 16 kHz mono); effects switched with `raptorctl rad set-*` in controlled foreground steps and **restored to off afterwards** (`rad status`: all four false, verified after the sequence). The track is not identical sample-for-sample across clips (it keeps playing), so comparisons use **long-term band powers**; two raw clips (before and after, `mus_raw`, `mus_raw2`) show the natural variation, about **1 dB** (up to 1.6 dB at 4-8 kHz).

**Stimulus level.** Raw music: rms -20.1 dBFS, **peak 0.0 dBFS, 0.04 % of samples at full scale** (the front end clips on the loudest passages) against the quiet room's -43.2 dBFS. Valid for relative comparisons; too hot for absolute fidelity statements.

Band power change against the mean of the two raw clips (dB; negative = attenuated):

| Condition | 50-120 Hz | 120-250 | 250-500 | 0.5-2 kHz | 2-4 kHz | 4-8 kHz | rms (dBFS) | quiet-frame level p10 (20 ms) |
|---|---|---|---|---|---|---|---|---|
| raw / raw2 (variation) | -0.5 | -0.6 | -0.5 | -0.5 | -0.1 | -1.6 | -20.1 / -23.0 | -28 / -34 |
| HPF on | **-17.4** | **-10.0** | -3.6 | +1.1 | -0.4 | +0.8 | -20.8 | -31 |
| NS on, level 1 | **-9.3** | **-10.1** | **-8.6** | -2.7 | -3.3 | -0.4 | -22.3 | **-39** |
| NS on, level 3 | **-16.8** | **-16.6** | **-12.2** | -5.3 | -5.1 | -2.1 | -24.0 | **-46** |
| AGC on (target 10 dBFS, compression 0) | -1.3 | -2.5 | -1.2 | +1.2 | -1.8 | **-6.2** | -25.6 | -37 |

**Reading (for Mode 1, R1, S12).**
1. **The upstream HPF cuts music well above its intended rumble band**: -17 dB at 50-120 Hz, -10 dB at 120-250 Hz, -3.6 dB at 250-500 Hz (the filter is a 300 Hz design for 16 kHz, §4.6 item 26). Vehicles and footsteps live in this band.
2. **The upstream NS removes a large part of non-speech content**: level 1 takes 9-10 dB off everything from 50 to 500 Hz and about 3 dB up to 4 kHz; **level 3 takes 12-17 dB below 500 Hz and about 5 dB up to 4 kHz**, and lowers quiet passages by 11-18 dB (p10), i.e. it **expands the dynamic range** and damages quiet ambience. Consistent with a speech-isolation design (Mode 2); it is the opposite of environment preservation.
3. **AGC at these settings** mostly lowers the loud music (rms -25.6 dBFS) and takes 6 dB off 4-8 kHz; broadband shape is otherwise kept. It did **not** alter the noise-only behaviour measured earlier (section 9, invalidated unit) in any way tested here.
4. **No effect adds energy**; none produced audible-level artefacts in these statistics (no clipping increase: 0.00-0.04 %). Pumping or modulation artefacts were **not examined** beyond the level percentiles.

**What is still missing:** the noise-only effects A/B on this camera (hum/comb against the effects), speech content, the sub-stream frame-rate test, and a thumping reproduction. A stimulus with speech and with transients (footsteps, vehicle) would test S12 properly.

## 13. Noise-only effects A/B and sub-stream test on 192.168.0.74 (2026-12-09)
**Quiet room** (music stopped), 40 s per condition from go2rtc, effects switched with `raptorctl rad set-*` and restored to off after each step (verified). **Line levels are absolute (dBFS) because the local floor itself moves with the effects.** The 120 Hz hum varies by itself: the two raw clips (60 s earlier, 40 s later) differ by **8 dB** at 120 Hz (-49.1 and -57.2 dBFS), so only changes larger than that mean anything for the hum.

| Condition | rms | 120 Hz line (dBFS) | Comb lines (29.85 Hz x 7..16) mean level (dBFS) and prominence | floor 2-8 kHz |
|---|---|---|---|---|
| raw (2 clips) | -43.2 / -44.6 | -49.1 / -57.2 | -77.4 / -78.5; 16.2 / 13.6 dB | -58 |
| HPF on | -49.5 | **-78.0** | -80.7; 14.4 dB | -59 |
| NS level 1 | -56.9 | -76.2 | **-88.8**; 15.5 dB | **-71** |
| NS level 3 | -56.9 | -77.8 | -89.6; 14.7 dB | -71 |
| AGC on (target 10 dBFS) | -47.0 | -73.1 | -79.7; 14.6 dB | -61 |

- **HPF** (correction in §18.4: the 300 Hz design takes the 120 Hz line down by 16 dB; the 21-29 dB here compares separate takes and includes the hum's own variation) removes the 120 Hz hum by 21-29 dB in level (it sits inside the HPF's skirt) and barely touches the comb (2-3 dB at 209-478 Hz).
- **NS** lowers the comb and the floor together by about 11-13 dB, so the **comb keeps its prominence (about 15 dB)** against the floor; it also lowers the hum line by roughly 19-28 dB (the NS floor is 12 dB here plus its low-frequency behaviour), but the hum's own variability (8 dB) limits how precisely this can be stated. Levels 1 and 3 are again nearly identical in a noise-only room.
- **AGC** does not remove tonal noise (levels within the clip-to-clip variation, comb unchanged).
- **None of the upstream effects separates the stationary lines from the floor:** NS attenuates them with everything else, HPF only the lowest. This repeats, on a valid unit, the conclusion drawn earlier on the invalidated one (section 9).

**Sub-stream test (answers the open question of section 9).** The sub-stream frame rate was changed from **5 to 10 fps** at runtime (`raptorctl rvd set-fps 1 10`), a 60 s clip recorded, and the sub stream then **restored to 5 fps** (go2rtc delivered the sub stream again; `config set stream1 fps` was set back to 5, nothing saved to disk). Result: the 29.85 Hz comb is **unchanged** (mean prominence 16.6 dB against 16.2 and 13.6 dB for the raw clips; higher harmonics 388.1 and 179.2 Hz visible) and **no new lines appear on the 10.08 Hz or 5.04 Hz grids** (mean prominence 7 dB, the same as the unaffected baseline). **The comb is therefore not produced by the sub stream.** Together with its fundamental matching the main-stream frame rate (29.85 Hz against 29.92 fps measured) and, on the other unit, following the main frame rate when changed from 30 to 25 fps, the **main-stream/ISP frame clock is the best-supported source**; a change of the main frame rate on this unit (for example 30 to 25 fps, or `set-sensor-fps`) would confirm it.

**Side effect to note:** changing the sub-stream rate made the go2rtc `upstairs_sub` stream stall until the rate was restored; Frigate's detect input (the sub stream) may have been interrupted during the test.

## 14. Speech preservation on 192.168.0.74 (audiobook, 2026-12-09)
Audiobook playing near the camera (stimulus content not identical across clips; long-term band powers compared against the mean of two raw clips, clip-to-clip variation about 1-2 dB). Effects switched with `raptorctl` and **restored to off** afterwards (verified).

| Condition | 50-120 Hz | 120-250 | 250-500 | 0.5-2 kHz | 2-4 kHz | 4-8 kHz | quiet frames p10 (dB) | p90-p10 range |
|---|---|---|---|---|---|---|---|---|
| raw / raw2 | -0.7 | 0.0 | +0.4 | -0.7 | -1.9 | +0.3 | -45 / -45 | 15 / 16 dB |
| HPF on | **-17.7** | **-8.6** | -1.1 | -1.3 | -0.8 | -0.3 | -49 | 20 |
| NS level 1 | **-10.7** | -4.1 | -3.2 | +0.1 | +0.3 | **-5.1** | **-57** | 29 |
| NS level 3 | **-10.1** | -7.8 | -3.2 | +0.3 | -1.1 | +0.9 | **-58** | 29 |
| AGC on (target 10 dBFS, compression 0) | -2.6 | -1.5 | -1.2 | -0.8 | -1.2 | +1.2 | -47 | 17 |

**Reading.** The upstream **speech band (0.5-4 kHz) is preserved by all three effects** (within about 1.3 dB, the clip variation), so as a speech-isolation chain it does no harm to speech here: the NS deepens the pauses by 12-13 dB (p10 -45 to -57/-58 dB), which is its intended action. What it removes is **the low-frequency content below about 500 Hz and, at level 1, 5 dB at 4-8 kHz**: the same bands that carry non-speech ambience (section 12: music lost 9-17 dB there). So the damage is to **non-speech** content, consistent with the Mode 1/Mode 2 distinction of R1. Not examined: transients (claps, footsteps), pumping, intelligibility measures.

The clips of sections 11-14 were staged as FLAC with a manifest outside the repository (`field_corpus.md`); **they are AAC-decoded, not raw** (section 2 there), and their stimuli are not publishable.

## 15. Frame-rate tests on 192.168.0.74: the comb follows the sensor rate (2026-12-09)
Quiet room, 60 s per condition from go2rtc (`upstairs`, AAC 16 kHz), effects off. Rates changed at runtime with `raptorctl rvd` and **restored afterwards** (sensor override 0 = base 30 fps; main encoder 30 fps; measured main packet rate 30.12 fps after the restore; `rad` effects all off).

| Condition | Main stream measured | Comb lines (>14 dB over the floor) | Old 29.85 Hz comb, mean prominence |
|---|---|---|---|
| baseline (sensor 30, encoder 30) | 29.92 fps | 209.0, 238.8, 268.7, 298.5, 328.4, 358.2, 447.8, 477.6, 507.5 Hz (= 7..17 x 29.85) | 16.2 dB (13.6 in a second clip) |
| **encoder** rate 25 fps (`set-fps 0 25`), sensor still 30 | 25.05 fps | 209.0, 268.7, 298.6, 328.5, 388.2, 477.8, 507.6 Hz: **unchanged** | 15.5 dB |
| **sensor** rate 25 fps (`set-sensor-fps 25`), encoder 25 | 25.09 fps | **49.78, 74.67, 99.55, 174.22, 199.1, 224.0, 323.55, 348.43, 472.88 Hz = 2, 3, 4, 7, 8, 9, 13, 14, 19 x 24.89 Hz** | **9.7 dB** (nearly gone); best-fit fundamental 24.89 Hz |

- Changing only the **encoder** frame rate (and, earlier, only the **sub stream**) does **not** move the comb. Changing the **sensor** frame rate moves it to the new rate: **the comb is frame-synchronous noise from the sensor/ISP clock**, not from the encoder or a stream.
- The fundamental is 0.5 % below the nominal rate in both cases (29.85 against 30, 24.89 against 25), a constant ratio, i.e. the sensor's actual frame period is about 0.5 % longer than nominal; the stream's packet-timestamp rate (about 29.9 and 25.1 fps) lies between and cannot resolve it in a 15 s window.
- This also explains why the first unit's comb (30.02 Hz) differs from this one (29.85 Hz): each unit's sensor clock has its own small offset.
- **Design consequence:** the comb frequency is **known from the sensor rate** (a runtime value of the camera, read via `get-sensor-fps` here) times a **unit-specific correction**, and is stationary: a **tracked comb/notch filter seeded by the sensor rate and refined from the signal** is justified; a fixed-frequency filter is not (frequency differs per camera and per frame-rate setting). The filter must stay narrow (lines are at 120-510 Hz in the speech/ambience range). This feeds harness row 10 and architecture §4 item 1; the source is the camera's electronics, so a camera-side remedy (ISP/sensor settings) is also possible and out of this library's scope.
- **Side effects of the test:** the main stream changed rate for several minutes (Frigate recording at 25 fps, a brief interruption at each change); restored.

## 16. Lossless tap versus the AAC path (Noorio T110, quiet room, 2026-12-09)
**Method.** `[audio2] codec = l16` was enabled in the camera's `raptor.conf` (backed up first; backup md5 `23d422fb43110fb14bfca58428989e3a`), `rad` restarted, and **44 s of raw PCM** read with `ringdump audio2 -d -s -n 2200` over SSH (2200 frames of 320 samples, big-endian s16, converted to FLAC) **while the AAC stream was recorded through go2rtc** at the same time (42 s). The two recordings were aligned by cross-correlation (offset 56,512 samples, correlation 1.000, no residual lag; 38 s overlap). **Restored afterwards:** `/etc/raptor.conf` copied back (md5 identical to the backup), `rad` restarted, effects off, sensor 30 fps, main 30 fps (verified).

| Band (Hz) | lossless (dBFS) | AAC-decoded | level difference | AAC error (dBFS) | band SNR (dB) |
|---|---|---|---|---|---|
| 0-50 | -85.6 | -85.7 | -0.1 | -113.7 | 28.1 |
| 50-120 | -51.8 | -51.8 | 0.0 | -105.5 | 53.7 |
| 120-250 | -49.1 | -49.1 | 0.0 | -101.7 | 52.6 |
| 250-500 | -55.1 | -55.1 | 0.0 | -100.4 | 45.3 |
| 500-2000 | -57.2 | -57.2 | 0.0 | -94.1 | 36.9 |
| 2000-4000 | -64.1 | -64.2 | -0.1 | -91.3 | 27.2 |
| 4000-6000 | -59.8 | -59.9 | -0.1 | -88.2 | 28.4 |
| 6000-8000 | -69.0 | -69.2 | -0.2 | -89.8 | 20.9 |

Broadband SNR of the AAC path against the lossless one: **30.2 dB**. Line prominences are **identical** to 0.1 dB (60 Hz 13.4, 120 Hz 35.0, 208.95 Hz 13.3, 268.7 Hz 16.3, 328.4 Hz 16.9, 477.7 Hz 17.5 dB in both).

**Reading.** At the camera's AAC settings (128 kbit/s configured, 16 kHz mono) the AAC path **reproduces this noise faithfully**: band levels agree within 0.2 dB, the hum and comb lines are unchanged, and the coding error is 21-54 dB below the signal, worst above 6 kHz. So **the AAC-decoded clips of sections 11-15 are valid for the hum/comb/band-level conclusions drawn from them** (this removes the main doubt about them). For **DSP benchmarking** (the replay of `field_corpus.md`) the lossless clip is still preferable: at 21-30 dB SNR the coding error is comparable to what a noise suppressor changes in the 2-8 kHz floor. The lossless clip and the same-time AAC clip are stored in the corpus (`../libaudioProcess-neo-corpus/`, manifest updated, 21 clips); the tap procedure is in `field_corpus.md` §7a. **Side effect:** two `rad` restarts interrupted the audio stream for a few seconds each (clients may need to reconnect).

## 17. Scripted lossless take: speech, claps, footsteps (Noorio T110, 2026-12-09)
**Capture.** One continuous **250 s lossless take** (pre-encoder PCM from the `audio2` `l16` ring via `ringdump`, 16 kHz mono; camera effects off; the maintainer in the room following a script). The camera's `raptor.conf` was restored afterwards (md5 identical to the backup `23d422fb43110fb14bfca58428989e3a`, `rad` restarted, no `audio2` output). Stored in the local corpus as `take1_lossless_talk_clap_steps.flac` with the segment table in `manifest.json`; **not publishable** (the maintainer's speech in a home).

| Segment | Time (s) | rms (dBFS) |
|---|---|---|
| start claps | 3.5-8 (onsets 4.3, 4.7, 5.7, 7.0) | -17.1 |
| silence 1 (person present, still) | 10-33 | **-42.8** |
| speech at about 1 m | 36-73 | **-32.6** |
| silence 2 | 77-97 | -43.2 |
| claps | 98-134 (12 onsets at 99.1, 101.3, 104.2, 107.6, 110.9, 114.3, 117.8, 120.8, 123.9, 127.2, 129.8, 132.2) | -19.8 |
| footsteps, then quiet | 135-174 | -42.3 |
| speech at about 3 m | 178-221 | **-35.3** |
| silence 3 | 225-242 | -43.6 |
| end claps | 244-249 (onsets 244.8, 246.2, 247.8) | -13.5 |

**Findings.**
1. **The noise floor is the same with a person present:** -42.8 to -43.6 dBFS in every silent segment, equal to the empty-room baseline (-43.2). The hum/comb floor is therefore the stable background any processing has to be judged against.
2. **Speech sits 10-11 dB above the floor at 1 m (-32.6 dBFS) and 7.6 dB at 3 m (-35.3 dBFS):** a modest speech-to-floor ratio, so noise-suppressor behaviour on this camera has little margin; the distant speech is only about 8 dB over the 120 Hz-dominated floor.
3. **Claps saturate the front end:** every clap reaches full scale (peak 0.0 dBFS) with 42-686 clipped samples in the 100 ms after the onset (the end claps up to 686). Transients from a person at 1 m are **clipped before any DSP**, which limits what "transient preservation" can measure for strong events; weaker transients are needed (the first start clap at 4.3 s, peak -16.2 dBFS, did not clip).
4. **Footsteps barely register:** in 133-155 s the frame-level p99 is -34.8 dBFS against -38.6 dBFS in silence 1 (max -27.1 against -31.2 dBFS), only 3-4 dB above the silent tail; the low-band (30-300 Hz) p99 is -38.4 against -41.8 dBFS. The walking was too soft or too far to serve as a footstep test; a harder surface or closer path is needed.
5. **The script was followed:** the structure is unambiguous in the per-second levels (quiet at -43, speech at -31 to -38, claps as isolated bursts), so the segment table can drive per-segment replay metrics (`field_corpus.md` §7).

**Use.** This take is the first stimulus set for the **offline replay** of the oracle (`475278e`) and this branch: speech preservation and pause depth (segments speech near/far against silences), transient retention (claps; the clipped ones as a stress case), and the hum/comb floor (silences). The comparison itself is section 18.

## 18. Host replay of the take through the oracle and this branch (2026-12-09; report-only, nothing pre-registered)
**Status of the numbers: all VALID** (Noorio T110, lossless take of §17; AAC clips only as relative statistics, §16). Development data, not a sealed split.
This section changes no gate. It reads the results twice, because `product_requirements.md` R1 defines two modes: **Mode 1** (environment preservation: a
smaller change is better) and **Mode 2** (speech isolation: removing the background is the goal). The maintainer's note: "this branch was fine tuned on the old test harness, predating the product requirements". `product_requirements.md` R1 records that the
older evaluation rewarded removing environmental sound (its status column); the rows below show what a design tuned that way does when read against R1. No row says which mode a
build should serve.

**Method.** `scripts/field_replay_driver.c` loads either library (`dlopen`) and runs one continuous stream in 160-sample ticks, serially, as the vendor `libimp`
record thread does: `ns_process(ns, in, 1, out)` with float int16-range samples (clamped by the driver), `hpf_process`, `agc_process` with
`set_config(h, 0, 255, 2, 16000, {target 10 dBFS, gain 0, limiter on})`, mic level 127, echo 0 (the camera's `rad` defaults, `caller_side_reverse_engineering.md`).
`scripts/field_replay_report.py` slices by the manifest's segments and computes the metrics; `scripts/field_replay_xval.py` is the check against the camera's own clips.
Builds: oracle `475278e` and this branch (`73c35cd`), `scripts/build_host_libs.sh` (stubs for `WebRtc_GetCPUInfo`, `aec_rdft_init_sse2`, `WebRtcAec_InitAec_SSE2`).
`results.json` and `xval.json` are in `../libaudioProcess-neo-corpus/replay/` (outside git); processed audio is not kept, the scripts regenerate it (commands in the docstring of `field_replay_report.py`). Matrix: NS off/0-3 x HPF x AGC plus the two other orders, 23 configurations per clip and library.
- **Chain order.** The task order is NS, HPF, AGC (order 0, the primary matrix). Two others were run for NS 1 + HPF + AGC: the vendor order of `design_and_interface.md` §2
  (NS, AGC, HPF, order 1) and the order of R3/D3 and of the gate's chain rows (HPF, NS, AGC, order 2). The three agree within 2.1 dB in every segment-level
  change (the largest spread is the oracle's AGC state on footsteps and on the 3 m p10), so these metrics do not separate the orders.
- **Delay.** NS adds 96 samples in **both** libraries (measured by cross-correlation); removed before slicing whenever NS is on. HPF and AGC add none.
  A pass-through run is bit-identical to the input; both HPFs treat a 120 Hz sine in noise identically (13.7 dB on that test signal; the line itself falls 16.1 dB in §18.4, the 16.0 dB of a 2nd-order Butterworth at 300 Hz).
- **Conventions and validation.** dBFS is mean square over 32768^2 (a full-scale sine is -3 dBFS). Segment rms reproduces the manifest (-42.8, -32.6, -43.2, -19.8, -35.3, -43.6, -13.5).
  **Band powers here are 3.0 dB above the band table of §16** (every band, +2.7 to +3.1; a PSD scaling difference; mine sum to the rms), so compare deltas, not absolute
  band levels, across the two sections. Line prominence is the peak within +-0.5 Hz over the median of the flanks 4-14 Hz away, on the whole-segment Hann periodogram: it reproduces
  §16 (120 Hz 36.2 against 35.0 dB; comb lines 13.5-17.5 against 13.3-17.5 dB; 60 Hz 16.8 against 13.4 dB, not close) but **grows with segment length**, so compare conditions only within one
  segment. The comb figure is the mean over lines 7..17 x 29.85 Hz; the 120 Hz mains line and the 4th comb harmonic (119.4 Hz) cannot be separated and are reported as the one 120 Hz line.
  Frames are 20 ms; "active retention" is the 300-3400 Hz power of the input's loudest quarter of frames, output over input.
- **Check against the camera's own clips** (the camera ran the oracle; different takes, statistics only; `xval.json`). HPF: replay band changes 50-120 / 120-250 / 250-500 Hz of
  -18.8 / -10.3 / -2.2 dB against the camera's -18.7 / -10.2 / -2.2 (quiet room). AGC: -2.3 dB in every band, both. NS level 1: -12.0 to -12.2 dB, camera -12.3 to -12.6.
  So the replay configuration of the oracle matches what the camera does for HPF, AGC and NS 1. **It does not for NS 3** (open point, below).

**Inputs.** Input levels per segment (dBFS frame p10 / p50 / p90): silences -45.8 / -43.6 / -41.4 (mean of three); speech 1 m -44.1 / -36.5 / -28.5; speech 3 m -44.9 / -41.0 / -30.9.

### 18.1 Silences (mean of silence 1-3, change against the input, dB; HPF and AGC off)
| NS | lib | rms | 50-120 | 120-250 | 250-500 | 0.5-2k | 2-4k | 4-8k | 120 Hz line level / prominence | comb level / prominence | p10 | p50 | p90 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | oracle | -6.0 | -6.0 | -6.0 | -6.0 | -5.9 | -5.9 | -5.8 | -6.0 / -0.1 | -6.0 / -0.0 | -6.0 | -6.0 | -6.0 |
| 0 | branch | -6.8 | -6.8 | -6.8 | -6.8 | -6.7 | -6.7 | -6.5 | -6.8 / -0.0 | -6.8 / -0.0 | -6.8 | -6.8 | -6.8 |
| 1 | oracle | -11.4 | -11.6 | -11.7 | -11.6 | -11.2 | -11.1 | -10.8 | -12.2 / -0.7 | -12.1 / +0.0 | -12.2 | -12.1 | -11.3 |
| 1 | branch | -12.7 | -12.9 | -12.8 | -12.8 | -12.4 | -12.2 | -11.7 | -12.9 / -0.1 | -12.8 / -0.0 | -12.9 | -12.9 | -12.8 |
| 2 | oracle | -16.7 | -16.8 | -17.1 | -17.2 | -16.4 | -16.3 | -15.9 | -18.1 / -1.2 | -17.9 / -0.1 | -18.3 | -18.0 | -16.3 |
| 2 | branch | -18.2 | -18.8 | -18.7 | -18.8 | -17.5 | -17.0 | -16.2 | -18.9 / -0.2 | -18.8 / -0.1 | -18.9 | -18.9 | -18.7 |
| 3 | oracle | -19.9 | -20.2 | -20.5 | -20.6 | -19.4 | -19.3 | -18.7 | -21.4 / -1.2 | -21.2 / -0.1 | -21.6 | -21.3 | -19.8 |
| 3 | branch | -22.0 | -23.2 | -23.1 | -23.1 | -20.9 | -20.3 | -19.3 | -23.3 / -0.2 | -23.2 / -0.0 | -23.3 | -23.3 | -23.1 |

Input: 120 Hz line -48.6 dBFS, prominence 31.2 dB; comb level -70.2 dBFS, prominence 12.0 dB; band levels in the §16 convention plus 3 dB.
- **Mode 2 reading.** The NS removes the floor by 6 (level 0) to 20-22 dB (level 3), almost flat across frequency; the branch goes 0.8-2.1 dB deeper than the oracle at every level.
- **Mode 1 reading.** **No NS level separates the artefact from the floor:** the 120 Hz line and the comb fall exactly as much as the floor, so their **prominence is unchanged** (within 1.2 dB), as
  §13 found on the camera. Level 0 is not a bypass (6 dB). The attenuation is nearly flat across bands (within 1.2 dB at level 1 in both libraries).
- **Pause depth** (frame p10 on the silence) equals that attenuation: -45.8 dBFS in the input, about -58 at level 1 and about -67 at level 3.

### 18.2 Speech at 1 m and 3 m (change against the input, dB; HPF and AGC off)
| segment | NS | lib | rms | p10 | p50 | p90 | active 300-3400 | 50-120 | 120-250 | 0.5-2k | 2-4k | 4-8k | 120 Hz prom. | comb prom. |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 m | 1 | oracle | -1.0 | -12.2 | -3.9 | -0.4 | +0.0 | -3.2 | -1.4 | +0.0 | -0.1 | -0.4 | -4.9 | -1.5 |
| 1 m | 1 | branch | -2.2 | -12.8 | -6.1 | -1.8 | -0.5 | -6.9 | -3.4 | -0.5 | -0.5 | -0.7 | -3.5 | -2.0 |
| 1 m | 3 | oracle | -1.5 | -21.4 | -6.0 | -0.8 | -0.1 | -4.7 | -2.1 | -0.1 | -0.3 | -0.7 | -7.9 | -2.3 |
| 1 m | 3 | branch | -2.4 | -23.1 | -8.0 | -1.9 | -0.6 | -8.2 | -4.0 | -0.5 | -0.5 | -0.7 | -7.3 | -2.9 |
| 3 m | 1 | oracle | -1.2 | -12.2 | -10.4 | -0.5 | -0.0 | -6.1 | -2.7 | -0.1 | -0.3 | -0.3 | -4.2 | -2.0 |
| 3 m | 1 | branch | -2.3 | -12.8 | -12.3 | -1.7 | -0.7 | -11.2 | -6.1 | -0.6 | -0.9 | -0.5 | -2.4 | -2.1 |
| 3 m | 3 | oracle | -1.7 | -21.5 | -17.1 | -0.8 | -0.2 | -9.1 | -3.9 | -0.3 | -0.6 | -0.5 | -7.8 | -2.8 |
| 3 m | 3 | branch | -2.5 | -23.2 | -22.0 | -1.8 | -0.7 | -15.7 | -7.2 | -0.7 | -1.0 | -0.5 | -8.5 | -2.9 |

(Levels 0 and 2 lie between; full set in `results.json`.)
- **Mode 2 reading.** The speech band is retained to within 0.2 dB (oracle) and 0.7 dB (branch) on the active frames, while the **pauses inside speech** drop by the same amount as a silence
  (-12 dB at level 1, -21 to -23 dB at level 3). At 3 m the input's median frame (-41.0 dBFS) is only 2.6 dB above the silence median (-43.6), so the median frame is mostly at pause level and its **drop of 10-12 dB at level 1 and 17-22 dB at level 3** shows floor removal; it does not show speech loss. How much quiet speech is lost between the pause level and the loudest quarter is not measured by these statistics (the active-frame figure covers only the loudest quarter).
- **Mode 1 reading.** Below 250 Hz speech and ambient lose more: the branch takes **3.4 / 6.1 dB at 120-250 Hz and 6.9 / 11.2 dB at 50-120 Hz (1 m / 3 m, level 1)** against the oracle's 1.4 / 2.7 and 3.2 / 6.1.
  In every row of this table the branch is 0.6 to 6.6 dB deeper than the oracle in rms, p10, p50, 50-120 Hz and 120-250 Hz.

### 18.3 Claps (HPF and AGC off unless stated)
The input claps clip before any DSP (649 / 2769 / 1975 samples at full scale in the three clap segments), so only the unclipped clap at 4.3 s (peak -16.2 dBFS) measures
retention; the others measure that nothing makes it worse. Retention is the energy of -10..+100 ms around the onset, output over input.
| processing | lib | 4.3 s clap (unclipped), retention | median retention, 12 claps | median retention, 3 end claps |
|---|---|---|---|---|
| NS 1 | oracle / branch | -2.0 / -1.6 dB | -0.1 / -0.0 dB | -0.1 / -0.0 dB |
| NS 3 | oracle / branch | -3.1 / -1.9 dB | -0.2 / -0.0 dB | -0.1 / -0.0 dB |
| HPF only | both (identical) | -3.9 dB | -0.3 dB | -0.4 dB |
| AGC only | oracle / branch | -0.1 / -1.3 dB | **-9.9 / -7.3 dB** | **-10.0 / -7.6 dB** |

- NS never produced a sample beyond the int16 range before the clamp (0 in every run). **After NS fewer samples sit exactly at full scale** (12 claps, level 1: oracle 959, branch 1380 of 2769; flat tops are reshaped), so that count is not a clip measure.
  The branch keeps about 1.4 times as many full-scale samples as the oracle.
- **AGC lowers a clap by 10 dB in the oracle (peak -9.6 to -10.0 dBFS: it holds the 10 dBFS target) and by 7-8 dB in the branch (peak -2.7 dBFS)**; the weak clap is untouched by the oracle (-0.1 dB) and cut 1.3 dB by the branch. The driver passes mode 2, as `libimp` does, so this is not item 24's "mode ignored": the branch AGC is a different design (a peak-envelope follower, `src/agc.c`) and behaves differently on transients and after them: **§4.6 item 28**.

### 18.4 HPF, AGC and their combinations (change against the input, dB; mean over the three silences, speech 1 m and 3 m, footsteps)
| config | lib | segment | rms | p10 | p50 | p90 | 50-120 | 120-250 | 250-500 | 120 Hz line level |
|---|---|---|---|---|---|---|---|---|---|---|
| HPF only | both (bit-identical) | silences | -5.6 | -4.4 | -5.5 | -6.4 | -18.0 | -11.6 | -2.2 | -16.1 |
| HPF only | both | speech 1 m | -3.0 | -5.2 | -5.0 | -2.9 | -18.6 | -9.0 | -1.7 | -16.1 |
| HPF only | both | footsteps | -5.2 | -4.1 | -5.0 | -5.7 | -18.4 | -11.3 | -2.1 | -16.1 |
| AGC only | oracle | silences / speech 1 m / speech 3 m / footsteps (rms) | -4.7 / -0.9 / -4.6 / **-9.1** | | | | | | | |
| AGC only | branch | silences / speech 1 m / speech 3 m / footsteps (rms) | -2.0 / -0.1 / -0.1 / -1.1 | | | | | | | |
| NS 1 + HPF + AGC (order 0) | oracle | silences | -20.5 | -20.5 | -21.3 | -21.4 | -33.4 | -26.9 | -17.6 | -32.2 |
| NS 1 + HPF + AGC (order 0) | branch | silences | -20.2 | -19.8 | -20.8 | -21.4 | -33.3 | -26.7 | -17.4 | -31.4 |
| NS 1 + HPF + AGC (order 0) | oracle | speech 1 m | -3.3 | -19.0 | -8.4 | -2.9 | -22.0 | -9.9 | -3.5 | -22.0 |
| NS 1 + HPF + AGC (order 0) | branch | speech 1 m | -4.1 | -20.0 | -10.5 | -3.7 | -26.0 | -11.9 | -4.8 | -26.2 |

- **HPF** (identical in both libraries, as §4.5 of the architecture record says): the fixed 300 Hz design removes 18 dB at 50-120 Hz, 9-12 dB at 120-250 Hz and 2 dB at 250-500 Hz, the 120 Hz line by 16 dB, and leaves the line's **prominence** unchanged (it removes floor and line together). It does not remove the comb (209-478 Hz, only 2-10 dB).
  **Mode 1 reading: the band that carries vehicles and footsteps is what it removes** (§4.6 item 26; R3 asks for a hum HPF, not this one).
- **AGC, Mode 1 reading.** The oracle is the less transparent of the two here: after loud events it takes the quiet ambience down (footsteps -9.1 dB, below), the branch stays within about 1 dB of the input outside the claps themselves. Both pull a loud clap down (oracle to the 10 dBFS target, branch less), so neither preserves transient peaks with AGC on (an R1 cue with no gated row). The oracle is the reference for what ships, not the target: the measure is R1/D5 (item 28).
- **AGC** is history-dependent in the oracle: after the claps it takes the **footsteps segment down by 9.1 dB** and the 3 m speech by 4.6 dB, where the branch moves 1.1 and 0.1 dB. In the quiet room the oracle's replay equals the camera's own AGC clip to 0.1 dB (-2.3 dB).
- **Order.** The three orders agree within 2.1 dB in every row; the spread is the oracle's AGC state on the footsteps (rms -20.9, -22.0, -19.9 dB for orders 0, 1, 2 against -17.4 in all three for the branch) and on the 3 m p10 (-21.7, -22.9, -20.8 dB).

### 18.5 Footsteps and the AAC clips
- **Footsteps** (135-174 s) stay at the floor: input p10 / p50 / p90 -45.5 / -43.4 / -40.8, i.e. as in §17 finding 4, **no usable footstep stimulus** in this take; the NS removes them with the floor (-8.8 dB rms oracle, -9.7 branch at level 1; the bands below 250 Hz lose 7-12 dB).
- **lossless_quiet_a (44 s)** repeats the silences: NS 1 -12.0 dB (oracle) and -12.7 dB (branch); NS 3 -20.1 and -22.1 dB; 120 Hz prominence change 0.0 to -0.6 dB; comb prominence unchanged.
- **AAC-decoded `q_*`, `mus_*`, `sp_*`** (relative statistics only; copyrighted content stays local): NS 1 on the music clip lowers 50-250 Hz by 9.3-9.4 dB (oracle replay) against 8.8-9.4 dB on the camera's own `mus_ns1` clip.

### 18.6 Open points
1. **RESOLVED 2026-12-09 (gate §3p): not reproduced; the camera `ns_level` k is policy k.** (Original text:) **NS level 3 on the camera does not equal policy 3 in a quiet room.** The camera's `q_ns3` is down 12.4 dB, the same as `q_ns1` (12.4), while the replay at policy 3 gives -21 dB (policy 2 -17 dB, policy 1 -12 dB); on the music clip the camera's level 3 is deeper than its level 1 (like the replay). The mapping from the camera's `ns_level` to the library's policy (`rad`, `libimp`) is not known here. **To check on the camera or in the `rad` source** before comparing "level 3" anywhere.
2. **The take has one noise floor, one room and one speaker**; the speech-to-floor ratio is 8-11 dB. Results on other floors need other recordings (wind, a louder footstep path: R4/D10 gaps, `field_corpus.md`).
3. **Environment preservation has no gated row** (R6 gap, `product_requirements.md`). These tables are the first measurements that show what such a row would see (low-band loss, the weak clap, the 3 m median); no threshold is proposed here.
4. **Defects found by the replay: (a) the branch NS never suppresses after a stream that starts with digital silence** (§4.6 item 27; the same test on the AGC shows no effect in either library), **(b) the branch AGC differs from the oracle on transients and afterwards** (§4.6 item 28; a difference judged against the requirements, not a defect to align). `sp_raw2.flac` starts with 448 zero samples; the AAC-decoded clips have such a lead-in from the decoder, the lossless take does not. The cross-check strips it; the untrimmed row is in `xval.json`.


## 19. Row 0 of the requirement rows E1-E7 (2026-12-09; report-only, development data, rule: `quality_gate_proposal.md` §3k)
**What this is.** The first run of the §3k rows on the lossless take (Noorio T110, §17), by `scripts/field_replay_report.py` (new in this run: flank level in `line()`, the line-excluded band powers `bands_noline`, `recovery_metrics()`). Builds: this repository at `a2712ab` (the baseline of this phase) and the same code built as OpenIMP builds it (`../openimp/tests/audio/fx_shim.c`): **all cells are identical (0 differing)**, so the OpenIMP-hosted code scores as this library. The previous results (§18) are kept as `results_section18.json` next to `results.json` (outside git). All values are changes against the unprocessed input in dB, mean over the three silences unless noted; HPF and AGC off unless named; policies, not "levels" (§18.6 item 1). One camera, one room, weak footsteps (§17 item 4): E4 on footsteps is labelled weak stimulus.

| Setting | E1 line level / flank (60 Hz) | (120 Hz) | (180 Hz) | E2 comb level / flank | E3 floor rms / p10 | E7 speech 1 m / 3 m (active retention) |
|---|---|---|---|---|---|---|
| NS policy 0 | -6.8 / -6.8 | -6.8 / -6.8 | -6.8 / -6.8 | -6.8 / -6.8 | -6.8 / -6.8 | -0.4 / -0.6 |
| NS policy 1 | -12.8 / -12.4 | -12.9 / -12.8 | -12.8 / -12.8 | -12.8 / -12.9 | -12.7 / -12.9 | -0.5 / -0.7 |
| NS policy 2 | -18.5 / -17.0 | -18.9 / -18.7 | -18.7 / -18.5 | -18.8 / -18.8 | -18.2 / -18.9 | -0.6 / -0.7 |
| NS policy 3 | -23.0 / -21.5 | -23.3 / -23.1 | -23.1 / -23.0 | -23.2 / -23.2 | -22.0 / -23.3 | -0.6 / -0.7 |
| HPF only | -27.9 / -26.9 | -16.1 / -16.0 | -9.4 / -9.4 | -2.6 / -2.6 | -5.6 / -4.4 | -0.4 / -0.5 |
| AGC only | -2.0 / -1.8 | -2.0 / -1.9 | -2.1 / -2.0 | -2.0 / -1.9 | -2.0 / -2.2 | -0.0 / -0.1 |
| NS 1 + HPF + AGC | -36.2 / -29.4 | -31.4 / -31.2 | -24.7 / -24.6 | -17.8 / -17.8 | -20.2 / -19.8 | -1.0 / -1.3 |

| Setting | E4 no-line bands 50-120 / 120-250 / 250-500 Hz: silences | footsteps (weak) | speech 1 m | E5 claps (12): retention / peak / clipped samples out (input 2 769) |
|---|---|---|---|---|
| NS policy 1 | -12.9 / -12.8 / -12.8 | -7.7 / -11.4 / -12.4 | -6.8 / -3.3 / -2.9 | -0.0 / +0.0 / 1 380 |
| NS policy 3 | -23.2 / -23.0 / -23.1 | -9.4 / -17.1 / -20.6 | -8.1 / -3.9 / -3.3 | -0.0 / +0.0 / 1 374 |
| HPF only | -19.1 / -9.9 / -2.2 | -19.1 / -10.1 / -2.1 | -19.0 / -8.9 / -1.7 | -0.3 / +0.0 / 1 428 |
| AGC only | -2.0 / -2.0 / -2.0 | -0.9 / -1.0 / -1.2 | -0.1 / -0.1 / -0.1 | -7.2 / -2.7 / 0 |

**Readings, in requirement terms.**
1. **No setting separates hum from the floor (R1 Mode 1, R3).** At every NS policy the 60/120/180 Hz lines and the comb fall by the same amount as the flanks beside them (differences 0.0-1.5 dB) and as the floor; so the lines' prominence is unchanged (§18) and a hum stage ahead of the estimator has a clear target: line level down while the flank level stays. HPF does remove the 60 Hz line (-27.9 dB) but takes the flank with it (-26.9), and 120 Hz and the comb 16 and 3 dB: a high pass is not a hum remover for this camera's lines at 120 Hz and above.
2. **NS takes the low band out of speech more than the mid band** (policy 1, speech 1 m: 50-120 Hz -6.8 dB against -2.9 dB at 250-500 Hz) and, on the weak footsteps, takes the low band less than the mid band (-7.7 against -12.4). In silence it is flat across bands (-12.8). This is what an attenuation-tuned noise estimator does to a sparse low-frequency source; its effect on real vehicles is untested (R4 gap).
3. **Claps are untouched by NS** (retention 0.0 dB, peak +0.0) and **cut by AGC 7.2 dB** (peak -2.7 dB, clipping gone): AGC is the setting that changes the event, not NS.
4. **Speech retention is within 0.6 dB for any single NS policy and 1.0 / 1.3 dB for the three-stage chain.**
5. **E6 (ambience recovery) as defined does not measure recovery here.** The output offset is not stable inside the reference window for NS policies 2 and 3 (never within 1 dB of the 24-33 s reference over the stretch) and settles at 22 s for policy 1 (the noise estimate keeps adapting through the 23 s of `silence_1`); the stretch after the speech settles at once (0.0-1.0 s) for policy 0, 1, HPF and AGC. So the row mixes the NS floor adaptation with the response to events; **it needs a redefinition (a written amendment to §3k, before any gate use)** that references a window after a stable estimate, or reports the adaptation separately.

**Self-checks.** The shim and this library agree in every cell (0 differing of 49 signals x all segments for the compared fields). The unprocessed input as candidate gives zero change by construction (the input row). `results_section18.json` is the previous run.
