#!/usr/bin/env python3
"""A14 (quality_gate_proposal.md 3i): near-end level on real recordings.  For every H3 near-end single-talk clip at 16 kHz, the level of the
library's output minus the level of the microphone (dB, whole clip).  Gate: median >= -0.2 dB and at most 2 % of the clips below -3 dB.

usage: a14.py --h3 DIR_OF_H3 --out a14.json --lib baseline=a.so --lib candidate=b.so   (host .so files from scripts/build_host_libs.sh)
"""
import argparse, ctypes as C, glob, json, os, sys
import numpy as np, soundfile as sf


class Frame(C.Structure):
    _fields_ = [("far", C.POINTER(C.c_int16)), ("near", C.POINTER(C.c_int16)), ("reserved", C.c_int), ("num_bytes", C.c_int)]


def load(path):
    l = C.CDLL(os.path.abspath(path))
    l.audio_process_aec_create.restype = C.c_void_p
    l.audio_process_aec_create.argtypes = [C.c_int, C.c_char_p]
    l.audio_process_aec_process.argtypes = [C.c_void_p, C.POINTER(Frame)]
    l.audio_process_aec_free.argtypes = [C.c_void_p]
    return l


def run(l, lpb, mic, fs):
    h = l.audio_process_aec_create(fs, None)
    n = fs // 100 * 2  # two 10 ms frames per call, as raptor's 20 ms capture
    out, far = mic.copy(), lpb.copy()
    for i in range(0, len(mic) // n * n, n):
        f = Frame(far[i:i + n].ctypes.data_as(C.POINTER(C.c_int16)), out[i:i + n].ctypes.data_as(C.POINTER(C.c_int16)), 0, 2 * n)
        l.audio_process_aec_process(h, C.byref(f))
    l.audio_process_aec_free(h)
    return out


def lev(x):
    x = x.astype(float)
    return 10 * np.log10((x ** 2).mean() + 1e-9)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--h3", required=True, help="the H3 directory (holds nearend-singletalk/)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--lib", action="append", required=True, metavar="ROLE=PATH")
    a = ap.parse_args()
    libs = {k: load(v) for k, v in (x.split("=", 1) for x in a.lib)}
    res = {k: [] for k in libs}
    files = sorted(glob.glob(a.h3 + "/nearend-singletalk/*_mic.flac"))
    if not files:
        sys.exit("a14: no near-end single-talk clips under " + a.h3)
    for mf in files:
        m, _ = sf.read(mf, dtype="int16")
        p, _ = sf.read(mf.replace("_mic", "_lpb"), dtype="int16")
        n = min(len(m), len(p))
        m, p = m[:n].copy(), p[:n].copy()
        for k, l in libs.items():
            res[k].append(lev(run(l, p, m, 16000)) - lev(m))
    out = {"n": len(files), "libs": {}}
    for k, v in res.items():
        v = np.array(v)
        out["libs"][k] = {"min": float(v.min()), "p5": float(np.percentile(v, 5)), "median": float(np.median(v)),
                          "n_lt_1": int((v < -1).sum()), "n_lt_3": int((v < -3).sum()), "per_clip": [round(float(x), 4) for x in v]}
        print("%-10s out-mic dB: min %+.1f p5 %+.2f median %+.2f  n<-1dB %d  n<-3dB %d  of %d" % (
            k, v.min(), np.percentile(v, 5), np.median(v), (v < -1).sum(), (v < -3).sum(), len(v)))
    json.dump(out, open(a.out, "w"), indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
