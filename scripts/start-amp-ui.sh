#!/usr/bin/env bash
# Start the guitar amp browser UI from the repo root.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ ! -f "$ROOT/guitar_amp_engine.py" ]]; then
  echo "Missing guitar_amp_engine.py in $ROOT" >&2
  echo "Checkout branch cursor/browser-amp-ui-97ad or merge PR #2." >&2
  exit 1
fi

VENV="$ROOT/.venv"
PY="$VENV/bin/python"

ensure_venv() {
  if [[ ! -d "$VENV" ]]; then
    echo "Creating project virtualenv at $VENV …"
    python3 -m venv "$VENV"
  fi
  if ! "$PY" -c "import fastapi, uvicorn, sounddevice, numpy" 2>/dev/null; then
    echo "Installing amp UI dependencies into .venv …"
    "$PY" -m pip install -U pip
    "$PY" -m pip install -r "$ROOT/requirements-amp-ui.txt"
    if "$PY" -m pip install -r "$ROOT/requirements-amp-ui-fast.txt" 2>/dev/null; then
      echo "Optional numba installed (faster Cathedral-class LASER presets)."
    else
      echo "Optional numba not installed; LASER presets use the Python path (still works)."
    fi
  fi
}

ensure_venv

HOST="${AMP_UI_HOST:-127.0.0.1}"
PORT="${AMP_UI_PORT:-8790}"
# PipeWire quantum for child processes (does not override user/system values).
export PIPEWIRE_LATENCY="${PIPEWIRE_LATENCY:-256/48000}"
export PIPEWIRE_QUANTUM="${PIPEWIRE_QUANTUM:-256}"
# Optional: AMP_BLOCKSIZE=512 for heavier presets; AMP_GATE_OFF=1 to disable the gate.
echo "Starting server on http://${HOST}:${PORT}/ (Tailscale peers: use this machine's Tailscale IP)"
echo "iPhone Crowd Fx is http://${HOST}:${PORT}/crowd on this same server"
echo "Start on the page also starts the guitar controller, and Stop stops both."
exec "$PY" -m amp_ui --host "$HOST" --port "$PORT"