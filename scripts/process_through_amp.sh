#!/usr/bin/env bash
# Process a raw m4a through the virtual guitar amp UI.
# Usage: ./process_through_amp.sh /path/to/sam_guitar_virtuoso.m4a
set -euo pipefail

INPUT="${1:-}"
if [[ -z "$INPUT" || ! -f "$INPUT" ]]; then
  echo "Usage: $0 <raw.m4a>" >&2
  exit 1
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ ! -f "$ROOT/guitar_amp_engine.py" ]]; then
  echo "Missing guitar_amp_engine.py in $ROOT" >&2
  echo "Checkout branch cursor/browser-amp-ui-97ad or merge PR #2." >&2
  exit 1
fi

if ! python3 -c "import fastapi, uvicorn, sounddevice, numpy" 2>/dev/null; then
  echo "Installing Python deps…"
  python3 -m pip install -r requirements-amp-ui.txt
fi

# Convert m4a to WAV if the UI expects WAV (common for sounddevice)
WAV_TMP="$(mktemp --suffix=.wav)"
echo "Converting $INPUT → $WAV_TMP"
ffmpeg -y -i "$INPUT" -acodec pcm_s16le -ar 48000 -ac 2 "$WAV_TMP"

HOST="${AMP_UI_HOST:-127.0.0.1}"
PORT="${AMP_UI_PORT:-8790}"

echo ""
echo "Starting amp UI on http://${HOST}:${PORT}/"
echo "Load this file in the browser UI: $WAV_TMP"
echo "(Or copy it somewhere convenient first.)"
echo "Tailscale peers: use this machine's Tailscale IP"
echo "Press Ctrl-C to stop the server when finished."
echo ""

# Keep the WAV around until the server exits
trap 'rm -f "$WAV_TMP"' EXIT

exec python3 -m amp_ui --host "$HOST" --port "$PORT"