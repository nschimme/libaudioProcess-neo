#!/usr/bin/env python3
"""Build the scoring set D1 (gate section 3r amendment 1) from ../libaudioProcess-neo-corpus/aec_d1 and take1.
usage: build_aec_d1.py CORPUS OUTDIR      OUTDIR gets index.csv (H3 layout plus scored_from_s) and FLAC files.
farend-singletalk: per sentence, the pair window starts one sentence length + 2 s before the sentence (or at the take start) so the preceding
  material is warm-up; the scored portion starts at the sentence's loopback start (scored_from_s, explicit). `cold` = fewer than that many seconds of warm-up.
nearend-singletalk: take1 speech windows, lpb digital silence.  doubletalk: the far-end pair plus a take1 window at the target's echo start,
  scaled so its active-frame RMS equals the echo RMS + R dB, R in 0, 6, 12 (pair ids ..._r0, _r6, _r12)."""
import sys, os, json, csv
import numpy as np, soundfile as sf
C, OUT = sys.argv[1:3]
FS, D = 16000, 1600
man = json.load(open(C + "/manifest.json")); sent = json.load(open(C + "/far/sentences.json"))
t1m = {c["file"]: c for c in json.load(open(C + "/../manifest.json"))["clips"]}["take1_lossless_talk_clap_steps.flac"]
take1, r = sf.read(C + "/../flac/take1_lossless_talk_clap_steps.flac" if os.path.exists(C + "/../flac/take1_lossless_talk_clap_steps.flac") else C + "/../take1_lossless_talk_clap_steps.flac", dtype="float64"); assert r == FS
take1 = take1 * 32768 if np.max(np.abs(take1)) <= 1.0 else take1
segs = [s for s in t1m["segments"] if s["name"] in ("speech_near_1m", "speech_far_3m")]
pool = np.concatenate([take1[int(s["start_s"] * FS):int(s["end_s"] * FS)] for s in segs])

def active_rms(x):
    n = len(x) // 320
    if n == 0: return 1e-9
    fr = np.mean(x[:n * 320].reshape(n, 320) ** 2, 1); k = max(1, n // 4)
    return float(np.sqrt(np.mean(np.sort(fr)[-k:])))
# take1 stretches (cursor) with the low-level skip rule: reject a stretch whose active level is more than 6 dB below the median of 5 s stretches
lv = np.array([20 * np.log10(active_rms(pool[i:i + 5 * FS]) + 1e-9) for i in range(0, len(pool) - 5 * FS, 5 * FS)]); med = np.median(lv)
cur = [0]
def next_stretch(n):
    """next window of n samples from the pool, wrapping around (the pool is about 70 s: windows are reused, gate section 3r amendment 2)"""
    for _ in range(4 * len(pool) // max(n, 1) + 4):
        if cur[0] + n > len(pool): cur[0] = 0
        w = pool[cur[0]:cur[0] + n]; cur[0] += n
        if 20 * np.log10(active_rms(w) + 1e-9) >= med - 6: return w
    raise RuntimeError("no take1 stretch passes the level rule")

os.makedirs(OUT + "/pairs", exist_ok=True); rows = []; meta = []
def add(sub, pid, mic, lpb, from_s, extra):
    for role, x in (("mic", mic), ("lpb", lpb)):
        rel = f"pairs/{sub}_{pid}_{role}.flac"
        sf.write(f"{OUT}/{rel}", np.clip(np.round(x), -32768, 32767).astype(np.int16), FS, subtype="PCM_16")
        rows.append([rel, sub, f"{len(x)/FS:.4f}", FS, 1, "PCM_16", len(x), os.path.basename(rel), pid, pid, 0, role, f"{from_s:.4f}"])
    meta.append(dict(subset=sub, pair=pid, scored_from_s=from_s, **extra))
for vv, tk in man["takes"].items():
    mic = sf.read(f"{C}/flac/mic_{vv}.flac", dtype="float64")[0] * 32768
    far = sf.read(f"{C}/flac/far_{vv}.flac", dtype="float64")[0] * 32768
    ps = tk["pairs"]; ids = [p["sentence"] for p in ps]
    # sentence positions in the far file: chirp 16000, 32000 silence, then sentence + 32000 silence
    pos = 48000; place = []
    for p in ps:
        d = int(sent[p["sentence"]]["dur_s"] * FS); place.append((pos, d)); pos += d + 32000
    lpb_take = np.zeros(len(mic))
    ch = ps[0]["echo_start_in_take"] - 48000 - D            # chirp's loopback start
    lpb_take[ch:ch + 16000] = far[:16000]
    for p, (fp, d) in zip(ps, place):
        s = p["echo_start_in_take"] - D; lpb_take[s:s + d] = far[fp:fp + d]
    for j, (p, (fp, d)) in enumerate(zip(ps, place)):
        e0 = p["echo_start_in_take"]; ls = e0 - D                               # loopback start of the target
        a = max(0, ls - d - 2 * FS - FS // 2); b = min(len(mic), e0 + d + 2 * FS)
        cold = (ls - a) < d + 2 * FS
        pid = p["id"]; m = mic[a:b]; l = lpb_take[a:b]; from_s = (ls - a) / FS
        echo_rms = np.sqrt(np.mean(mic[e0:e0 + d] ** 2))
        ex = dict(volume=vv, cold=bool(cold), echo_dbfs=p["echo_level_dbfs"], clipped=p["clipped"], clipped_frac=p["clipped"] / len(m))
        add("farend-singletalk", pid, m, l, from_s, ex)
        near = next_stretch(d)
        for R in (0, 6, 12):
            g = echo_rms * 10 ** (R / 20) / (active_rms(near) + 1e-9); mix = m.copy(); n = near * g
            s0 = e0 - a; mix[s0:s0 + d] += n
            over = int(np.sum(np.abs(mix) > 32767)); ex_r = R      # a sum above full scale is clipped by add(); the count is kept in meta (some v20 pairs already clip)
            add("doubletalk", f"{pid}_r{R}", mix, l, from_s, dict(ratio_db=R, ratio_actual_db=float(ex_r), summed_over_full_scale=over, **ex))
        nst = next_stretch(b - a)
        add("nearend-singletalk", pid, nst, np.zeros(b - a), 0.0, dict(volume=vv))
with open(OUT + "/index.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow("path,subset,duration_s,orig_rate,orig_channels,orig_subtype,samples,orig_name,pair_id,session,movement,role,scored_from_s".split(","))
    w.writerows(rows)
json.dump(meta, open(OUT + "/meta.json", "w"), indent=1)
print(len(rows) // 2, "pairs;", sum(1 for m in meta if m["subset"] == "farend-singletalk"), "far-end,", sum(1 for m in meta if m["subset"] == "doubletalk"), "double talk,", sum(1 for m in meta if m["subset"] == "nearend-singletalk"), "near-end;", "cold:", [m["pair"] for m in meta if m.get("cold") and m["subset"] == "farend-singletalk"])
