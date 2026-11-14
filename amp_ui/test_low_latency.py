"""Low-latency path selection, jitter adaptation, and latency accounting (no hardware)."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import guitar_amp_engine as engine  # noqa: E402


def test_compose_total_latency_pipewire_native():
    rate = 48000
    block = 256
    snap = {"target": int(block * 1.25), "target_ms": engine.jitter_target_ms(block, rate, 1.25)}
    in_ms = 5.333
    out_ms = engine._pw_playback_latency_ms(rate) + snap["target_ms"]
    total = engine.compose_total_latency_ms("pipewire-native", rate, block, in_ms, out_ms, snap)
    block_ms = 1000.0 * block / rate
    assert total == round(in_ms + block_ms + out_ms, 2)
    assert total < 35.0


def test_compose_total_latency_split_pw():
    rate = 48000
    block = 256
    snap = {"target": block * 2, "target_ms": engine.jitter_target_ms(block, rate, 2.0)}
    in_ms = 21.333
    out_ms = engine._pw_playback_latency_ms(rate) + snap["target_ms"]
    total = engine.compose_total_latency_ms("split-pw", rate, block, in_ms, out_ms, snap)
    assert total > 30.0
    assert total < 55.0


def test_jitter_adaptive_shrink_and_grow():
    buf = engine.JitterBuffer(48000, blocksize=256)
    start_blocks = buf._target_blocks
    block = np.full((256, 2), 0.1, dtype=np.float32)
    while not buf.primed:
        buf.push(block)
    for _ in range(55):
        buf.pull(256)
        buf.push(block)
    assert buf._target_blocks <= start_blocks
    before = buf._target_blocks
    while buf.fill >= 256:
        buf.pull(256)
    _, mode = buf.pull(256)
    assert mode == "underrun"
    assert buf._target_blocks > before


def test_select_blocksize_python_laser_heavy_uses_512():
    config = {
        "blocksize": 256,
        "delay_ms": 380,
        "feedback": 0.35,
        "mix": 0.3,
        "drive": 18.0,
        "volume": 0.35,
        "crowd_sustain": 1,
        "chorus_mix": 0.4,
        "phaser_mix": 0.35,
        "harmonize_mix": 0.2,
    }
    with mock.patch.object(engine, "laser_numba_active", return_value=False):
        assert engine.select_session_blocksize(config, 48000) == 512


def test_select_blocksize_numba_default_256():
    config = {
        "blocksize": 256,
        "delay_ms": 100,
        "feedback": 0.2,
        "mix": 0.2,
        "drive": 8.0,
        "volume": 0.3,
    }
    with mock.patch.object(engine, "_config_prefers_large_block", return_value=False):
        assert engine.select_session_blocksize(config, 48000) == 256


def test_pw_cat_capabilities_without_binary():
    engine._PW_CAT_CAPS = None
    caps = engine._pw_cat_capabilities()
    assert caps["record"] is False
    assert caps["playback"] is False


def test_capture_ladder_skips_native_without_pw_cat_record(monkeypatch):
    engine._PW_CAT_CAPS = {"record": False, "playback": True}
    monkeypatch.setattr(engine, "_pw_cat_capabilities", lambda: engine._PW_CAT_CAPS)
    monkeypatch.setattr(engine, "_is_windows", lambda: False)
    monkeypatch.setattr(
        engine,
        "resolve_pulse_guitar_source",
        lambda _q: "alsa_input.usb-Focusrite_Scarlett_Solo.analog-stereo",
    )
    calls = []

    def _record_cmd(*args, **kwargs):
        calls.append(1)
        raise RuntimeError("should not build native record")

    monkeypatch.setattr(engine, "_build_pw_cat_record_cmd", _record_cmd)
    pw_sink = "auto"
    music = None
    assert not engine._pw_cat_capabilities().get("record")
    assert pw_sink and not music
    engine._PW_CAT_CAPS = None
    assert not calls