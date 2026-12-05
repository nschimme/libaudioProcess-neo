#!/usr/bin/env python3
"""Fetch the NS development set D1 (quality_gate_proposal.md 2a): the 400 clips listed in scripts/d1_subset.csv from the VoiceBank+DEMAND
28-speaker TRAINING set (Edinburgh DataShare 10283/2791, CC BY 4.0).  Downloads the two zips (about 2.8 GB + 2.5 GB), verifies SHA-256
against the values recorded in the d1_subset.csv header, extracts only the listed clips to DATA/noisy/<id>.wav and DATA/clean/<id>.wav
(the layout scripts/score_holdout.py --set D1 reads), and deletes the zips.  Already complete data is left alone.

usage: fetch_d1.py DATA_DIR [--csv scripts/d1_subset.csv] [--tmp DIR]   (--tmp: where the zips go while extracting; default DATA_DIR/.download,
       never use a RAM-backed /tmp for it)
"""
import argparse, hashlib, os, re, shutil, sys, urllib.request, zipfile

BASE = "https://datashare.ed.ac.uk/server/api/core/bitstreams/%s/content"
ARCHIVES = {  # role: (file name, bitstream uuid, size)
    "noisy": ("noisy_trainset_28spk_wav.zip", "ecb5a102-bb00-46d3-8af5-40c79823b837", 2830205201),
    "clean": ("clean_trainset_28spk_wav.zip", "245452b6-6235-44b6-a6f9-e7eb19797769", 2486057279),
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def download(url, dest, size):
    have = os.path.getsize(dest) if os.path.exists(dest) else 0
    if have == size:
        return
    if have > size:
        os.remove(dest)
        have = 0
    req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
    with urllib.request.urlopen(req) as r, open(dest, "ab" if have and r.status == 206 else "wb") as f:
        shutil.copyfileobj(r, f, 1 << 22)
    if os.path.getsize(dest) != size:
        sys.exit(f"fetch_d1: {dest}: size {os.path.getsize(dest)} != expected {size} (rerun to resume)")


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("--csv", default=os.path.join(here, "..", "..", "scripts", "d1_subset.csv"))
    ap.add_argument("--tmp")
    a = ap.parse_args()
    data = os.path.abspath(a.data)
    ids, want = [], {}
    for line in open(a.csv):
        m = re.match(r"# source (\S+) sha256=([0-9a-f]{64})", line)
        if m:
            want[m.group(1)] = m.group(2)
        elif line and line[0] != "#" and not line.startswith("file_id"):
            ids.append(line.split(",")[0])
    assert len(ids) == 400, len(ids)
    if all(os.path.exists(f"{data}/{r}/{i}.wav") for r in ARCHIVES for i in ids):
        print("fetch_d1: all 800 files present in", data)
        return
    tmp = os.path.abspath(a.tmp or data + "/.download")
    os.makedirs(tmp, exist_ok=True)
    for role, (name, uuid, size) in ARCHIVES.items():
        z = f"{tmp}/{name}"
        print(f"fetch_d1: {name} ({size / 1e9:.2f} GB)", flush=True)
        download(BASE % uuid, z, size)
        if sha256(z) != want[name]:
            sys.exit(f"fetch_d1: SHA-256 of {name} differs from {want[name]}; delete {z} and rerun")
        os.makedirs(f"{data}/{role}", exist_ok=True)
        with zipfile.ZipFile(z) as zf:
            by = {os.path.basename(n)[:-4]: n for n in zf.namelist() if n.endswith(".wav")}
            missing = [i for i in ids if i not in by]
            if missing:
                sys.exit(f"fetch_d1: {name} lacks {len(missing)} listed clips, e.g. {missing[:3]}")
            for i in ids:
                with zf.open(by[i]) as src, open(f"{data}/{role}/{i}.wav", "wb") as dst:
                    shutil.copyfileobj(src, dst)
        os.remove(z)
    shutil.rmtree(tmp, ignore_errors=True)
    print("fetch_d1: wrote 400 noisy + 400 clean clips to", data)


if __name__ == "__main__":
    main()
