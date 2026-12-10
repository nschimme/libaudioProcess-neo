# Open-source projects and datasets that could help

**Owner of:** the list of external resources considered for algorithms, evaluation data and tools, with the evidence level for each. Written 2026-12-09.
Tags: **[checked]** confirmed by a web search on 2026-12-09 (source linked); **[memory]** from the author's general knowledge, **not verified**, check the licence and the
current state before using. Nothing here has been downloaded or evaluated. Licences matter twice: for what may ship in the image, and for what may be used to train or score
(`product_requirements.md` D2, S7).

## 1. Algorithms and reference implementations (to learn from, benchmark against or wrap)
| Resource | What it offers | Fit | Evidence |
|---|---|---|---|
| WebRTC audio processing (AEC3, NS, AGC2) | The modern open echo canceller and suppressors; BSD | Reference for AEC quality at 32/48 kHz and delay handling; the oracle is the *old* WebRTC | [memory] |
| SpeexDSP (AEC/MDF, preprocess, resampler) | Small embedded-oriented DSP; BSD | Footprint and heuristic baseline for the lite end | [memory] |
| RNNoise (Xiph) | Tiny GRU noise suppressor; BSD | The earlier spike (+0.27 D1 at 11x cycles); GRU is not in the NN stack's op set | [memory] |
| DeepFilterNet, NSNet2 (Microsoft DNS baseline), DTLN / DTLN-aec | Neural NS and AEC, ONNX-friendly variants exist | Candidates for the opt-in ML estimator; check size, op set, licence | [memory] |
| Silero VAD, libfvad (WebRTC VAD) | Small voice-activity detectors | Scene-feature "speech presence" baselines | [memory] |
| YAMNet / AudioSet classifiers, PANNs | General sound-event classifiers (521 classes for YAMNet) | Event lane candidates; Frigate uses YAMNet for audio events [memory] | [memory] |
| Wake-word projects (openWakeWord, microWakeWord) | Small keyword models | Event lane; model licences vary | [memory] |
| **BirdNET** (Cornell) | Bird-species classifier. Code MIT, **models CC BY-NC-SA 4.0** per the project's PyPI and README listings; one Finnish model page says MIT, so **read the upstream LICENSE**. V2.4 FP32 TFLite is about **36.4 MB** (no INT8 size found) | Non-commercial: add-on only (decision D2). **36 MB FP32 does not fit the 13.5-17.5 MB free on a T41 camera**; a quantised or smaller variant, or a bigger-RAM SoC, is a precondition | [checked: [BirdNET-Analyzer models page](https://birdnet-team.github.io/BirdNET-Analyzer/models.html), [PyPI](https://pypi.org/project/birdnet-analyzer/), [README](https://raw.githubusercontent.com/birdnet-team/BirdNET-Analyzer/main/README.md), [Finnish model licence note](https://info.laji.fi/?p=2364)] |
| **Perch 2.0** (Google DeepMind) | Bioacoustics foundation model based on EfficientNet-B3; state of the art on BirdSet and BEANS per its paper. Code (chirp) Apache-2.0 on a mirror; **weight licence not confirmed** | Alternative to BirdNET; check weight licence and size | [checked, licence open: [Google blog](https://blog.google/technology/google-deepmind/perch-ai-model/), [HF mirror](https://huggingface.co/tphakala/Perch-v2-Models), [arXiv 2508.04665](https://arxiv.org/pdf/2508.04665v2)] |
| BirdNET-Pi and similar community builds | Existing users running bird classification on small boards | Evidence of demand; their experience of noise reduction hurting detection is worth collecting | [memory] |
| Frigate (audio events), go2rtc, OpenIPC | Open camera stacks with audio handling | How other stacks tap and use audio | [memory] |

## 2. Datasets
| Resource | Use for | Licence / note | Evidence |
|---|---|---|---|
| **RWTH Aachen Wind Noise Database** | Wind noise (R4): indoor-booth and outdoor recordings, 16 kHz wav, with a wind-noise model in MATLAB | Distributed with MIT licence files | [checked: [RWTH page](https://www.iks.rwth-aachen.de/forschung/tools-downloads/databases/wind-noise-database/)] |
| TUM Wind Noise Dataset (Zenodo, 2022) | Wind noise, artificial and phone-recorded samples | Open access; **licence text not confirmed** | [checked, licence open: [Zenodo 6687982](https://zenodo.org/records/6687982)] |
| AudioSet "Wind noise (microphone)" class | Real wind-on-microphone examples (6,172 unbalanced train clips) | YouTube-derived; terms differ from a licensed dataset | [checked: [AudioSet class](https://research.google.com/audioset/dataset/wind_noise_microphone.html)] |
| Low-complexity neural wind noise work | Method reference for small wind-noise models | Paper | [checked: [arXiv 2507.01821](https://arxiv.org/pdf/2507.01821)] |
| EARS | Clean-speech side for mixing (already used in H6) | CC BY-NC 4.0 (non-commercial: fine for evaluation, not for shipping a trained model) | [checked via the same search] |
| FSD50K / Freesound (hum, buzz, wind, alarms), MUSAN, ESC-50, UrbanSound8K, DCASE tasks (MIMII for machine hum) | Camera-adjacent noises and event classes; labelled events for the preservation rows | Mixed CC licences, several non-commercial | [memory] |
| BirdSet, Xeno-canto, BirdVox, BEANS | Labelled bird audio for classifier evaluation | Licences vary per recording; BirdSet card not retrieved | [memory] (BirdSet named by the Perch paper, [checked]) |
| Room impulse responses (OpenSLR RIRS_NOISES, others) | Simulating echo paths and enclosures | [memory] | [memory] |

**No dataset found with camera self-noise (Wi-Fi bursts, board hum) or camera thumps.** That corpus (R4) has to be recorded (wind is in scope, D10, and has public sources above); sources above can supply the wind and event parts.

## 3. Tools for building and scoring corpora
| Tool | Use | Evidence |
|---|---|---|
| Zimtohrli, ViSQOL, DNSMOS, AECMOS | Already in the gate | in repo |
| **Scaper** (soundscape synthesis with labelled events), audiomentations, pyroomacoustics | Build labelled mixes: speech + events + wind + self-noise at controlled SNRs; simulate rooms | [memory] |
| torchmetrics (SI-SDR and others), pyloudnorm, NISQA | Extra report-only metrics; loudness normalisation | [memory] |
| Microsoft DNS Challenge data-synthesis scripts | Mixing recipes already referenced by H1/H2 | [memory] |

## 3b. Vendor documentation archive
| Resource | What it offers | Evidence |
|---|---|---|
| `../ingenic-docs/text/` (Ingenic Documentation Archive, Markdown mirror of vendor PDFs; per-chip `INDEX.md`, `<!-- page N -->` anchors, prefer `.min.md`) | Datasheets, programming manuals, SDK API references for T10-T41, A1, C100; the source for `related_raptor_hal_nn_api.md` §6 | [checked: local archive, read 2026-12-10] |

## 4. What this suggests
- **Wind (R4):** start from the RWTH database (licence clear) mixed with EARS/LibriSpeech-style clean speech at set SNRs, then add TUM if its licence allows.
- **Event preservation (S12):** build labelled mixes with Scaper from FSD50K/ESC-50 alarm and glass-break classes; keep them out of the NS tuning sets.
- **Classifier add-ons (D2):** BirdNET's size and licence make it a **user-installed add-on on larger-RAM boards**; Perch and YAMNet-class models are the candidates for something that could be a default add-on.
- **Next steps:** verify the unverified licences (TUM, Perch weights, FSD50K subsets, BirdSet) before any of them enters a gate or an image; fetch the BirdSet card; look for a quantised BirdNET.
