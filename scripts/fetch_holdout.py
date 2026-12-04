#!/usr/bin/env python3
"""Fetch, verify and normalise the public held-out sets (docs/quality_gate_proposal.md section 3e).

Every wav is stored at its native sample rate as mono 16-bit FLAC (lossless; rate conversion happens at scoring time).
Archives are streamed, hashed against scripts/holdout_manifest.json, read member by member (no extraction
to disk) and deleted afterwards.  The sets are SEALED: this script only downloads, hashes, reads wav
headers and writes the index CSVs.  It never runs either audio library and never computes a quality score.

  fetch_holdout.py --out DIR [--sets H1,H3] [--archive-dir DIR] [--keep-archives]
  fetch_holdout.py --out DIR --check
  fetch_holdout.py --out DIR --pin        (maintainer only: write sha256/size/processed_sha256 to the manifest)
"""
import argparse, csv, hashlib, io, json, os, re, sys, tarfile, time, urllib.request, urllib.error, zipfile
import numpy as np
import soundfile as sf

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(HERE, "holdout_manifest.json")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def download(url, dest, retries=6):
    """Stream to dest with retries; resumes a partial file with a Range request."""
    for attempt in range(retries):
        have = os.path.getsize(dest) if os.path.exists(dest) else 0
        req = urllib.request.Request(url, headers={"User-Agent": "holdout-fetch"})
        if have:
            req.add_header("Range", "bytes=%d-" % have)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                mode = "ab" if (have and r.status == 206) else "wb"
                with open(dest, mode) as f:
                    while True:
                        b = r.read(1 << 20)
                        if not b:
                            break
                        f.write(b)
            return
        except urllib.error.HTTPError as e:
            if e.code == 416:  # already complete
                return
            err = e
        except Exception as e:  # noqa: BLE001
            err = e
        print("  retry %d/%d after: %s" % (attempt + 1, retries, err), file=sys.stderr)
        time.sleep(min(60, 2 ** attempt))
    raise SystemExit("download failed: " + url)


def fetch_verified(entry, dirpath, pin):
    """Download entry (name,url,sha256,size) into dirpath and verify; returns path."""
    path = os.path.join(dirpath, entry["file"])
    if not (os.path.exists(path) and entry.get("size") and os.path.getsize(path) == entry["size"]):
        print("downloading", entry["url"])
        download(entry["url"], path)
    digest = sha256_file(path)
    if pin and not entry.get("sha256"):
        entry["sha256"], entry["size"] = digest, os.path.getsize(path)
    elif digest != entry["sha256"] or os.path.getsize(path) != entry["size"]:
        os.remove(path)
        raise SystemExit("SHA-256/size mismatch for %s: got %s" % (entry["url"], digest))
    return path


def norm_name(name):
    """Stable file name: strip repeated .wav/.WAV, keep the rest, always end in .flac."""
    base = os.path.basename(name)
    while base.lower().endswith(".wav"):
        base = base[:-4]
    return base + ".flac"


def to_mono_int16(data):
    """data: float64 array in [-1,1) as read from an int16 file (soundfile always_2d)."""
    if data.shape[1] > 1:
        data = data.mean(axis=1, keepdims=True)
    return np.clip(np.rint(data[:, 0] * 32768.0), -32768, 32767).astype(np.int16)


def convert(fileobj, out_path):
    with sf.SoundFile(fileobj) as src:
        info = (src.samplerate, src.channels, src.subtype, src.frames)
        data = src.read(dtype="float64", always_2d=True)
    pcm = to_mono_int16(data)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    sf.write(out_path, pcm, info[0], subtype="PCM_16", format="FLAC")
    back, rate = sf.read(out_path, dtype="int16", always_2d=False)
    if rate != info[0] or back.shape != pcm.shape or not np.array_equal(back, pcm):
        raise SystemExit("FLAC round-trip is not lossless: " + out_path)
    return info


def iter_members(path):
    """Yield (member_path, file-like) for every wav in a zip (sorted) or tar.bz2 (archive order)."""
    if path.endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            for n in sorted(z.namelist()):
                if n.lower().endswith(".wav"):
                    yield n, io.BytesIO(z.read(n))
    else:
        with tarfile.open(path, "r|bz2") as t:  # sequential stream, archive order (no re-decompression)
            for m in t:
                if m.isfile() and m.name.lower().endswith(".wav"):
                    yield m.name, io.BytesIO(t.extractfile(m).read())


class _AecMatch:
    """Wraps the AEC file-name match; .scen is the canonical scenario name (hyphenated)."""
    def __init__(self, m):
        self.m = m
        self.scen = m.group(2).lower().replace("_", "-")

    def group(self, i):
        return self.m.group(i)


