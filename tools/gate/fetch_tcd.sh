#!/bin/sh
# Fetch the TCD-VoIP archive the AEC harness reads its clean speech from (development speakers FA, MK) into DATA/harte2015tcd.zip.
# usage: fetch_tcd.sh DATA_DIR
set -eu
D=${1:?usage: fetch_tcd.sh DATA_DIR}
SHA=1f9351091d8f50e6ca7eec212604645bd2a10cc9628cc6ad301d283aedc2b52b
mkdir -p "$D"
if [ -f "$D/harte2015tcd.zip" ] && echo "$SHA  $D/harte2015tcd.zip" | sha256sum -c --quiet - 2>/dev/null; then echo "fetch_tcd: present"; exit 0; fi
curl -fL --retry 3 -o "$D/harte2015tcd.zip" https://codeload.github.com/nschimme/TCD-VOIP/zip/refs/tags/harte2015tcd
echo "$SHA  $D/harte2015tcd.zip" | sha256sum -c -
