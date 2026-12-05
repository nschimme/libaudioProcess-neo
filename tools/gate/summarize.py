#!/usr/bin/env python3
"""Apply the release-gate rules (docs/quality_gate_proposal.md) to the outputs of run_gate.sh, with the BASELINE as the reference.

Prints a Markdown table (criterion, baseline, candidate, bound, margin, status) for $GITHUB_STEP_SUMMARY, writes summary.md and summary.json
into --out, exits 1 when any row is FAIL.  Status: PASS, FAIL, WARN (a known item of known_issues.json, not worse than its recorded value),
INFO (report-only).  Margin is positive when the criterion holds with room to spare (candidate side of the bound).
usage: summarize.py --out DIR --stage fast|aec-real|ns-real [--known known_issues.json] [--github-summary FILE]
"""
import argparse, json, math, os, re, sys

ROWS = []
STEPS = {}
KNOWN = {}


BASE_SHA = ""   # full sha of the baseline when it is a git ref ("" for a library path: baseline-keyed items then do not apply)


def add(cid, crit, base, cand, bound, margin, status, note="", vals=None):
    """vals: measured numbers a known item may compare with ({"abs": candidate value, "ratio": candidate / baseline, ...})."""
    ROWS.append(dict(id=cid, criterion=crit, baseline=base, candidate=cand, bound=bound, margin=margin, status=status, note=note, vals=vals or {}))


def num(x, d=0):
    if x is None:
        return "-"
    if isinstance(x, str):
        return x
    if d == 0:
        return f"{x:,.0f}"
    return f"{x:+.{d}f}" if d < 0 else f"{x:.{d}f}"


def signed(x, d=4):
    return "-" if x is None else f"{x:+.{d}f}"


def read(path):
    try:
        return open(path, errors="replace").read()
    except OSError:
        return None


def load(path):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return None


def step_failed(name):
    return name in STEPS and STEPS[name][0] != 0


def missing(cid, crit, what, step):
    rc = STEPS.get(step, (None,))[0]
    add(cid, crit, "-", "-", "-", "-", "FAIL", f"{what} missing" + (f" (step {step} exit {rc})" if rc is not None else f" (step {step} did not run)"))


def applies(item):
    """An item with a "baseline" key applies only while that commit (prefix of at least 7 hex digits) is the baseline."""
    b = item.get("baseline")
    return b is None or (len(b) >= 7 and bool(BASE_SHA) and BASE_SHA.startswith(b))


def known(kid):
    it = KNOWN.get(kid)
    return it if it and applies(it) else None


def apply_known():
    """Rows that FAIL on a value covered by an applicable known item: WARN while the measure is no worse than recorded (+ tolerance), else FAIL.
    Item: {"baseline": sha prefix, "rows": {row id: recorded}, "measure": key of the row's vals, "worse": "higher"|"lower", "tolerance": t}."""
    for r in ROWS:
        if r["status"] != "FAIL":
            continue
        for it in KNOWN.values():
            if "rows" not in it or r["id"] not in it["rows"] or not applies(it):
                continue
            rec, tol, v = it["rows"][r["id"]], it["tolerance"], r["vals"].get(it["measure"])
            if v is None:
                continue
            worse = v > rec + tol if it["worse"] == "higher" else v < rec - tol
            what = f"{it['measure']} {v:.4g} vs recorded {rec} (tolerance {tol}, worse is {it['worse']})"
            r["status"] = "FAIL" if worse else "WARN"
            r["note"] = ((r["note"] + "; ") if r["note"] else "") + (f"WORSE than the known item ({what}): " if worse else f"known ({what}): ") + it["doc"]
            break


# ------------------------------------------------------------------ fast stage
def le_row(cid, crit, b, c, note=""):
    add(cid, crit, num(b), num(c), "<= baseline", num(b - c), "PASS" if c <= b else "FAIL", note, {"abs": c, "ratio": c / b if b else None})



