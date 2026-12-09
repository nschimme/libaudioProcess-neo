#!/usr/bin/env python3
"""AEC held-out scoring for H3 and H4 of docs/quality_gate_proposal.md section 3e (H-A1, H-A2, H-A3) and for the sealed sets H8 and H9
of section 3i (H-A4, H-A5; --sets H8,H9).  H8 is scored like H3 (16 kHz native; 16 and 8 kHz), H9 like H4 (48 kHz native; 48, 32, 16, 8 kHz).
H-A4 = H-A1 at 16 kHz (gated, amendment 3 double-talk rule) and H-A2 at 16 and 8 kHz (gated, one verdict); H-A5 = H-A1 and H-A2 on H9 at
16 kHz (gated); H9 at 48/32 kHz candidate-only absolute, 8 kHz report-only.  The H9 index subset enrl (personalised-track enrolment
clips, not AEC test material) is skipped explicitly and the count reported.

  score_holdout_aec.py --data DIR --libdir DIR [--oracle 475278e] --cand COMMIT|bypass --out PREFIX --work DIR
                       [--sets H3,H4] [--jobs 4] [--limit N] [--models DIR]
  score_holdout_aec.py report --csv FILE [--noise-json FILE]       (re-print the verdicts from a per-file CSV)

--data holds H3/ and H4/ as written by fetch_holdout.py (index.csv + FLAC), and models/ (aecmos.py and the onnx files, checked against
scripts/holdout_manifest.json).  --cand bypass scores the raw microphone as a "candidate" (latency 0), a sanity floor.
The libraries are built by commit with scripts/build_host_libs.sh when LIBDIR lacks lib_<commit>.so, and scripts/aec_driver.c is
compiled as aec_harness.py does.  Output: PREFIX.csv (one row per pair, rate), PREFIX.md (report).

Processing: lpb = far end, mic = near end; both resampled (resample_poly) from the native rate to the scoring rate (H3: 16, 8 kHz;
H4: 48, 32, 16, 8 kHz), int16, create(rate, NULL), two 10 ms frames per call, output in place (aec_driver).  The output is advanced by
the library's latency, measured per library and rate on a synthetic probe (far end silent, modulated-noise microphone; the
cross-correlation of aec_harness.py measure_latency), so no held-out audio is used for it.  Near-end single-talk files also log the
cross-correlation lag of output against microphone, and any more than 2 samples from the probe value is flagged.
Scored portion (AECMOS README at the pinned commit): far-end single talk = last half of the clip; double talk = last
(length_s - 15) / 2 s; near-end single talk = whole clip.  The same portion is used for ERLE.
AECMOS: pinned aecmos.py (unchanged, imported; only its onnxruntime session is cached and made single-threaded), scenario markers
st/nst/dt.  Model per row: 16 kHz model Run_1663915512 (v4, scenario marker) on H3 at 16 kHz (gated) and on H3 8 kHz, H4 16/8 kHz
(report-only; lpb, mic and output resampled to 16 kHz, lpb and mic from the native files); fullband Run_1668423760 on H4 at 48 kHz
(gated) and 32 kHz (report-only; output resampled to 48 kHz).  The AECMOS 20 s cap is the model script's own.
Echo measure (far-end single talk; gated, section 3i "Echo-measure study", "Bound"): M2, far-coherent ERLE, in the unclipped-bias form of
scripts/echo_measure_study.py (SHA-256 44e87644...6ba2; align_far, delayed, _frames, m2_powers, m2_erle are copied verbatim from it).  The
far end is aligned to the raw microphone once per clip (peak |cross-correlation| over 0-500 ms, at the scoring rate; column align_ms); over the
scored portion, Welch spectra (Hann, 32 ms, 50 % overlap) give the bias-corrected magnitude-squared coherence ((g2 - 1/K)/(1 - 1/K), not
clipped) of the aligned far end with the microphone and with the output; the far-coherent power is the coherence-weighted spectrum summed
over 100 Hz..0.45 fs; M2 = 10 log10(P_mic / max(P_out, floor)), floor = 1 LSB^2 white noise in the same band.  Columns m2_o, m2_c.  The gate
reads the per-clip capped value min(M2, M2_CAP) (M2_CAP = 36 dB): H-A2 / A13 / H-A3 (16 kHz row) = median capped candidate no more than 3 dB
below median capped oracle.  The whole-portion ERLE, 10 log10(sum mic^2 / max(sum out^2, N x 1 LSB^2)) over the scored portion, int16 scale,
per file (columns erle_o, erle_c), is a report-only row.  A CSV without m2 columns (older runs) is reported on the whole-portion ERLE as before.
Deltas are candidate - oracle per file; bootstrap: 10 000 resamples over files, seed 20261203, 95% percentile interval.
Nothing here ever selects a constant.
"""
import os
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
import argparse, hashlib, importlib.util, json, subprocess, sys, time, types
import numpy as np, pandas as pd, soundfile as sf, scipy.signal as sps
from multiprocessing import Pool
sys.dont_write_bytecode = True        # importing the pinned aecmos.py must not write __pycache__ into the hashed models/ tree

