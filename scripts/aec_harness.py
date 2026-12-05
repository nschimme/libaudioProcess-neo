#!/usr/bin/env python3
"""AEC evaluation harness, built to docs/quality_gate_proposal.md section 3h ("AEC development rule").

usage: aec_harness.py --libs ORACLE.so CAND.so --out DIR [--speakers FA,MK] [--cells GLOB,...]
                      [--instances 8] [--jobs N] [--refs DIR | --zip harte2015tcd.zip] [--keep] [--round2 [--models DIR]]

Speech: clean TCD-VoIP reference sentences (R_*_FA.wav / R_*_MK.wav, 48 kHz). The sealed test speakers
(FG, ML) are refused unless --test-half is given (the development rule says not to). Files are filtered
by speaker from the file name before any audio is read.
Outputs in DIR: instances.csv (one row per instance and build), summary.txt (per-cell table and the A1-A8
verdicts), extra.csv (path-change, divergence and silent-far-end streams).
Needs numpy, scipy, soundfile, zimtohrli (use the faac-benchmark venv) and gcc (builds aec_driver.c).
--round2 applies the section 3i amendment (AEC round 2): loopback floor (pink -55 dBFS) in the far signal of the grid and path-change
streams, pink -45 dBFS microphone noise in the noisy run, no-echo loopback streams (A11), low-level echo streams (A12) and report-only
AECMOS (16 kHz model; needs onnxruntime and --models DIR holding aecmos.py and the onnx file). Without --round2 the output is byte-identical
to the frozen section 3h harness.
"""
import argparse, csv, fnmatch, glob, hashlib, io, math, os, re, shutil, subprocess, sys, time, zipfile
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from scipy import signal as sps

BASE_SEED = 20261203
SEED_OFFSET = 0   # --seed-offset: added to every per-instance seed (not to the bootstrap seed)
SEALED = {"FG", "ML"}
DEV = ("FA", "MK")
SEG = {"A": (0, 8), "B": (8, 14), "C": (14, 19), "D": (19, 23), "E": (23, 29)}   # seconds
TOTAL_S = 29
LEVEL_DB = -25.0            # active-speech level of the far speech (the loudspeaker reference), dBFS
COUPLING_DB = -6.0          # grid: active level of the echo re the far active level (amendment 1); near = echo level - echo_db
NEAR_LEVEL_DB = -31.0       # near level for the silent-far-end streams only, dBFS
D_SKIP = 0.5                # seconds skipped at the start of segment D (echo tail of C still in the mic: d + 0.3 s <= 0.48 s)
C_FACTOR = 12.0             # soft clip c = 12 x far RMS
RT60 = 0.150
TAIL_REL_DB = -10.0         # energy of the exponential tail relative to the direct tap (spec silent)
ERLE_FLOOR = 1.0           # output energy floor in ERLE, LSB^2 per sample (spec silent)
NOISE_DBFS = -65.0
ROUND2 = False              # --round2: section 3i amendment (set in every worker by set_globals)
R2_FLOOR_DB = -55.0         # 3i item 1: pink loopback floor in the far signal, dBFS RMS
R2_MICNOISE_DB = -45.0      # 3i item 2: pink microphone noise of the noisy run, dBFS RMS
R2_LOW_LEVEL_DB = -45.0     # 3i item 4: far active level of the low-level echo streams
R2_NOECHO_LEVELS = {"pink": -55.0, "speech": -45.0, "music": -40.0}   # 3i item 3 (pink and music: RMS / active level as noted in the code)
R2_MODELS = "/home/nschimme/.cache/libaudioprocess-holdout/models"
R2_MODEL16 = "Run_1663915512_Stage_0.onnx"
D_CHANGE = 1.2              # segment E: d changed by +20 %
GRID = [(16000, d) for d in (20, 60, 100)] + [(8000, d) for d in (20, 60, 100, 180)]
ECHO_DB = (0, 6)
HERE = os.path.dirname(os.path.abspath(__file__))
DRIVER_C = os.path.join(HERE, "aec_driver.c")


# ----------------------------------------------------------------------------- speech source
def list_refs(speakers, refs_dir=None, zip_path=None):
    """Return [(name, loader)] for the clean reference sentences of the given speakers only."""
    out = []
    pat = re.compile(r"R_\d+_[A-Z]+_([A-Z]{2})\.wav$")
    if refs_dir:
        for p in sorted(glob.glob(os.path.join(refs_dir, "R_*.wav"))):
            m = pat.search(p)
            if m and m.group(1) in speakers:           # speaker filter happens before any read
                out.append((os.path.basename(p), ("file", p)))
    else:
        with zipfile.ZipFile(zip_path) as zf:
            for nm in sorted(zf.namelist()):
                m = pat.search(nm)
                if m and "/ref/" in nm and m.group(1) in speakers:
                    out.append((os.path.basename(nm), ("zip", nm)))
    return out


_POOL = {}


def load_pool(spk, fs, refs_dir, zip_path):
    """Utterances of one speaker (each reference file has two), silence-trimmed, resampled to fs, files de-duplicated by content."""
    key = (spk, fs, refs_dir, zip_path)
    if key in _POOL:
        return _POOL[key]
    import soundfile as sf
    items = list_refs({spk}, refs_dir, zip_path)
    zf = zipfile.ZipFile(zip_path) if zip_path and not refs_dir else None
    seen, pool = set(), []
    for name, (kind, ref) in items:
        raw = open(ref, "rb").read() if kind == "file" else zf.read(ref)
        h = hashlib.md5(raw).hexdigest()
        if h in seen:
            continue
        seen.add(h)
        x, sr = sf.read(io.BytesIO(raw), dtype="float64")
        assert sr == 48000 and x.ndim == 1, name
        n = len(x) // 480 * 480
        e = 10 * np.log10((x[:n].reshape(-1, 480) ** 2).mean(1) + 1e-12)
        act = e > e.max() - 40
        # each reference holds two utterances separated by a ~2 s pause: split at pauses of 0.5 s or more
        # (10 ms frames below the 40 dB activity floor), trim each utterance with 100 ms margins
        idx = np.where(act)[0]
        cuts = np.where(np.diff(idx) > 50)[0]
        starts = np.r_[idx[0], idx[cuts + 1]]
        ends = np.r_[idx[cuts], idx[-1]]
        for fa, fb in zip(starts, ends):
            a, b = max(0, (fa - 10) * 480), min(len(x), (fb + 11) * 480)
            pool.append(sps.resample_poly(x[a:b], fs, 48000) * 32768.0)
    _POOL[key] = pool
    return pool


