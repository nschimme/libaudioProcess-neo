#!/usr/bin/env python3
"""NS quality scoring for the held-out sets of docs/quality_gate_proposal.md section 3e (and the D1 development set of 2a).

  build     scripts/build_host_libs.sh LIBDIR ORACLE CANDIDATE   (host .so named by commit, plus ns_driver)
  score     --set D1|H5   referenced sets: Zimtohrli (delay-compensated, full length) at 48/32/16/8 kHz, policies 1 and 2,
                          plus report-only ViSQOL, PESQ and DNSMOS P.835 at 16 and 8 kHz (policy 1)
            --set H1|H2   unreferenced sets: DNSMOS P.835 SIG/BAK/OVRL at 16 kHz (gated) and 8 kHz (report-only), policies 1 and 2
  report    --kind ref|unref --csv FILE [FILE...]   rule verdicts (H-N1, H-N2, H-N3; B1/B2/B3 for D1) as text

Processing: the library is driven as libimp drives it: 80-sample calls at 8 kHz, 160 at 16/32/48 kHz, consecutive slices of the
full-rate signal as ONE band with the real rate in set_config (scripts/ns_driver.c).  The output is advanced by the known
delay (96 samples; 48 at 8 kHz) and scored over the full input length; the cross-correlation lag is logged per file and any
file more than 2 samples from the known value is flagged.  Bootstrap: 10 000 resamples over files, seed 20261203, 95% percentile.
Every delta is candidate minus oracle.  H3/H4 (AEC) are not handled here.
"""
import argparse, os, subprocess, sys, time
import numpy as np, pandas as pd, soundfile as sf, scipy.signal as sps
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
KNOWN = {48000: 96, 32000: 96, 16000: 96, 8000: 48}
SEED = 20261203
CFG = {}
_vq = None
_ort = None
P_OVR = np.poly1d([-0.06766283, 1.11546468, 0.04602535])
P_SIG = np.poly1d([-0.08397278, 1.22083953, 0.0052439])
P_BAK = np.poly1d([-0.13166888, 1.60915514, -0.39604546])


# ---------------------------------------------------------------- metrics
def zim(a, b, sr):
    import zimtohrli
    a = sps.resample_poly(a, 48000, sr) if sr != 48000 else a
    b = sps.resample_poly(b, 48000, sr) if sr != 48000 else b
    return float(zimtohrli.mos_from_signals(a, b))


def lag_of(y, x):
    c = sps.correlate(y.astype(float), x.astype(float), mode="full", method="fft")
    lags = np.arange(-(len(x) - 1), len(y))
    m = (lags >= 0) & (lags <= 300)
    return int(lags[m][np.argmax(c[m])])


def visqol(ref, deg, sr, tag):
    global _vq
    if _vq is None:
        from visqol import VisqolApi
        _vq = VisqolApi()
        _vq.create(mode="speech")
    r = sps.resample_poly(ref, 16000, sr) if sr != 16000 else ref
    d = sps.resample_poly(deg, 16000, sr) if sr != 16000 else deg
    pr, pd_ = f"{CFG['work']}/{tag}_r.wav", f"{CFG['work']}/{tag}_d.wav"
    sf.write(pr, r, 16000)
    sf.write(pd_, d, 16000)
    try:
        return float(_vq.measure(pr, pd_).moslqo)
    finally:
        os.remove(pr)
        os.remove(pd_)


def dnsmos(a16):
    """P.835 SIG, BAK, OVRL (non-personalized polyfit), 9.01 s windows hopped by 1 s, as dnsmos_local.py."""
    global _ort
    if _ort is None:
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.intra_op_num_threads = 1
        o.inter_op_num_threads = 1
        _ort = ort.InferenceSession(CFG["dnsmos_model"], o, providers=["CPUExecutionProvider"])
    fs = 16000
    L = int(9.01 * fs)
    audio = np.asarray(a16, dtype=np.float64)
    while len(audio) < L:
        audio = np.append(audio, audio)
    nh = int(np.floor(len(audio) / fs) - 9.01) + 1
    s, b, o = [], [], []
    for i in range(nh):
        seg = audio[int(i * fs):int((i + 9.01) * fs)]
        if len(seg) < L:
            continue
        r = _ort.run(None, {"input_1": np.array(seg).astype("float32")[np.newaxis, :]})[0][0]
        s.append(P_SIG(r[0])); b.append(P_BAK(r[1])); o.append(P_OVR(r[2]))
    return float(np.mean(s)), float(np.mean(b)), float(np.mean(o))