HERE = os.path.dirname(os.path.abspath(__file__))
SEED = 20261203
CFG = {}
ERLE_FLOOR = 1.0                      # LSB^2 per sample (section 3h amendment 1 item 3)
RATES = {"H3": [16000, 8000], "H4": [48000, 32000, 16000, 8000], "H8": [16000, 8000], "H9": [48000, 32000, 16000, 8000], "D1": [16000]}
MODEL16, MODEL48 = "Run_1663915512_Stage_0.onnx", "Run_1668423760_Stage_0.onnx"
SCEN = {"farend-singletalk": "st", "nearend-singletalk": "nst", "doubletalk": "dt"}
SCEN_ORDER = ["farend-singletalk", "doubletalk", "nearend-singletalk"]
GATED_MOS = {("H3", 16000): MODEL16, ("H8", 16000): MODEL16, ("H9", 16000): MODEL16, ("D1", 16000): MODEL16}                                  # AECMOS rows that are gated (H4 is report-only, section 3e amendment)
A13_ROWS = {("H4", 16000)}            # section 3i A13: H4 at 16 kHz is also gated for H-A1 and H-A2 (explicit view; the 3e labels above are kept)
DT_OTHER_GUARD = -0.15                # section 3i amendment 3: lower bound of the double-talk other-DMOS delta alone
ABS_RATES = (32000, 48000)            # the oracle writes uninitialised memory there (section 4.6 item 15): candidate only, absolute figures
MOS_MODEL = {("H3", 16000): MODEL16, ("H3", 8000): MODEL16, ("H4", 48000): MODEL48, ("H4", 32000): MODEL48,
             ("H4", 16000): MODEL16, ("H4", 8000): MODEL16, ("H8", 16000): MODEL16, ("H8", 8000): MODEL16,
             ("H9", 48000): MODEL48, ("H9", 32000): MODEL48, ("H9", 16000): MODEL16, ("H9", 8000): MODEL16, ("D1", 16000): MODEL16}
GATED_ERLE = {("H3", 16000), ("H3", 8000), ("H8", 16000), ("H8", 8000), ("H9", 16000)}
SET_LABEL = {"H8": "H-A4", "H9": "H-A5"}          # section 3i: H8 and H9 verdicts carry the gate name instead of H-A1/H-A2/H-A3
# Per-clip cap on M2 (dB) in the gated echo measure: docs/quality_gate_proposal.md section 3i, "Bound" bullet (maintainer's decision
# 2026-12-04): C fitted once to AECMOS echo saturation on development data by the rule written before the fit.  Not selected here.
M2_CAP = 36.0
M2_FRAME_S, M2_MAXLAG_S, M2_F0, M2_F1 = 0.032, 0.5, 100.0, 0.45
MARGIN = -0.05
_est, _sess = {}, {}


# ---------------------------------------------------------------- build and driver
def build(a):
    libdir = os.path.abspath(a.libdir)
    need = [c for c in (a.oracle, a.cand) if c != "bypass" and not os.path.exists(f"{libdir}/lib_{c}.so")]
    if need:
        subprocess.check_call([os.path.join(HERE, "build_host_libs.sh"), libdir] + need)
    exe = os.path.join(libdir, "aec_driver")
    src = os.path.join(HERE, "aec_driver.c")
    if not os.path.exists(exe) or os.path.getmtime(exe) < os.path.getmtime(src):
        subprocess.check_call(["gcc", "-O2", "-I" + os.path.join(HERE, "..", "src"), "-o", exe, src, "-ldl",
                               "-Wl,--no-as-needed", "-lm"])
    return exe, {nm: (None if c == "bypass" else f"{libdir}/lib_{c}.so") for nm, c in (("o", a.oracle), ("c", a.cand))}


def run_lib(so, rate, far, mic, tag):
    """int16 far/mic -> int16 output of the library (or the raw mic for bypass)."""
    if so is None:
        return mic.copy()
    f, m, o = (f"{CFG['work']}/{tag}.{x}" for x in ("far", "mic", "out"))
    far.astype("<i2").tofile(f)
    mic.astype("<i2").tofile(m)
    try:
        subprocess.run([CFG["driver"], so, str(rate), "2", f, m, o], check=True, capture_output=True)
        return np.fromfile(o, dtype="<i2")
    finally:
        for p in (f, m, o):
            if os.path.exists(p):
                os.remove(p)


