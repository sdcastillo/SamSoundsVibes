#!/usr/bin/env bash
# Linux only. Installs Python packages for the guitar amp UI.
# Does not install a Windows or macOS build.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

apt_line() {
  echo "This installer does not use root. Install the missing packages, then run it again:" >&2
  echo "sudo apt-get install $*" >&2
}

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 was not found." >&2
  apt_line python3 python3-pip libportaudio2
  exit 1
fi

missing=()
if ! python3 -m pip --version >/dev/null 2>&1; then
  missing+=(python3-pip)
fi

portaudio_ok=0
if ldconfig -p 2>/dev/null | grep -q 'libportaudio\.so'; then
  portaudio_ok=1
elif python3 -c 'import ctypes; ctypes.CDLL("libportaudio.so.2")' >/dev/null 2>&1; then
  portaudio_ok=1
fi
if [[ "$portaudio_ok" -ne 1 ]]; then
  missing+=(libportaudio2)
fi

if ((${#missing[@]})); then
  echo "Missing apt packages: ${missing[*]}" >&2
  apt_line "${missing[@]}"
  exit 1
fi

if [[ -f "$ROOT/requirements-amp-ui.txt" ]]; then
  python3 -m pip install --user -r "$ROOT/requirements-amp-ui.txt"
else
  echo "No requirements-amp-ui.txt in $ROOT; skipped pip install."
fi

cat <<'EOF'

Linux packages are installed. This script does not install Windows or macOS.

Next, from this repo:
  bash scripts/start-amp-ui.sh

Then open http://127.0.0.1:8790/ for the amp, or /music on a host that serves this app,
and press Start. That also starts the guitar-to-text controller (riff_control.py).
Tick "Type gestures at my cursor" on the amp page if cues should be typed where
the cursor is; otherwise cues only appear on the page or go to the webhook.
EOF
