#!/usr/bin/env python3
"""Field-corpus replay metrics (report-only, nothing pre-registered; docs/field_observations.md section 18).
Run with the holdout venv:  python -I scripts/field_replay_report.py WORKDIR CORPUSDIR ORACLE_SO BRANCH_SO DRIVER
Setup (nothing here goes into git):
  scripts/build_host_libs.sh WORKDIR/libs 475278e <branch commit>        # -> lib_475278e.so, lib_<commit>.so (xval wants these names)
  gcc -O2 -Isrc -o WORKDIR/libs/field_replay_driver scripts/field_replay_driver.c -ldl -lm
  ffmpeg -i CORPUSDIR/flac/<clip>.flac -f s16le -ac 1 WORKDIR/raw/<clip>.s16   # take1_lossless_talk_clap_steps, lossless_quiet_a (+ q_/mus_/sp_ clips for xval)
Audio stays outside git: WORKDIR holds raw/processed s16 files, CORPUSDIR/replay gets results.json.
Conventions: dBFS = 10 log10(mean square / 32768^2) (a full-scale sine is -3 dBFS); PSD by Welch, Hann, 16384 samples
(0.98 Hz bins) for 16 kHz; the NS delay (96 samples, measured) is removed from NS-on outputs before slicing."""
import sys, os, json, subprocess, itertools
import numpy as np
from scipy import signal
from concurrent.futures import ThreadPoolExecutor

FS = 16000
NS_DELAY = 96
BANDS = [(0, 50), (50, 120), (120, 250), (250, 500), (500, 2000), (2000, 4000), (4000, 6000), (6000, 8000)]
SPEECH = (300, 3400)
COMB0 = 29.85
COMB_K = list(range(7, 18))
CLAP_ONSETS = {
    "sync_start_claps": [4.3, 4.7, 5.7, 7.0],
    "claps_12_onsets": [99.1, 101.3, 104.2, 107.6, 110.9, 114.3, 117.8, 120.8, 123.9, 127.2, 129.8, 132.2],
    "sync_end_claps": [244.8, 246.2, 247.8],
}


def db(p):
    return 10 * np.log10(max(p, 1e-12))


def psd(x):
    f, p = signal.welch(x.astype(float), FS, window="hann", nperseg=16384, noverlap=8192, detrend=False)
    return f, p


def band_power(f, p, lo, hi):
    m = (f >= lo) & (f < hi)
    return db(np.sum(p[m]) * (f[1] - f[0]) / 32768.0 ** 2)


def line_mask(f):
    """True where a bin is more than 1.5 Hz from 60/120/180 Hz and from k x 29.85 Hz, k = 7..17 (gate section 3k E4)."""
    keep = np.ones(len(f), bool)
    for f0 in [60.0, 120.0, 180.0] + [k * COMB0 for k in COMB_K]:
        keep &= np.abs(f - f0) > 1.5
    return keep


def band_power_noline(f, p, lo, hi):
    m = (f >= lo) & (f < hi) & line_mask(f)
    return db(np.sum(p[m]) * (f[1] - f[0]) / 32768.0 ** 2)


def recovery_metrics(y, x):
    """Section 3k E6 on the whole take (delay-compensated y against x): 1 s windows of the output level minus the input
    level (dB) over two stretches, the reference offset, and the time until the offset is within 1 dB of it.
    A: after the last start clap (7.0 s) into silence_1 (10-33 s), windows from 8 s to 33 s, reference 24-33 s.
    B: after speech_near_1m (ends 73 s) into silence_2 (77-97 s), windows from 73 s to 97 s, reference silence_1 24-33 s."""
    def offs(a, b):
        out = []
        for t in range(int(a), int(b)):
            seg_y = y[t * FS:(t + 1) * FS].astype(float)
            seg_x = x[t * FS:(t + 1) * FS].astype(float)
            out.append(db(np.mean(seg_y ** 2) / 32768.0 ** 2) - db(np.mean(seg_x ** 2) / 32768.0 ** 2))
        return np.array(out)
    ref = float(np.mean(offs(24, 33)))
    res = {"ref_offset_db": ref}
    for name, (a, b) in (("A_startclaps_to_silence1", (8, 33)), ("B_speech1m_to_silence2", (73, 97))):
        o = offs(a, b)
        within = np.abs(o - ref) <= 1.0
        # first window from which every later window stays within 1 dB (the whole stretch, including the silence)
        settle = next((i for i in range(len(o)) if within[i:].all()), None)
        res[name] = {"offsets_db": [float(v) for v in o], "settle_s": None if settle is None else float(settle)}
    return res


