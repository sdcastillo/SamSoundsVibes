"""Tests for /api/status audio diagnostics and render budget."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from amp_presets import engine_params, get_preset  # noqa: E402
import guitar_amp_engine as engine  # noqa: E402


def _stereo(mono):
    return np.column_stack((mono, mono)).astype(np.float32)


def test_callback_diagnostics_track_overruns():
    amp = engine.FastAmp(48000, 380.0, 0.35, 0.30, 18.0, 0.35)
    amp.blocksize = 256
    amp.samplerate = 48000
    real_render = amp.render

    def slow_render(indata, frames):
        time.sleep(0.006)
        return real_render(indata, frames)

    amp.render = slow_render
    block = _stereo(np.random.randn(256).astype(np.float32) * 0.05)
    amp.input_callback(block, 256, None, None)
    diag = amp.callback_diagnostics()
    assert diag["blocksize"] == 256
    assert diag["samplerate"] == 48000
    assert diag["callback_max_ms"] >= 5.0
    assert diag["overruns"] >= 1


def test_status_merges_audio_fields():
    sess = engine.AmpSession()
    st = sess.status()
    assert st["running"] is False
    for key in (
        "samplerate",
        "blocksize",
        "input_latency_ms",
        "output_latency_ms",
        "callback_avg_ms",
        "callback_max_ms",
        "overruns",
    ):
        assert key in st


def test_preset_217_render_within_generous_budget():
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
        phaser_mix=float(play.get("phaser_mix", 0.0)),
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
    budget_ms = blocksize / 48000.0 * 1000.0
    times = []
    phase = 0.0
    for _ in range(40):
        t = (np.arange(blocksize) + phase) / 48000.0
        mono = (np.sin(2 * np.pi * 220 * t) * 0.2).astype(np.float32)
        phase += blocksize
        t0 = time.perf_counter()
        amp.render(_stereo(mono), blocksize)
        times.append((time.perf_counter() - t0) * 1000.0)
    mean_ms = sum(times) / len(times)
    assert mean_ms < budget_ms * 0.5, f"mean render {mean_ms:.2f}ms vs budget {budget_ms:.2f}ms"
    times.sort()
    p99 = times[int(0.99 * (len(times) - 1))]
    assert p99 < budget_ms, f"p99 render {p99:.2f}ms vs budget {budget_ms:.2f}ms"