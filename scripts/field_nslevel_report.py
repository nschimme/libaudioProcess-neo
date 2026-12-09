#!/usr/bin/env python3
"""Gate section 3p: camera ns_level clips against the replay of the vendor library. usage: DIR DRV ORACLE_LIB"""
import sys, subprocess, numpy as np
from scipy.io import wavfile
d, drv, lib = sys.argv[1:4]
FS = 16000
def load(n):
    r, x = wavfile.read(f"{d}/{n}.wav"); assert r == FS
    return x[3 * FS:].astype(np.int16)            # drop the first 3 s (settle, decoder lead-in)
def q(x):
    x = x.astype(float); X = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2; f = np.fft.rfftfreq(len(x), 1 / FS)
    b = lambda lo, hi: 10 * np.log10(X[(f >= lo) & (f < hi)].sum() + 1e-9)
    return np.array([10 * np.log10(np.mean(x ** 2) + 1e-9), b(0, 2000), b(2000, 4000), b(4000, 8000)])
raw = [q(load(f"raw{i}")) for i in range(5)]
print("raw rms/0-2/2-4/4-8k:", *[np.round(r, 1).tolist() for r in raw])
print("raw spread (dB):", np.round(np.max(raw, 0) - np.min(raw, 0), 1).tolist())
cam = {k: q(load(f"l{k}")) - (raw[k] + raw[k + 1]) / 2 for k in range(4)}
x = load("raw2"); x.tofile(f"{d}/raw2.s16")
rep = {}
for k in range(4):
    subprocess.run([drv, lib, f"{d}/raw2.s16", f"{d}/rep{k}.s16", str(k), "0", "0", "0"], check=True)
    y = np.fromfile(f"{d}/rep{k}.s16", "<i2")[96:]
    rep[k] = q(y) - q(x[:len(y)])
print("level  camera attenuation rms/0-2/2-4/4-8k        replay policy (same)")
for k in range(4):
    print(k, np.round(cam[k], 1).tolist(), np.round(rep[k], 1).tolist())
print("max |camera level i - replay policy j| over the four quantities:")
for i in range(4):
    print(i, [round(float(np.max(np.abs(cam[i] - rep[j]))), 1) for j in range(4)])
