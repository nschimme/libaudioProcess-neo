#!/usr/bin/env python3
"""Build the sealed held-out set H6 (docs/quality_gate_proposal.md section 3g, "H6 recipe").

Speech: EARS test speakers p102-p107 (48 kHz).  Noise: ESC-50 (44.1 kHz, resampled to 48 kHz with polyphase 160/147).
600 mixes, 100 per speaker, 150 per SNR bin (0-5, 5-10, 10-15, 15-20 dB), numpy default_rng(SEED) for every choice.
Output: OUT/H6/noisy/<id>.flac, OUT/H6/clean/<id>.flac (mono 16-bit, 48 kHz) and OUT/H6/index.csv.

This script mixes and measures only levels and durations; it never runs either audio library and computes no quality metric.

  make_h6.py --ears-dir DIR_WITH_p102.zip..p107.zip --esc50 esc50.zip --out OUT [--stats stats.json]
Run with python -I.
"""
import argparse, csv, io, json, os, re, sys, zipfile
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

SEED = 20261205
SPEAKERS = ["p102", "p103", "p104", "p105", "p106", "p107"]
PER_SPEAKER = 100
BINS = [(0, 5), (5, 10), (10, 15), (15, 20)]
RATE = 48000
WIN_S = 8.0
MIN_S = 4.0
FRAME = RATE // 100          # 10 ms speech frames
XFADE = RATE // 10           # 100 ms crossfade
EXCLUDE_PREFIX = ("nonverbal", "interjection", "vegetative", "melodic")


def speech_ok(name):
    base = os.path.basename(name).lower()
    return base.endswith(".wav") and not base.startswith(EXCLUDE_PREFIX) and "whisper" not in base


def speech_level(x):
    """Mean power of the 10 ms frames within 40 dB (power) of the loudest frame."""
    n = len(x) // FRAME
    p = (x[: n * FRAME].reshape(n, FRAME) ** 2).mean(axis=1)
    return p[p >= p.max() * 1e-4].mean() if p.max() > 0 else 0.0


def noise_eligible(x44):
    """At least 4.5 of 5 s (90% of 10 ms frames) have RMS within 60 dB of the clip's peak sample level."""
    peak = np.abs(x44).max()
    if peak == 0:
        return False
    f = 441
    n = len(x44) // f
    rms = np.sqrt((x44[: n * f].reshape(n, f) ** 2).mean(axis=1))
    return (rms >= peak * 1e-3).mean() >= 0.9


def join(a, b):
    w = 0.5 - 0.5 * np.cos(np.pi * np.arange(XFADE) / XFADE)
    mid = a[-XFADE:] * (1 - w) + b[:XFADE] * w
    return np.concatenate([a[:-XFADE], mid, b[XFADE:]])


def snr_bin(db):
    for lo, hi in BINS:
        if lo <= db < hi:
            return "%d-%d" % (lo, hi)
    raise SystemExit("snr out of bins")