def line(f, p, f0):
    """On the whole-segment Hann periodogram (bin = 1/length, 0.02-0.06 Hz): level (dBFS, power within +-1.5 Hz) and
    prominence (dB) = peak within +-0.5 Hz over the median of the flanks 4..14 Hz away. Reproduces field_observations
    section 16 (120 Hz 36.2 against 35.0 dB, comb lines 13.5-17.5 against 13.3-17.5 dB on lossless_quiet_a). Prominence
    grows with segment length, so compare conditions only within one segment."""
    df = f[1] - f[0]
    core = np.abs(f - f0) <= 1.5
    peak = np.abs(f - f0) <= 0.5
    flank = (np.abs(f - f0) >= 4) & (np.abs(f - f0) <= 14)
    lvl = db(np.sum(p[core]) * df / 32768.0 ** 2)
    prom = 10 * np.log10(np.max(p[peak]) / max(np.median(p[flank]), 1e-18))
    # flank level (gate section 3k E1/E2): the median flank bin power over the width of the core, dBFS
    flank_lvl = db(np.median(p[flank]) * np.sum(core) * df / 32768.0 ** 2)
    return lvl, prom, flank_lvl


def frame_db(x):
    n = len(x) // 320
    if n == 0:
        return np.array([-100.0])
    fr = x[: n * 320].astype(float).reshape(n, 320)
    return 10 * np.log10(np.maximum(np.mean(fr ** 2, axis=1), 1e-3) / 32768.0 ** 2)


