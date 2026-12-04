#!/bin/bash
# Release gate entry point (docs/quality_gate_proposal.md).  One local command; CI calls the same one.
#
#   tools/gate/run_gate.sh --baseline REF --candidate REF [--oracle REF] --stage fast|aec-real|ns-real --out DIR --data DIR [options]
#
# REF is a git ref or sha of this repository (built from `git archive`, nothing in the working tree is touched), or the path of a library:
# a MIPS .so serves the footprint and cycle steps, an x86-64 .so (host build, see scripts/build_host_libs.sh) the harness and scorers.
# The BASELINE is the reference every criterion is judged against (in CI: the PR's base ref).  The oracle (475278e, WebRTC) is an
# optional report-only column.  Exit status: 0 no FAIL, 1 at least one FAIL (known items from known_issues.json show as WARN), 2 usage/setup.
#
#   stage fast      unit tests (host, ASan+UBSan, MIPS under QEMU XBurstR2), ABI, defect sweep, footprint F1-F4, cycles P1/P3, AEC harness
#                   --round2 on the full grid (8 instances, A1-A12)                                    needs DATA/harte2015tcd.zip, DATA/models
#   stage aec-real  scripts/score_holdout_aec.py on H3,H4 (A13, H-A1, H-A2) and A14                       needs DATA/H3, DATA/H4, DATA/models
#   stage ns-real   scripts/score_holdout.py on D1 (B1, B2, B3, B11)                                       needs DATA/D1/{noisy,clean}, DATA/models
# Data: tools/gate/fetch_tcd.sh DATA ; scripts/fetch_holdout.py --out DATA --sets H3,H4 ; tools/gate/fetch_d1.py DATA/D1
# Options: --jobs N (default 4) --qemu-prefix DIR (build_qemu.sh output; built there if missing, default ~/.cache/libaudioprocess-gate/qemu)
#          --python PATH (venv from tools/gate/requirements.txt, default python3) --keep-work
# Output in --out: info.json, steps.tsv, logs/, <stage>/..., summary.md, summary.json.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../.." && pwd)
BASELINE= CANDIDATE= ORACLE= STAGE= OUT= DATA= JOBS=4 PY=${GATE_PYTHON:-python3} KEEP=0
QEMU_PREFIX=${GATE_QEMU_PREFIX:-$HOME/.cache/libaudioprocess-gate/qemu}
CROSS=${CROSS_COMPILE:-mipsel-linux-gnu-}; SYSROOT=${MIPS_SYSROOT:-/usr/mipsel-linux-gnu}
die() { echo "run_gate: $*" >&2; exit 2; }
while [ $# -gt 0 ]; do
  case $1 in
    --baseline) BASELINE=$2; shift 2;; --candidate) CANDIDATE=$2; shift 2;; --oracle) ORACLE=$2; shift 2;;
    --stage) STAGE=$2; shift 2;; --out) OUT=$2; shift 2;; --data) DATA=$2; shift 2;; --jobs) JOBS=$2; shift 2;;
    --qemu-prefix) QEMU_PREFIX=$2; shift 2;; --python) PY=$2; shift 2;; --keep-work) KEEP=1; shift;;
    -h|--help) sed -n 2,22p "$0"; exit 0;; *) die "unknown option $1";;
  esac
done
[ -n "$BASELINE" ] && [ -n "$CANDIDATE" ] && [ -n "$STAGE" ] && [ -n "$OUT" ] || die "need --baseline --candidate --stage --out (see --help)"
case $STAGE in fast|aec-real|ns-real) ;; *) die "bad --stage $STAGE";; esac
[ -n "$DATA" ] || die "--data is required (stage fast reads DATA/harte2015tcd.zip and DATA/models)"
[ -z "$DATA" ] || DATA=$(realpath "$DATA")
mkdir -p "$OUT"; OUT=$(realpath "$OUT"); W=$OUT/work; mkdir -p "$OUT/logs" "$W" "$OUT/$STAGE"
PY="$PY -I"
: > "$OUT/steps.tsv"
step() { # name cmd... : run, log to logs/name.log, record rc and seconds; never aborts the stage (summarize.py judges)
  local n=$1; shift; local t0=$SECONDS
  echo "[$(date +%H:%M:%S)] $n" >&2
  "$@" >"$OUT/logs/$n.log" 2>&1; local rc=$?
  printf '%s\t%d\t%d\n' "$n" $rc $((SECONDS - t0)) >>"$OUT/steps.tsv"
  [ $rc -eq 0 ] || echo "  $n: exit $rc (see logs/$n.log)" >&2
  return 0
}

