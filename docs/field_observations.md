# Field observations: noise in recordings from the maintainer's cameras (legacy chain active)

**Owner of:** measurements taken from real camera recordings, their method, caveats and the hypotheses they support. Written 2026-12-09. **These are residual-noise
observations after the legacy `libaudioProcess` (WebRTC-based) chain**, which the maintainer states was already filtering; they are not raw self-noise. The analyst cannot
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
