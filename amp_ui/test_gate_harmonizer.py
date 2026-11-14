#!/usr/bin/env python3
"""Noise gate, scale harmonizer, and signature preset catalog.

Run from the repo root: python3 amp_ui/test_gate_harmonizer.py
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from amp_presets import engine_params, get_preset, list_presets  # noqa: E402
from guitar_amp_engine import FastAmp, validate_params  # noqa: E402

RATE = 48000
BLOCK = 256
A2 = 110.0


def _amp(**kwargs):
    return FastAmp(RATE, 380.0, 0.0, 0.0, 6.0, 0.35, **kwargs)


def _run_blocks(amp, mono):
    mono = np.asarray(mono, dtype=np.float32)
    return np.concatenate([amp.render(_stereo(mono[i : i + BLOCK]), BLOCK)[:, 0] for i in range(0, mono.size, BLOCK)])


def _stereo(mono):
    return np.column_stack((mono, mono))


def _burst(freq, seconds, amp=0.35, decay=2.5):
    t = np.arange(int(RATE * seconds), dtype=np.float64) / RATE
    return (amp * np.sin(2.0 * np.pi * freq * t) * np.exp(-decay * t)).astype(np.float32)


def _hiss(seconds=1.0, amp=0.012):
    rng = np.random.default_rng(42)
    return (rng.standard_normal(int(RATE * seconds)).astype(np.float32) * amp)


def _dominant(signal, lo=80.0, hi=4000.0):
    samples = np.asarray(signal, dtype=np.float64)
    if samples.size < 512:
        return 0.0
    power = np.abs(np.fft.rfft(samples[-4096:] * np.hanning(min(4096, samples.size))))
    freqs = np.fft.rfftfreq(min(4096, samples.size), 1.0 / RATE)
    mask = (freqs >= lo) & (freqs <= hi)
    if not np.any(mask):
        return 0.0
    return float(freqs[mask][np.argmax(power[mask])])


def test_noise_gate_clamps_hiss():
    os.environ.pop("AMP_GATE_OFF", None)
    amp = _amp(noise_gate=0.55)
    y = _run_blocks(amp, _hiss(1.5))
    assert float(np.max(np.abs(y))) < 0.02


def test_noise_gate_passes_note():
    os.environ.pop("AMP_GATE_OFF", None)
    amp = _amp(noise_gate=0.55)
    y = _run_blocks(amp, _burst(A2, 0.8, amp=0.4))
    assert float(np.max(np.abs(y))) > 0.05


def test_harmonizer_scales_raise_octave():
    source = _burst(A2, 1.2, amp=0.32)
    for scale in ("major_pentatonic", "minor_pentatonic", "major", "minor"):
        amp = _amp(harmonize_scale=scale, harmonize_mix=0.65, harmonize_root=9)
        y = _run_blocks(amp, source)
        late = y[RATE // 2 :]
        dom = _dominant(late, lo=180.0, hi=3500.0)
        assert dom > A2 * 1.55, (scale, dom)


def test_list_presets_signature_first():
    data = list_presets()
    rows = data["presets"]
    assert len(rows) == 148
    assert rows[0]["category"] == "Signature"
    assert rows[19]["category"] == "Signature"
    assert rows[20].get("category") is None


def test_signature_quick_presets_load():
    for name in ("80s Arena Rock Solo", "Spotlight Solo", "Rhythm"):
        preset = get_preset(name=name)
        params = engine_params(preset)
        validate_params(params["feedback"], params["mix"], params["volume"], noise_gate=params.get("noise_gate"))
        assert params["preset"] == name


def main():
    tests = [
        test_noise_gate_clamps_hiss,
        test_noise_gate_passes_note,
        test_harmonizer_scales_raise_octave,
        test_list_presets_signature_first,
        test_signature_quick_presets_load,
    ]
    for test in tests:
        test()
        print(f"ok {test.__name__}")
    print(f"{len(tests)} tests passed")


if __name__ == "__main__":
    main()