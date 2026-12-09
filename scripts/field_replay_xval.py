#!/usr/bin/env python3
"""Cross-check of the replay configuration against the camera's own legacy-effect clips (report-only).
The camera ran the oracle (475278e) for q_hpf/q_ns1/q_ns3/q_agc (and mus_*, sp_*), recorded at another time than *_raw2, so
only band/line/percentile statistics are comparable, not samples. Leading all-zero samples (AAC decoder priming) are stripped
from the replay input; the untrimmed branch NS 1 row is kept to show section 4.6 item 27.
usage (venv python -I): field_replay_xval.py WORKDIR CORPUSDIR  (WORKDIR/raw/<clip>.s16 and WORKDIR/libs/{lib_475278e.so,lib_<branch>.so,field_replay_driver})"""
import sys, subprocess, importlib.util, json, numpy as np
here = __file__.rsplit('/', 1)[0]
sp = importlib.util.spec_from_file_location('r', here + '/field_replay_report.py'); r = importlib.util.module_from_spec(sp); sp.loader.exec_module(r)
D, C, BR = sys.argv[1], sys.argv[2], sys.argv[3]   # BR = branch library file name, e.g. lib_73c35cd.so
rd = lambda n: np.fromfile(f'{D}/raw/{n}.s16', '<i2')
def run(lib, x, args):
    x.astype('<i2').tofile(f'{D}/raw/_t.s16')
    subprocess.run([f'{D}/libs/field_replay_driver', f'{D}/libs/{lib}', f'{D}/raw/_t.s16', f'{D}/raw/_o.s16', *map(str, args), '0'], check=True)
    y = rd('_o')
    return y[96:] if args[0] >= 0 else y
out = {}
for fam in ('q', 'mus', 'sp'):
    x0 = rd(f'{fam}_raw2'); lead = int(np.argmax(x0 != 0)); x = x0[lead:]
    rows = {'raw2 (input)': r.seg_metrics(x, x), f'lead zeros stripped (samples)': lead}
    for eff in ('hpf', 'ns1', 'ns3', 'agc'):
        y = rd(f'{fam}_{eff}'); rows[f'camera {eff}'] = r.seg_metrics(y, y)
    for nm, lib in (('oracle', 'lib_475278e.so'), ('branch', BR)):
        for eff, a in (('hpf', (-1, 1, 0)), ('ns1', (1, 0, 0)), ('ns3', (3, 0, 0)), ('agc', (-1, 0, 1))):
            y = run(lib, x, a); rows[f'{nm} replay {eff}'] = r.seg_metrics(y, x[:len(y)])
    if lead:
        y = run(BR, x0, (1, 0, 0)); rows['branch replay ns1 UNTRIMMED'] = r.seg_metrics(y, x0[:len(y)])
    out[fam] = rows
json.dump(out, open(C + '/replay/xval.json', 'w'))
for fam, rows in out.items():
    ref = rows['raw2 (input)']
    print('==', fam)
    for k, m in rows.items():
        if not isinstance(m, dict): print(k, m); continue
        print(f"{k:30s} rms {m['rms']:6.1f} dbands {[round(a-b,1) for a,b in zip(m['bands'],ref['bands'])]} l120 prom {m['l120'][1]:4.1f} p {[round(v,1) for v in m['frame_p']]}")