# ---------------------------------------------------------------- processing
def process(inw, sr, pol, tag):
    """Run both libraries on the int16 wav `inw`; returns {o: int16, c: int16}."""
    outs = {}
    for nm, so in (("o", CFG["oracle_so"]), ("c", CFG["cand_so"])):
        ow = f"{CFG['work']}/{nm}_{tag}.wav"
        subprocess.run([CFG["driver"], so, inw, ow, "ns"], check=True, env=dict(os.environ, NSPOL=str(pol)))
        y, _ = sf.read(ow, dtype="int16")
        os.remove(ow)
        outs[nm] = y
    return outs


def advance(y, d, n):
    y = y.astype(np.float64) / 32768
    z = np.zeros(n)
    m = min(n, len(y) - d)
    z[:m] = y[d:d + m]
    return z


def prep_input(x, fs, sr, tag):
    xs = sps.resample_poly(x, sr, fs) if sr != fs else x
    inw = f"{CFG['work']}/in_{tag}.wav"
    sf.write(inw, xs, sr, subtype="PCM_16")
    xi, _ = sf.read(inw, dtype="int16")
    return inw, xi


def run_ref(args):
    r0, sr, pol = args
    x, fs = sf.read(r0["noisy"])
    r, fs2 = sf.read(r0["clean"])
    assert fs == fs2 == 48000, (r0["file"], fs, fs2)
    n0 = min(len(x), len(r))
    x, r = x[:n0], r[:n0]
    tag = f"{r0['file']}_{sr}_{pol}"
    inw, xi = prep_input(x, fs, sr, tag)
    rr = sps.resample_poly(r, sr, fs) if sr != fs else r
    outs = process(inw, sr, pol, tag)
    os.remove(inw)
    n = len(rr)
    res = dict(file=r0["file"], noise=r0["noise"], snr=r0["snr"], sr=sr, pol=pol, n=n)
    res["raw"] = zim(rr, (xi.astype(np.float64) / 32768)[:n], sr)
    extras = CFG["extras"] and pol == 1 and sr in (16000, 8000)
    for nm in "oc":
        y = outs[nm]
        L = lag_of(y, xi)
        d = KNOWN[sr]
        res["lag_" + nm], res["d_" + nm] = L, d
        z = advance(y, d, n)
        res[nm] = zim(rr, z, sr)
        res["same_" + nm] = bool(np.array_equal(y[:len(xi)], xi))
        if extras:
            res["visqol_" + nm] = visqol(rr, z, sr, nm + tag)
            z16 = sps.resample_poly(z, 16000, sr) if sr != 16000 else z
            res["sig_" + nm], res["bak_" + nm], res["ovrl_" + nm] = dnsmos(z16)
            from pesq import pesq
            try:
                res["pesq_" + nm] = float(pesq(sr, rr, z, "wb" if sr == 16000 else "nb"))
            except Exception:
                res["pesq_" + nm] = np.nan
    return res


def run_unref(args):
    r0, sr, pol = args
    x, fs = sf.read(r0["noisy"])
    tag = f"{r0['file'].replace('/', '_')}_{sr}_{pol}"
    inw, xi = prep_input(x, fs, sr, tag)
    outs = process(inw, sr, pol, tag)
    os.remove(inw)
    n = len(xi)
    res = dict(file=r0["file"], set=r0["set"], subset=r0["subset"], sr=sr, pol=pol, n=n)
    to16 = lambda a: sps.resample_poly(a, 16000, sr) if sr != 16000 else a
    if pol == 1 and sr == 16000:
        res["sig_raw"], res["bak_raw"], res["ovrl_raw"] = dnsmos(to16(xi.astype(np.float64) / 32768))
    for nm in "oc":
        y = outs[nm]
        res["lag_" + nm] = lag_of(y, xi)
        res["d_" + nm] = KNOWN[sr]
        res["same_" + nm] = bool(np.array_equal(y[:len(xi)], xi))
        res["sig_" + nm], res["bak_" + nm], res["ovrl_" + nm] = dnsmos(to16(advance(y, KNOWN[sr], n)))
    return res