# ---- resolve the three roles: name (short sha or file name), kind (ref|mips|host), path
declare -A KIND NAME LIBPATH SHA FULL
resolve() { # role value
  local r=$1 v=$2
  if [ -f "$v" ]; then
    local m; m=$(readelf -h "$v" 2>/dev/null | awk -F: '/Machine/{print $2}')
    case $m in *MIPS*) KIND[$r]=mips;; *X86-64*|*Advanced*) KIND[$r]=host;; *) die "$v: unknown ELF machine '$m'";; esac
    LIBPATH[$r]=$(realpath "$v"); NAME[$r]=$(basename "$v" .so)
  else
    SHA[$r]=$(git -C "$REPO" rev-parse --short=7 --verify "$v^{commit}" 2>/dev/null) || die "cannot resolve $r '$v' in $REPO"
    FULL[$r]=$(git -C "$REPO" rev-parse --verify "$v^{commit}")
    KIND[$r]=ref; NAME[$r]=${SHA[$r]}
  fi
}
resolve baseline "$BASELINE"; resolve candidate "$CANDIDATE"
ROLES="baseline candidate"
if [ -n "$ORACLE" ]; then
  resolve oracle "$ORACLE"
  [ "${NAME[oracle]}" != "${NAME[baseline]}" ] && ROLES="$ROLES oracle"
fi
declare -A MIPSLIB HOSTLIB TREE
need_mips() { # builds the MIPS lib of every role that is a ref
  for r in $ROLES; do
    case ${KIND[$r]} in
      ref) [ -f "$W/mips/${SHA[$r]}/libaudioProcess.so" ] || step "build_mips_${SHA[$r]}" env JOBS=$JOBS CROSS_COMPILE=$CROSS "$HERE/build_mips.sh" "${SHA[$r]}" "$W/mips" "$REPO"
         MIPSLIB[$r]=$W/mips/${SHA[$r]}/libaudioProcess.so; TREE[$r]=$W/mips/${SHA[$r]}/tree;;
      mips) MIPSLIB[$r]=${LIBPATH[$r]};;
    esac
  done
}
need_host() { # builds host libs for the refs among baseline, candidate (and oracle); prints nothing
  local refs=
  for r in $ROLES; do [ "${KIND[$r]}" = ref ] && refs="$refs ${SHA[$r]}"; done
  [ -z "$refs" ] || { [ -f "$W/host/lib_${NAME[candidate]}.so" ] || step build_host "$REPO/scripts/build_host_libs.sh" "$W/host" $refs; }
  mkdir -p "$W/host"
  for r in $ROLES; do
    case ${KIND[$r]} in
      ref) HOSTLIB[$r]=$W/host/lib_${SHA[$r]}.so;;
      host) ln -sf "${LIBPATH[$r]}" "$W/host/lib_${NAME[$r]}.so"; HOSTLIB[$r]=$W/host/lib_${NAME[$r]}.so;;   # the scorers look for lib_<name>.so in --libdir
    esac
  done
  [ -x "$W/host/ns_driver" ] || gcc -O2 -I"$REPO/src" -o "$W/host/ns_driver" "$REPO/scripts/ns_driver.c" -ldl -lm
}
need_qemu() { [ -x "$QEMU_PREFIX/bin/qemu-mipsel" ] && [ -f "$QEMU_PREFIX/lib/libhowvec_full.so" ] || step build_qemu env JOBS=$JOBS "$HERE/build_qemu.sh" "$QEMU_PREFIX"; }
elapsed() { echo "$((SECONDS - T0)) s"; }
T0=$SECONDS
free -g | head -2 >&2
cat > "$OUT/info.json" <<J
{"stage":"$STAGE","baseline":"${NAME[baseline]}","candidate":"${NAME[candidate]}","baseline_sha":"${FULL[baseline]:-}","candidate_sha":"${FULL[candidate]:-}","oracle":"${NAME[oracle]:-}","jobs":$JOBS,
 "baseline_kind":"${KIND[baseline]}","candidate_kind":"${KIND[candidate]}","roles":"$ROLES","head":"$(git -C "$REPO" rev-parse --short=7 HEAD)"}