def reeval_a5(txt):
    """A5 under 3i amendment 1: per cell the level change is <= +0.5 dB and >= min(-0.5, baseline's own - 0.2); Zimtohrli D mean >= -0.05; silent far end within 0.1 dB."""
    fails = []   # (cell, kind, value, text); kind "zD" is the only clause a known item can waive
    for m in re.finditer(r"^(\d+k-d\d+-e\d+(?:-c\d+)?)\s+(.*)$", txt.split("REPORT-ONLY measures")[0], re.M):
        tok = m[2].split()
        if len(tok) < 10:
            continue
        o, c = (float(x) for x in tok[6].split("/"))
        zd = float(tok[9])
        if not (c <= 0.5 and c >= min(-0.5, o - 0.2)):
            fails.append((m[1], "level", c, f"{m[1]} level {c:+.2f} (baseline {o:+.2f})"))
        if zd < -0.05:
            fails.append((m[1], "zD", zd, f"{m[1]} Zimtohrli D {zd:+.3f}"))
    for m in re.finditer(r"silent far end (\S+): level change oracle ([+-][\d.]+) dB, candidate ([+-][\d.]+) dB", txt):
        if abs(float(m[3])) > 0.1:
            fails.append((m[1], "silent", float(m[3]), f"{m[1]} silent-far {m[3]}"))
    return fails


def reeval_a11(txt):
    """A11 under 3i amendment 1: per stream, level change from 1.0 s on within [min(-0.5, baseline-0.2), +0.5] and over the whole stream within [min(-1.0, baseline-0.2), +1.0]; Zimtohrli mean >= -0.05 per rate."""
    fails = []
    for m in re.finditer(r"^\s+(noecho-\S+)\s+([+-][\d.]+) /\s+([+-][\d.]+) \|\s+([+-][\d.]+) /\s+([+-][\d.]+)", txt, re.M):
        ot, oa, ct, ca = (float(m[i]) for i in range(2, 6))
        if not (ct <= 0.5 and ct >= min(-0.5, ot - 0.2)):
            fails.append(f"{m[1]} tail {ct:+.3f} (baseline {ot:+.3f})")
        if not (ca <= 1.0 and ca >= min(-1.0, oa - 0.2)):
            fails.append(f"{m[1]} whole {ca:+.3f} (baseline {oa:+.3f})")
    for m in re.finditer(r"zimtohrli no-echo delta vs oracle, (\d+) kHz n=\d+: mean ([+-][\d.]+)", txt):
        if float(m[2]) < -0.05:
            fails.append(f"zimtohrli {m[1]}k mean {m[2]}")
    return fails


