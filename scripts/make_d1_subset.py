#!/usr/bin/env python3
"""Draw the D1 development subset (docs/quality_gate_proposal.md section 2a).

D1 = VoiceBank+DEMAND training set (28 speakers, Edinburgh DataShare 10283/2791).
40 clips per noise condition, numpy default_rng(20261203), stratified over the SNRs (10 per SNR,
or all clips of a stratum if it has fewer). Only the training-set log is read; no audio is needed,
the SHA-256 of the three source files are recorded in the CSV header when the paths are given.

usage: make_d1_subset.py log_trainset_28spk.txt out.csv [noisy.zip clean.zip logfiles.zip]
"""
import hashlib, sys
import numpy as np

SEED, PER_SNR = 20261203, 10

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()

def main(log, out, *zips):
    rows = [l.split() for l in open(log) if l.strip()]
    rows = sorted((r[0], r[1], int(r[2])) for r in rows)          # (file id, noise, snr), sorted
    rng = np.random.default_rng(SEED)
    pick = []
    for noise in sorted({r[1] for r in rows}):
        for snr in sorted({r[2] for r in rows if r[1] == noise}):
            pool = [r for r in rows if r[1] == noise and r[2] == snr]
            k = min(PER_SNR, len(pool))
            if k < PER_SNR:
                print(f"short stratum {noise} {snr}: {len(pool)}", file=sys.stderr)
            idx = np.sort(rng.choice(len(pool), size=k, replace=False))
            pick += [pool[i] for i in idx]
    with open(out, "w") as f:
        f.write(f"# D1 subset, rng=numpy default_rng({SEED}), {PER_SNR} per noise x SNR stratum, {len(pick)} clips\n")
        f.write(f"# log source: {log.split('/')[-1]} sha256={sha256(log)}\n")
        for z in zips:
            f.write(f"# source {z.split('/')[-1]} sha256={sha256(z)}\n")
        f.write("file_id,noise,snr\n")
        for r in pick:
            f.write(f"{r[0]},{r[1]},{r[2]}\n")
    print(len(pick), "clips")

if __name__ == "__main__":
    main(*sys.argv[1:])