def probe_mic(rate, seed=20261203):
    """Synthetic far-end-silent probe: modulated noise, about -25 dBFS RMS, 6 s (no held-out audio)."""
    rng = np.random.default_rng(seed)
    n = 6 * rate
    x = rng.standard_normal(n)
    env = np.abs(np.convolve(rng.standard_normal(n), np.ones(rate // 8) / (rate // 8), mode="same"))
    x = x * (0.3 + env / env.max())
    x = x / np.sqrt(np.mean(x ** 2)) * 10 ** (-25 / 20) * 32768
    return np.clip(np.round(x), -32768, 32767).astype(np.int16)


def corr_latency(mic, out, rate, a, b, maxlag):
    c = sps.correlate(out[a:b + maxlag].astype(float), mic[a:b].astype(float), mode="valid", method="fft")
    return int(np.argmax(c))


def measure_latencies(libs):
    """Per library and rate: latency (samples) and a function check on the probe: the output, advanced by the latency, must be a
    copy of the far-silent microphone (relative error < 0.2) and a second run must be identical.  A library that fails this at a
    rate does not process there (the shipped WebRTC wrapper returns the error of BufferFarend unchecked for frames of
    80/160 samples only, and leaves its output buffer unset at 32 and 48 kHz)."""
    lat, info = {}, {}
    for nm, so in libs.items():
        for rate in (16000, 8000, 32000, 48000):
            if so is None:
                lat[(nm, rate)] = 0
                info[(nm, rate)] = dict(rel=0.0, det=True, ok=True)
                continue
            m = probe_mic(rate)
            tag = f"probe_{nm}_{rate}_{os.getpid()}"
            o = run_lib(so, rate, np.zeros_like(m), m, tag)
            o2 = run_lib(so, rate, np.zeros_like(m), m, tag)
            k = corr_latency(m, o, rate, rate, len(m) - rate // 4 - rate // 10, rate // 10)
            n = len(m) - rate // 4
            z = np.concatenate([o[k:], np.zeros(k, o.dtype)]).astype(float)
            rel = float(np.sqrt(np.mean((z[:n] - m[:n]) ** 2) / np.mean(m[:n].astype(float) ** 2)))
            det = bool(np.array_equal(o, o2))
            lat[(nm, rate)] = k
            info[(nm, rate)] = dict(rel=rel, det=det, ok=bool(det and rel < 0.2))
    return lat, info


# ---------------------------------------------------------------- AECMOS
def load_aecmos():
    models = CFG["models"]
    spec = importlib.util.spec_from_file_location("aecmos_pinned", os.path.join(models, "aecmos.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    import onnxruntime as ort

    def factory(path, *args, **kw):          # same model and math as aecmos.py; session cached, one thread
        if path not in _sess:
            o = ort.SessionOptions()
            o.intra_op_num_threads = 1
            o.inter_op_num_threads = 1
            _sess[path] = ort.InferenceSession(path, o, providers=["CPUExecutionProvider"])
        return _sess[path]
    mod.ort = types.SimpleNamespace(InferenceSession=factory)
    return mod


def estimator(model):
    if model not in _est:
        mod = load_aecmos()
        _est[model] = mod.AECMOSEstimator(os.path.join(CFG["models"], model))
    return _est[model]


def mos(model, talk, lpb, mic, enh, mr, start_s):
    a = int(round(start_s * mr))
    n = min(len(lpb), len(mic), len(enh))
    sl = lambda x: np.asarray(x[a:n], dtype=np.float32)
    e = estimator(model)
    assert e.sampling_rate == mr
    return e.run(talk, sl(lpb), sl(mic), sl(enh))


# ---------------------------------------------------------------- one (pair, rate)
def rs(x, to, fr):
    return sps.resample_poly(x, to, fr) if to != fr else x


def to_i16(x):
    return np.clip(np.round(x * 32768), -32768, 32767).astype(np.int16)


def portion_start(scen, L, notes):
    """Start (s) of the scored portion for a clip of L seconds."""
    if scen == "farend-singletalk":
        return L / 2
    if scen == "doubletalk":
        if L > 15:
            return L - (L - 15) / 2
        notes.append("dt<=15s:whole")
        return 0.0
    return 0.0


def lag_nst(out, mic, rate):
    c = sps.correlate(out.astype(float), mic.astype(float), mode="full", method="fft")
    lags = np.arange(-(len(mic) - 1), len(out))
    m = (lags >= 0) & (lags <= rate // 10)
    return int(lags[m][np.argmax(c[m])])


# ---------------------------------------------------------------- M2 (copied verbatim from scripts/echo_measure_study.py; only sc.ERLE_FLOOR -> ERLE_FLOOR)
def align_far(mic, far, rate):
    """Delay d (samples, 0..500 ms) maximising |sum_t mic[t] far[t-d]| over the whole clip."""
    n = len(mic)
    N = 1 << int(np.ceil(np.log2(2 * n)))
    X = np.fft.rfft(mic.astype(np.float64), N)
    Y = np.fft.rfft(far.astype(np.float64), N)
    r = np.fft.irfft(X * np.conj(Y), N)[:int(round(M2_MAXLAG_S * rate)) + 1]
    return int(np.argmax(np.abs(r)))


def delayed(far, d, n):
    return np.concatenate([np.zeros(d), far.astype(np.float64)])[:n]


def _frames(x, nper):
    hop = nper // 2
    idx = np.arange(0, len(x) - nper + 1, hop)
    w = sps.get_window("hann", nper)
    return np.array([x[i:i + nper] * w for i in idx]), w


def m2_powers(far_al, sigs, rate):
    """far_al and each of sigs: float arrays of the scored portion.  Returns the far-coherent band power of each signal and the floor."""
    nper = int(round(M2_FRAME_S * rate))
    Fx, w = _frames(far_al, nper)
    X = np.fft.rfft(Fx, axis=1)
    K = X.shape[0]
    norm = 2.0 / np.sum(w) ** 2                                     # one-sided 'spectrum' scaling: sum over bins ~ mean square
    Sxx = np.mean(np.abs(X) ** 2, axis=0)
    f = np.fft.rfftfreq(nper, 1.0 / rate)
    band = (f >= M2_F0) & (f <= M2_F1 * rate)
    out = []
    for s in sigs:
        Fy, _ = _frames(s, nper)
        Y = np.fft.rfft(Fy, axis=1)
        Syy = np.mean(np.abs(Y) ** 2, axis=0)
        Sxy = np.mean(X * np.conj(Y), axis=0)
        g2 = np.abs(Sxy) ** 2 / np.maximum(Sxx * Syy, 1e-300)
        g2 = (g2 - 1.0 / K) / (1.0 - 1.0 / K)           # amendment 1 to the study: no clip at 0
        out.append(float(np.sum((g2 * Syy * norm)[band])))
    floor = float(np.sum(band) * np.sum(w ** 2) * norm * ERLE_FLOOR)   # E|X|^2 = sum w^2 for unit-variance white noise
    return out, floor


def m2_erle(far_al, mic, z, a, rate, info=None):
    (pm, po), floor = m2_powers(far_al[a:], [mic[a:].astype(np.float64), z[a:].astype(np.float64)], rate)
    if info is not None:
        info["mic_le_floor"] = int(pm <= floor)
    return 10 * np.log10(max(pm, 1e-30) / max(po, floor))


def job(args):
    row, rate = args
    res = dict(set=row["set"], subset=row["subset"], pair=row["pair"], rate=rate, err="")
    notes = []
    try:
        lpb, fs1 = sf.read(row["lpb"], dtype="float64")
        mic, fs2 = sf.read(row["mic"], dtype="float64")
        if lpb.ndim > 1 or mic.ndim > 1:
            raise ValueError("not mono")
        if fs1 != fs2:
            raise ValueError(f"rate mismatch {fs1} {fs2}")
        fs = fs1
        if len(lpb) != len(mic):
            notes.append(f"len lpb {len(lpb)} mic {len(mic)}")
            n0 = min(len(lpb), len(mic))
            lpb, mic = lpb[:n0], mic[:n0]
        L = len(mic) / fs
        start_s = float(row["scored_from_s"]) if row.get("scored_from_s") not in (None, "") else portion_start(row["subset"], L, notes)   # D1: explicit (gate section 3r amendment 1)
        scen = SCEN[row["subset"]]
        lpb_r, mic_r = to_i16(rs(lpb, rate, fs)), to_i16(rs(mic, rate, fs))
        n = len(mic_r)
        a = int(round(start_s * rate))
        tag = f"{row['set']}_{row['pair']}_{rate}".replace("/", "_")
        res.update(scen=scen, n=n, dur_s=round(L, 3), start_s=round(start_s, 3), native=fs)
        e_in = float(np.sum(mic_r[a:].astype(np.float64) ** 2))
        res["erle_raw_in"] = e_in
        mr = 48000 if MOS_MODEL[(row["set"], rate)] == MODEL48 else 16000
        model = MOS_MODEL[(row["set"], rate)]
        res["model"] = model
        lpb_m, mic_m = to_i16(rs(lpb, mr, fs)).astype(np.float64) / 32768, to_i16(rs(mic, mr, fs)).astype(np.float64) / 32768
        far_al = None
        if scen == "st":
            d = align_far(mic_r, lpb_r, rate)           # once per clip, from the raw microphone (not from any library output)
            far_al = delayed(lpb_r, d, n)
            res["align_ms"] = 1000.0 * d / rate
        for nm in ("c" if rate in ABS_RATES else "oc"):
            y = run_lib(CFG["libs"][nm], rate, lpb_r, mic_r, f"{tag}_{nm}")
            if len(y) != n:
                raise ValueError(f"output length {len(y)} != {n}")
            lat = CFG["lat"][(nm, rate)]
            z = np.concatenate([y[lat:], np.zeros(lat, y.dtype)])
            res["lat_" + nm] = lat
            if scen == "nst":
                res["lag_" + nm] = lag_nst(y, mic_r, rate) if CFG["libs"][nm] is not None else 0
            eo = float(np.sum(z[a:].astype(np.float64) ** 2))
            N = n - a
            res["erle_" + nm] = 10 * np.log10(max(e_in, 1.0) / max(eo, ERLE_FLOOR * N))
            if far_al is not None:
                res["m2_" + nm] = m2_erle(far_al, mic_r, z, a, rate)
            enh = rs(z.astype(np.float64) / 32768, mr, rate)
            try:
                echo, other = mos(model, scen, lpb_m, mic_m, enh, mr, start_s)
                res["echo_" + nm], res["other_" + nm] = echo, other
            except Exception as ex:
                res["echo_" + nm] = res["other_" + nm] = np.nan
                res["err"] += f"aecmos {nm}: {type(ex).__name__} {ex}; "
    except Exception as ex:
        res["err"] += f"{type(ex).__name__}: {ex}"
    res["note"] = "; ".join(notes)
    return res


# ---------------------------------------------------------------- data and noise level
def load_pairs(data, name):
    df = pd.read_csv(f"{data}/{name}/index.csv", dtype=str, keep_default_na=False)
    skipped = int((df.subset == "enrl").sum())          # H9: personalised-track enrolment clips, not AEC test material
    df = df[df.subset != "enrl"]
    rows, bad = [], []
    for (sub, pid), g in df.groupby(["subset", "pair_id"]):
        r = {k: v for k, v in zip(g.role, g.path)}
        if len(g) != 2 or set(r) != {"mic", "lpb"} or sub not in SCEN:
            bad.append((sub, pid))
            continue
        rows.append(dict(set=name, subset=sub, pair=f"{sub}/{pid}", lpb=f"{data}/{name}/{r['lpb']}", mic=f"{data}/{name}/{r['mic']}",
                         scored_from_s=(g["scored_from_s"].iloc[0] if "scored_from_s" in g.columns else "")))
    return rows, bad, skipped


def noise_levels(rows_by_set):
    """Amendment 2 item 5: the noise level of the far-end single-talk mic clips, from the input only (scored half).
    Per clip: 10th percentile and median of the 20 ms frame RMS level (dBFS); then the distribution over clips."""
    out, lines = {}, []
    for name, rows in rows_by_set.items():
        p10s, meds, fails = [], [], 0
        for r in rows:
            if r["subset"] != "farend-singletalk":
                continue
            try:
                x, fs = sf.read(r["mic"], dtype="float64")
                x = x[len(x) // 2:]
                k = int(round(0.02 * fs))
                f = x[:len(x) // k * k].reshape(-1, k)
                lv = 10 * np.log10(np.mean(f ** 2, axis=1) + 1e-12)
                p10s.append(np.percentile(lv, 10))
                meds.append(np.median(lv))
            except Exception:
                fails += 1
        if p10s:
            q = lambda v: "min %.1f  p10 %.1f  p25 %.1f  median %.1f  p75 %.1f  max %.1f" % tuple(np.percentile(v, [0, 10, 25, 50, 75, 100]))
            lines.append(f"{name} far-end single-talk mic, last half, 20 ms frame levels (dBFS), {len(p10s)} clips ({fails} unreadable):")
            lines.append(f"  per-clip 10th-percentile frame level, over clips: {q(p10s)}")
            lines.append(f"  per-clip median frame level, over clips:          {q(meds)}")
            out[name] = dict(n=len(p10s), p10_median=float(np.median(p10s)), level_median=float(np.median(meds)))
    return lines, out


# ---------------------------------------------------------------- statistics
def boot(x):
    rng = np.random.default_rng(SEED)
    x = np.asarray(x, dtype=float)
    n = len(x)
    m = x[rng.integers(0, n, (10000, n))].mean(1)
    return np.percentile(m, [2.5, 97.5])


def bstat(x):
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if len(x) == 0:
        return dict(n=0, mean=np.nan, med=np.nan, lo=np.nan, hi=np.nan)
    lo, hi = boot(x)
    return dict(n=len(x), mean=float(np.mean(x)), med=float(np.median(x)), lo=float(lo), hi=float(hi))


def fs_(s):
    return f"{s['mean']:+.4f} (median {s['med']:+.4f}) [{s['lo']:+.4f},{s['hi']:+.4f}]"


def make_report(r, lat, info, noise_lines, meta):
    L = []
    P = L.append
    ok = r[r.err == ""].copy()
    P("# AEC held-out scoring (H-A1, H-A2, H-A3)\n")
    for m in meta:
        P(m)
    P("\n## Noise level of the far-end single-talk microphone clips (from the input only, before any library output was scored)\n")
    L.extend(["    " + s for s in noise_lines] or ["    (not available)"])
    P("\n## Latency (samples), measured on the synthetic probe\n")
    for (nm, rate), v in sorted(lat.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        i = info.get((nm, rate), {})
        P(f"- {'oracle' if nm == 'o' else 'candidate'} {rate} Hz: {v}"
          + (f"  (probe: relative error {i['rel']:.3f}, repeatable {i['det']}, functional {i['ok']})" if i else ""))
    P("\n## Counts\n")
    for (s, rate), g in r.groupby(["set", "rate"]):
        P(f"- {s} {rate} Hz: {len(g)} rows, {int((g.err != '').sum())} failures; by scenario "
          + ", ".join(f"{k} {int(v)}" for k, v in g[g.err == ''].groupby('subset').size().items()))
    bad = r[r.err != ""]
    for b in bad.itertuples():
        P(f"  - FAIL {b.set} {b.rate} {b.pair}: {b.err}")
    for b in ok[ok.note != ""].itertuples():
        P(f"  - note {b.set} {b.rate} {b.pair}: {b.note}")
    ok["d_echo"] = ok.echo_c - ok.echo_o
    ok["d_other"] = ok.other_c - ok.other_o
    ok["d_erle"] = ok.erle_c - ok.erle_o
    has_m2 = "m2_c" in ok.columns
    if has_m2:
        for nm in ("o", "c"):
            if "m2_" + nm in ok.columns:
                ok["m2cap_" + nm] = ok["m2_" + nm].clip(upper=M2_CAP)
        ok["d_m2cap"] = ok.m2cap_c - ok.m2cap_o
    else:
        P("\nNote: this CSV has no m2 columns (an older run): the echo measure below is the whole-portion ERLE, as before.")
    verdict = []
    h8_m2, h8_ok = [], []
    for s in ("H3", "H4", "H8", "H9"):
        for rate in RATES[s]:
            g = ok[(ok.set == s) & (ok.rate == rate)]
            if not len(g):
                continue
            mos_gated = (s, rate) in GATED_MOS
            a13 = (s, rate) in A13_ROWS
            h3 = SET_LABEL.get(s, "H-A3")
            if rate in ABS_RATES:
                P(f"\n## {s} at {rate} Hz  (candidate only, absolute figures, report-only; the oracle is not run at this rate)\n")
                for sub in SCEN_ORDER:
                    h = g[g.subset == sub]
                    if not len(h):
                        continue
                    P(f"**{sub}**, n={len(h)}: echo-DMOS mean {h.echo_c.mean():.3f} median {h.echo_c.median():.3f}; other-DMOS mean {h.other_c.mean():.3f} median {h.other_c.median():.3f}"
                      + (f"; whole-portion ERLE median {h.erle_c.median():.2f} dB, mean {h.erle_c.mean():.2f} dB" if SCEN[sub] == "st" else "")
                      + (f"; M2 capped at {M2_CAP:g} dB median {h.m2cap_c.median():.2f} dB, uncapped median {h.m2_c.median():.2f} dB, at the cap {int((h.m2_c >= M2_CAP).sum())} of {len(h)}"
                         if SCEN[sub] == "st" and has_m2 else ""))
                st = g[g.subset == "farend-singletalk"]
                if len(st):
                    if has_m2:
                        verdict.append(f"{h3} ({s} {rate} Hz) M2: report-only, candidate median capped {st.m2cap_c.median():.2f} dB, uncapped {st.m2_c.median():.2f} dB")
                    verdict.append(f"{h3} ({s} {rate} Hz) whole-portion ERLE: report-only, candidate median {st.erle_c.median():.2f} dB")
                verdict.append(f"{h3} ({s} {rate} Hz) AECMOS ({MOS_MODEL[(s, rate)].split('_Stage')[0]}): report-only, absolute (see section above)")
                continue
            P(f"\n## {s} at {rate} Hz  (AECMOS {MOS_MODEL[(s, rate)].split('_Stage')[0]}: {'GATED' if mos_gated else 'report-only'}; {'M2' if has_m2 else 'ERLE'}: {'GATED' if (s, rate) in GATED_ERLE else 'report-only'})\n")
            lbs = {}
            for sub in SCEN_ORDER:
                h = g[g.subset == sub]
                if not len(h):
                    continue
                sc = SCEN[sub]
                P(f"**{sub}** ({sc}), n={len(h)}: echo oracle {h.echo_o.mean():.3f} candidate {h.echo_c.mean():.3f}; "
                  f"other oracle {h.other_o.mean():.3f} candidate {h.other_c.mean():.3f}")
                se, so = bstat(h.d_echo), bstat(h.d_other)
                gv = mos_gated or a13
                gtag = "  <- gated" if mos_gated else ("  <- gated (section 3i A13)" if a13 else "")
                if sc == "dt":
                    # section 3i amendment 3: (a) combined (echo+other)/2 per-clip delta, (b) other delta alone as a guard
                    sd = bstat((h.d_echo + h.d_other) / 2)
                    P(f"  - echo-DMOS delta {fs_(se)}  (separate, reported)")
                    P(f"  - other-DMOS delta {fs_(so)}{'  <- gated, guard ' + format(DT_OTHER_GUARD, '+.2f') if gv else '  (guard ' + format(DT_OTHER_GUARD, '+.2f') + ')'}")
                    P(f"  - combined (echo+other)/2 per-clip delta {fs_(sd)}{gtag}")
                    lbs[("dt", "combined")] = (sd["lo"], MARGIN)
                    lbs[("dt", "other (guard)")] = (so["lo"], DT_OTHER_GUARD)
                else:
                    P(f"  - echo-DMOS delta {fs_(se)}{gtag if sc == 'st' else ''}")
                    P(f"  - other-DMOS delta {fs_(so)}{gtag if sc == 'nst' else ''}")
                    if sc == "st":
                        lbs[(sc, "echo")] = (se["lo"], MARGIN)
                    if sc == "nst":
                        lbs[(sc, "other")] = (so["lo"], MARGIN)
                if sc == "st":
                    sr_ = bstat(h.d_erle)
                    if has_m2:
                        sm = bstat(h.d_m2cap)
                        P(f"  - M2 capped at {M2_CAP:g} dB (dB): oracle median {h.m2cap_o.median():.2f} candidate median {h.m2cap_c.median():.2f}; per-file delta {fs_(sm)}  <- gated" if (s, rate) in GATED_ERLE
                          else f"  - M2 capped at {M2_CAP:g} dB (dB): oracle median {h.m2cap_o.median():.2f} candidate median {h.m2cap_c.median():.2f}; per-file delta {fs_(sm)}")
                        P(f"  - M2 uncapped (dB): oracle median {h.m2_o.median():.2f} candidate median {h.m2_c.median():.2f}; clips at the cap (M2 >= {M2_CAP:g}): oracle {int((h.m2_o >= M2_CAP).sum())} of {len(h)}, candidate {int((h.m2_c >= M2_CAP).sum())} of {len(h)}")
                        P(f"  - whole-portion ERLE (dB), report-only: oracle median {h.erle_o.median():.2f} candidate median {h.erle_c.median():.2f}; per-file delta {fs_(sr_)}")
                    else:
                        P(f"  - ERLE (dB) oracle median {h.erle_o.median():.2f} candidate median {h.erle_c.median():.2f}; per-file delta {fs_(sr_)}")
                if sc == "nst" and "lag_o" in h:
                    for nm, nmx in (("o", "oracle"), ("c", "candidate")):
                        k = CFG_LAT(lat, nm, rate)
                        if k is None:              # report without --json: latency unknown, no lag check
                            P(f"  - {nmx} output-to-mic lag on near-end single talk: counts {h['lag_' + nm].value_counts().to_dict()} (latency unknown: pass --json)")
                            continue
                        bad_ = h[(h["lag_" + nm] - k).abs() > 2]
                        P(f"  - {nmx} output-to-mic lag on near-end single talk: known {k}, counts {h['lag_' + nm].value_counts().to_dict()}, flagged (>2 from known): {len(bad_)}")
            inval = ""
            if mos_gated or a13:
                p1 = all(v >= b for v, b in lbs.values())
                order = [("st", "echo"), ("dt", "combined"), ("dt", "other (guard)"), ("nst", "other")]
                detail = ", ".join(f"{k[0]} {k[1]} lb {lbs[k][0]:+.4f}" for k in order if k in lbs)
                nm = (SET_LABEL[s] + " H-A1") if s in SET_LABEL else ("H-A1" if mos_gated else "A13 H-A1")
                verdict.append(f"{nm} ({s} {rate} Hz): {'PASS' if p1 else 'FAIL'}  [{detail}]{inval}")
            st = g[g.subset == "farend-singletalk"]
            if len(st):
                if has_m2:
                    mo, mc = float(st.m2cap_o.median()), float(st.m2cap_c.median())
                    what = f"median M2 capped at {M2_CAP:g} dB"
                else:
                    mo, mc = float(st.erle_o.median()), float(st.erle_c.median())
                    what = "median ERLE"
                p2 = mc >= mo - 3.0
                nm = "H-A2" if s == "H3" else "H-A3 (16/8 kHz row vs oracle)"
                gated = (s, rate) in GATED_ERLE
                if s == "H8":              # H-A4's H-A2 part: one verdict over the 16 and 8 kHz rows (both gated), emitted below
                    h8_m2.append(f"{rate} Hz {'pass' if p2 else 'fail'}: {what} oracle {mo:.2f} dB, candidate {mc:.2f} dB, difference {mc - mo:+.2f} dB")
                    h8_ok.append(p2)
                else:
                    if s == "H9":
                        nm = "H-A5 H-A2"
                    verdict.append(f"{nm} ({s} {rate} Hz): {'PASS' if p2 else 'FAIL'}  [{what} oracle {mo:.2f} dB, candidate {mc:.2f} dB, "
                                   f"difference {mc - mo:+.2f} dB, bound -3]" + ("" if gated else "  (report-only)") + inval)
                    if a13:
                        verdict.append(f"A13 H-A2 ({s} {rate} Hz): {'PASS' if p2 else 'FAIL'}  [{what} oracle {mo:.2f} dB, candidate {mc:.2f} dB, "
                                       f"difference {mc - mo:+.2f} dB, bound -3]  (section 3i A13 view)")
            if not mos_gated:
                verdict.append(f"AECMOS ({s} {rate} Hz): report-only")
        if s == "H8" and h8_ok:
            verdict.append(f"H-A4 H-A2 (H8 16000/8000 Hz): {'PASS' if all(h8_ok) else 'FAIL'}  [{'; '.join(h8_m2)}; bound -3]")
    P("\n## Verdicts\n")
    for v in verdict:
        P("- " + v)
    gated = [v for v in verdict if "report-only" not in v]
    P("\nGated: " + ("ALL PASS" if all("PASS" in v for v in gated) else "FAIL") + f" ({sum('PASS' in v for v in gated)} of {len(gated)})")
    return "\n".join(L)


def CFG_LAT(lat, nm, rate):
    return lat.get((nm, rate))


# ---------------------------------------------------------------- main
def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def check_models(models):
    man = json.load(open(os.path.join(HERE, "holdout_manifest.json")))["sets"]["models"]["files"]
    for e in man:
        if e["name"] in ("aecmos.py", MODEL16, MODEL48):
            if sha(os.path.join(models, e["name"])) != e["sha256"]:
                raise SystemExit("model hash mismatch: " + e["name"])


def cmd_score(a):
    data = os.path.abspath(a.data)
    work = os.path.abspath(a.work)
    os.makedirs(work, exist_ok=True)
    models = os.path.abspath(a.models or f"{data}/models")
    check_models(models)
    exe, libs = build(a)
    CFG.update(work=work, driver=exe, libs=libs, models=models)
    sets = a.sets.split(",")
    rows_by_set, meta = {}, []
    for s in sets:
        rows, bad, skipped = load_pairs(data, s)
        if a.limit:
            rows = rows[::max(1, len(rows) // a.limit)][:a.limit]
        rows_by_set[s] = rows
        meta.append(f"- {s}: {len(rows)} pairs ({len(bad)} unpaired or unknown-scenario entries skipped: {bad[:5]})"
                    + (f"; {skipped} enrl (enrolment) index entries skipped explicitly" if skipped else ""))
    # amendment 2 item 5: noise level of the far-end single-talk clips, from the input only, before any output is scored
    noise_lines, noise = noise_levels(rows_by_set)
    print("\n".join(noise_lines), flush=True)
    lat, info = measure_latencies(libs)
    print("latencies:", {f"{'oracle' if k[0] == 'o' else 'cand'} {k[1]}": v for k, v in sorted(lat.items())}, flush=True)
    print("probe:", {f"{'oracle' if k[0] == 'o' else 'cand'} {k[1]}": v for k, v in sorted(info.items())}, flush=True)
    CFG["lat"] = lat
    meta.append(f"- oracle {a.oracle}, candidate {a.cand}; data {data}; jobs {a.jobs}; models checked against holdout_manifest.json")
    jobs = [(r, rate) for s in sets for r in rows_by_set[s] for rate in RATES[s]]
    t = time.time()
    with Pool(a.jobs) as p:
        res = p.map(job, jobs, chunksize=1)
    dt = time.time() - t
    r = pd.DataFrame(res).sort_values(["set", "rate", "pair"], kind="stable").reset_index(drop=True)
    for c in ("erle_raw_in",):
        r = r.drop(columns=c)
    r.to_csv(a.out + ".csv", index=False, float_format="%.6f")
    print(f"done {len(res)} jobs in {dt:.0f} s -> {a.out}.csv", flush=True)
    meta.append(f"- {len(res)} (pair, rate) jobs, {dt:.0f} s wall")
    with open(a.out + ".md", "w") as f:
        f.write(make_report(r, lat, info, noise_lines, meta) + "\n")
    json.dump({"lat": {f"{k[0]}_{k[1]}": v for k, v in lat.items()}, "info": {f"{k[0]}_{k[1]}": v for k, v in info.items()}, "noise": noise}, open(a.out + ".json", "w"))
    print(open(a.out + ".md").read())


def cmd_report(a):
    r = pd.read_csv(a.csv, keep_default_na=False, na_values=[""])
    r["err"] = r.err.fillna("")
    r["note"] = r.note.fillna("")
    j = json.load(open(a.json)) if a.json else {"lat": {}, "noise": {}}
    lat = {(k.split("_")[0], int(k.split("_")[1])): v for k, v in j["lat"].items()}
    info = {(k.split("_")[0], int(k.split("_")[1])): v for k, v in j.get("info", {}).items()}
    print(make_report(r, lat, info, [], ["- report regenerated from CSV"]))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "report":
        ap = argparse.ArgumentParser()
        ap.add_argument("cmd")
        ap.add_argument("--csv", required=True)
        ap.add_argument("--json", default=None)
        cmd_report(ap.parse_args())
        return
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--libdir", required=True)
    ap.add_argument("--oracle", default="475278e")
    ap.add_argument("--cand", required=True, help="commit, or 'bypass' (raw microphone)")
    ap.add_argument("--out", required=True, help="prefix of the .csv, .md and .json outputs")
    ap.add_argument("--work", required=True)
    ap.add_argument("--sets", default="H3,H4")
    ap.add_argument("--models", default=None)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    cmd_score(ap.parse_args())


if __name__ == "__main__":
    main()