def fast(out):
    d = out + "/fast"
    info = load(out + "/info.json") or {}
    # --- unit tests, ABI, sweep
    for step, label, plat in (("tests_host", "host", None), ("tests_asan", "ASan+UBSan", "asan"), ("tests_mips", "MIPS XBurstR2 (QEMU)", "mips")):
        log = read(f"{out}/logs/{step}.log")
        if log is None:
            if os.path.exists(f"{out}/logs/tests_skipped.log"):
                add(f"B7-{step}", f"B7 unit tests, {label}", "-", "skipped", "pass", "-", "WARN", "candidate is a library: no source tree, tests not run")
            else:
                missing(f"B7-{step}", f"B7 unit tests, {label}", "test log", step)
            continue
        ok = "Passed Successfully" in log
        add(f"B7-{step}", f"B7 unit tests, {label}", "-", "pass" if ok else "FAIL", "all pass", "-", "PASS" if ok else "FAIL",
            "" if ok else f"step exit {STEPS.get(step, ('?',))[0]}")
        if plat:
            sw = re.search(r"SWEEP (PASS|FAIL) \((\d+) failures\)", log)
            if sw:
                add(f"A9-sweep-{plat}", f"A9 defect sweep, {label}", "-", f"{sw[1]} ({sw[2]} failures)", "0 failures", "-", "PASS" if sw[1] == "PASS" else "FAIL",
                    "" if sw[1] == "PASS" else "; ".join(re.findall(r"^FAIL: .*$", log, re.M)[:4]))
            else:
                add(f"A9-sweep-{plat}", f"A9 defect sweep, {label}", "-", "no result", "0 failures", "-", "FAIL", "sweep did not finish")
            k = re.search(r"KNOWN-ITEM-20 fs=\d+ case=\d+ after=([\d.]+) fresh=([\d.]+) shortfall=([\d.-]+) rule=(\w+)", log)
            item = known("sweep-item-20")
            if k and item:
                sf = float(k[3])
                rec = item["recorded"][plat]
                if k[4] == "ok":
                    st, note = "PASS", "below the 3 dB rule"
                elif sf <= rec + item["tolerance"]:
                    st, note = "WARN", "known: " + item["doc"]
                else:
                    st, note = "FAIL", f"worse than the recorded {rec} dB; known item: " + item["doc"]
                add(f"A9-item20-{plat}", f"A9 sweep, known item 20 ({label})", f"{rec} dB (recorded)", f"{sf:.2f} dB", "< 3 dB, else <= recorded", signed(rec - sf, 2), st, note)
    log = read(out + "/logs/abi.log")
    if log is not None:
        add("B8", "B8 ABI symbol check", "-", "pass" if STEPS.get("abi", (1,))[0] == 0 else "FAIL", "19/19 symbols", "-", "PASS" if STEPS.get("abi", (1,))[0] == 0 else "FAIL", log.strip().splitlines()[-1][:120] if log.strip() else "")
    # --- footprint F1-F4
    fp = load(d + "/footprint.json")
    if not fp:
        missing("F", "F1-F4 footprint", "footprint.json", "footprint")
    else:
        B, C, O = fp["libs"]["baseline"], fp["libs"]["candidate"], fp["libs"].get("oracle")
        on = (lambda f: f" (oracle {num(f(O))})") if O else (lambda f: "")
        le_row("F1", "F1 static RAM .data+.bss (B)", B["static"]["data_bss"], C["static"]["data_bss"], on(lambda o: o["static"]["data_bss"]) if O else "")
        le_row("F4", "F4 code .text (B)", B["static"]["text"], C["static"]["text"], f"oracle {num(O['static']['text'])}" if O else "")
        mods = (("NS", "NS "), ("AGC", "AGC "), ("AEC", "AEC "))
        for fid, label, key in (("F2a", "heap after create", "heap_create"), ("F2b", "peak heap in 1000 calls", "heap_peak"), ("F3", "peak stack of process()", "stack")):
            for m, pre in mods:
                keys = [k for k in B["instances"] if k.startswith(pre) and k in C["instances"]]
                if not keys:
                    add(f"{fid}-{m}", f"{fid} {label}, {m}", "-", "-", "<= baseline", "-", "FAIL", "instance rows missing")
                    continue
                worst = min(keys, key=lambda k: B["instances"][k][key] - C["instances"][k][key])
                b, c = B["instances"][worst][key], C["instances"][worst][key]
                note = f"tightest instance '{worst}'" + (f"; oracle {num(O['instances'][worst][key])}" if O and worst in O["instances"] else "")
                add(f"{fid}-{m}", f"{fid} {label}, {m} (B)", num(b), num(c), "<= baseline", num(b - c), "PASS" if c <= b else "FAIL", note, {"abs": c, "ratio": c / b if b else None})
        leaks = [k for k, v in C["instances"].items() if v["leak"] != 0]
        add("F2c", "F2 leak after free (B)", "0", str(sum(v["leak"] for v in C["instances"].values())), "0", "-", "FAIL" if leaks else "PASS", ", ".join(leaks))
        sr = C.get("static_report")
        if sr:
            add("F3s", "F3 static stack chain (report-only)", "-", "; ".join(f"{k.replace('audio_process_','')} {v[0]}" for k, v in sr["stack_chains"].items() if k.endswith("_process")), "-", "-", "INFO", "")
    # --- cycles P1/P3
    cy = load(d + "/cycles.json")
    if not cy:
        missing("P", "P1/P3 cycles", "cycles.json", "cycles")
    else:
        B, C, O = cy["libs"]["baseline"], cy["libs"]["candidate"], cy["libs"].get("oracle")
        for k in sorted(B, key=lambda s: (["ns", "agc", "aec", "hpf"].index(s.split("_")[0]), -int(s.split("_")[1]))):
            m, r = k.split("_")
            b, c = B[k]["est"], C[k]["est"]
            note = f"cand/base {c / b:.3f}" + (f"; oracle {num(O[k]['est'])}" if O else "")
            add(f"P1-{k}", f"P1 est. cycles/frame {m.upper()} {int(r) // 1000} kHz", num(b), num(c), "<= baseline", num(b - c), "PASS" if c <= b else "FAIL", note, {"abs": c, "ratio": c / b})
        add("P3", "P3 howvec logs identical across two runs", "-", "yes" if cy["deterministic"] else "NO", "identical", "-", "PASS" if cy["deterministic"] else "FAIL",
            ", ".join(cy.get("nondeterministic", [])[:4]))
    # --- AEC harness A1-A8, A11, A12 and A9 latency
    txt = read(d + "/harness/summary.txt")
    if txt is None:
        missing("A", "A1-A12 AEC harness", "harness/summary.txt", "harness")
        return
    lat = {}
    for m in re.finditer(r"^\s+(oracle|candidate)\s+(\d+) kHz \(grid streams\): (\d+) / (\d+) / (\d+)", txt, re.M):
        lat[(m[1], int(m[2]) * 1000)] = int(m[4])
    item = known("aec-latency-vs-oracle")
    for rate in (16000, 8000):
        b, c = lat.get(("oracle", rate)), lat.get(("candidate", rate))   # harness names: oracle = first lib = baseline
        if b is None:
            add(f"A9-lat-{rate}", f"A9 latency {rate // 1000} kHz (samples)", "-", "-", "<= baseline", "-", "FAIL", "latency block missing")
            continue
        if c <= b:
            st, note = "PASS", ""
        elif item and c <= item["recorded"][str(rate)]:
            st, note = "WARN", "known: " + item["doc"]
        else:
            st, note = "FAIL", ""
        add(f"A9-lat-{rate}", f"A9 output latency {rate // 1000} kHz (samples)", str(b), str(c), "<= baseline", str(b - c), st, note)
    # per-cell medians table for margins
    cells = {}
    gated_txt = txt.split("REPORT-ONLY measures")[0]
    for m in re.finditer(r"^(\d+k-d\d+-e\d+(?:-c\d+)?)\s+(.*)$", gated_txt, re.M):
        vals = re.findall(r"(-?[\d.]+|inf|never)/(-?[\d.]+|inf|never)", m[2])
        if len(vals) >= 6:
            cells[m[1]] = [(float(a.replace("never", "inf")), float(b.replace("never", "inf"))) for a, b in vals]
    def margin(col, f):
        ms = [f(v[col][0], v[col][1]) for v in cells.values() if len(v) > col]
        return min(ms) if ms else None
    mg = {"A1": margin(0, lambda o, c: c - (o - 3)), "A2": margin(1, lambda o, c: (o + 0.1) - c), "A4": margin(4, lambda o, c: c - (o - 3))}
    bnd = {"A1": "cand >= base - 3 dB", "A2": "cand <= base + 0.1 s", "A4": "cand >= base - 3 dB"}
    for m in re.finditer(r"^(A(\d+)[^\n:]*): (PASS|FAIL)(?:  <- (.*))?$", txt, re.M):
        aid = "A" + m[2]
        st = m[3]
        note = (m[4] or "")[:300]
        margin_v = mg.get(aid)
        extra = ""
        if aid == "A3":
            lbs = [float(x) for x in re.findall(r"zimtohrli B delta, pooled: .*? \[([+-][\d.]+),", txt)]
            margin_v = min(lbs) + 0.05 if lbs else None
            extra = "min pooled Zimtohrli lb vs -0.05"
        elif aid == "A11":
            ms = [float(x) for x in re.findall(r"zimtohrli no-echo delta vs oracle, .*?mean ([+-][\d.]+)", txt)]
            margin_v = min(ms) + 0.05 if ms else None
            extra = "min Zimtohrli mean vs -0.05"
        elif aid == "A12":
            ds = [float(x) for x in re.findall(r"delta ([+-][\d.]+)$", txt[txt.index("A12 low-level"):], re.M)[:2]]
            margin_v = min(ds) + 3 if ds else None
            extra = "min delta vs -3 dB"
        if st == "FAIL" and aid in ("A5", "A11"):
            waived = []
            if aid == "A5":
                rf = reeval_a5(txt)
                it = known("a5-zimtohrli-cells")
                keep = []
                for cell, kind, val, text in rf:
                    if it and kind == "zD" and cell in it["rows"] and val >= it["rows"][cell] - it["tolerance"]:
                        waived.append(f"{text} (known, recorded {it['rows'][cell]})")
                    else:
                        keep.append(text + (f" (WORSE than recorded {it['rows'][cell]})" if it and kind == "zD" and cell in it["rows"] else ""))
                rf = keep
            else:
                rf = reeval_a11(txt)
            note = ("harness (absolute level bounds) failed; re-evaluated under 3i amendment 1: " + ("still fails: " + "; ".join(rf[:4]) if rf else "passes") +
                    ("; known, not worse than recorded: " + "; ".join(waived) + " [" + it["doc"] + "]" if waived else "") + ". harness: " + note)[:700]
            st = "FAIL" if rf else ("WARN" if waived else "PASS")
        add(f"{aid}", m[1] + (f" [margin: {extra}]" if extra else ""), "-", "-", bnd.get(aid, "per cell, see harness"), "-" if margin_v is None else f"{margin_v:+.2f}", st, note)
    for aid in ("A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A11", "A12"):
        if not any(r["id"] == aid for r in ROWS):
            add(aid, aid + " (harness)", "-", "-", "-", "-", "FAIL", "verdict line missing in harness/summary.txt")


