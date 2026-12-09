#!/usr/bin/env python3
"""Gate section 3q Q1/Q2 on the device-path set D1 (section 3r), from the scorer's CSV.
usage: d1_report.py SCORER.csv D1/meta.json     Q1: per-file capped M2 delta (candidate - oracle, cap 36 dB), 21 non-cold far-end pairs pooled, lb of the 95 % bootstrap
(10 000 resamples, seed 20261203) >= -3 dB.  Q2: lb of the echo-DMOS delta (st), the (echo+other)/2 delta and the other delta (dt, near/echo +6 dB), the other delta (nst) >= -0.05.
Per-volume and the 0 and 12 dB double-talk rows are report-only."""
import sys, json
import numpy as np, pandas as pd
SEED, CAP = 20261203, 36.0
def boot(x):
    x = np.asarray(x, float); x = x[np.isfinite(x)]; rng = np.random.default_rng(SEED)
    m = x[rng.integers(0, len(x), (10000, len(x)))].mean(1); return float(x.mean()), *np.percentile(m, [2.5, 97.5])
r = pd.read_csv(sys.argv[1], keep_default_na=False, na_values=[""]); meta = {(m["subset"], m["pair"]): m for m in json.load(open(sys.argv[2]))}
r["pid"] = r.pair.str.split("/").str[1]; r["vol"] = r.pid.str[:3]
r["cold"] = [meta[(s, p)].get("cold", False) for s, p in zip(r.subset, r.pid)]
print("Q1 (st, capped M2 delta, non-cold):"); st = r[(r.subset == "farend-singletalk")]
nc = st[~st.cold]; d = nc.m2_c.clip(upper=CAP) - nc.m2_o.clip(upper=CAP); mn, lo, hi = boot(d)
print(f"  pooled n={len(d)}  mean {mn:+.2f} [{lo:+.2f}, {hi:+.2f}]  lb >= -3: {'PASS' if lo >= -3 else 'FAIL'}   capped medians oracle/cand {nc.m2_o.clip(upper=CAP).median():.2f}/{nc.m2_c.clip(upper=CAP).median():.2f}, uncapped {nc.m2_o.median():.2f}/{nc.m2_c.median():.2f}, at cap {int((nc.m2_o>=CAP).sum())}/{int((nc.m2_c>=CAP).sum())} of {len(nc)}")
for v, g in nc.groupby("vol"):
    dd = g.m2_c.clip(upper=CAP) - g.m2_o.clip(upper=CAP); print(f"  {v} (report-only) n={len(g)} mean {dd.mean():+.2f}  uncapped medians {g.m2_o.median():.1f}/{g.m2_c.median():.1f}  whole-portion ERLE medians {g.erle_o.median():.1f}/{g.erle_c.median():.1f}")
print("Q2 (AECMOS delta candidate - oracle, lb of the 95 % interval, bound -0.05):")
def row(name, sub, sel, col):
    g = r[(r.subset == sub) & sel(r)]
    x = (g.echo_c - g.echo_o) if col == "echo" else (g.other_c - g.other_o) if col == "other" else ((g.echo_c + g.other_c) / 2 - (g.echo_o + g.other_o) / 2)
    mn, lo, hi = boot(x); print(f"  {name:38s} n={len(x):3d} mean {mn:+.3f} [{lo:+.3f}, {hi:+.3f}]  {'PASS' if lo >= -0.05 else 'FAIL'}")
tag = lambda t: (lambda d: d.pid.str.endswith(t))
allp = lambda d: d.pid.notna()
row("st echo", "farend-singletalk", lambda d: ~d.cold, "echo")
for t in ("_r6", "_r0", "_r12"):
    for c, nm in (("comb", "combined"), ("other", "other (guard)"), ("echo", "echo")):
        row(f"dt{t} {nm}" + ("" if t == "_r6" else " (report-only)"), "doubletalk", tag(t), c)
row("nst other", "nearend-singletalk", allp, "other")
