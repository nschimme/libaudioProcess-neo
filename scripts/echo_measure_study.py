#!/usr/bin/env python3
"""Echo-measure study of docs/quality_gate_proposal.md section 3i ("Echo-measure study").  Development data only (H3, H4); never H8/H9.
Not a gate.  Subcommands: validate (synthetic M2 checks, no audio), check (M0 against the scorer's own job), run, analyze.

Measures (per far-end single-talk clip, scored portion = last half, int16 scale, output advanced by the probe latency):
  M0 whole-portion ERLE (identical to score_holdout_aec.job).
  M1 echo-present-frame ERLE (the withdrawn draft of amendment 2; frame_energy / echo_present copied verbatim from that draft).
  M2 far-coherent ERLE (section 3i): far aligned to the mic by the peak of |cross-correlation| over lags 0-500 ms (whole clip);
     Welch (Hann, 32 ms, 50 % overlap) over the scored portion; bias-corrected coherence (g2 - 1/K)/(1 - 1/K), not clipped (amendment 1 to the study);
     far-coherent power = sum over 100 Hz..0.45 fs of g'2 * S; M2 = 10 log10(P_mic / max(P_out, floor)); floor = band power of white
     noise of 1 LSB^2 in the same Welch normalisation.
"""
import os
os.environ.setdefault("OMP_NUM_THREADS", "1")
import sys, time, json, importlib.util, subprocess
sys.dont_write_bytecode = True
import numpy as np, pandas as pd, soundfile as sf, scipy.signal as sps
from scipy.stats import spearmanr, rankdata
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("sc", os.path.join(HERE, "score_holdout_aec.py"))
sc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sc)

ROOT = "/home/nschimme/.cache/libaudioprocess-aec-r2"
STUDY = ROOT + "/study"
DATA = "/home/nschimme/.cache/libaudioprocess-holdout"
MODELS = DATA + "/models"
SEED = 20261203
NBOOT = 10000
NCLIPS = 50
BUILDS = ["o", "f", "a", "c", "cn", "od", "bp"]            # oracle, fde2665, add2ff9, 1f9ccdc, rejected CN+OD, rejected OD-only, bypass
LIBFILE = {"o": "lib_475278e.so", "f": "lib_fde2665.so", "a": "lib_add2ff9.so", "c": "lib_1f9ccdc.so",
           "cn": "lib_rej_with_cn.so", "od": "lib_rej_od_only.so", "bp": None}
GROUPS = [("H3", 16000), ("H3", 8000), ("H4", 16000)]
EP_FRAME_S, EP_PCT, EP_DB, EP_MIN = 0.02, 10, 10.0, 50
M2_FRAME_S, M2_MAXLAG_S, M2_F0, M2_F1 = 0.032, 0.5, 100.0, 0.45