# ------------------------------------------------------------------ aec-real
H1_CLAUSES = (("st echo lb", -0.05), ("dt combined lb", -0.05), ("dt other (guard) lb", -0.15), ("nst other lb", -0.05))


def aec_real(out):
    md = read(out + "/aec-real/scorer.md")
    if md is None:
        missing("A13", "A13 H-A1/H-A2 on H3/H4", "scorer.md", "aec_scorer")
    else:
        seen = 0
        for m in re.finditer(r"^- (A13 )?(H-A[12]) \((H\d) (\d+) Hz\): (PASS|FAIL)\s+\[(.*?)\](.*)$", md, re.M):
            if "report-only" in m[7]:
                continue
            seen += 1
            a13, kind, st_, rate, verdict, br = m[1], m[2], m[3], int(m[4]), m[5], m[6]
            tag = f"{'A13 ' if a13 else ''}{kind} {st_} {rate // 1000} kHz"
            if kind == "H-A1":
                clause_fail = False
                for name, bound in H1_CLAUSES:
                    v = re.search(re.escape(name) + r" ([+-][\d.]+)", br)
                    if not v:
                        add(f"{tag} {name}", f"{tag}: {name}", "-", "-", f">= {bound}", "-", "FAIL", "clause missing in scorer output")
                        continue
                    val = float(v[1])
                    ok = val >= bound
                    status, note = ("PASS", "") if ok else ("FAIL", "")
                    kid = f"{'A13 ' if a13 else ''}H-A1 {st_} {rate} Hz {name}"
                    add(kid, f"{tag}: {name} (AECMOS DMOS delta, candidate - baseline)", "0 (reference)", signed(val), f">= {bound}", signed(val - bound), status, note, {"val": val})
                    clause_fail |= not ok
                if (verdict == "FAIL") != clause_fail:
                    add(f"{tag} consistency", f"{tag}: scorer verdict vs clause check", verdict, "clauses fail" if clause_fail else "clauses pass", "agree", "-", "FAIL", "scorer text and summarize.py disagree")
            else:
                v = re.search(r"candidate ([\d.]+) dB, difference ([+-][\d.]+) dB, bound ([+-]?\d+)", br)
                o = re.search(r"oracle ([\d.]+) dB", br)
                if not v:
                    add(tag, tag, "-", "-", "-", "-", "FAIL", "unparsed: " + br[:80])
                    continue
                diff, bound = float(v[2]), float(v[3])
                ok = diff >= bound
                add(f"{tag}", f"{tag}: median capped M2 (dB)", o[1] if o else "-", v[1], f"diff >= {bound:g} dB", f"{diff - bound:+.2f}", "PASS" if ok else "FAIL", f"difference {diff:+.2f} dB")
                if (verdict == "PASS") != ok:
                    add(f"{tag} consistency", f"{tag}: scorer verdict vs clause check", verdict, "-", "agree", "-", "FAIL", "scorer text and summarize.py disagree")
        if not seen:
            add("A13", "A13 verdict lines", "-", "-", "-", "-", "FAIL", "no gated verdict line found in scorer.md")
        nb = re.search(r"(\d+) \(pair, rate\) jobs, (\d+) s wall", md)
        if "Gated:" in md:
            add("A13-tally", "scorer tally (informational)", "-", "-", "-", "-", "INFO", re.search(r"Gated: .*", md)[0])
    a = load(out + "/aec-real/a14.json")
    if not a:
        missing("A14", "A14 near-end level", "a14.json", "a14")
    else:
        c, b = a["libs"]["candidate"], a["libs"]["baseline"]
        n = a["n"]
        add("A14a", "A14 H3 near-end single talk: median out-mic level (dB)", f"{b['median']:+.2f}", f"{c['median']:+.2f}", ">= -0.2", f"{c['median'] + 0.2:+.2f}", "PASS" if c["median"] >= -0.2 else "FAIL")
        frac = 100.0 * c["n_lt_3"] / n
        add("A14b", "A14 clips below -3 dB (%)", f"{100.0 * b['n_lt_3'] / n:.1f}", f"{frac:.1f}", "<= 2.0", f"{2.0 - frac:+.1f}", "PASS" if frac <= 2.0 else "FAIL", f"{c['n_lt_3']} of {n}; min {c['min']:+.1f} dB")


