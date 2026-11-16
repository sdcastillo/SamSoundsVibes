#!/usr/bin/env bash
# Install SamSoundsVibes on Linux: system audio libraries, then this package.
# Amp, lessons, and Song Studio. Does not start the server.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

if [[ ! -f "$ROOT/guitar_amp_engine.py" || ! -f "$ROOT/pyproject.toml" ]]; then
  echo "Run ./install.sh from the SamSoundsVibes folder (it contains guitar_amp_engine.py)." >&2
  exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is not installed." >&2
  exit 1
fi

if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "Python 3.10 or newer is required. This machine has: $(python3 --version 2>&1)" >&2
  exit 1
fi

install_apt() {
  local alsa="libasound2"
  if apt-cache show libasound2t64 >/dev/null 2>&1; then
    alsa="libasound2t64"
  fi
  sudo apt-get update
  sudo apt-get install -y \
    python3 \
    python3-venv \
    python3-pip \
    python3-dev \
    build-essential \
    "$alsa" \
    alsa-utils \
    libportaudio2 \
    portaudio19-dev
  # pw-cat and pactl route the amp to the system speakers or a headset.
  sudo apt-get install -y pipewire pipewire-bin pulseaudio-utils \
    || sudo apt-get install -y pipewire pulseaudio-utils
}

install_dnf() {
  sudo dnf install -y \
    python3 \
    python3-devel \
    python3-pip \
    gcc \
    alsa-lib \
    alsa-utils \
    portaudio \
    portaudio-devel \
    pipewire \
    pipewire-utils \
    pulseaudio-utils
}

install_pacman() {
  sudo pacman -S --needed --noconfirm \
    python \
    python-pip \
    base-devel \
    alsa-lib \
    alsa-utils \
    portaudio \
    pipewire
}

install_system() {
  if command -v apt-get >/dev/null 2>&1; then
    install_apt
  elif command -v dnf >/dev/null 2>&1; then
    install_dnf
  elif command -v pacman >/dev/null 2>&1; then
    install_pacman
  else
    echo "No apt-get, dnf, or pacman on this machine." >&2
    echo "Install Python 3.10+, PortAudio (libportaudio), ALSA, PipeWire (pw-cat), and pactl, then re-run with SKIP_SYSTEM=1." >&2
    exit 1
  fi
}

if [[ "${SKIP_SYSTEM:-}" == "1" ]]; then
  echo "SKIP_SYSTEM=1: not installing apt/dnf/pacman packages."
else
  install_system
fi

python3 -m venv "$ROOT/.venv"
"$ROOT/.venv/bin/python" -m pip install --upgrade pip
if [[ -f "$ROOT/requirements-amp-ui.lock" ]]; then
  "$ROOT/.venv/bin/python" -m pip install -c "$ROOT/requirements-amp-ui.lock" "$ROOT"
else
  "$ROOT/.venv/bin/python" -m pip install "$ROOT"
fi

if [[ -f "$ROOT/requirements-amp-ui-fast.txt" ]]; then
  if ! "$ROOT/.venv/bin/python" -m pip install -r "$ROOT/requirements-amp-ui-fast.txt"; then
    echo "Optional numba not installed; LASER presets use the Python path (still works)."
  fi
fi

if [[ -f "$ROOT/requirements-amp-ui.txt" ]]; then
  {
    sha256sum "$ROOT/requirements-amp-ui.txt"
    if [[ -f "$ROOT/requirements-amp-ui-fast.txt" ]]; then
      sha256sum "$ROOT/requirements-amp-ui-fast.txt"
    fi
  } | sha256sum | awk '{print $1}' > "$ROOT/.venv/.req_stamp"
fi

"$ROOT/.venv/bin/python" "$ROOT/scripts/check_amp_install.py"

cat <<EOF

Installed into $ROOT/.venv

Start the amp, lessons, and Song Studio (leave this terminal open):

  $ROOT/.venv/bin/samsounds-amp

Then open http://127.0.0.1:8790/ on this computer.
Same server: $ROOT/.venv/bin/python -m amp_ui
EOF
