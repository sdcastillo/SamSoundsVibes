"""LASER path works when numba is disabled or missing."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from amp_presets import engine_params, get_preset  # noqa: E402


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