SNR_RE = re.compile(r"SNR_(-?[0-9.]+)dB", re.I)


def subdir_and_meta(setname, member):
    """Return (subdir, extra-metadata dict) from the archive member path / file name."""
    parts = member.split("/")
    base = parts[-1]
    low = base.lower()
    meta = {}
    sub = ""
    if setname in ("H2",):
        sub = {"handpicked_emotion_testclips_16k_600_withsnr": "emotional",
               "mouseclicks_testclips_withsnr_16k": "mouseclick",
               "noisy_blind_testset_v2_challenge_withsnr_16k": "V2",
               "noisy_blind_testset_v3_challenge_withsnr_16k": "V3"}[parts[-2].lower()]
        m = SNR_RE.search(base)
        meta["snr_db"] = m.group(1) if m else ""
    elif setname == "H7":
        # DNS Challenge ICASSP 2022 blind set: only testclips/ (enrollment_speech/ is skipped by the caller).
        sub = "mobile" if "_Mobile_" in base else "desktop"
        meta["channel"] = "neighbor" if "neighbor" in low else "primary"
        meta["clip_id"] = base[:-4] if base.lower().endswith(".wav") else base
    elif setname in ("H3", "H4", "H8", "H9"):
        m = re.match(r"(.+?)_(doubletalk|farend[-_]singletalk|nearend[-_]singletalk)([-_]with[-_]movement)?_(mic|lpb|enrl)\.wav$",
                     base, re.I)
        if not m:
            raise SystemExit("unexpected AEC file name: " + member)
        m = _AecMatch(m)
        if setname == "H8":  # flat archive (git repo folder): the scenario comes from the file name
            sub = m.scen
        else:
            sub = {"doubletalk": "doubletalk", "farend-singletalk": "farend-singletalk",
                   "nearend-singletalk": "nearend-singletalk"}[parts[-2]]
            if sub != m.scen:
                raise SystemExit("folder/file-name scenario mismatch: " + member)
        if m.group(4).lower() == "enrl":  # H9 enrollment clips (personalised track): kept apart from the mic/lpb pairs
            sub = "enrl"
        meta["pair_id"] = m.group(1) + ("_movement" if m.group(3) else "")
        meta["movement"] = "1" if m.group(3) else "0"
        meta["role"] = m.group(4).lower()
        meta["session"] = m.group(1)
    else:  # H1: only real recordings; no SNR, no clean reference in the archive
        m = re.match(r"ms_realrec_([a-z]+)_", low)
        meta["category"] = m.group(1) if m else ""
        meta["distance"] = "far" if "_far" in low else ("near" if "_near" in low else "")
    return sub, meta


EXTRA_COLS = {
    "H1": ["category", "distance"], "H2": ["snr_db"],
    "H7": ["channel"],
    "H3": ["pair_id", "session", "movement", "role"], "H4": ["pair_id", "session", "movement", "role"],
    "H8": ["pair_id", "session", "movement", "role"], "H9": ["pair_id", "session", "movement", "role"],
}


# Sessions (GUIDs) already in an earlier AEC set are dropped from H8/H9 (docs/quality_gate_proposal.md section 3i).
EXCLUDE_FROM = {"H8": ["H3", "H4"], "H9": ["H3", "H4", "H8"]}


def excluded_sessions(setname, out_root):
    ids = set()
    for other in EXCLUDE_FROM.get(setname, []):
        p = os.path.join(out_root, other, "index.csv")
        if not os.path.exists(p):
            raise SystemExit("%s needs %s/index.csv for the overlap exclusion; fetch %s first" % (setname, other, other))
        with open(p, newline="") as f:
            ids |= {r["session"] for r in csv.DictReader(f)}
    return ids


def iter_h8_members(listing_path, dirpath):
    """H8 is a flat set of git-LFS files, not an archive: yield (name, file-like) for each file in the pinned listing."""
    for line in sorted(open(listing_path).read().splitlines()):
        name = line.split("\t")[0]
        with open(os.path.join(dirpath, name), "rb") as f:
            yield name, io.BytesIO(f.read())


