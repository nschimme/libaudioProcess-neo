#!/bin/bash
# Build the Thingino QEMU fork (gtxaspec/qemu, branch ingenic-txx) linux-user mipsel emulator plus the patched howvec plugin.
# usage: tools/gate/build_qemu.sh PREFIX
#   -> PREFIX/bin/qemu-mipsel   (use with: -cpu XBurstR2 -L /usr/mipsel-linux-gnu)
#      PREFIX/lib/libhowvec_full.so   (howvec with the 50-opcode report limit removed, see quality_gate_proposal.md 3b)
# Env: QEMU_REPO (default https://github.com/gtxaspec/qemu), QEMU_COMMIT (default: the pinned commit), JOBS.
# Build dependencies (Debian/Ubuntu):
#   sudo apt-get install -y git build-essential ninja-build pkg-config python3 python3-venv python3-pip \
#        libglib2.0-dev libpixman-1-dev flex bison patch
# Runtime dependencies for the guest: gcc-mipsel-linux-gnu and libc6-mipsel-cross (provides /usr/mipsel-linux-gnu).
set -euo pipefail
PREFIX=$(realpath -m "${1:?usage: build_qemu.sh PREFIX}")
REPO_URL=${QEMU_REPO:-https://github.com/gtxaspec/qemu}
COMMIT=${QEMU_COMMIT:-9654eb868ce052d17799284fa7a2e55a91b22662}
JOBS=${JOBS:-4}
HERE=$(cd "$(dirname "$0")" && pwd)
stamp="$PREFIX/.built-$COMMIT"
if [ -x "$PREFIX/bin/qemu-mipsel" ] && [ -f "$PREFIX/lib/libhowvec_full.so" ] && [ -f "$stamp" ]; then
  echo "qemu: $PREFIX already built at $COMMIT"; exit 0
fi
mkdir -p "$PREFIX"
SRC="$PREFIX/src"
if [ ! -d "$SRC/.git" ]; then
  git init -q "$SRC"
  git -C "$SRC" remote add origin "$REPO_URL"
fi
git -C "$SRC" fetch -q --depth 1 origin "$COMMIT"
git -C "$SRC" checkout -q -f "$COMMIT"
git -C "$SRC" clean -qfdx -e build
[ "$(git -C "$SRC" rev-parse HEAD)" = "$COMMIT" ] || { echo "qemu: checked-out commit differs from $COMMIT" >&2; exit 1; }
# howvec_full: stock howvec reports only the top 50 opcodes and drops its last entry; the patch changes those two lines.
cp "$SRC/contrib/plugins/howvec.c" "$SRC/contrib/plugins/howvec_full.c"
patch -s -p1 -d "$SRC" --no-backup-if-mismatch < "$HERE/qemu/howvec_full.patch"
grep -q "^'howvec_full.c'," "$SRC/contrib/plugins/meson.build" || sed -i "s/^'howvec.c',/'howvec.c',\n'howvec_full.c',/" "$SRC/contrib/plugins/meson.build"
mkdir -p "$SRC/build"
cd "$SRC/build"
[ -f build.ninja ] || ../configure --target-list=mipsel-linux-user --enable-plugins --disable-docs --disable-werror >configure.log 2>&1 \
  || { tail -30 configure.log >&2; exit 1; }
ninja -j"$JOBS" qemu-mipsel contrib/plugins/libhowvec_full.so >ninja.log 2>&1 || { tail -30 ninja.log >&2; exit 1; }
mkdir -p "$PREFIX/bin" "$PREFIX/lib"
cp qemu-mipsel "$PREFIX/bin/qemu-mipsel"
cp contrib/plugins/libhowvec_full.so "$PREFIX/lib/libhowvec_full.so"
[ "$("$PREFIX/bin/qemu-mipsel" -cpu help | grep -c XBurstR2)" -ge 1 ] || { echo "qemu: XBurstR2 CPU missing" >&2; exit 1; }
rm -f "$PREFIX"/.built-*; echo "$COMMIT" > "$stamp"
echo "qemu: built $COMMIT into $PREFIX"