def concat_speech(pool, rng, seconds, fs):
    order = rng.permutation(len(pool))
    out, n, i = [], 0, 0
    while n < seconds * fs:
        s = pool[order[i % len(order)]]
        out.append(s)
        n += len(s)
        i += 1
    return np.concatenate(out)[: int(seconds * fs)]


def active_level_db(x, fs):
    """Active-speech level: 10 ms frames within 40 dB of the loudest, pooled RMS, dB re 1 LSB RMS."""
    n = len(x) // (fs // 100) * (fs // 100)
    p = (x[:n].reshape(-1, fs // 100) ** 2).mean(1)
    sel = p > p.max() * 1e-4
    return 10 * np.log10(p[sel].mean() + 1e-12)


def scale_to_dbfs(x, fs, dbfs):
    return x * 10 ** ((dbfs + 90.309 - active_level_db(x, fs)) / 20)   # 90.309 = 20log10(32768)


# ----------------------------------------------------------------------------- stream generation
def make_path(fs, d_ms, rng):
    d = int(round(d_ms * fs / 1000))
    return make_path_samples(fs, d, rng)


def make_path_samples(fs, d, rng):
    n_tail = int(0.3 * fs)
    t = np.arange(1, n_tail + 1) / fs
    tail = rng.standard_normal(n_tail) * 10 ** (-3.0 * t / RT60)        # -60 dB in RT60 (amplitude 1e-3)
    tail *= math.sqrt(10 ** (TAIL_REL_DB / 10) / np.sum(tail ** 2))
    h = np.zeros(d + 1 + n_tail)
    h[d] = 1.0
    h[d + 1:] = tail
    return h


def to_i16(x):
    return np.clip(np.round(x), -32768, 32767).astype(np.int16)


def pink_noise(n, fs, rng, dbfs, lo=100.0, hi_frac=0.45):
    """1/f (power) noise, band lo .. hi_frac x fs, scaled to the given RMS in dBFS (full scale 32768)."""
    X = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1.0 / fs)
    H = np.zeros(len(f))
    band = (f >= lo) & (f <= hi_frac * fs)
    H[band] = 1.0 / np.sqrt(f[band])
    y = np.fft.irfft(X * H, n)
    return y * (10 ** (dbfs / 20) * 32768.0 / np.sqrt(np.mean(y ** 2)))


def gen_grid_stream(spec, refs_dir, zip_path, speakers):
    """spec: dict(fs, d, d_e (segment-E delay in ms or None -> 1.2 d), echo_db, inst)."""
    fs, i = spec["fs"], spec["inst"]
    pairing = spec.get("pairing", i // 4)
    far_spk, near_spk = (speakers[0], speakers[1]) if pairing == 0 else (speakers[1], speakers[0])
    rng = np.random.default_rng(SEED_OFFSET + BASE_SEED + i)
    far25 = concat_speech(load_pool(far_spk, fs, refs_dir, zip_path), rng, 25, fs)
    near10 = concat_speech(load_pool(near_spk, fs, refs_dir, zip_path), rng, 10, fs)
    lvl = spec.get("level", LEVEL_DB)
    far25 = scale_to_dbfs(far25, fs, lvl)
    sec = lambda s: int(round(s * fs))
    N = TOTAL_S * fs
    far = np.zeros(N)
    far[sec(0):sec(19)] = far25[: sec(19)]
    far[sec(23):sec(29)] = far25[sec(19):sec(25)]
    if ROUND2:   # 3i item 1: loopback floor over the whole stream, through the echo path with the rest of the far signal
        far = far + pink_noise(N, fs, np.random.default_rng(SEED_OFFSET + BASE_SEED + 400 + i), R2_FLOOR_DB)
    cpl = spec.get("coupling", COUPLING_DB)
    near = np.zeros(N)
    near[sec(8):sec(14)] = near10[: sec(6)]
    near[sec(19):sec(23)] = near10[sec(6):sec(10)]
    c = C_FACTOR * np.sqrt(np.mean(far25 ** 2))
    y = c * np.tanh(far / c)
    hA = make_path(fs, spec["d"], np.random.default_rng(SEED_OFFSET + BASE_SEED + 100 + i))
    if spec.get("d_e") is not None:
        dE = int(round(spec["d_e"] * fs / 1000))
    else:
        dE = int(round(D_CHANGE * int(round(spec["d"] * fs / 1000))))
    hE = make_path_samples(fs, dE, np.random.default_rng(SEED_OFFSET + BASE_SEED + 200 + i))
    eA = sps.fftconvolve(y, hA)[:N]
    eE = sps.fftconvolve(y, hE)[:N]
    echo = eA.copy()
    echo[sec(23):] = eE[sec(23):]
    # amendment 1: echo active level = far active level + coupling; near speech is echo_db below the echo
    g = 10 ** ((active_level_db(far, fs) + cpl - active_level_db(echo, fs)) / 20)
    echo *= g
    near = scale_to_dbfs(near, fs, lvl + cpl - spec["echo_db"])
    if ROUND2:   # 3i item 2: pink microphone noise at -45 dBFS in the noisy run
        noise = pink_noise(N, fs, np.random.default_rng(SEED_OFFSET + BASE_SEED + 300 + i), R2_MICNOISE_DB)
    else:
        noise = np.random.default_rng(SEED_OFFSET + BASE_SEED + 300 + i).standard_normal(N) * 10 ** (NOISE_DBFS / 20) * 32768
    mic = echo + near + noise
    mic_nf = echo + near                                               # amendment 2: noise-free run, mic noise zero
    b0, b1 = sec(8), sec(14)
    mic2 = mic.copy(); mic2[b0:b1] -= echo[b0:b1]                      # B without its echo
    mic3 = mic.copy(); mic3[b0:b1] -= near[b0:b1]                      # B echo only (report-only leak)
    return dict(far=to_i16(far), mic=to_i16(mic), mic_nf=to_i16(mic_nf), nearn=to_i16(near + noise), mic2=to_i16(mic2[:b1]), mic3=to_i16(mic3[:b1]),
                near=to_i16(near), far2=to_i16(far[:b1]))


def harmonic_far(fs, secs, rng_unused=None, level=None):
    t = np.arange(int(secs * fs)) / fs
    f0 = 100 + 60 * (0.5 - 0.5 * np.cos(2 * np.pi * t / 3.0))           # moving pitch 100-160 Hz
    ph = 2 * np.pi * np.cumsum(f0) / fs
    x = np.zeros_like(t)
    for k in range(1, int(0.45 * fs / 160)):                              # harmonics below 0.45 fs
        x += np.sin(k * ph) / k
    gate = ((t % 1.2) < 0.8).astype(float)                                # on 0.8 s, off 0.4 s
    gate = np.convolve(gate, np.ones(int(0.01 * fs)) / int(0.01 * fs), mode="same")
    x *= gate
    return scale_to_dbfs(x, fs, LEVEL_DB if level is None else level)


def gen_div_stream(kind, fs, d_ms):
    secs = 12
    if kind == "harm":
        far = harmonic_far(fs, secs)
    else:
        t = np.arange(secs * fs) / fs
        far = np.sqrt(2) * 10 ** (LEVEL_DB / 20) * 32768 * np.sin(2 * np.pi * 500 * t)
    d = int(round(d_ms * fs / 1000))
    echo = np.zeros_like(far)
    echo[d:] = 0.5 * far[: len(far) - d]                                  # pure delay, coupling -6 dB, no noise
    return dict(far=to_i16(far), mic=to_i16(echo))


def gen_silent_stream(fs, inst, refs_dir, zip_path, speakers):
    rng = np.random.default_rng(SEED_OFFSET + BASE_SEED + inst)
    spk = speakers[inst % 2]
    near = scale_to_dbfs(concat_speech(load_pool(spk, fs, refs_dir, zip_path), rng, 10, fs), fs, NEAR_LEVEL_DB)
    noise = np.random.default_rng(SEED_OFFSET + BASE_SEED + 300 + inst).standard_normal(len(near)) * 10 ** (NOISE_DBFS / 20) * 32768
    return dict(far=np.zeros(len(near), np.int16), mic=to_i16(near + noise))


def gen_noecho_stream(sub, fs, inst, refs_dir, zip_path, speakers):
    """3i item 3: 20 s of near speech only; the far signal (pink, other speaker's speech, or the harmonic stimulus) never reaches the mic."""
    N = 20 * fs
    pairing = inst % 2
    far_spk, near_spk = (speakers[0], speakers[1]) if pairing == 0 else (speakers[1], speakers[0])
    k = ("pink", "speech", "music").index(sub)
    rng = np.random.default_rng(SEED_OFFSET + BASE_SEED + 600 + 10 * k + inst)
    near = scale_to_dbfs(concat_speech(load_pool(near_spk, fs, refs_dir, zip_path), rng, 20, fs), fs, NEAR_LEVEL_DB)
    if sub == "pink":
        far = pink_noise(N, fs, np.random.default_rng(SEED_OFFSET + BASE_SEED + 700 + 10 * k + inst), R2_NOECHO_LEVELS[sub])
    elif sub == "speech":
        far = scale_to_dbfs(concat_speech(load_pool(far_spk, fs, refs_dir, zip_path), rng, 20, fs), fs, R2_NOECHO_LEVELS[sub])
    else:
        far = harmonic_far(fs, 20, level=R2_NOECHO_LEVELS[sub])
    noise = pink_noise(N, fs, np.random.default_rng(SEED_OFFSET + BASE_SEED + 300 + 10 * k + inst), R2_MICNOISE_DB)
    return dict(far=to_i16(far), mic=to_i16(near + noise))


# ----------------------------------------------------------------------------- AECMOS (report-only, 3i item 5)
_MOS = {}


def aecmos_est():
    if "e" not in _MOS:
        import importlib.util, types
        import onnxruntime as ort
        spec = importlib.util.spec_from_file_location("aecmos_pinned", os.path.join(R2_MODELS, "aecmos.py"))
        wd = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.dont_write_bytecode = wd
        sess = {}

        def factory(path, *a, **kw):          # same as score_holdout_aec.py: one cached single-thread session
            if path not in sess:
                o = ort.SessionOptions()
                o.intra_op_num_threads = 1
                o.inter_op_num_threads = 1
                sess[path] = ort.InferenceSession(path, o, providers=["CPUExecutionProvider"])
            return sess[path]
        mod.ort = types.SimpleNamespace(InferenceSession=factory)
        _MOS["e"] = mod.AECMOSEstimator(os.path.join(R2_MODELS, R2_MODEL16))
    return _MOS["e"]


def aecmos(scen, far, mic, out, a, b):
    """(echo, other) AECMOS of the int16 arrays over samples a:b."""
    f = lambda x: np.asarray(x[a:b], dtype=np.float32) / 32768.0
    e, o = aecmos_est().run(scen, f(far), f(mic), f(out))
    return float(e), float(o)


# ----------------------------------------------------------------------------- driver
def build_driver(workdir):
    exe = os.path.join(workdir, "aec_driver")
    if not os.path.exists(exe):
        subprocess.check_call(["gcc", "-O2", "-I" + os.path.join(HERE, "..", "src"), "-o", exe, DRIVER_C, "-ldl", "-Wl,--no-as-needed", "-lm"])
    return exe


def run_lib(exe, lib, fs, far, mic, tmp, fpc=2):
    f, m, o = tmp + ".far", tmp + ".mic", tmp + ".out"
    far.astype("<i2").tofile(f)
    mic.astype("<i2").tofile(m)
    subprocess.check_call([exe, lib, str(fs), str(fpc), f, m, o])
    out = np.fromfile(o, dtype="<i2")
    for p in (f, m, o):
        os.remove(p)
    return out


def measure_latency(mic, out, fs, seg=(SEG["D"][0] + D_SKIP, SEG["D"][1]), maxlag=800):
    a, b = int(seg[0] * fs), int(seg[1] * fs)
    c = sps.correlate(out[a:b + maxlag].astype(float), mic[a:b].astype(float), mode="valid", method="fft")
    return int(np.argmax(c))


# ----------------------------------------------------------------------------- measures
def adv(x, lat, n=None):
    y = np.concatenate([x[lat:], np.zeros(lat, x.dtype)])
    return y if n is None else y[:n]


def energy(x):
    return float(np.sum(x.astype(np.float64) ** 2))


def erle(mic, out, a, b):
    """10 log10(sum mic^2 / sum out^2); the output energy is floored at 1 LSB^2 per sample (the shipped WebRTC
    AEC writes exact digital zeros when it fully suppresses, which would make the ratio infinite)."""
    return 10 * np.log10(max(energy(mic[a:b]), 1.0) / max(energy(out[a:b]), ERLE_FLOOR * (b - a)))


def conv_time(mic, out, fs, t0, t1, thr=15.0, win=0.25):
    """Earliest t (seconds from t0) after which every non-overlapping 250 ms window up to t1 has ERLE >= thr."""
    n = int(round((t1 - t0) / win))
    ok = [erle(mic, out, int((t0 + k * win) * fs), int((t0 + (k + 1) * win) * fs)) >= thr for k in range(n)]
    k = n
    while k > 0 and ok[k - 1]:
        k -= 1
    return float("inf") if k == n else k * win


def zim(ref, deg, fs):
    import zimtohrli
    r = sps.resample_poly(ref / 32768.0, 48000 // math.gcd(48000, fs), fs // math.gcd(48000, fs)).astype(np.float32)
    d = sps.resample_poly(deg / 32768.0, 48000 // math.gcd(48000, fs), fs // math.gcd(48000, fs)).astype(np.float32)
    return float(zimtohrli.mos_from_signals(r, d))


def sec_idx(fs, a, b):
    return int(round(a * fs)), int(round(b * fs))


def grid_metrics(S, o1, o2, o3, o4, lat, fs):
    mic, near = S["mic"], S["near"]
    mnf, outnf = S["mic_nf"], adv(o4, lat)                              # noise-free run (gated A1, A2, A4, A6, A7)
    out = adv(o1, lat)
    A, B, C, D, E = (sec_idx(fs, *SEG[k]) for k in "ABCDE")
    D = (D[0] + int(D_SKIP * fs), D[1])
    m = {}
    m["erle_ss"] = erle(mic, out, *sec_idx(fs, 4, 8))
    m["conv"] = conv_time(mic, out, fs, 0, 8)
    m["reconv"] = conv_time(mic, out, fs, 23, 29)
    m["erle_C"] = erle(mic, out, *C)
    m["erle_E36"] = erle(mic, out, *sec_idx(fs, 26, 29))
    m["nf_erle_ss"] = erle(mnf, outnf, *sec_idx(fs, 4, 8))
    m["nf_conv"] = conv_time(mnf, outnf, fs, 0, 8)
    m["nf_reconv"] = conv_time(mnf, outnf, fs, 23, 29)
    m["nf_erle_C"] = erle(mnf, outnf, *C)
    m["nf_erle_E36"] = erle(mnf, outnf, *sec_idx(fs, 26, 29))
    m["zim_B"] = zim(S["nearn"][B[0]:B[1]], out[B[0]:B[1]], fs)       # amendment 2: reference = near + mic noise (echo-free mic)
    o2a = adv(o2, lat)
    m["near_gain"] = 10 * np.log10((energy(o2a[B[0]:B[1]]) + 1.0) / (energy(near[B[0]:B[1]]) + 1.0))
    m["d_level"] = 10 * np.log10((energy(out[D[0]:D[1]]) + 1.0) / (energy(mic[D[0]:D[1]]) + 1.0))
    m["zim_D"] = zim((S["nearn"] if ROUND2 else near)[D[0]:D[1]], out[D[0]:D[1]], fs)    # 3i: echo-free mic as the reference
    o3a = adv(o3, lat)
    m["erle_B_leak"] = erle(S["mic3"], o3a, B[0], B[1])
    if ROUND2 and fs == 16000:     # report-only AECMOS on the noisy run: A far only (st), B double talk (dt), D near only (nst, after the skip)
        for nm, scen, (a, b) in (("A", "st", A), ("B", "dt", B), ("D", "nst", D)):
            m["mos_" + nm + "_echo"], m["mos_" + nm + "_other"] = aecmos(scen, S["far"], mic, out, a, b)
    return m


def div_metrics(S, o1, lat, fs, kind):
    mic = S["mic"]
    out = adv(o1, lat)
    w = fs // 2
    worst = -1e9
    for k in range(len(mic) // w):
        a, b = k * w, (k + 1) * w
        worst = max(worst, 10 * np.log10((energy(out[a:b]) + w) / (energy(mic[a:b]) + w)))
    return dict(worst_window_db=worst, erle_ss=erle(mic, out, 8 * fs, 12 * fs))


# ----------------------------------------------------------------------------- tasks (run in worker processes)
def task_stage1(args):
    spec, libs, work, refs_dir, zip_path, speakers = args
    exe = build_driver(work)
    fs = spec["fs"]
    tag = spec["id"]
    kind = spec["kind"]
    if kind in ("grid", "pc", "low"):
        S = gen_grid_stream(spec, refs_dir, zip_path, speakers)
    elif kind == "div":
        S = gen_div_stream(spec["stim"], fs, spec["d"])
    elif kind == "noecho":
        S = gen_noecho_stream(spec["sub"], fs, spec["inst"], refs_dir, zip_path, speakers)
    else:
        S = gen_silent_stream(fs, spec["inst"], refs_dir, zip_path, speakers)
    res = {}
    done = {}
    for li, lib in enumerate(libs):
        if lib in done:
            res[li] = done[lib]
            continue
        tmp = os.path.join(work, f"{tag}.{li}")
        o1 = run_lib(exe, lib, fs, S["far"], S["mic"], tmp + "a")
        r = {"o1": o1}
        if kind in ("grid", "pc", "low"):
            r["o2"] = run_lib(exe, lib, fs, S["far2"], S["mic2"], tmp + "b")
            r["o3"] = run_lib(exe, lib, fs, S["far2"], S["mic3"], tmp + "c")
            r["o4"] = run_lib(exe, lib, fs, S["far"], S["mic_nf"], tmp + "d")
            r["lat"] = measure_latency(S["mic"], o1, fs)
        elif kind == "silent":     # far end silent: the whole stream is near-only, usable for the latency (fallback)
            r["lat"] = measure_latency(S["mic"], o1, fs, seg=(0, len(S["mic"]) / fs - 0.1))
        else:
            r["lat"] = None
        done[lib] = res[li] = r
    np.savez(os.path.join(work, tag + ".npz"), **{k: v for k, v in S.items()},
             **{f"{k}_{li}": v for li, r in res.items() for k, v in r.items() if k.startswith("o")})
    return tag, {li: r["lat"] for li, r in res.items()}


def task_stage2(args):
    spec, lats, work, nlibs = args
    S = np.load(os.path.join(work, spec["id"] + ".npz"))
    fs = spec["fs"]
    rows = []
    for li in range(nlibs):
        lat = lats[(li, fs)]
        o1 = S[f"o1_{li}"]
        if spec["kind"] in ("grid", "pc", "low"):
            m = grid_metrics(S, o1, S[f"o2_{li}"], S[f"o3_{li}"], S[f"o4_{li}"], lat, fs)
        elif spec["kind"] == "div":
            m = div_metrics(S, o1, lat, fs, spec["stim"])
        elif spec["kind"] == "noecho":
            out, mic = adv(o1, lat), S["mic"]
            t = fs                                                       # from 1.0 s to the end
            m = dict(lvl_tail_db=10 * np.log10((energy(out[t:]) + 1.0) / (energy(mic[t:]) + 1.0)),
                     lvl_all_db=10 * np.log10((energy(out) + 1.0) / (energy(mic) + 1.0)),
                     zim_mic=zim(mic, out, fs))
            if fs == 16000:
                m["mos_N_echo"], m["mos_N_other"] = aecmos("nst", S["far"], mic, out, 0, len(mic))
        else:
            out = adv(o1, lat)
            m = dict(level_change_db=10 * np.log10((energy(out) + 1.0) / (energy(S["mic"]) + 1.0)))
        m.update(dict(id=spec["id"], kind=spec["kind"], build=li, lat=lat))
        rows.append(m)
    return spec, rows


# ----------------------------------------------------------------------------- orchestration
def set_globals(tail_db, floor, level_db, coupling_db, seed_offset=0, round2=False, models=None):
    global TAIL_REL_DB, ERLE_FLOOR, LEVEL_DB, COUPLING_DB, SEED_OFFSET, ROUND2, R2_MODELS
    TAIL_REL_DB, ERLE_FLOOR, LEVEL_DB, COUPLING_DB = tail_db, floor, level_db, coupling_db
    SEED_OFFSET = seed_offset
    ROUND2 = round2
    if models:
        R2_MODELS = models


def cell_name(fs, d, e):
    return f"{fs // 1000}k-d{d}-e{e}"


def bootstrap_lower(delta, nres=10000, seed=BASE_SEED):
    delta = np.asarray(delta, float)
    if len(delta) == 0:
        return float("nan"), float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(delta), size=(nres, len(delta)))
    mm = delta[idx].mean(1)
    return float(delta.mean()), float(np.percentile(mm, 2.5)), float(np.percentile(mm, 97.5))


def fmt(v):
    return "never" if v == float("inf") else f"{v:.2f}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--libs", nargs=2, required=True, metavar=("ORACLE.so", "CAND.so"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--speakers", default="FA,MK")
    ap.add_argument("--test-half", action="store_true", help="allow the sealed speakers FG,ML (do not use before the rule passes)")
    ap.add_argument("--cells", default="*", help="comma list of globs over cell names like 16k-d60-e6 (default all)")
    ap.add_argument("--instances", type=int, default=8)
    ap.add_argument("--no-extra", action="store_true", help="skip path-change, divergence and silent-far-end streams")
    ap.add_argument("--jobs", type=int, default=os.cpu_count())
    ap.add_argument("--refs", help="directory holding R_*_<SPK>.wav (48 kHz mono references)")
    ap.add_argument("--zip", help="harte2015tcd.zip (references are read from it)")
    ap.add_argument("--work", help="work dir (default OUT/work, removed unless --keep)")
    ap.add_argument("--tail-db", type=float, default=TAIL_REL_DB, help="echo-path tail energy re the direct tap, dB (spec silent; default -10)")
    ap.add_argument("--erle-floor", type=float, default=ERLE_FLOOR, help="output energy floor in ERLE, LSB^2 per sample (default 1)")
    ap.add_argument("--level-db", type=float, default=LEVEL_DB, help="active-speech level of far and near speech, dBFS (spec silent; default -25)")
    ap.add_argument("--coupling-db", type=float, default=COUPLING_DB, help="grid echo active level re the far active level, dB (amendment 1: -6)")
    ap.add_argument("--seed-offset", type=int, default=0, help="added to every per-instance seed (default 0)")
    ap.add_argument("--round2", action="store_true", help="section 3i amendment: loopback floor, pink mic noise, no-echo and low-level echo streams, AECMOS (report-only)")
    ap.add_argument("--models", default=R2_MODELS, help="--round2: directory with aecmos.py and the AECMOS 16 kHz onnx model")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    speakers = a.speakers.split(",")
    if len(speakers) != 2:
        sys.exit("--speakers needs exactly two speakers")
    if set(speakers) & SEALED and not a.test_half:
        sys.exit("refusing sealed speakers FG/ML without --test-half")
    if not (a.refs or a.zip):
        sys.exit("give --refs DIR or --zip FILE")
    os.makedirs(a.out, exist_ok=True)
    work = os.path.abspath(a.work or os.path.join(a.out, "work"))
    os.makedirs(work, exist_ok=True)
    t_start = time.time()
    build_driver(work)
    libs = [os.path.abspath(l) for l in a.libs]
    pats = a.cells.split(",")

    specs = []
    for fs, d in GRID:
        for e in ECHO_DB:
            name = cell_name(fs, d, e)
            if not any(fnmatch.fnmatch(name, p) for p in pats):
                continue
            for i in range(a.instances):
                specs.append(dict(kind="grid", fs=fs, d=d, d_e=None, echo_db=e, inst=i, cell=name,
                                  id=f"{name}-i{i}"))
    for fs in (16000, 8000):
        for cpl in (0, 6):
            name = f"{fs // 1000}k-d60-e6-c{cpl}"
            if not any(fnmatch.fnmatch(name, p) for p in pats):
                continue
            for i in range(a.instances):
                specs.append(dict(kind="grid", fs=fs, d=60, d_e=None, echo_db=6, coupling=cpl, inst=i, cell=name,
                                  id=f"{name}-i{i}"))
    extra = []
    if not a.no_extra:
        for d0, d1 in ((100, 40), (20, 100)):
            for i in range(4):
                extra.append(dict(kind="pc", fs=16000, d=d0, d_e=d1, echo_db=ECHO_DB[i // 2], inst=i, pairing=i % 2,
                                  cell=f"pc{d0}to{d1}", id=f"pc{d0}to{d1}-i{i}"))
        for stim in ("harm", "tone"):
            for fs, d in ((16000, 20), (16000, 60), (16000, 100), (8000, 100)):
                extra.append(dict(kind="div", stim=stim, fs=fs, d=d, cell=f"div-{stim}", id=f"div-{stim}-{fs // 1000}k-d{d}"))
        for fs in (16000, 8000):
            for i in range(2):
                extra.append(dict(kind="silent", fs=fs, inst=i, cell="silent", id=f"silent-{fs // 1000}k-i{i}"))
    if a.round2 and not a.no_extra:
        for fs in (16000, 8000):
            name = f"{fs // 1000}k-d60-low"
            if any(fnmatch.fnmatch(name, p) for p in pats):
                for i in range(a.instances):
                    extra.append(dict(kind="low", fs=fs, d=60, d_e=None, echo_db=0, inst=i, cell=name, level=R2_LOW_LEVEL_DB, id=f"{name}-i{i}"))
        for fs in (16000, 8000):
            for sub in ("pink", "speech", "music"):
                for i in range(4):
                    extra.append(dict(kind="noecho", sub=sub, fs=fs, inst=i, cell=f"noecho-{sub}", id=f"noecho-{sub}-{fs // 1000}k-i{i}"))
    allspecs = specs + extra
    print(f"{len(specs)} grid streams, {len(extra)} extra streams, {len(libs)} libs, {a.jobs} jobs", flush=True)

    gargs = (a.tail_db, a.erle_floor, a.level_db, a.coupling_db, a.seed_offset) + ((True, os.path.abspath(a.models)) if a.round2 else ())
    set_globals(*gargs)
    with ProcessPoolExecutor(a.jobs, initializer=set_globals, initargs=gargs) as ex:
        jobs1 = [(s, libs, work, a.refs, a.zip, speakers) for s in allspecs]
        lat_samples = {}
        for k, (tag, lats) in enumerate(ex.map(task_stage1, jobs1, chunksize=1)):
            sp = allspecs[k]
            for li, l in lats.items():
                if l is not None:
                    grp = "grid" if sp["kind"] in ("grid", "pc", "low") else "silent"
                    lat_samples.setdefault((li, sp["fs"], grp), []).append(l)
        t1 = time.time()
        print(f"stage 1 (stream generation and library runs) {t1 - t_start:.0f} s", flush=True)
        # per build and rate: the median of the per-stream cross-correlation latency on segment D
        lats, lat_info = {}, {}
        for (li, fs, grp), v in sorted(lat_samples.items(), reverse=True):     # "silent" first, "grid" overrides it
            lats[(li, fs)] = int(np.median(v))
            lat_info[(li, fs, grp)] = (min(v), int(np.median(v)), max(v))
        jobs2 = [(s, lats, work, len(libs)) for s in allspecs]
        results = list(ex.map(task_stage2, jobs2, chunksize=1))
    t2 = time.time()
    print(f"stage 2 (measures, Zimtohrli) {t2 - t1:.0f} s", flush=True)

    # ---------------- per-instance CSV
    bn = ["oracle", "candidate"]
    cols = ["id", "kind", "cell", "build", "lat", "nf_erle_ss", "nf_conv", "nf_reconv", "nf_erle_C", "nf_erle_E36", "erle_ss", "conv", "reconv", "erle_C", "erle_E36", "zim_B",
            "near_gain", "d_level", "zim_D", "erle_B_leak", "worst_window_db", "level_change_db"]
    if a.round2:
        cols += ["lvl_tail_db", "lvl_all_db", "zim_mic"] + [f"mos_{s}_{k}" for s in "ABDN" for k in ("echo", "other")]
    with open(os.path.join(a.out, "instances.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for sp, rows in results:
            for r in rows:
                w.writerow([sp["cell"] if c == "cell" else (bn[r[c]] if c == "build" else r.get(c, "")) for c in cols])
    # ---------------- summary
    L = []
    P = L.append
    P(f"AEC harness, section 3h{' + 3i (--round2)' if a.round2 else ''}. oracle={libs[0]} candidate={libs[1]} speakers={speakers} instances={a.instances}")
    P(f"unspecified parameters: tail {a.tail_db} dB re direct tap, ERLE output floor {a.erle_floor} LSB^2/sample, far level {a.level_db} dBFS, coupling {a.coupling_db} dB, segment D skips its first {D_SKIP} s")
    P(f"runtime: stage 1 {t1 - t_start:.0f} s, stage 2 {t2 - t1:.0f} s, total {t2 - t_start:.0f} s on {a.jobs} jobs")
    P("")
    P("Latency (samples), per build and rate: min / median(used) / max of the per-stream segment-D cross-correlation")
    for (li, fs, grp), v in sorted(lat_info.items()):
        P(f"  {bn[li]:9s} {fs // 1000:2d} kHz ({grp} streams): {v[0]} / {v[1]} / {v[2]}")
    byc = {}
    for sp, rows in results:
        if sp["kind"] == "grid":
            byc.setdefault(sp["cell"], []).append((sp, rows))
    med = lambda xs: float(np.median(xs))
    keys = ["nf_erle_ss", "nf_conv", "nf_reconv", "near_gain", "nf_erle_C", "nf_erle_E36", "d_level", "erle_B_leak"]
    rkeys = ["erle_ss", "conv", "reconv", "erle_C", "erle_E36"]
    allk = keys + rkeys
    P("")
    P("GATED measures (noise-free run, amendment 2), per-cell medians (oracle / candidate). nf_conv and nf_reconv in s; near_gain, d_level in dB; zD = mean Zimtohrli D delta; zB = mean B delta (reference = near + mic noise)")
    P(f"{'cell':12s}" + "".join(f"{k:>16s}" for k in keys) + f"{'zB':>8s}{'zD':>8s}")
    cellstat = {}
    for cell, lst in byc.items():
        st = {}
        for k in allk:
            st[k] = [med([r[b][k] for _, r in [(s, {rr['build']: rr for rr in rows}) for s, rows in lst]]) for b in (0, 1)]
        zB = [r[1]["zim_B"] - r[0]["zim_B"] for r in [{rr["build"]: rr for rr in rows} for _, rows in lst]]
        zD = [r[1]["zim_D"] - r[0]["zim_D"] for r in [{rr["build"]: rr for rr in rows} for _, rows in lst]]
        st["zB_list"], st["zD_mean"] = zB, float(np.mean(zD))
        cellstat[cell] = st
        P(f"{cell:12s}" + "".join(f"{fmt(st[k][0]):>8s}/{fmt(st[k][1]):<7s}" for k in keys)
          + f"{np.mean(zB):8.3f}{st['zD_mean']:8.3f}")
    P("")
    P(f"REPORT-ONLY measures (noisy {'pink -45' if a.round2 else '-65'} dBFS run), per-cell medians (oracle / candidate); not gated")
    P(f"{'cell':12s}" + "".join(f"{k:>16s}" for k in rkeys))
    for cell, st in cellstat.items():
        P(f"{cell:12s}" + "".join(f"{fmt(st[k][0]):>8s}/{fmt(st[k][1]):<7s}" for k in rkeys))
    # pooled over the two echo levels, per rate and d (to compare with the architecture doc 4.9 table, which pooled them)
    P("")
    P("Medians pooled over both echo levels per rate and d, oracle / candidate: gated (noise-free) steady ERLE, convergence s, reconvergence s, near-speech gain dB; then report-only noisy steady ERLE, convergence s")
    pooled = {}
    for sp, rows in results:
        if sp["kind"] == "grid" and "coupling" not in sp:
            pooled.setdefault((sp["fs"], sp["d"]), []).append(rows)
    for (fs, d), lst in sorted(pooled.items()):
        g = lambda k, b: med([rows[b][k] for rows in lst])
        P(f"  {fs // 1000:2d} kHz d {d:3d} ms (n={len(lst)}): " + "; ".join(f"{k} {fmt(g(k, 0))}/{fmt(g(k, 1))}" for k in ("nf_erle_ss", "nf_conv", "nf_reconv", "near_gain", "erle_ss", "conv")))
    # ---------------- verdicts
    P("")
    P("Verdicts (per-cell failures listed; 'pass' needs every cell)")
    V = {}

    def check(name, fails):
        V[name] = "PASS" if not fails else "FAIL"
        P(f"{name}: {V[name]}" + ("" if not fails else "  <- " + "; ".join(fails)))

    cs = cellstat
    check("A1 steady ERLE (noise-free)", [c for c, s in cs.items() if not (s["nf_erle_ss"][1] >= s["nf_erle_ss"][0] - 3 and
                                                              (s["nf_erle_ss"][0] < 25 or s["nf_erle_ss"][1] >= 25))])
    check("A2 convergence (noise-free)", [c for c, s in cs.items() if not (s["nf_conv"][1] != float("inf") and s["nf_conv"][1] <= s["nf_conv"][0] + 0.1)])
    f3 = [c for c, s in cs.items() if not s["near_gain"][1] >= s["near_gain"][0] - 1.0]
    bsum = []
    for fs in (16000, 8000):
        for e in ECHO_DB:
            dl = [x for c, s in cs.items() if c.startswith(f"{fs // 1000}k-") and c.endswith(f"-e{e}") for x in s["zB_list"]]
            if dl:
                mean, lo, hi = bootstrap_lower(dl)
                bsum.append(f"{fs // 1000}k e{e} n={len(dl)} mean {mean:+.4f} [{lo:+.4f}, {hi:+.4f}]")
                if not lo >= -0.05:
                    f3.append(f"zimtohrli {fs // 1000}k e{e} lower {lo:+.4f}")
    check("A3 double talk", f3)
    for s_ in bsum:
        P("    zimtohrli B delta, pooled: " + s_)
    check("A4 recovery (C ERLE, noise-free)", [c for c, s in cs.items() if not s["nf_erle_C"][1] >= s["nf_erle_C"][0] - 3])
    sil = [(sp, rows) for sp, rows in results if sp["kind"] == "silent"]
    f5 = [c for c, s in cs.items() if not (abs(s["d_level"][1]) <= 0.5 and s["zD_mean"] >= -0.05)]
    for sp, rows in sil:
        lc = rows[1]["level_change_db"]
        P(f"    silent far end {sp['id']}: level change oracle {rows[0]['level_change_db']:+.4f} dB, candidate {lc:+.4f} dB")
        if not abs(lc) <= 0.1:
            f5.append(sp["id"] + f" silent-far level {lc:+.3f} dB")
    check("A5 transparency", f5)
    check("A6 path change (noise-free)", [c for c, s in cs.items() if not (s["nf_reconv"][1] <= 1.0 and s["nf_erle_E36"][1] >= s["nf_erle_E36"][0] - 3)])
    check("A7 delay reach (noise-free)", [c for c, s in cs.items() if s["nf_erle_ss"][0] >= 15 and s["nf_erle_ss"][1] < 15])
    f8 = []
    for sp, rows in results:
        if sp["kind"] == "div":
            r = rows[1]
            P(f"    divergence {sp['id']}: worst 500 ms window out vs mic oracle {rows[0]['worst_window_db']:+.2f} dB, candidate {r['worst_window_db']:+.2f} dB; steady ERLE {rows[0]['erle_ss']:.1f} / {r['erle_ss']:.1f}")
            if r["worst_window_db"] > 1.0:
                f8.append(sp["id"] + " window")
            if sp["stim"] == "harm" and r["erle_ss"] < 20:
                f8.append(sp["id"] + " ERLE<20")
    if not any(sp["kind"] == "div" for sp, _ in results):
        V["A8 divergence"] = "not run"
        P("A8 divergence: not run (--no-extra)")
    else:
        check("A8 divergence (unit-test clause not evaluated here)", f8)
    P("A9: not evaluated (harness measures latency only; see latency block above)")
    P("A10: not evaluated")
    if a.round2:
        # ---- A11 no-echo loopback
        f11 = []
        ne = [(sp, rows) for sp, rows in results if sp["kind"] == "noecho"]
        P("")
        P("A11 no-echo loopback streams: output minus microphone level, 1.0 s to end / whole stream (dB), oracle | candidate; Zimtohrli vs the mic, oracle | candidate")
        for sp, rows in ne:
            o, c = rows[0], rows[1]
            P(f"    {sp['id']:24s} {o['lvl_tail_db']:+7.3f} / {o['lvl_all_db']:+7.3f} | {c['lvl_tail_db']:+7.3f} / {c['lvl_all_db']:+7.3f}   zim {o['zim_mic']:.3f} | {c['zim_mic']:.3f}")
            if not abs(c["lvl_tail_db"]) <= 0.5:
                f11.append(sp["id"] + f" level 1.0 s-end {c['lvl_tail_db']:+.3f}")
            if not abs(c["lvl_all_db"]) <= 1.0:
                f11.append(sp["id"] + f" level whole {c['lvl_all_db']:+.3f}")
        for fs in (16000, 8000):
            dl = [rows[1]["zim_mic"] - rows[0]["zim_mic"] for sp, rows in ne if sp["fs"] == fs]
            if dl:
                mean, lo, hi = bootstrap_lower(dl)
                P(f"    zimtohrli no-echo delta vs oracle, {fs // 1000} kHz n={len(dl)}: mean {mean:+.4f} [{lo:+.4f}, {hi:+.4f}]  (gate: mean >= -0.05)")
                if not mean >= -0.05:
                    f11.append(f"zimtohrli {fs // 1000}k mean {mean:+.4f}")
        if ne:
            check("A11 no-echo loopback (unit test test_aec_no_echo_loopback not evaluated here)", f11)
        else:
            V["A11"] = "not run"
            P("A11: not run (--no-extra or no matching streams)")
        # ---- A12 low-level echo
        lo_ = [(sp, rows) for sp, rows in results if sp["kind"] == "low"]
        f12 = []
        P("")
        P("A12 low-level echo (far -45 dBFS, d = 60 ms, noise-free run), steady ERLE median over instances, oracle / candidate")
        for fs in (16000, 8000):
            rr = [rows for sp, rows in lo_ if sp["fs"] == fs]
            if rr:
                mo, mc = med([r[0]["nf_erle_ss"] for r in rr]), med([r[1]["nf_erle_ss"] for r in rr])
                P(f"    {fs // 1000} kHz (n={len(rr)}): {mo:.2f} / {mc:.2f}  delta {mc - mo:+.2f}")
                if not mc >= mo - 3:
                    f12.append(f"{fs // 1000}k median {mc:.2f} vs oracle {mo:.2f}")
        if lo_:
            check("A12 low-level echo", f12)
        else:
            V["A12"] = "not run"
            P("A12: not run")
        # ---- AECMOS report-only
        P("")
        P("AECMOS (16 kHz model, report-only), mean over streams, oracle / candidate, echo | other (noisy run, latency-advanced output)")
        grp16 = [rows for sp, rows in results if sp["kind"] == "grid" and sp["fs"] == 16000]
        for seg, nm in (("A", "A far only"), ("B", "B double talk"), ("D", "D near only")):
            if grp16:
                g = lambda k, b: np.mean([r[b][f"mos_{seg}_{k}"] for r in grp16])
                P(f"    grid segment {nm} (n={len(grp16)}): echo {g('echo', 0):.3f} / {g('echo', 1):.3f}, other {g('other', 0):.3f} / {g('other', 1):.3f}")
        for sub in ("pink", "speech", "music"):
            rr = [rows for sp, rows in ne if sp["fs"] == 16000 and sp["cell"] == f"noecho-{sub}"]
            if rr:
                g = lambda k, b: np.mean([r[b][f"mos_N_{k}"] for r in rr])
                P(f"    no-echo {sub} (n={len(rr)}): echo {g('echo', 0):.3f} / {g('echo', 1):.3f}, other {g('other', 0):.3f} / {g('other', 1):.3f}")
    P("")
    P("Path-change streams (16 kHz, medians over 4), nf_ = noise-free (gated measure), others noisy run (report-only): reconv s oracle/cand, E 3-6 s ERLE, steady ERLE")
    for nm in ("pc100to40", "pc20to100"):
        rr = [rows for sp, rows in results if sp["kind"] == "pc" and sp["cell"] == nm]
        if rr:
            g = lambda k, b: med([r[b][k] for r in [{x["build"]: x for x in rows} for rows in rr]])
            P(f"  {nm}: " + ", ".join(f"{k} {fmt(g(k, 0))}/{fmt(g(k, 1))}" for k in ("nf_reconv", "nf_erle_E36", "nf_erle_ss", "reconv", "erle_E36", "erle_ss")))
    open(os.path.join(a.out, "summary.txt"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    if not a.keep:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
