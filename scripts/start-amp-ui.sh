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
REQ_MAIN="$ROOT/requirements-amp-ui.txt"
REQ_FAST="$ROOT/requirements-amp-ui-fast.txt"
REQ_STAMP="$VENV/.req_stamp"

compute_req_stamp() {
  {
    sha256sum "$REQ_MAIN"
    if [[ -f "$REQ_FAST" ]]; then
      sha256sum "$REQ_FAST"
    fi
  } | sha256sum | awk '{print $1}'
}

core_imports_ok() {
  "$PY" -c "import fastapi, uvicorn, sounddevice, numpy" 2>/dev/null
}

install_requirements() {
  echo "Installing amp UI dependencies into .venv …"
  if ! "$PY" -m pip install -U pip 2>/dev/null; then
    echo "Note: pip upgrade skipped." >&2
  fi
  if ! "$PY" -m pip install -r "$REQ_MAIN"; then
    if core_imports_ok; then
      echo "Warning: pip install failed; continuing with existing packages." >&2
      return 1
    fi
    echo "Could not install requirements and core imports are missing." >&2
    exit 1
  fi
  if "$PY" -m pip install -r "$REQ_FAST" 2>/dev/null; then
    echo "Optional numba installed (faster Cathedral-class LASER presets)."
  else
    echo "Optional numba not installed; LASER presets use the Python path (still works)."
  fi
  return 0
}

ensure_venv() {
  if [[ ! -d "$VENV" ]]; then
    echo "Creating project virtualenv at $VENV …"
    python3 -m venv "$VENV"
  fi
  local want
  want="$(compute_req_stamp)"
  if [[ -f "$REQ_STAMP" ]] && [[ "$(cat "$REQ_STAMP")" == "$want" ]] && core_imports_ok; then
    return 0
  fi
  if [[ ! -f "$REQ_STAMP" ]] || [[ "$(cat "$REQ_STAMP")" != "$want" ]]; then
    echo "Requirements changed or venv not synced; refreshing packages …"
  elif ! core_imports_ok; then
    echo "Core imports missing; refreshing packages …"
  fi
  if install_requirements; then
    echo "$want" > "$REQ_STAMP"
  fi
}

ensure_venv

HOST="${AMP_UI_HOST:-127.0.0.1}"
PORT="${AMP_UI_PORT:-8790}"
# PipeWire quantum for child processes (does not override user/system values).
export PIPEWIRE_LATENCY="${PIPEWIRE_LATENCY:-256/48000}"
export PIPEWIRE_QUANTUM="${PIPEWIRE_QUANTUM:-256}"
# Optional: AMP_BLOCKSIZE=512 for heavier presets; AMP_GATE_OFF=1 to disable the gate.
MDNS_HOST="$(hostname -s 2>/dev/null | tr '[:upper:]' '[:lower:]' || echo "localhost")"
LAN_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
LAN_IP="${LAN_IP:-$HOST}"
echo "Starting server on http://${HOST}:${PORT}/"
echo "Phone (same Wi-Fi):  http://${MDNS_HOST}.local:${PORT}/c  (mDNS — needs avahi on this machine)"
echo "Phone (LAN fallback): http://${LAN_IP}:${PORT}/c"
echo "Phone (record video): http://${LAN_IP}:${PORT}/v"
echo "Tailscale: use your machine's https URL with /c (crowd) or /v (video take)."
echo "Start on the amp page also starts the guitar controller, and Stop stops both."
exec "$PY" -m amp_ui --host "$HOST" --port "$PORT"