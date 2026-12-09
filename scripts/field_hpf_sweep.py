#!/usr/bin/env python3
"""Gate section 3n: default HPF cutoff sweep (HPF only, NS and AGC off) on take1 and quiet_a at 16 kHz.
usage: field_hpf_sweep.py WORK CORPUS LIB DRV   (WORK/raw/<stem>.s16 as for field_replay_report.py)
Writes CORPUS/replay/results_hpf.json and prints the rows of section 3n."""
import sys, os, json, subprocess
argv = list(sys.argv)
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import field_replay_report as R

CUTS = [60, 80, 100, 150, 200, 300]
work, corpus, lib, drv = argv[1:5]
man = {c["file"]: c for c in json.load(open(corpus + "/manifest.json"))["clips"]}
clips = {"take1": ("take1_lossless_talk_clap_steps", man["take1_lossless_talk_clap_steps.flac"]["segments"]),
         "quiet_a": ("lossless_quiet_a", [{"name": "quiet_a", "start_s": 0.0, "end_s": 44.0}])}
os.makedirs(work + "/hpf", exist_ok=True)
res = {}
for cn, (stem, segs) in clips.items():
    x = np.fromfile(f"{work}/raw/{stem}.s16", "<i2")
    for cut in CUTS:
        out = f"{work}/hpf/{cn}.{cut}.s16"
        env = dict(os.environ, REPLAY_HPF_HZ=str(cut))
        subprocess.run([drv, lib, f"{work}/raw/{stem}.s16", out, "-1", "1", "0", "0"], check=True, env=env)
        y = np.fromfile(out, "<i2")
        for s in segs:
            a, b = int(s["start_s"] * R.FS), min(int(s["end_s"] * R.FS), len(y), len(x))
            m = R.seg_metrics(y[a:b], x[a:b]); mi = R.seg_metrics(x[a:b], x[a:b])
            d = {"d_bands": [p - q for p, q in zip(m["bands"], mi["bands"])],
                 "d_noline": [p - q for p, q in zip(m["bands_noline"], mi["bands_noline"])],
                 "d_active": m.get("active_retention")}
            if s["name"] in R.CLAP_ONSETS:
                d["clap_ret"] = float(np.mean([c["ret"] for c in R.clap_metrics(y[a:b], x[a:b], R.CLAP_ONSETS[s["name"]], s["start_s"])]))
            res.setdefault(cut, {}).setdefault(cn, {})[s["name"]] = d
json.dump(res, open(corpus + "/replay/results_hpf.json", "w"))
for cut in CUTS:
    print("cutoff", cut)
    for cn, segs in res[cut].items():
        for n, d in segs.items():
            print(f"  {n:22s} 0-50 {d['d_bands'][0]:6.1f} | noline 50-120 {d['d_noline'][1]:5.2f} 120-250 {d['d_noline'][2]:5.2f} 250-500 {d['d_noline'][3]:5.2f}"
                  + (f" | active {d['d_active']:5.2f}" if d['d_active'] is not None else "")
                  + (f" | clap {d['clap_ret']:5.2f}" if 'clap_ret' in d else ""))
