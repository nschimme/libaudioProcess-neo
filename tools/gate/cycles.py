#!/usr/bin/env python3
"""Estimated cycles per 10 ms frame (quality_gate_proposal.md 3b, P1/P3).

Runs the MIPS pdrv driver under the Thingino qemu-mipsel (-cpu XBurstR2) with the howvec_full plugin, for each library, module
(ns, agc, aec, hpf) and rate (16000, 8000), with N=0 and N=1000 frames, twice.  Instructions are classified from the opcode of
every howvec line: major opcode 0x11 (COP1) or 0x13 (COP1X) = FP, everything else = other.
est cycles/frame = (C(1000) - C(0)) / 1000 with C = 3.70 * FP + 1.35 * other.  XB2 weights 1/0.66 and 1/0.71 are report-only.
P3: the two repetitions must give byte-identical howvec logs.

usage: cycles.py --qemu-prefix DIR --tree REPO --work DIR --out cycles.json --jobs 4 --lib baseline=a.so --lib candidate=b.so [--lib oracle=c.so]
"""
import argparse, concurrent.futures as cf, hashlib, json, os, re, subprocess, sys

MODS = ["ns", "agc", "aec", "hpf"]
RATES = [16000, 8000]
W_FP, W_OTHER = 3.70, 1.35
HITS = re.compile(r"\((\d+) hits\)\s+\(op=0x([0-9a-f]{8})/")


def count(path):
    fp = oth = 0
    with open(path) as f:
        for line in f:
            m = HITS.search(line)
            if m:
                h = int(m.group(1))
                if int(m.group(2), 16) >> 26 in (0x11, 0x13):
                    fp += h
                else:
                    oth += h
    return fp, oth


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--qemu-prefix", required=True)
    ap.add_argument("--tree", required=True, help="repo root holding tools/gate/perf/pdrv.c and src/audio_process.h")
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--lib", action="append", required=True, metavar="ROLE=PATH")
    ap.add_argument("--cc", default="mipsel-linux-gnu-gcc")
    ap.add_argument("--sysroot", default="/usr/mipsel-linux-gnu")
    ap.add_argument("--keep-logs", action="store_true")
    ap.add_argument("--pdrv-bin", help="use this prebuilt MIPS driver instead of compiling perf/pdrv.c")
    ap.add_argument("--modules", default=",".join(MODS))
    a = ap.parse_args()
    libs = dict(x.split("=", 1) for x in a.lib)
    work = os.path.abspath(a.work)
    os.makedirs(work + "/logs", exist_ok=True)
    pdrv = work + "/pdrv"
    mods = a.modules.split(",")
    if a.pdrv_bin:
        pdrv = os.path.abspath(a.pdrv_bin)
    else:
        subprocess.run([a.cc, "-std=gnu11", "-O1", f"-I{a.tree}/src", f"{a.tree}/tools/gate/perf/pdrv.c",
                        "-o", pdrv, "-ldl", "-lm"], check=True)
    qemu = a.qemu_prefix + "/bin/qemu-mipsel"
    hv = a.qemu_prefix + "/lib/libhowvec_full.so"

    def run(job):
        role, mod, rate, n, rep = job
        log = f"{work}/logs/{role}_{mod}_{rate}_{n}_r{rep}.log"
        cmd = [qemu, "-cpu", "XBurstR2", "-L", a.sysroot, "-plugin", hv, "-d", "plugin", "-D", log,
               pdrv, os.path.abspath(libs[role]), mod, str(rate), str(n)]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
        return job, count(log), sha(log)

    jobs = [(r, m, rt, n, rep) for rep in (1, 2) for r in libs for m in mods for rt in RATES for n in (0, 1000)]
    res = {}
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        for job, c, h in ex.map(run, jobs):
            res[job] = (c, h)
            if not a.keep_logs:
                os.remove(f"{work}/logs/{job[0]}_{job[1]}_{job[2]}_{job[3]}_r{job[4]}.log")
    det = True
    out = {"weights": {"fp": W_FP, "other": W_OTHER}, "libs": {}}
    nondet = []
    for r in libs:
        out["libs"][r] = {}
        for m in mods:
            for rt in RATES:
                for n in (0, 1000):
                    if res[(r, m, rt, n, 1)] != res[(r, m, rt, n, 2)]:
                        det = False
                        nondet.append(f"{r}_{m}_{rt}_{n}")
                a1, b1 = res[(r, m, rt, 1000, 1)][0], res[(r, m, rt, 0, 1)][0]
                fp, oth = (a1[0] - b1[0]) / 1000, (a1[1] - b1[1]) / 1000
                raw = fp + oth
                out["libs"][r][f"{m}_{rt}"] = {
                    "est": W_FP * fp + W_OTHER * oth, "xb2": fp / .66 + oth / .71, "raw": raw,
                    "fp_pct": 100 * fp / raw if raw else 0.0, "fp": fp, "other": oth}
    out["deterministic"] = det
    out["nondeterministic"] = nondet
    json.dump(out, open(a.out, "w"), indent=1, sort_keys=True)
    print("cycles: deterministic =", det)
    for r in libs:
        for k, v in sorted(out["libs"][r].items()):
            print(f"  {r:10s} {k:10s} {v['est']:14,.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
