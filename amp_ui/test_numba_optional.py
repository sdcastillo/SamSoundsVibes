"""LASER path with numba absent, stubbed, and warmup failure guards."""
from __future__ import annotations

import importlib
import os
import sys
import threading
import types
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from amp_presets import engine_params, get_preset  # noqa: E402


def _fresh_engine():
  """Reload engine module after env patches (isolates _LASER_HOLD_FAST)."""
  import guitar_amp_engine

  return importlib.reload(guitar_amp_engine)


def _force_python_laser():
  os.environ["SAMS_NO_NUMBA"] = "1"
  import guitar_amp_engine as engine

  engine._LASER_NUMBA_DISABLED = True
  engine._LASER_HOLD_FAST = None
  return engine


def test_slot_217_renders_finite_without_numba():
  engine = _force_python_laser()
  assert "python" in engine.laser_render_backend_label().lower()
  preset = get_preset(slot=217)
  play = engine_params(preset)
  amp = engine.FastAmp(
    48000,
    play["delay_ms"],
    play["feedback"],
    play["mix"],
    play["drive"],
    play["volume"],
    ir=str(play.get("ir") or ""),
    ir_mix=float(play.get("ir_mix", 0.0)),
    crowd_octave=int(play.get("crowd_octave", 0)),
    crowd_sustain=int(play.get("crowd_sustain", 0) or 0),
    volume_swell=float(play.get("volume_swell", 0.0)),
    chorus_mix=float(play.get("chorus_mix", 0.0)),
    noise_gate=float(play.get("noise_gate", 0.25)),
    bass=float(play.get("bass", 0.5)),
    mid=float(play.get("mid", 0.5)),
    treble=float(play.get("treble", 0.5)),
    presence=float(play.get("presence", 0.5)),
    low_cut=float(play.get("low_cut", 80.0)),
    high_cut=float(play.get("high_cut", 8000.0)),
  )
  amp.signaled = True
  amp.signaled_out = True
  blocksize = 512
  t = np.arange(blocksize, dtype=np.float32) / 48000.0
  mono = (np.sin(2 * np.pi * 220 * t) * 0.25).astype(np.float32)
  indata = np.column_stack((mono, mono * 0.02)).astype(np.float32)
  for _ in range(20):
    ears = amp.render(indata, blocksize)
    assert np.all(np.isfinite(ears))
  amp._laser_state = "hold"
  amp._crowd_sus_len = 400
  amp._laser_infade_left = 0
  ears = amp.render(indata, blocksize)
  assert np.all(np.isfinite(ears))
  assert float(np.max(np.abs(ears))) > 1e-6


def test_laser_hold_fast_false_not_treated_as_numba():
  """Regression: _LASER_HOLD_FAST=False must not be returned/callable (bool is not None)."""
  os.environ.pop("SAMS_NO_NUMBA", None)
  engine = _fresh_engine()
  engine._LASER_NUMBA_DISABLED = False
  engine._LASER_HOLD_FAST = False
  assert engine._laser_hold_core_fast() is None
  assert not engine.laser_numba_active()
  assert "python" in engine.laser_render_backend_label().lower()
  engine.warmup_laser_numba(blocksize=256, rate=48000)


def test_warmup_with_stub_numba_module():
  """Inject minimal numba so _build_laser_hold_numba runs without real numba."""
  os.environ.pop("SAMS_NO_NUMBA", None)
  saved_numba = sys.modules.get("numba")
  fake = types.ModuleType("numba")

  def njit(*_args, **_kwargs):
    def decorator(fn):
      return fn

    return decorator

  fake.njit = njit
  sys.modules["numba"] = fake
  try:
    engine = _fresh_engine()
    engine._LASER_NUMBA_DISABLED = False
    engine._LASER_HOLD_FAST = None
    engine.warmup_laser_numba(blocksize=256, rate=48000)
    assert engine.laser_numba_active()
    assert engine.laser_render_backend_label() == "numba"
    core = engine._laser_hold_core_fast()
    assert callable(core)
    n = 64
    source = np.zeros(n, dtype=np.float32)
    out = np.zeros(n, dtype=np.float32)
    loop = np.ones(512, dtype=np.float32) * np.float32(0.02)
    comb_bufs = [np.zeros(64, dtype=np.float32) for _ in range(4)]
    comb_idx = np.zeros(4, dtype=np.int64)
    comb_lp = np.zeros(4, dtype=np.float32)
    ap_x = [np.zeros(32, dtype=np.float32) for _ in range(2)]
    ap_y = [np.zeros(32, dtype=np.float32) for _ in range(2)]
    ap_idx = np.zeros(2, dtype=np.int64)
    result = core(
      source,
      out,
      loop,
      512,
      0,
      0.0,
      0.05,
      comb_bufs,
      comb_idx,
      comb_lp,
      0.84,
      0.28,
      ap_x,
      ap_y,
      ap_idx,
      0.5,
      0.55,
      1.0,
      0,
      32,
      0,
      32,
      False,
    )
    assert result is not None
    assert np.all(np.isfinite(out))
  finally:
    if saved_numba is None:
      sys.modules.pop("numba", None)
    else:
      sys.modules["numba"] = saved_numba
    import guitar_amp_engine

    importlib.reload(guitar_amp_engine)


def test_warmup_failure_does_not_propagate():
  import guitar_amp_engine as engine

  def boom(*_a, **_k):
    raise RuntimeError("jit warmup kaboom")

  with mock.patch.object(engine, "_laser_hold_core_fast", return_value=boom):
    engine.warmup_laser_numba(blocksize=256, rate=48000)


def test_amp_session_start_survives_exploding_warmup(monkeypatch):
  import guitar_amp_engine as engine

  monkeypatch.setattr(
    engine,
    "warmup_laser_numba",
    mock.Mock(side_effect=RuntimeError("start warmup kaboom")),
  )
  monkeypatch.setattr(
    engine.sd,
    "query_devices",
    lambda _idx: {"max_input_channels": 2, "max_output_channels": 2, "name": "test"},
  )
  monkeypatch.setattr(
    engine,
    "resolve_audio_devices",
    lambda _cfg: (
      0,
      0,
      {
        "pw_sink": None,
        "device": "test",
        "auto_detected": False,
        "input_device": 0,
        "output_device": 0,
      },
    ),
  )
  monkeypatch.setattr(engine, "_config_prefers_large_block", lambda _cfg: False)
  monkeypatch.setattr(engine, "_pulse_duplex_device_index", lambda: None)
  monkeypatch.setattr(threading.Thread, "start", lambda _self: None)
  monkeypatch.setattr(threading.Event, "wait", lambda _self, timeout=None: True)

  session = engine.AmpSession()
  config = {
    "delay_ms": 50,
    "feedback": 0.3,
    "mix": 0.2,
    "drive": 0.5,
    "volume": 0.8,
    "rate": 48000,
    "blocksize": 256,
    "bass": 0.5,
    "mid": 0.5,
    "treble": 0.5,
    "presence": 0.5,
  }
  session.start(config)
  assert session.amp is not None
  session.amp.running = False
  session._threads = []