# ---------------------------------------------------------------- datasets
def load_set(name, data):
    if name == "D1":
        df = pd.read_csv(os.path.join(HERE, "d1_subset.csv"), comment="#")
        return [dict(file=r.file_id, noise=r.noise, snr=r.snr, noisy=f"{data}/noisy/{r.file_id}.wav",
                     clean=f"{data}/clean/{r.file_id}.wav") for r in df.itertuples()]
    if name == "H5":
        df = pd.read_csv(f"{data}/index.csv")
        return [dict(file=r.id, noise=r.noise, snr=r.snr_db, noisy=f"{data}/{r.noisy_path}",
                     clean=f"{data}/{r.clean_path}") for r in df.itertuples()]
    if name in ("H1", "H2"):
        df = pd.read_csv(f"{data}/index.csv")
        return [dict(file=r.path, set=name, subset=(r.subset if name == "H2" else name),
                     noisy=f"{data}/{r.path}") for r in df.itertuples()]
    raise SystemExit("unknown set " + name)


def cmd_score(a):
    CFG.update(work=os.path.abspath(a.work), driver=os.path.abspath(os.path.join(a.libdir, "ns_driver")),
               oracle_so=os.path.abspath(os.path.join(a.libdir, f"lib_{a.oracle}.so")),
               cand_so=os.path.abspath(os.path.join(a.libdir, f"lib_{a.cand}.so")),
               dnsmos_model=a.dnsmos_model, extras=not a.no_extras)
    os.makedirs(CFG["work"], exist_ok=True)
    rows = load_set(a.set, a.data)
    if a.limit:
        rows = rows[::max(1, len(rows) // a.limit)][:a.limit]
    ref = a.set in ("D1", "H5")
    rates = [int(r) for r in a.rates.split(",")]
    jobs = [(r, sr, p) for p in (1, 2) for sr in rates for r in rows]
    print(f"set {a.set}: {len(rows)} files, {len(jobs)} jobs; oracle {a.oracle} cand {a.cand}", flush=True)
    t = time.time()
    with Pool(a.jobs) as p:
        res = p.map(run_ref if ref else run_unref, jobs, chunksize=2)
    dt = time.time() - t
    pd.DataFrame(res).to_csv(a.out, index=False)
    print(f"done {len(res)} jobs in {dt:.0f} s -> {a.out}", flush=True)
    with open(a.out + ".time", "w") as f:
        f.write(f"{dt:.1f} s wall, {a.jobs} processes, {len(jobs)} jobs, {len(rows)} files\n")


# ---------------------------------------------------------------- statistics
def boot(x):
    rng = np.random.default_rng(SEED)
    x = np.asarray(x, dtype=float)
    n = len(x)
    m = x[rng.integers(0, n, (10000, n))].mean(1)
    return np.percentile(m, [2.5, 97.5])


def fmt(x):
    lo, hi = boot(x)
    return f"{np.mean(x):+.4f} [{lo:+.4f},{hi:+.4f}]"


def lag_lines(r):
    out = []
    for (pol, sr), g in r.groupby(["pol", "sr"]):
        k = KNOWN[sr]
        fo, fc = int(((g.lag_o - k).abs() > 2).sum()), int(((g.lag_c - k).abs() > 2).sum())
        co = g.lag_o.value_counts().to_dict(); cc = g.lag_c.value_counts().to_dict()
        out.append(f"  policy {pol} {sr} Hz: known {k}; oracle lags {co}, candidate lags {cc}; flagged (>2 from known) "
                   f"oracle {fo}, candidate {fc}; outputs identical to input: oracle {int(g.same_o.sum())}, candidate {int(g.same_c.sum())}")
        for nm in "oc":
            bad = g[(g["lag_" + nm] - k).abs() > 2]
            for b in bad.itertuples():
                out.append(f"    FLAG {'oracle' if nm == 'o' else 'candidate'} {b.file}: lag {getattr(b, 'lag_' + nm)}")
    return out


def report_ref(csvs, dev):
    r = pd.concat([pd.read_csv(c) for c in csvs])
    r["d"] = r.c - r.o
    gcol, galt = ("noise", "snr") if dev else ("snr", "noise")
    L = [f"referenced set, {r.file.nunique()} files, mean Zimtohrli MOS delta = candidate - oracle [95% bootstrap CI]"]
    verdict = {}
    for pol in (1, 2):
        for sr in (48000, 32000, 16000, 8000):
            g = r[(r.pol == pol) & (r.sr == sr)]
            if not len(g):
                continue
            gated = pol == 1 and (sr in (16000, 8000) if dev else True)
            L.append(f"\n== policy {pol}, {sr} Hz, n={len(g)}, {'GATED' if gated else 'report-only'}: raw {g.raw.mean():.3f} oracle {g.o.mean():.3f} candidate {g.c.mean():.3f}")
            b1ok = True
            for t, h in g.groupby(gcol):
                lo, hi = boot(h.d)
                ok = lo >= -0.05
                b1ok &= ok
                L.append(f"  {gcol} {t!s:10s} n={len(h):3d} o={h.o.mean():.3f} c={h.c.mean():.3f} delta {h.d.mean():+.4f} [{lo:+.4f},{hi:+.4f}] B1 {'PASS' if ok else 'FAIL'}")
            lo, hi = boot(g.d)
            w = g.sort_values("d")
            b3 = bool(w.d.iloc[0] >= -0.30)
            L.append(f"  ALL n={len(g)} delta {g.d.mean():+.4f} [{lo:+.4f},{hi:+.4f}]  mean>=0: {'PASS' if g.d.mean() >= 0 else 'FAIL'}; lower bound > 0: {lo > 0}")
            L.append(f"  B3 worst {w.file.iloc[0]} ({w.noise.iloc[0]}, {w.snr.iloc[0]}) {w.d.iloc[0]:+.4f} -> {'PASS' if b3 else 'FAIL'}; files below -0.30: {int((g.d < -0.30).sum())}; files below -0.05: {int((g.d < -0.05).sum())} of {len(g)}")
            L.append("  10 worst: " + "; ".join(f"{a} {b} {s} {c:+.3f}" for a, b, s, c in zip(w.file[:10], w.noise[:10], w.snr[:10], w.d[:10])))
            for t, h in g.groupby(galt):
                L.append(f"    by {galt} {t!s:10s} n={len(h):3d} delta {fmt(h.d)}")
            if pol == 1:
                verdict[sr] = dict(b1=b1ok, b3=b3, b2=bool(g.d.mean() >= 0), lo=lo, mean=g.d.mean())
    L.append("\n== VERDICTS (policy 1)")
    for sr, v in verdict.items():
        if dev and sr not in (16000, 8000):
            continue
        L.append(f"  {sr} Hz: {'B1 ' + ('PASS' if v['b1'] else 'FAIL')}, B3 {'PASS' if v['b3'] else 'FAIL'}"
                 + (f", B2 {'PASS' if v['b2'] else 'FAIL'}" if dev else "")
                 + f"  => {'H-N1' if not dev else 'D1 B1/B2/B3'} {'PASS' if v['b1'] and v['b3'] and (v['b2'] or not dev) else 'FAIL'};"
                 f" overall {v['mean']:+.4f}, lower bound {v['lo']:+.4f} -> H-N3 'improved' at this rate: {'YES' if v['lo'] > 0 else 'NO'}")
    L.append("\n== report-only extras (policy 1, candidate - oracle [95% CI]; candidate and oracle means)")
    for sr in (16000, 8000):
        g = r[(r.pol == 1) & (r.sr == sr)]
        if "visqol_o" not in g or g.visqol_o.isna().all():
            continue
        for m in ("visqol", "pesq", "sig", "bak", "ovrl"):
            d = (g[m + "_c"] - g[m + "_o"]).dropna()
            L.append(f"  {sr} Hz {m:7s} n={len(d)} delta {fmt(d)}  o={g[m + '_o'].mean():.3f} c={g[m + '_c'].mean():.3f}")
        d = g.visqol_c - g.visqol_o
        w = g.assign(dv=d).sort_values("dv")
        L.append(f"    ViSQOL worst 5: " + "; ".join(f"{a} {dv:+.3f}" for a, dv in zip(w.file[:5], w.dv[:5])))
    L.append("\n== lags (cross-correlation of output against input, lags 0..300)")
    L += lag_lines(r)
    return "\n".join(L)


def report_unref(csvs):
    r = pd.concat([pd.read_csv(c) for c in csvs])
    for m in ("sig", "bak", "ovrl"):
        r["d" + m] = r[m + "_c"] - r[m + "_o"]
    L = [f"unreferenced sets, {r.file.nunique()} files, DNSMOS P.835 delta = candidate - oracle [95% bootstrap CI]"]
    ver = {}
    for pol in (1, 2):
        for sr in (16000, 8000):
            g = r[(r.pol == pol) & (r.sr == sr)]
            if not len(g):
                continue
            gated = pol == 1 and sr == 16000
            L.append(f"\n== policy {pol}, {sr} Hz, {'GATED' if gated else 'report-only'}")
            for t, h in list(g.groupby("subset")) + [("ALL (H1+H2 pooled)", g)] if g.set.nunique() > 1 else list(g.groupby("subset")):
                lbs = {}
                s = f"  {t!s:20s} n={len(h):4d}"
                for m in ("sig", "ovrl", "bak"):
                    lo, hi = boot(h["d" + m])
                    lbs[m] = lo
                    s += f" | {m.upper()} o={h[m + '_o'].mean():.3f} c={h[m + '_c'].mean():.3f} d {h['d' + m].mean():+.4f} [{lo:+.4f},{hi:+.4f}]"
                ok = lbs["sig"] >= -0.05 and lbs["ovrl"] >= -0.05
                pooled = str(t).startswith("ALL")
                if gated and not pooled:
                    s += f" | H-N2 {'PASS' if ok else 'FAIL'}"
                L.append(s)
                if gated:
                    ver[t] = (ok, lbs, pooled)
            w = g.sort_values("dovrl")
            L.append("  OVRL worst 8: " + "; ".join(f"{a[-60:]} {c:+.3f}" for a, c in zip(w.file[:8], w.dovrl[:8])))
            w = g.sort_values("dsig")
            L.append("  SIG worst 8: " + "; ".join(f"{a[-60:]} {c:+.3f}" for a, c in zip(w.file[:8], w.dsig[:8])))
    L.append("\n== VERDICTS (policy 1, 16 kHz)")
    for t, (ok, lbs, pooled) in ver.items():
        if pooled:
            L.append(f"  {t}: OVRL lower bound {lbs['ovrl']:+.4f} -> H-N3 (16 kHz H1+H2 OVRL lower bound > 0): {'YES' if lbs['ovrl'] > 0 else 'NO'}")
        else:
            L.append(f"  {t}: SIG lower bound {lbs['sig']:+.4f}, OVRL lower bound {lbs['ovrl']:+.4f} -> H-N2 {'PASS' if ok else 'FAIL'}")
    L.append("\n== lags (cross-correlation of output against input, lags 0..300)")
    L += lag_lines(r)
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("score")
    s.add_argument("--set", required=True)
    s.add_argument("--data", required=True, help="D1: dir with noisy/ and clean/ wav; H*: held-out set dir with index.csv")
    s.add_argument("--libdir", required=True)
    s.add_argument("--oracle", default="475278e")
    s.add_argument("--cand", default="5f54018")
    s.add_argument("--out", required=True)
    s.add_argument("--work", required=True)
    s.add_argument("--rates", default=None)
    s.add_argument("--jobs", type=int, default=12)
    s.add_argument("--limit", type=int, default=0)
    s.add_argument("--no-extras", action="store_true")
    s.add_argument("--dnsmos-model", default=None)
    r = sub.add_parser("report")
    r.add_argument("--kind", choices=("ref", "unref"), required=True)
    r.add_argument("--csv", nargs="+", required=True)
    r.add_argument("--dev", action="store_true", help="D1 (development set): group by noise, apply B1/B2/B3 at 16 and 8 kHz")
    a = ap.parse_args()
    if a.cmd == "score":
        if a.rates is None:
            a.rates = "48000,32000,16000,8000" if a.set in ("D1", "H5") else "16000,8000"
        if a.dnsmos_model is None:
            a.dnsmos_model = os.path.join(os.path.dirname(os.path.abspath(a.data)), "models", "sig_bak_ovr.onnx") \
                if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(a.data)), "models", "sig_bak_ovr.onnx")) else "sig_bak_ovr.onnx"
        cmd_score(a)
    else:
        print(report_ref(a.csv, a.dev) if a.kind == "ref" else report_unref(a.csv))


if __name__ == "__main__":
    main()