# ------------------------------------------------------------------ ns-real
def ns_real(out):
    rep = read(out + "/ns-real/report.txt")
    if rep is None:
        missing("B", "B1/B2/B3/B11 on D1", "report.txt", "ns_report")
        return
    for rate in (16000, 8000):
        m = re.search(rf"== policy 1, {rate} Hz, n=(\d+), GATED: raw [\d.]+ oracle ([\d.]+) candidate ([\d.]+)\n(.*?)(?=\n== )", rep, re.S)
        if not m:
            add(f"B-{rate}", f"D1 {rate // 1000} kHz policy 1", "-", "-", "-", "-", "FAIL", "section missing in report")
            continue
        n, ob, oc, body = int(m[1]), m[2], m[3], m[4]
        groups = re.findall(r"noise (\S+)\s+n=\s*(\d+) o=([\d.]+) c=([\d.]+) delta ([+-][\d.]+) \[([+-][\d.]+),([+-][\d.]+)\]", body)
        k = f"{rate // 1000} kHz"
        if groups:
            worst = min(groups, key=lambda g: float(g[5]))
            bad = [g[0] for g in groups if float(g[5]) < -0.05]
            add(f"B1-{rate}", f"B1 D1 {k}: worst noise type, lower bound of Zimtohrli delta ({len(groups)} types)", f"{worst[2]}", f"{worst[3]}", ">= -0.05",
                f"{float(worst[5]) + 0.05:+.4f}", "FAIL" if bad else "PASS", f"{worst[0]} {worst[4]} [{worst[5]},{worst[6]}]" + (f"; failing: {', '.join(bad)}" if bad else ""))
        else:
            add(f"B1-{rate}", f"B1 D1 {k}", "-", "-", ">= -0.05", "-", "FAIL", "no noise groups parsed")
        a = re.search(r"ALL n=\d+ delta ([+-][\d.]+) \[([+-][\d.]+),([+-][\d.]+)\]\s+mean>=0: (\w+); lower bound > 0: (\w+)", body)
        if a:
            mean = float(a[1])
            add(f"B2-{rate}", f"B2 D1 {k}: overall mean Zimtohrli delta", ob, oc, ">= 0", f"{mean:+.4f}", "PASS" if mean >= 0 else "FAIL", f"[{a[2]},{a[3]}]; 'improved' (lower bound > 0): {a[5]}")
        else:
            add(f"B2-{rate}", f"B2 D1 {k}", "-", "-", ">= 0", "-", "FAIL", "ALL line missing")
        b3 = re.search(r"B3 worst (\S+) \(([^)]*)\) ([+-][\d.]+) -> \w+; files below -0.30: (\d+); files below -0.05: (\d+) of (\d+)", body)
        if b3:
            worst, below, tot = float(b3[3]), int(b3[4]), int(b3[6])
            allowed = int(0.005 * tot) if tot >= 200 else 0
            ok = below <= allowed and worst >= -0.50
            add(f"B3-{rate}", f"B3 D1 {k}: files below -0.30 (amended: <= 0.5 %, none below -0.50)", "-", f"{below} (worst {worst:+.3f})", f"<= {allowed} files, worst >= -0.50",
                f"{allowed - below} files / {worst + 0.5:+.3f}", "PASS" if ok else "FAIL", f"worst {b3[1]} ({b3[2]})")
        else:
            add(f"B3-{rate}", f"B3 D1 {k}", "-", "-", "-", "-", "FAIL", "B3 line missing")
        v = re.search(rf"^\s+{rate} Hz visqol\s+n=\d+ delta ([+-][\d.]+) \[([+-][\d.]+),([+-][\d.]+)\]\s+o=([\d.]+) c=([\d.]+)", rep, re.M)
        if v:
            lb = float(v[2])
            add(f"B11-{rate}", f"B11 D1 {k}: ViSQOL delta lower bound", v[4], v[5], ">= -0.05", f"{lb + 0.05:+.4f}", "PASS" if lb >= -0.05 else "FAIL", f"mean {v[1]} [{v[2]},{v[3]}]")
        else:
            add(f"B11-{rate}", f"B11 D1 {k}: ViSQOL", "-", "-", ">= -0.05", "-", "FAIL", "ViSQOL line missing (extras not computed?)")
        for mname in ("pesq", "sig", "bak", "ovrl"):
            x = re.search(rf"^\s+{rate} Hz {mname}\s+n=\d+ delta ([+-][\d.]+) \[([+-][\d.]+),([+-][\d.]+)\]\s+o=([\d.]+) c=([\d.]+)", rep, re.M)
            if x:
                add(f"I-{mname}-{rate}", f"report-only D1 {k}: {mname.upper()} delta", x[4], x[5], "-", "-", "INFO", f"{x[1]} [{x[2]},{x[3]}]")
    lag = re.findall(r"^  policy 1 (\d+) Hz: known (\d+); .*?flagged \(>2 from known\) oracle (\d+), candidate (\d+)", rep, re.M)
    for rate, known_l, fo, fc in lag:
        if rate in ("16000", "8000"):
            add(f"B6-{rate}", f"B6 NS delay {int(rate) // 1000} kHz: files with lag > 2 samples from {known_l}", fo, fc, "0", "-", "PASS" if fc == "0" else "FAIL")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--stage", required=True)
    ap.add_argument("--known", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "known_issues.json"))
    ap.add_argument("--github-summary")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    for it in (load(a.known) or {}).get("items", []):
        KNOWN[it["id"]] = it
    for line in (read(out + "/steps.tsv") or "").splitlines():
        n, rc, s = line.split("\t")
        STEPS[n] = (int(rc), int(s))
    info = load(out + "/info.json") or {}
    global BASE_SHA
    BASE_SHA = info.get("baseline_sha") or ""
    {"fast": fast, "aec-real": aec_real, "ns-real": ns_real}[a.stage](out)
    apply_known()
    # steps that failed without the output they produce being judged elsewhere
    for n, (rc, s) in STEPS.items():
        if rc != 0 and n.startswith(("build_",)):
            add(f"step-{n}", f"step {n}", "-", f"exit {rc}", "0", "-", "FAIL", f"see logs/{n}.log")
    nf = sum(r["status"] == "FAIL" for r in ROWS)
    nw = sum(r["status"] == "WARN" for r in ROWS)
    L = [f"## Release gate, stage `{a.stage}`: baseline `{info.get('baseline')}` vs candidate `{info.get('candidate')}`"
         + (f" (oracle `{info['oracle']}` report-only)" if info.get("oracle") else ""), "",
         f"**{'FAIL' if nf else 'PASS'}**: {sum(r['status'] == 'PASS' for r in ROWS)} pass, {nw} warn (known items), {nf} fail, {sum(r['status'] == 'INFO' for r in ROWS)} report-only.", "",
         "| Criterion | Baseline | Candidate | Bound | Margin | Status |", "|---|---|---|---|---|---|"]
    for r in ROWS:
        note = f" {r['note']}" if r["note"] and r["status"] in ("FAIL", "WARN", "INFO") else ""
        L.append(f"| {r['criterion']}{(' <br><sub>' + r['note'] + '</sub>') if r['note'] else ''} | {r['baseline']} | {r['candidate']} | {r['bound']} | {r['margin']} | **{r['status']}** |")
    L += ["", "Step timings: " + ", ".join(f"{n} {s} s" + ("" if rc == 0 else f" (exit {rc})") for n, (rc, s) in STEPS.items())]
    md = "\n".join(L)
    print(md)
    open(out + "/summary.md", "w").write(md + "\n")
    json.dump({"stage": a.stage, "info": info, "fail": nf, "warn": nw, "rows": ROWS, "steps": STEPS}, open(out + "/summary.json", "w"), indent=1)
    if a.github_summary:
        with open(a.github_summary, "a") as f:
            f.write(md + "\n")
    sys.exit(1 if nf else 0)


if __name__ == "__main__":
    main()
