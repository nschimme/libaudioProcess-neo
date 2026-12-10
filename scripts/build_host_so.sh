#!/bin/sh
# Host (x86-64) build of the working tree as a shared library, for host-side bit-identity checks (gate 3s).
# usage: scripts/build_host_so.sh OUT.so [SRC_DIR]   (SRC_DIR defaults to this repository's src/)
set -eu
out=${1:?usage: build_host_so.sh OUT.so [SRC_DIR]}
here=$(cd "$(dirname "$0")/.." && pwd)
src=${2:-$here/src}
gcc -std=c11 -D_GNU_SOURCE -O2 -fPIC -shared -I"$src" -w \
	"$src"/*.c -Wl,--version-script="$src/libaudioProcess.map" -lm -lpthread -o "$out"