def process_archive_set(setname, entry, archive_path, out_root):
    setdir = os.path.join(out_root, setname)
    os.makedirs(setdir, exist_ok=True)
    rows, seen = [], set()
    only = entry.get("only_members")  # substring filter, e.g. "/testclips/" for H7
    skip = excluded_sessions(setname, out_root)
    dropped = set()
    members = iter_h8_members(entry["listing"], archive_path) if setname == "H8" else iter_members(archive_path)
    for member, fobj in members:
        if only and only not in member:
            continue
        sub, meta = subdir_and_meta(setname, member)
        if meta.get("session") in skip:
            dropped.add(meta["session"])
            continue
        rel = "/".join(x for x in (sub, norm_name(member)) if x)
        if rel in seen:
            raise SystemExit("name collision after normalisation: " + rel)
        seen.add(rel)
        rate, ch, subtype, frames = convert(fobj, os.path.join(setdir, rel))
        row = {"path": rel, "subset": sub, "duration_s": "%.4f" % (frames / rate), "orig_rate": rate,
               "orig_channels": ch, "orig_subtype": subtype, "samples": frames,
               "orig_name": os.path.basename(member)}
        for c in EXTRA_COLS[setname]:
            row[c] = meta.get(c, "")
        rows.append(row)
    rows.sort(key=lambda r: r["path"])
    cols = ["path", "subset", "duration_s", "orig_rate", "orig_channels", "orig_subtype", "samples", "orig_name"] + EXTRA_COLS[setname]
    with open(os.path.join(setdir, "index.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    if skip:
        print("%s: dropped %d overlapping sessions" % (setname, len(dropped)))
    return len(rows)


def process_h5(noisy_zip, clean_zip, log_zip, out_root):
    """VoiceBank+DEMAND test set: H5/noisy/<id>.flac, H5/clean/<id>.flac, index.csv pairing them with noise type and SNR."""
    setdir = os.path.join(out_root, "H5")
    with zipfile.ZipFile(log_zip) as z:
        log = {}
        for line in z.read("log_testset.txt").decode().splitlines():
            parts = line.split()
            if len(parts) == 3 and re.match(r"p\d+_\d+$", parts[0]):
                log[parts[0]] = (parts[1], float(parts[2]))
    rows, ids = [], {}
    for role, zp in (("noisy", noisy_zip), ("clean", clean_zip)):
        ids[role] = {}
        for member, fobj in iter_members(zp):
            fid = os.path.splitext(os.path.basename(member))[0]
            ids[role][fid] = convert(fobj, os.path.join(setdir, role, fid + ".flac"))
    if set(ids["noisy"]) != set(ids["clean"]) or set(ids["noisy"]) != set(log):
        raise SystemExit("H5: noisy/clean/log id sets differ")
    for fid in sorted(log):
        rate, ch, subtype, frames = ids["noisy"][fid]
        crate, cch, csub, cframes = ids["clean"][fid]
        rows.append({"id": fid, "noisy_path": "noisy/%s.flac" % fid, "clean_path": "clean/%s.flac" % fid,
                     "noise": log[fid][0], "snr_db": "%g" % log[fid][1],
                     "duration_s": "%.4f" % (frames / rate), "orig_rate": rate, "clean_orig_rate": crate,
                     "orig_channels": ch, "orig_subtype": subtype, "samples": frames, "clean_samples": cframes})
    cols = list(rows[0])
    with open(os.path.join(setdir, "index.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return len(rows)


def content_hash(path):
    """FLAC: SHA-256 of the sample rate (u32le) and the decoded int16 samples, so the encoder version
    cannot change it.  Any other file (index.csv, models): SHA-256 of its bytes."""
    if not path.endswith(".flac"):
        return sha256_file(path)
    data, rate = sf.read(path, dtype="int16", always_2d=False)
    if data.ndim != 1:
        raise SystemExit("not mono: " + path)
    h = hashlib.sha256(rate.to_bytes(4, "little"))
    h.update(np.ascontiguousarray(data.astype("<i2")).tobytes())
    return h.hexdigest()


def tree_hash(root):
    """One SHA-256 over the sorted 'relpath<TAB>content-hash' lines of every file under root."""
    lines = []
    for d, _, files in os.walk(root):
        for fn in files:
            p = os.path.join(d, fn)
            lines.append("%s\t%s\n" % (os.path.relpath(p, root).replace(os.sep, "/"), content_hash(p)))
    return hashlib.sha256("".join(sorted(lines)).encode()).hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--sets", default="", help="comma list, default all (includes models)")
    ap.add_argument("--archive-dir", default=None)
    ap.add_argument("--keep-archives", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--pin", action="store_true")
    a = ap.parse_args()
    man = json.load(open(MANIFEST))
    names = [s for s in a.sets.split(",") if s] or list(man["sets"])
    out = os.path.abspath(a.out)

    if a.check:
        bad = 0
        for n in names:
            want = man["sets"][n].get("processed_sha256")
            d = os.path.join(out, n)
            got = tree_hash(d) if os.path.isdir(d) else None
            ok = bool(want) and got == want
            print("%-6s %s" % (n, "ok" if ok else "MISMATCH (got %s want %s)" % (got, want)))
            bad += not ok
        sys.exit(1 if bad else 0)

    arch = os.path.abspath(a.archive_dir or os.path.join(out, ".archives"))
    os.makedirs(arch, exist_ok=True)
    for n in names:
        s = man["sets"][n]
        if n == "models":
            mdir = os.path.join(out, "models")
            os.makedirs(mdir, exist_ok=True)
            for e in s["files"]:
                e["file"] = e["name"]
                p = fetch_verified(e, mdir, a.pin)
            print("models: %d files" % len(s["files"]))
        elif n == "H6":
            import importlib.util, shutil, tempfile
            spec = importlib.util.spec_from_file_location("make_h6", os.path.join(HERE, "make_h6.py"))
            mk = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mk)
            if a.pin:
                s["script_sha256"] = sha256_file(os.path.join(HERE, "make_h6.py"))
            elif sha256_file(os.path.join(HERE, "make_h6.py")) != s["script_sha256"]:
                raise SystemExit("make_h6.py differs from the pinned script_sha256")
            paths = []
            for e in s["archives"]:
                e["file"] = e["name"]
                paths.append(fetch_verified(e, arch, a.pin))
            if os.path.isdir(os.path.join(out, n)):
                shutil.rmtree(os.path.join(out, n))
            ears_dir = os.path.join(arch, "h6_ears")
            os.makedirs(ears_dir, exist_ok=True)
            for e, q in zip(s["archives"], paths):  # the six speaker zips are linked under their own names
                if e["name"].startswith("p"):
                    link = os.path.join(ears_dir, e["name"])
                    if os.path.lexists(link):
                        os.remove(link)
                    os.symlink(q, link)
            stats = mk.build({sp: os.path.join(ears_dir, sp + ".zip") for sp in mk.SPEAKERS},
                             [q for e, q in zip(s["archives"], paths) if e["name"] == "esc50.zip"][0], out)
            print("H6:", json.dumps(stats))
            shutil.rmtree(ears_dir)
            if not a.keep_archives:
                for q in paths:
                    os.remove(q)
            for e in s["archives"]:
                e.pop("file", None)
        elif n == "H8":
            import shutil, urllib.parse
            e = s["archive"]
            listing = os.path.join(HERE, e["listing"])
            digest = sha256_file(listing)
            if a.pin and not e.get("sha256"):
                e["sha256"] = digest
            elif digest != e["sha256"]:
                raise SystemExit("%s differs from the pinned sha256" % e["listing"])
            files = [l.split("\t") for l in open(listing).read().splitlines()]
            if sum(int(z) for _, _, z in files) != e["size"] or len(files) != e["files"]:
                raise SystemExit("H8 listing size/count differs from the manifest")
            h8dir = os.path.join(arch, "h8_files")
            os.makedirs(h8dir, exist_ok=True)
            for name, h, z in files:  # each file is verified against the git-LFS oid (SHA-256) and size in the listing
                fe = {"file": name, "sha256": h, "size": int(z), "url": e["url"].rstrip("/") + "/" + urllib.parse.quote(name)}
                fetch_verified(fe, h8dir, False)
            if os.path.isdir(os.path.join(out, n)):
                shutil.rmtree(os.path.join(out, n))
            cnt = process_archive_set(n, dict(e, listing=listing), h8dir, out)
            nbytes = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(os.path.join(out, n)) for f in fs if f.endswith(".flac"))
            print("%s: %d files, %.1f MB FLAC" % (n, cnt, nbytes / 1e6))
            if not a.keep_archives:
                shutil.rmtree(h8dir)
        else:
            e = s["archive"]
            e["file"] = e.get("file_name") or os.path.basename(e["url"])
            p = fetch_verified(e, arch, a.pin)
            comp = {}
            for c in s.get("companions", []):
                c["file"] = c["name"]
                comp[c["role"]] = fetch_verified(c, arch, a.pin)
            if os.path.isdir(os.path.join(out, n)):
                import shutil
                shutil.rmtree(os.path.join(out, n))
            if n == "H5":
                cnt = process_h5(p, comp["clean"], comp["log"], out)
            else:
                cnt = process_archive_set(n, e, p, out)
            nbytes = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(os.path.join(out, n)) for f in fs if f.endswith(".flac"))
            print("%s: %d files, %.1f MB FLAC" % (n, cnt, nbytes / 1e6))
            if not a.keep_archives:
                for q in [p] + list(comp.values()):
                    os.remove(q)
        for e in (s["files"] if n == "models" else ([s["archive"]] + s.get("companions", []) if "archive" in s else [])):
            e.pop("file", None)
        digest = tree_hash(os.path.join(out, n))
        if a.pin:
            s["processed_sha256"] = digest
        elif digest != s.get("processed_sha256"):
            raise SystemExit("processed hash mismatch for %s: %s" % (n, digest))
    if a.pin:
        with open(MANIFEST, "w") as f:
            json.dump(man, f, indent=2)
            f.write("\n")


if __name__ == "__main__":
    main()