J

case $STAGE in
fast)
  need_qemu; need_mips; need_host
  QEMU="$QEMU_PREFIX/bin/qemu-mipsel -cpu XBurstR2 -L $SYSROOT"
  if [ -n "${TREE[candidate]:-}" ]; then
    T=${TREE[candidate]}
    step tests_host    make -C "$T" -f "$REPO/Makefile" GATE_OUT="$W/tests" test
    step tests_asan    make -C "$T" -f "$REPO/Makefile" GATE_OUT="$W/tests" test-asan
    step tests_mips    make -C "$T" -f "$REPO/Makefile" GATE_OUT="$W/tests" CROSS_COMPILE=$CROSS QEMU="$QEMU" test-mips
  else
    echo "tests skipped: candidate is a library, no source tree" >"$OUT/logs/tests_skipped.log"
    printf 'tests_skipped\t0\t0\n' >>"$OUT/steps.tsv"
  fi
  if [ -n "${MIPSLIB[candidate]:-}" ]; then
    step abi sh "$REPO/scripts/check_abi.sh" "${MIPSLIB[candidate]}" ${CROSS}nm
  fi
  LIBARGS=(); STATICARGS=()
  for r in $ROLES; do [ -n "${MIPSLIB[$r]:-}" ] && LIBARGS+=(--lib "$r=${MIPSLIB[$r]}"); done
  [ -n "${TREE[candidate]:-}" ] && STATICARGS=(--static-tree "candidate=${TREE[candidate]}")
  step footprint $PY "$HERE/footprint.py" --qemu-prefix "$QEMU_PREFIX" --tree "$REPO" --work "$W/footprint" --out "$OUT/fast/footprint.json" \
       --cross "$CROSS" --sysroot "$SYSROOT" "${LIBARGS[@]}" "${STATICARGS[@]}"
  step cycles $PY "$HERE/cycles.py" --qemu-prefix "$QEMU_PREFIX" --tree "$REPO" --work "$W/cycles" --out "$OUT/fast/cycles.json" \
       --jobs "$JOBS" --cc ${CROSS}gcc --sysroot "$SYSROOT" "${LIBARGS[@]}"
  if [ -n "${HOSTLIB[baseline]:-}" ] && [ -n "${HOSTLIB[candidate]:-}" ]; then
    step harness $PY "$REPO/scripts/aec_harness.py" --libs "${HOSTLIB[baseline]}" "${HOSTLIB[candidate]}" --out "$OUT/fast/harness" \
         --zip "$DATA/harte2015tcd.zip" --instances 8 --jobs "$JOBS" --round2 --models "$DATA/models" --work "$W/harness"
  fi;;
aec-real)
  need_host
  step aec_scorer $PY "$REPO/scripts/score_holdout_aec.py" --data "$DATA" --libdir "$W/host" --oracle "${NAME[baseline]}" --cand "${NAME[candidate]}" \
       --out "$OUT/aec-real/scorer" --work "$W/aec_real" --sets H3,H4 --jobs "$JOBS"
  step a14 $PY "$HERE/a14.py" --h3 "$DATA/H3" --out "$OUT/aec-real/a14.json" --lib "baseline=${HOSTLIB[baseline]}" --lib "candidate=${HOSTLIB[candidate]}";;
ns-real)
  need_host
  step ns_score $PY "$REPO/scripts/score_holdout.py" score --set D1 --data "$DATA/D1" --libdir "$W/host" --oracle "${NAME[baseline]}" --cand "${NAME[candidate]}" \
       --out "$OUT/ns-real/d1.csv" --work "$W/ns_real" --jobs "$JOBS"
  step ns_report sh -c "$PY \"$REPO/scripts/score_holdout.py\" report --kind ref --dev --csv \"$OUT/ns-real/d1.csv\" > \"$OUT/ns-real/report.txt\"";;
esac
echo "$(( SECONDS - T0 ))" > "$OUT/$STAGE/wall_seconds"
[ "$KEEP" -eq 1 ] || rm -rf "$W/cycles/logs" "$W/harness" "$W/aec_real" "$W/ns_real"
$PY "$HERE/summarize.py" --out "$OUT" --stage "$STAGE" --known "$HERE/known_issues.json" ${GITHUB_STEP_SUMMARY:+--github-summary "$GITHUB_STEP_SUMMARY"}
exit $?