def seg_metrics(y, x):
    """y processed (delay-compensated), x input, same segment."""
    f, p = psd(y)
    m = {"rms": db(np.mean(y.astype(float) ** 2) / 32768.0 ** 2)}
    m["bands"] = [band_power(f, p, lo, hi) for lo, hi in BANDS]
    m["speech_band"] = band_power(f, p, *SPEECH)
    m["bands_noline"] = [band_power_noline(f, p, lo, hi) for lo, hi in BANDS]   # section 3k E4
    fl, pl = signal.periodogram(y.astype(float), FS, window="hann", detrend=False)
    for name, f0 in (("l60", 60.0), ("l120", 120.0), ("l180", 180.0)):
        m[name] = line(fl, pl, f0)
    cl = [line(fl, pl, k * COMB0) for k in COMB_K]
    m["comb_flank"] = float(np.mean([c[2] for c in cl]))  # 7..17 x 29.85 Hz; 4 x 29.85 = 119.4 Hz lies 0.6 Hz from the 120 Hz mains line and is not separable
    m["comb_level"] = float(np.mean([c[0] for c in cl]))
    m["comb_prom"] = float(np.mean([c[1] for c in cl]))
    fy, fx = frame_db(y), frame_db(x)
    m["frame_p"] = [float(np.percentile(fy, q)) for q in (10, 50, 90)]
    # active-frame speech retention: the top quarter of input frames by energy, 300-3400 Hz power ratio
    n = min(len(fy), len(fx))
    if n >= 8:
        idx = np.argsort(fx[:n])[-(n // 4):]
        sel = lambda a: np.concatenate([a[i * 320:(i + 1) * 320] for i in idx]).astype(float)
        sos = signal.butter(4, SPEECH, btype="bandpass", fs=FS, output="sos")
        ey = np.mean(signal.sosfilt(sos, sel(y)) ** 2); ex = np.mean(signal.sosfilt(sos, sel(x)) ** 2)
        m["active_retention"] = float(10 * np.log10(max(ey, 1e-9) / max(ex, 1e-9)))
    return m


def clap_metrics(y, x, onsets, t0=0.0):
    out = []
    for t in onsets:
        c = int(round((t - t0) * FS))
        a, b = max(c - 480, 0), min(c + 480, len(x))
        c = a + int(np.argmax(np.abs(x[a:b].astype(float))))      # refine the onset to the input's peak
        w0, w1 = max(c - 160, 0), min(c + 1600, len(x))            # -10 ms .. +100 ms
        wy, wx = y[w0:w1].astype(float), x[w0:w1].astype(float)
        out.append({"t": t, "peak_in": db(np.max(np.abs(wx)) ** 2 / 32768.0 ** 2),
                    "peak_out": db(np.max(np.abs(wy)) ** 2 / 32768.0 ** 2),
                    "ret": db(np.sum(wy ** 2)) - db(np.sum(wx ** 2)),
                    "clip_in": int(np.sum(np.abs(wx) >= 32767)), "clip_out": int(np.sum(np.abs(wy) >= 32767))})
    return out


def run_one(args):
    drv, lib, inp, out, ns, hpf, agc, order = args
    ov = out + ".ov"
    subprocess.run([drv, lib, inp, out, str(ns), str(hpf), str(agc), str(order), ov], check=True)
    return int(open(ov).read())


def main():
    work, corpus, oracle, branch, drv = sys.argv[1:6]
    os.makedirs(work + "/proc", exist_ok=True)
    os.makedirs(corpus + "/replay", exist_ok=True)
    manifest = {c["file"]: c for c in json.load(open(corpus + "/manifest.json"))["clips"]}
    clips = {"take1": ("take1_lossless_talk_clap_steps", manifest["take1_lossless_talk_clap_steps.flac"]["segments"]),
             "quiet_a": ("lossless_quiet_a", [{"name": "quiet_a", "start_s": 0.0, "end_s": 44.0}])}
    conds = [(ns, h, a, 0) for ns in (-1, 0, 1, 2, 3) for h in (0, 1) for a in (0, 1)]
    conds += [(ns, 1, 1, o) for o in (1, 2) for ns in (-1, 1, 2)]   # order 1 = vendor NS,AGC,HPF (design section 2); 2 = HPF,NS,AGC (R3/D3); HPF+AGC cells
    jobs, keys = [], []
    for cn, (stem, _) in clips.items():
        inp = f"{work}/raw/{stem}.s16"
        for lib_name, lib in (("oracle", oracle), ("branch", branch)):
            for c in conds:
                if c[:3] == (-1, 0, 0) or (c[3] == 2 and c[0] == -1):
                    continue  # pass-through; HPF+AGC without NS is the same in every order
                key = f"{cn}.{lib_name}.ns{c[0]}.h{c[1]}.a{c[2]}.o{c[3]}"
                jobs.append((drv, lib, inp, f"{work}/proc/{key}.s16", c[0], c[1], c[2], c[3])); keys.append(key)
    with ThreadPoolExecutor(4) as ex:
        overs = list(ex.map(run_one, jobs))
    overs = dict(zip(keys, overs))
    res = {}
    for cn, (stem, segs) in clips.items():
        x = np.fromfile(f"{work}/raw/{stem}.s16", "<i2")
        sig = {"input": x}
        for k in keys:
            if k.startswith(cn + "."):
                y = np.fromfile(f"{work}/proc/{k}.s16", "<i2")
                ns = int(k.split(".ns")[1].split(".")[0])
                if ns >= 0:
                    y = y[NS_DELAY:]
                sig[k[len(cn) + 1:]] = y
        for name, y in sig.items():
            for s in segs:
                a, b = int(s["start_s"] * FS), int(s["end_s"] * FS)
                a_, b_ = a, min(b, len(y), len(x))
                m = seg_metrics(y[a_:b_], x[a_:b_])
                if s["name"] in CLAP_ONSETS:
                    m["claps"] = clap_metrics(y[a_:b_], x[a_:b_], CLAP_ONSETS[s["name"]], s["start_s"])
                res.setdefault(cn, {}).setdefault(name, {})[s["name"]] = m
            res[cn][name]["_overs"] = overs.get(f"{cn}.{name}", 0)
            if cn == "take1" and len(y) >= 100 * FS:
                res[cn][name]["_recovery"] = recovery_metrics(y, x)
    tag = os.environ.get("REPLAY_TAG", "")
    json.dump(res, open(corpus + f"/replay/results{tag}.json", "w"))
    print("wrote", corpus + f"/replay/results{tag}.json")


if __name__ == "__main__":
    main()
