#!/bin/bash
# Host (x86) builds of the oracle and a candidate, from the exact commits, for the NS scoring scripts.
# usage: build_host_libs.sh LIBDIR ORACLE_COMMIT CANDIDATE_COMMIT   -> LIBDIR/lib_<commit>.so and LIBDIR/ns_driver
# The oracle (WebRTC) needs a stub: WebRtc_GetCPUInfo as a function-pointer variable that points at a function reporting
# no CPU features (a NULL pointer crashes WebRtcAec_CreateAec), plus empty SSE2 init functions.
set -euo pipefail
LIB=$(realpath -m "$1"); shift
REPO=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "$LIB"
cat > "$LIB/stub.c" <<'S'
static int no_cpu_features(int feature) { (void)feature; return 0; }
int (*WebRtc_GetCPUInfo)(int) = no_cpu_features;
void aec_rdft_init_sse2(void){}
void WebRtcAec_InitAec_SSE2(void){}
S
for c in "$@"; do
  T=$(mktemp -d -p "$LIB" "src_$c.XXXX")
  git -C "$REPO" archive "$c" | tar -x -C "$T"
  # MIPS-only assembly files are empty on the host (their functions are guarded by MIPS_FPU_LE at the call sites)
  find "$T/src" -name "*_mips.c" -exec sh -c ': > "$1"' _ {} \;
  # each tree's own Makefile supplies the source list; flags are host flags (no LTO, no MIPS, no strip)
  make -C "$T" -s CROSS_COMPILE= STRIP=true \
    CFLAGS="-std=c11 -D_GNU_SOURCE -O2 -fPIC -DWEBRTC_POSIX -Isrc -w" \
    LDFLAGS="-shared -fPIC -Wl,--version-script=src/libaudioProcess.map $LIB/stub.c -lm -lpthread" \
    libaudioProcess.so
  cp "$T/libaudioProcess.so" "$LIB/lib_$c.so"
  rm -rf "$T"
done
gcc -O2 -I"$REPO/src" -o "$LIB/ns_driver" "$REPO/scripts/ns_driver.c" -ldl -lm
