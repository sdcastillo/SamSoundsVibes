#!/usr/bin/env bash
# Build the paid source bundle from the committed tree. Never commit the output.
# Usage: bash scripts/make_release.sh [ref]   (default ref: HEAD)
set -euo pipefail
REF="${1:-HEAD}"
DATE="$(date +%Y-%m-%d)"
OUT_DIR="${HOME}/SamSounds_release"
NAME="sam-sounds-amp-${DATE}"
mkdir -p "$OUT_DIR"
git archive --format=tar.gz --prefix="${NAME}/" -o "${OUT_DIR}/${NAME}.tar.gz" "$REF"
( cd "$OUT_DIR" && sha256sum "${NAME}.tar.gz" > "${NAME}.tar.gz.sha256" && cat "${NAME}.tar.gz.sha256" )
ls -lh "${OUT_DIR}/${NAME}.tar.gz"