def build(ears_zips, esc_zip, out_root):
    rng = np.random.default_rng(SEED)
    # --- noise pool
    zesc = zipfile.ZipFile(esc_zip)
    meta_name = [n for n in zesc.namelist() if n.endswith("meta/esc50.csv")][0]
    prefix = meta_name[: -len("meta/esc50.csv")]
    meta = list(csv.DictReader(io.StringIO(zesc.read(meta_name).decode())))
    elig, n_excl = {}, 0
    for r in meta:
        x, rate = sf.read(io.BytesIO(zesc.read(prefix + "audio/" + r["filename"])), dtype="float64")
        if rate != 44100 or x.ndim != 1 or len(x) != 220500:
            raise SystemExit("unexpected ESC-50 clip: " + r["filename"])
        if noise_eligible(x):
            elig.setdefault(r["category"], []).append(r["filename"])
        else:
            n_excl += 1
    classes = sorted(c for c, v in elig.items() if len(v) >= 2)
    for c in elig:
        elig[c].sort()
    noise_cache = {}

    def noise48(fn):
        if fn not in noise_cache:
            x, _ = sf.read(io.BytesIO(zesc.read(prefix + "audio/" + fn)), dtype="float64")
            noise_cache[fn] = resample_poly(x, 160, 147)
        return noise_cache[fn]

    # --- speech pool: (zip, member, frames) per speaker
    zears, pool = {}, {}
    for sp in SPEAKERS:
        z = zipfile.ZipFile(ears_zips[sp])
        zears[sp] = z
        pool[sp] = []
        for n in sorted(z.namelist()):
            if speech_ok(n):
                with sf.SoundFile(z.open(n)) as f:
                    if f.samplerate != RATE or f.channels != 1:
                        raise SystemExit("unexpected EARS format: " + n)
                    if f.frames >= MIN_S * RATE:
                        pool[sp].append((n, f.frames))
    os.makedirs(os.path.join(out_root, "H6", "noisy"), exist_ok=True)
    os.makedirs(os.path.join(out_root, "H6", "clean"), exist_ok=True)
    rows, scaled, errs = [], 0, []
    for k in range(len(SPEAKERS) * PER_SPEAKER):
        sp = SPEAKERS[k // PER_SPEAKER]
        lo, hi = BINS[k % 4]            # 25 clips per bin per speaker, 150 per bin overall
        while True:
            name, frames = pool[sp][int(rng.integers(len(pool[sp])))]
            if frames <= 10 * RATE:     # 4-10 s: the whole file
                start, length = 0, frames
            else:
                start, length = int(rng.integers(0, frames - int(WIN_S * RATE) + 1)), int(WIN_S * RATE)
            with sf.SoundFile(zears[sp].open(name)) as f:
                f.seek(start)
                s = f.read(length, dtype="float64")
            if speech_level(s) > 0:
                break
        cls = classes[int(rng.integers(len(classes)))]
        ia, ib = rng.choice(len(elig[cls]), size=2, replace=False)
        fa, fb = elig[cls][int(ia)], elig[cls][int(ib)]
        n = join(noise48(fa), noise48(fb))
        s = s[: len(n)]                 # two joined 5 s clips are 9.9 s: a whole-file speech clip of 9.9-10 s is cut to that
        n = n[: len(s)]
        length = len(s)
        snr = float(rng.uniform(lo, hi))
        g = np.sqrt(speech_level(s) / ((n ** 2).mean() * 10 ** (snr / 10)))
        mix = s + g * n
        peak = np.abs(mix).max()
        f_ = 1.0
        if peak > 0.99:
            f_ = 0.99 / peak
            scaled += 1
        cq = np.clip(np.rint(s * f_ * 32768.0), -32768, 32767).astype(np.int16)
        mq = np.clip(np.rint(mix * f_ * 32768.0), -32768, 32767).astype(np.int16)
        cf = cq.astype(np.float64)
        nf = mq.astype(np.float64) - cf
        ach = 10 * np.log10(speech_level(cf) / (nf ** 2).mean())
        errs.append(ach - snr)
        fid = "h6_%03d" % k
        for sub, arr in (("noisy", mq), ("clean", cq)):
            p = os.path.join(out_root, "H6", sub, fid + ".flac")
            sf.write(p, arr, RATE, subtype="PCM_16", format="FLAC")
            back, r = sf.read(p, dtype="int16")
            if r != RATE or not np.array_equal(back, arr):
                raise SystemExit("FLAC round-trip is not lossless: " + p)
        rows.append({"id": fid, "noisy_path": "noisy/%s.flac" % fid, "clean_path": "clean/%s.flac" % fid,
                     "speaker": sp, "source_file": os.path.basename(name),
                     "window_start_s": "%.4f" % (start / RATE), "window_len_s": "%.4f" % (length / RATE),
                     "noise_class": cls, "noise_clip_a": fa, "noise_clip_b": fb,
                     "snr_db": "%.2f" % snr, "achieved_snr_db": "%.2f" % ach, "snr_bin": "%d-%d" % (lo, hi),
                     "peak_scale": "%.5f" % f_, "duration_s": "%.4f" % (len(cq) / RATE),
                     "orig_rate": RATE, "samples": len(cq)})
    with open(os.path.join(out_root, "H6", "index.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    e = np.abs(np.array(errs))
    return {"clips": len(rows), "per_bin": {b: sum(r["snr_bin"] == b for r in rows) for b in ["0-5", "5-10", "10-15", "15-20"]},
            "snr_err_max": float(e.max()), "snr_err_mean_abs": float(e.mean()), "snr_err_mean": float(np.mean(errs)),
            "peak_scaled": scaled, "noise_excluded": n_excl, "noise_eligible": 2000 - n_excl,
            "noise_classes_used": len(classes)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ears-dir", required=True)
    ap.add_argument("--esc50", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--stats")
    a = ap.parse_args()
    stats = build({sp: os.path.join(a.ears_dir, sp + ".zip") for sp in SPEAKERS}, a.esc50, a.out)
    print(json.dumps(stats, indent=1))
    if a.stats:
        json.dump(stats, open(a.stats, "w"), indent=1)


if __name__ == "__main__":
    main()