# ---------------------------------------------------------------- M1 (verbatim from the withdrawn draft)
def frame_energy(x, k):
    x = x.astype(np.float64)
    return np.sum(x[:len(x) // k * k].reshape(-1, k) ** 2, axis=1)


def echo_present(mic, a, rate):
    k = int(round(EP_FRAME_S * rate))
    floor = np.percentile(frame_energy(mic, k), EP_PCT)
    em = frame_energy(mic[a:], k)
    sel = np.nonzero(em >= floor * 10 ** (EP_DB / 10))[0]
    return k, sel, 10 * np.log10(floor / k / 32768.0 ** 2 + 1e-20)


def m1_erle(mic, z, a, rate):
    k, sel, _ = echo_present(mic, a, rate)
    if len(sel) < EP_MIN:
        return np.nan, len(sel)
    ei = float(np.sum(frame_energy(mic[a:], k)[sel]))
    eo = float(np.sum(frame_energy(z[a:], k)[sel]))
    return 10 * np.log10(max(ei, 1.0) / max(eo, sc.ERLE_FLOOR * k * len(sel))), len(sel)


# ---------------------------------------------------------------- M2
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
    floor = float(np.sum(band) * np.sum(w ** 2) * norm * sc.ERLE_FLOOR)   # E|X|^2 = sum w^2 for unit-variance white noise
    return out, floor


def m2_erle(far_al, mic, z, a, rate, info=None):
    (pm, po), floor = m2_powers(far_al[a:], [mic[a:].astype(np.float64), z[a:].astype(np.float64)], rate)
    if info is not None:
        info["mic_le_floor"] = int(pm <= floor)
    return 10 * np.log10(max(pm, 1e-30) / max(po, floor))


# ---------------------------------------------------------------- one clip, all builds
def job(args):
    sname, rate, pid, lf, mf = args
    res = []
    lpb, fs1 = sf.read(lf, dtype="float64")
    mic, fs2 = sf.read(mf, dtype="float64")
    assert fs1 == fs2 and lpb.ndim == 1 and mic.ndim == 1
    fs = fs1
    n0 = min(len(lpb), len(mic))
    lpb, mic = lpb[:n0], mic[:n0]
    L = n0 / fs
    start_s = sc.portion_start("farend-singletalk", L, [])
    far_r, mic_r = sc.to_i16(sc.rs(lpb, rate, fs)), sc.to_i16(sc.rs(mic, rate, fs))
    n = len(mic_r)
    a = int(round(start_s * rate))
    e_in = float(np.sum(mic_r[a:].astype(np.float64) ** 2))
    d = align_far(mic_r, far_r, rate)
    far_al = delayed(far_r, d, n)
    mr = 16000
    model = sc.MODEL16
    lpb_m, mic_m = sc.to_i16(sc.rs(lpb, mr, fs)).astype(np.float64) / 32768, sc.to_i16(sc.rs(mic, mr, fs)).astype(np.float64) / 32768
    for nm in BUILDS:
        tag = f"st_{sname}_{pid}_{rate}_{nm}_{os.getpid()}"
        y = sc.run_lib(sc.CFG["libs"][nm], rate, far_r, mic_r, tag)
        assert len(y) == n
        lat = sc.CFG["lat"][(nm, rate)]
        z = np.concatenate([y[lat:], np.zeros(lat, y.dtype)])
        eo = float(np.sum(z[a:].astype(np.float64) ** 2))
        N = n - a
        m0 = 10 * np.log10(max(e_in, 1.0) / max(eo, sc.ERLE_FLOOR * N))
        m1, nsel = m1_erle(mic_r, z, a, rate)
        inf = {}
        m2 = m2_erle(far_al, mic_r, z, a, rate, inf)
        enh = sc.rs(z.astype(np.float64) / 32768, mr, rate)
        echo, other = sc.mos(model, "st", lpb_m, mic_m, enh, mr, start_s)
        res.append(dict(set=sname, rate=rate, pair=pid, build=nm, m0=m0, m1=m1, ep_frames=nsel, m2=m2, mic_le_floor=inf['mic_le_floor'], echo=echo, other=other,
                        lat=lat, align_ms=1000.0 * d / rate, start_s=start_s))
    return res


def pairs(setname, n=NCLIPS):
    """First n far-end single-talk pairs sorted by pair id (as diag/common.pairs of the development tools)."""
    df = pd.read_csv(f"{DATA}/{setname}/index.csv", dtype=str, keep_default_na=False)
    df = df[df["subset"] == "farend-singletalk"]
    out = []
    for pid in sorted(df.pair_id.unique())[:n]:
        g = df[df.pair_id == pid]
        d = {x.role: f"{DATA}/{setname}/{x.path}" for x in g.itertuples()}
        out.append((pid, d["lpb"], d["mic"]))
    return out


def setup(work):
    os.makedirs(work, exist_ok=True)
    sc.check_models(MODELS)
    exe = f"{STUDY}/lib/aec_driver"
    src = os.path.join(HERE, "aec_driver.c")
    if not os.path.exists(exe) or os.path.getmtime(exe) < os.path.getmtime(src):
        subprocess.check_call(["gcc", "-O2", "-I" + os.path.join(HERE, "..", "src"), "-o", exe, src, "-ldl", "-Wl,--no-as-needed", "-lm"])
    libs = {nm: (None if f is None else f"{STUDY}/lib/{f}") for nm, f in LIBFILE.items()}
    sc.CFG.update(work=work, driver=exe, libs=libs, models=MODELS)
    lat, info = sc.measure_latencies(libs)
    sc.CFG["lat"] = lat
    return lat, info


# ---------------------------------------------------------------- run
def cmd_run(out, jobs=4):
    t0 = time.time()
    lat, info = setup(STUDY + "/work")
    print("latencies:", {f"{k[0]} {k[1]}": v for k, v in sorted(lat.items()) if k[1] in (16000, 8000)}, flush=True)
    print("probe ok:", {f"{k[0]} {k[1]}": v["ok"] for k, v in sorted(info.items()) if k[1] in (16000, 8000)}, flush=True)
    json.dump({f"{k[0]}_{k[1]}": v for k, v in lat.items()}, open(out + "_lat.json", "w"))
    jl = [(s, rate, pid, lf, mf) for s, rate in GROUPS for pid, lf, mf in pairs(s)]
    with Pool(jobs) as p:
        res = p.map(job, jl, chunksize=1)
    r = pd.DataFrame([x for rr in res for x in rr])
    r.to_csv(out + ".csv", index=False, float_format="%.6f")
    print(f"run: {len(jl)} clips x {len(BUILDS)} builds in {time.time() - t0:.0f} s -> {out}.csv", flush=True)


# ---------------------------------------------------------------- M0 check against the scorer's own job
def cmd_check(nclips=6):
    lat, _ = setup(STUDY + "/work")
    rows = []
    for s, rate in GROUPS[:2]:
        for pid, lf, mf in pairs(s, nclips):
            r = sc.job((dict(set=s, subset="farend-singletalk", pair=f"farend-singletalk/{pid}", lpb=lf, mic=mf), rate))
            mine = job((s, rate, pid, lf, mf))
            md = {x["build"]: x for x in mine}
            rows.append((s, rate, pid, r["erle_o"], md["o"]["m0"], r["erle_c"], md["c"]["m0"], r["echo_o"], md["o"]["echo"], r["echo_c"], md["c"]["echo"]))
    d = pd.DataFrame(rows, columns="set rate pair so mo sc mc eo_s eo_m ec_s ec_m".split())
    print(d.to_string())
    print("max |M0 - scorer| oracle %.3g cand %.3g; max |echo - scorer| oracle %.3g cand %.3g" % (
        (d.so - d.mo).abs().max(), (d.sc - d.mc).abs().max(), (d.eo_s - d.eo_m).abs().max(), (d.ec_s - d.ec_m).abs().max()))


# ---------------------------------------------------------------- synthetic validation of M2
def synth_far(rate, secs=20, seed=1):
    rng = np.random.default_rng(seed)
    n = secs * rate
    x = rng.standard_normal(n)
    b, aa = sps.butter(2, [200 / (rate / 2), 3500 / (rate / 2)], btype="band")
    x = sps.lfilter(b, aa, x)
    env = np.abs(np.convolve(rng.standard_normal(n), np.ones(rate // 10) / (rate // 10), mode="same"))
    x = x * (0.2 + env / env.max())
    return x / np.sqrt(np.mean(x ** 2)) * 3000.0


def cmd_validate():
    rng = np.random.default_rng(7)
    lines = []
    for rate in (16000, 8000):
        far = synth_far(rate)
        n = len(far)
        a = n // 2
        noise = lambda sd: rng.standard_normal(n) * sd
        # 1: aligned far = mic
        d1 = align_far(far, far, rate)
        fa = delayed(far, d1, n)
        lines.append(f"{rate} Hz: far = mic: alignment {d1} samples; M2 bypass {m2_erle(fa, far, far, a, rate):+.3f} dB")
        for snr in (-10, -20, -30):
            o = far + noise(3000.0 * 10 ** (snr / 20))
            lines.append(f"{rate} Hz: output = mic + independent noise ({snr} dB re mic): M2 {m2_erle(fa, far, o, a, rate):+.3f} dB")
        lines.append(f"{rate} Hz: output = 0.1 * mic: M2 {m2_erle(fa, far, 0.1 * far, a, rate):+.3f} dB (expected 20)")
        # delayed echo, 200 ms, with a short decaying room response and independent near noise
        dly = int(0.2 * rate)
        h = rng.standard_normal(int(0.03 * rate)) * np.exp(-np.arange(int(0.03 * rate)) / (0.008 * rate))
        h[0] = 3.0
        e = np.convolve(far, h)[:n]
        e = e / np.sqrt(np.mean(e ** 2)) * 2000.0
        mic = np.concatenate([np.zeros(dly), e])[:n] + noise(300.0)
        d2 = align_far(mic, far, rate)
        fa2 = delayed(far, d2, n)
        lines.append(f"{rate} Hz: echo delayed 200 ms (+ near noise 300 rms): alignment {d2} samples = {1000.0 * d2 / rate:.1f} ms (expected {dly})")
        lines.append(f"{rate} Hz: delayed echo: M2 bypass {m2_erle(fa2, mic, mic, a, rate):+.3f} dB; output = 0.1*mic {m2_erle(fa2, mic, 0.1 * mic, a, rate):+.3f} dB; "
                     f"output = mic + independent noise (-10 dB) {m2_erle(fa2, mic, mic + noise(0.3 * np.std(mic)), a, rate):+.3f} dB; "
                     f"output = only the noise (echo removed) {m2_erle(fa2, mic, mic - np.concatenate([np.zeros(dly), e])[:n], a, rate):+.3f} dB")
        lines.append(f"{rate} Hz: no alignment (d=0) on the delayed echo, bypass: {m2_erle(far, mic, mic, a, rate):+.3f} dB; 0.1*mic {m2_erle(far, mic, 0.1 * mic, a, rate):+.3f} dB "
                     f"(shows why alignment is needed)")
    print("\n".join(lines))


# ---------------------------------------------------------------- analysis
def spear(x, y):
    m = np.isfinite(x) & np.isfinite(y)
    if m.sum() < 5:
        return np.nan
    return float(np.corrcoef(rankdata(x[m]), rankdata(y[m]))[0, 1])


def build_arrays(r):
    """Per group: delta arrays (clips x non-oracle builds) for each measure, and AECMOS echo delta; plus level arrays (clips x builds)."""
    G = {}
    nb = [b for b in BUILDS if b != "o"]
    for s, rate in GROUPS:
        g = r[(r["set"] == s) & (r.rate == rate)]
        pids = sorted(g.pair.unique())
        lev, dl = {}, {}
        for m in ("m0", "m1", "m2", "echo"):
            P = g.pivot(index="pair", columns="build", values=m).loc[pids, BUILDS]
            lev[m] = P.values
            dl[m] = (P[nb].values - P[["o"]].values)
        G[(s, rate)] = dict(pids=pids, lev=lev, dl=dl)
    return G


def corr_set(G, idx, groups, m):
    xs, ys = [], []
    for k in groups:
        i = idx[k]
        xs.append(G[k]["dl"][m][i].ravel())
        ys.append(G[k]["dl"]["echo"][i].ravel())
    return spear(np.concatenate(xs), np.concatenate(ys))


def cmd_analyze(csv, out):
    r = pd.read_csv(csv)
    G = build_arrays(r)
    keys = list(G)
    full = {k: np.arange(len(G[k]["pids"])) for k in keys}
    meas = ["m0", "m1", "m2"]
    sets = [[k] for k in keys] + [keys]
    names = [f"{k[0]} {k[1] // 1000} kHz" for k in keys] + ["pooled"]
    point = {(nm, m): corr_set(G, full, g, m) for nm, g in zip(names, sets) for m in meas}
    rng = np.random.default_rng(SEED)
    boots = {(nm, m): np.empty(NBOOT) for nm in names for m in meas}
    for b in range(NBOOT):
        idx = {k: rng.integers(0, len(G[k]["pids"]), len(G[k]["pids"])) for k in keys}
        for nm, g in zip(names, sets):
            for m in meas:
                boots[(nm, m)][b] = corr_set(G, idx, g, m)
    ci = lambda v: tuple(np.nanpercentile(v, [2.5, 97.5]))
    L = []
    P = L.append
    P("## Echo-measure study (scripts/echo_measure_study.py)")
    P(f"\nSpearman over (clip, build other than the oracle) of the per-clip measure delta against the oracle vs the AECMOS echo-DMOS delta; "
      f"builds: fde2665, add2ff9, 1f9ccdc, rejected CN+OD, rejected OD-only, bypass; {NBOOT} bootstrap resamples over clips (seed {SEED}), "
      f"clips resampled within each (set, rate) group, all builds of a clip together, pooled rows use the same draws; 95 % percentile intervals.\n")
    P("| group | n pairs M0/M1/M2 | M0 | M1 | M2 | M1 - M0 | M2 - M0 |")
    P("|---|---|---|---|---|---|---|")
    diff = {}
    for nm, g in zip(names, sets):
        npairs = []
        for m in meas:
            c = 0
            for k in g:
                x, y = G[k]["dl"][m].ravel(), G[k]["dl"]["echo"].ravel()
                c += int((np.isfinite(x) & np.isfinite(y)).sum())
            npairs.append(c)
        cells = [f"{point[(nm, m)]:+.3f} [{ci(boots[(nm, m)])[0]:+.3f}, {ci(boots[(nm, m)])[1]:+.3f}]" for m in meas]
        ds = []
        for m in ("m1", "m2"):
            dv = boots[(nm, m)] - boots[(nm, "m0")]
            diff[(nm, m)] = (point[(nm, m)] - point[(nm, "m0")], ci(dv))
            ds.append(f"{diff[(nm, m)][0]:+.3f} [{diff[(nm, m)][1][0]:+.3f}, {diff[(nm, m)][1][1]:+.3f}]")
        P(f"| {nm} | {npairs[0]}/{npairs[1]}/{npairs[2]} | " + " | ".join(cells + ds) + " |")
    # decision
    pooled = {m: point[("pooled", m)] for m in meas}
    best = max(meas, key=lambda m: pooled[m])
    P(f"\n**Decision (pooled).** Pooled correlations: M0 {pooled['m0']:+.3f}, M1 {pooled['m1']:+.3f}, M2 {pooled['m2']:+.3f}. Highest: {best.upper()}.")
    if best == "m0":
        outcome = "M0 has the highest pooled correlation: M0 stays."
    else:
        dd, (lo, hi) = diff[("pooled", best)]
        ok1, ok2 = dd >= 0.10, lo > 0
        outcome = (f"{best.upper()} exceeds M0 by {dd:+.3f} (needs >= 0.10: {'yes' if ok1 else 'no'}); interval of the difference [{lo:+.3f}, {hi:+.3f}] "
                   f"(excludes 0: {'yes' if ok2 else 'no'}). " + (f"{best.upper()} replaces M0 in H-A2." if ok1 and ok2 else "M0 stays."))
    P(outcome)
    mx = max(pooled.values())
    P(f"Highest pooled correlation {mx:+.3f}: " + ("a measure reaches 0.30 (the maintainer-escalation condition does not apply)." if mx >= 0.30
      else "NO measure reaches 0.30 pooled: per the rule the result goes to the maintainer before any change."))
    P("Per (set, rate) groups reaching 0.30: " + "; ".join(f"{nm}: " + ("/".join(m.upper() for m in meas if point[(nm, m)] >= 0.30) or "none") for nm in names[:3]))
    # medians and levels
    P("\n### Per-build medians and mean AECMOS echo (descriptive; M1 excludes clips with < 1 s of echo-present frames)\n")
    P("| group | build | M0 median | M1 median | M2 median | mean AECMOS echo | mean AECMOS other |")
    P("|---|---|---|---|---|---|---|")
    for s, rate in GROUPS:
        g = r[(r["set"] == s) & (r.rate == rate)]
        for b in BUILDS:
            h = g[g.build == b]
            P(f"| {s} {rate // 1000} kHz | {b} | {h.m0.median():.2f} | {h.m1.median():.2f} | {h.m2.median():.2f} | {h.echo.mean():.3f} | {h.other.mean():.3f} |")
    for s, rate in GROUPS:
        g = r[(r["set"] == s) & (r.rate == rate) & (r.build == "o")]
        P(f"\n{s} {rate} Hz: M1 excluded clips (under 50 frames): {int(g.m1.isna().sum())} of {len(g)}; median selected frames {g.ep_frames.median():.0f}; "
          f"alignment lags (ms) min/median/max {g.align_ms.min():.1f}/{g.align_ms.median():.1f}/{g.align_ms.max():.1f}; latencies "
          + ", ".join(f"{b} {int(r[(r['set'] == s) & (r.rate == rate) & (r.build == b)].lat.iloc[0])}" for b in BUILDS))
    P("\n### Per-clip M2 difference oracle minus 1f9ccdc (dB)\n")
    P("| group | median | Q1 | Q3 | min | max |")
    P("|---|---|---|---|---|---|")
    for s_, rate in GROUPS:
        g = r[(r["set"] == s_) & (r.rate == rate)]
        dd = (g[g.build == "o"].set_index("pair").m2 - g[g.build == "c"].set_index("pair").m2).values
        q = np.percentile(dd, [25, 50, 75])
        P(f"| {s_} {rate // 1000} kHz | {q[1]:+.2f} | {q[0]:+.2f} | {q[2]:+.2f} | {dd.min():+.2f} | {dd.max():+.2f} |")
    P(f"\nClips where the microphone's far-coherent band power is at or below the floor (mic term then floored only by 1e-30): {int(r.mic_le_floor.sum())} of {len(r)} (clip, build) rows; "
      f"clips affected: {r[r.mic_le_floor == 1].groupby(['set', 'rate']).pair.nunique().to_dict()}")
    P("\n### Per-level Spearman of each measure vs AECMOS echo (all (clip, build) incl. oracle and bypass; not deltas)\n")
    P("| group | n | M0 | M1 | M2 |")
    P("|---|---|---|---|---|")
    for nm, g in zip(names, sets):
        cells = []
        for m in meas:
            xs = np.concatenate([G[k]["lev"][m].ravel() for k in g])
            ys = np.concatenate([G[k]["lev"]["echo"].ravel() for k in g])
            cells.append(f"{spear(xs, ys):+.3f}")
        P(f"| {nm} | {sum(G[k]['lev']['echo'].size for k in g)} | " + " | ".join(cells) + " |")
    # subset AECMOS echo deltas for the rejected variants (confirmation against the ledger)
    P("\n### Subset AECMOS echo delta (mean, build - oracle) for the ledger cross-check\n")
    P("| group | " + " | ".join(b for b in BUILDS if b != "o") + " |")
    P("|---|" + "---|" * (len(BUILDS) - 1))
    for k in keys:
        dm = G[k]["dl"]["echo"].mean(axis=0)
        P(f"| {k[0]} {k[1] // 1000} kHz | " + " | ".join(f"{v:+.3f}" for v in dm) + " |")
    txt = "\n".join(L)
    open(out, "w").write(txt + "\n")
    print(txt)


if __name__ == "__main__":
    c = sys.argv[1]
    if c == "validate":
        cmd_validate()
    elif c == "check":
        cmd_check()
    elif c == "run":
        cmd_run(STUDY + "/results")
    elif c == "analyze":
        cmd_analyze(STUDY + "/results.csv", STUDY + "/analysis.md")
