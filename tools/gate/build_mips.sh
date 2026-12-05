#!/bin/bash
# Build the MIPS libaudioProcess.so of a git ref with that ref's own Makefile (stripped, -Os, LTO), from a clean `git archive` tree.
# usage: build_mips.sh REF OUTDIR [REPO]   -> OUTDIR/<short-sha>/tree (sources) and OUTDIR/<short-sha>/libaudioProcess.so
# Prints the short sha on stdout's last line.
set -euo pipefail
REF=${1:?usage: build_mips.sh REF OUTDIR [REPO]}; OUT=$(realpath -m "${2:?}"); REPO=${3:-$(cd "$(dirname "$0")/../.." && pwd)}
SHA=$(git -C "$REPO" rev-parse --short=7 "$REF^{commit}")
D="$OUT/$SHA"; mkdir -p "$D/tree"
if [ ! -f "$D/libaudioProcess.so" ]; then
  git -C "$REPO" archive "$SHA" | tar -x -C "$D/tree"
  make -C "$D/tree" -s -j"${JOBS:-4}" CROSS_COMPILE=${CROSS_COMPILE:-mipsel-linux-gnu-} libaudioProcess.so >"$D/build.log" 2>&1 \
    || { tail -30 "$D/build.log" >&2; exit 1; }
  cp "$D/tree/libaudioProcess.so" "$D/libaudioProcess.so"
fi
echo "$SHA"
