#!/usr/bin/env python3
"""Footprint measurement (quality_gate_proposal.md 3a, F1-F4) of stripped MIPS libaudioProcess.so files.

F1/F4: `mipsel-linux-gnu-size` (data+bss, text) of the stripped library.
F2/F3: footprint/drv.c under qemu-mipsel with the footprint/interpose.c malloc interposer: heap live after create+set_config, peak during
       1000 process calls, leak after free, and the painted-stack high-water mark of one process call (minus an empty job), per instance.
Report-only (--static-tree ROLE=TREE): per-object sizes and the static -fcallgraph-info stack chain of a non-LTO -Os build (chain.py).

usage: footprint.py --qemu-prefix DIR --tree REPO --work DIR --out footprint.json --lib baseline=a.so --lib candidate=b.so
                    [--static-tree candidate=TREEDIR]
"""
import argparse, json, os, re, subprocess, sys, glob, shutil

ROW = re.compile(r"^(?P<name>.+?)\s+create_live=\s*(?P<create>\d+)\s+peak_during_\d+_calls=\s*(?P<peak>\d+)\s+leak_after_free=(?P<leak>-?\d+)\s+stack_hw=(?P<stack>\d+)")


def static_size(so, size_tool):
    out = subprocess.run([size_tool, so], check=True, capture_output=True, text=True).stdout.split("\n")[1].split()
    text, data, bss = (int(x) for x in out[:3])
    return {"text": text, "data": data, "bss": bss, "data_bss": data + bss, "file_bytes": os.path.getsize(so)}


def chain_report(tree, cc):
    """Per-object sizes and worst static stack chains of a non-LTO build of tree/src (report-only)."""
    d = tree + "/gate_static"
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d + "/src")
    objs = []
    for c in sorted(glob.glob(tree + "/src/*.c")):
        if c.endswith("_mips.c"):
            continue
        o = d + "/src/" + os.path.basename(c)[:-2] + ".o"
        r = subprocess.run([cc, "-std=c11", "-D_GNU_SOURCE", "-Os", "-fPIC", "-DMIPS_FPU_LE", "-I" + tree + "/src", "-ffunction-sections",
                            "-fdata-sections", "-fno-asynchronous-unwind-tables", "-fcallgraph-info=su", "-c", "-o", o, c],
                           capture_output=True, text=True)
        if r.returncode == 0:
            objs.append(o)
    sizes = {}
    if objs:
        size_tool = cc.replace("gcc", "size")
        for line in subprocess.run([size_tool] + objs, capture_output=True, text=True).stdout.split("\n")[1:]:
            f = line.split()
            if len(f) >= 6:
                sizes[os.path.basename(f[5])] = {"text": int(f[0]), "data": int(f[1]), "bss": int(f[2])}
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import chain
    return {"object_sizes": sizes, "stack_chains": chain.chains(d)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--qemu-prefix", required=True)
    ap.add_argument("--tree", required=True, help="repo root holding tools/gate/footprint and src/")
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--lib", action="append", required=True, metavar="ROLE=PATH")
    ap.add_argument("--static-tree", action="append", default=[], metavar="ROLE=TREEDIR")
    ap.add_argument("--frames", type=int, default=1000)
    ap.add_argument("--cross", default="mipsel-linux-gnu-")
    ap.add_argument("--sysroot", default="/usr/mipsel-linux-gnu")
    a = ap.parse_args()
    libs = dict(x.split("=", 1) for x in a.lib)
    work = os.path.abspath(a.work)
    os.makedirs(work, exist_ok=True)
    src = a.tree + "/tools/gate/footprint"
    cc = a.cross + "gcc"
    subprocess.run([cc, "-shared", "-fPIC", "-O1", src + "/interpose.c", "-o", work + "/interpose.so"], check=True)
    subprocess.run([cc, "-std=gnu11", "-O1", "-I" + a.tree + "/src", src + "/drv.c", "-o", work + "/drv", work + "/interpose.so",
                    "-Wl,-rpath," + work, "-ldl", "-lpthread", "-lm"], check=True)
    os.makedirs(work + "/empty_dir", exist_ok=True)
    out = {"libs": {}}
    for role, so in libs.items():
        so = os.path.abspath(so)
        r = {"static": static_size(so, a.cross + "size"), "instances": {}}
        p = subprocess.run([a.qemu_prefix + "/bin/qemu-mipsel", "-cpu", "XBurstR2", "-E", "LD_BIND_NOW=1", "-E", "LD_PRELOAD=" + work + "/interpose.so",
                            "-L", a.sysroot, work + "/drv", so, str(a.frames), work + "/empty_dir"], capture_output=True, text=True)
        open(f"{work}/{role}.txt", "w").write(p.stdout + p.stderr)
        if p.returncode:
            print(p.stdout, p.stderr, file=sys.stderr)
            sys.exit(f"footprint: drv failed for {role}")
        for line in p.stdout.split("\n"):
            m = ROW.match(line)
            if m:
                r["instances"][m["name"].strip()] = {"heap_create": int(m["create"]), "heap_peak": int(m["peak"]), "leak": int(m["leak"]), "stack": int(m["stack"])}
        if not r["instances"]:
            sys.exit(f"footprint: no rows parsed for {role}")
        out["libs"][role] = r
    for x in a.static_tree:
        role, tree = x.split("=", 1)
        try:
            out["libs"][role]["static_report"] = chain_report(os.path.abspath(tree), cc)
        except Exception as e:  # report-only
            out["libs"][role]["static_report_error"] = str(e)
    json.dump(out, open(a.out, "w"), indent=1, sort_keys=True)
    for role, r in out["libs"].items():
        print(role, r["static"])
        for k, v in r["instances"].items():
            print(f"  {k:24s} heap {v['heap_create']:8d} peak {v['heap_peak']:8d} leak {v['leak']} stack {v['stack']}")


if __name__ == "__main__":
    main()
