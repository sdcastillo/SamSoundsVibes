#!/usr/bin/env python3
"""LASER sustain (Crowd Fx) and crowd octave-up: held notes, new-note capture, release, pitch.

Run from the repo root: python3 amp_ui/test_laser_sustain.py
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["AMP_GATE_OFF"] = "1"

from guitar_amp_engine import FastAmp  # noqa: E402

RATE = 48000
BLOCK = 256
A2 = 110.0
E3 = 164.81


def _amp(**kwargs):
    return FastAmp(RATE, 380.0, 0.0, 0.0, 6.0, 0.35, **kwargs)


def _run(amp, mono):
    mono = np.asarray(mono, dtype=np.float32)
    return np.concatenate(
        [amp._apply_crowd(mono[i : i + BLOCK]) for i in range(0, mono.size, BLOCK)]
    )


def _rms(signal):
    return float(np.sqrt(np.mean(np.asarray(signal, dtype=np.float64) ** 2)))


def _dominant(signal, lo=40.0, hi=6000.0):
    samples = np.asarray(signal, dtype=np.float64)
    power = np.abs(np.fft.rfft(samples * np.hanning(samples.size)))
    freqs = np.fft.rfftfreq(samples.size, 1.0 / RATE)
    mask = (freqs >= lo) & (freqs <= hi)
    return float(freqs[mask][np.argmax(power[mask])])


def _burst(freq, seconds, decay=3.0, amp=0.3):
    t = np.arange(int(RATE * seconds), dtype=np.float64) / RATE
    return (amp * np.sin(2.0 * np.pi * freq * t) * np.exp(-decay * t)).astype(np.float32)


def test_off_path_is_passthrough():
    amp = _amp(crowd_octave=0, crowd_sustain=0)
    x = _burst(A2, 0.1)
    y = _run(amp, x)
    assert np.array_equal(y, x)


def test_sustain_holds_through_silence():
    amp = _amp(crowd_sustain=1)
    signal = np.zeros(int(RATE * 3.0), dtype=np.float32)
    signal[:RATE] = _burst(A2, 1.0)
    y = _run(amp, signal)
    held = _rms(y[int(0.3 * RATE) : int(0.6 * RATE)])
    # 1.5-2.0 s after the input ended (at 1.0 s) the note must still be held
    # at a constant level: not decayed away, not silent, not railed.
    late = y[int(2.5 * RATE) : int(3.0 * RATE)]
    late_rms = _rms(late)
    print(f"held RMS={held:.4f} late RMS={late_rms:.4f} peak={np.max(np.abs(late)):.3f}")
    assert held > 0.05
    assert late_rms > 0.4 * held, (late_rms, held)
    assert late_rms > 0.02
    assert float(np.max(np.abs(late))) < 0.9
    assert abs(_dominant(late) - A2) <= max(5.0, 0.03 * A2)
    # The held loop is click-free: no big sample-to-sample jumps late on.
    assert float(np.max(np.abs(np.diff(late.astype(np.float64))))) < 0.05


def test_new_note_replaces_held_note():
    amp = _amp(crowd_sustain=1)
    signal = np.zeros(int(RATE * 4.0), dtype=np.float32)
    signal[: int(0.6 * RATE)] = _burst(A2, 0.6, decay=2.0)
    start = int(1.2 * RATE)
    signal[start : start + int(0.6 * RATE)] = _burst(E3, 0.6, decay=2.0)
    y = _run(amp, signal)
    held_a = y[int(0.3 * RATE) : int(0.55 * RATE)]
    assert abs(_dominant(held_a) - A2) <= max(5.0, 0.03 * A2)
    late = y[int(3.0 * RATE) : int(3.9 * RATE)]
    found = _dominant(late)
    print(f"replacement: A2 held, late dominant={found:.1f} Hz RMS={_rms(late):.4f}")
    assert _rms(late) > 0.05
    assert abs(found - E3) <= max(6.0, 0.03 * E3), found


def test_sustain_off_fades_without_click():
    amp = _amp(crowd_sustain=1)
    signal = np.zeros(int(RATE * 1.5), dtype=np.float32)
    signal[:RATE] = _burst(A2, 1.0)
    _run(amp, signal)
    assert amp._laser_state == "hold"
    amp.apply_params(crowd_sustain=0)
    y = _run(amp, np.zeros(RATE, dtype=np.float32))
    print(
        f"release: RMS 0-0.1s={_rms(y[: int(0.1 * RATE)]):.4f} "
        f"0.3-0.5s={_rms(y[int(0.3 * RATE) : int(0.5 * RATE)]):.5f} "
        f"max jump={np.max(np.abs(np.diff(y.astype(np.float64)))):.4f}"
    )
    # It fades from audible instead of cutting, settles to silence, and the
    # whole release stays click-free.
    assert _rms(y[: int(0.1 * RATE)]) > 0.03
    assert _rms(y[int(0.3 * RATE) : int(0.5 * RATE)]) < 0.01
    assert float(np.max(np.abs(np.diff(y.astype(np.float64))))) < 0.05
    # After the fade, dry passes through untouched again.
    x = _burst(A2, 0.1)
    assert np.array_equal(_run(amp, x), x)


def test_laser_hold_envelope_smooth():
    amp = _amp(crowd_sustain=1)
    signal = np.zeros(int(RATE * 3.0), dtype=np.float32)
    signal[:RATE] = _burst(A2, 1.0)
    y = _run(amp, signal)
    late = y[int(2.0 * RATE) : int(2.8 * RATE)]
    hop = max(1, int(RATE * 0.020))
    rms_vals = [
        _rms(late[i : i + hop])
        for i in range(0, max(1, late.size - hop), hop)
    ]
    mean_rms = float(np.mean(rms_vals))
    std_rms = float(np.std(rms_vals))
    ripple = std_rms / max(mean_rms, 1e-6)
    print(f"hold ripple std/mean={ripple:.4f} mean_rms={mean_rms:.4f}")
    assert ripple < 0.06, ripple


def test_octave_up_one_to_four():
    t = np.arange(RATE, dtype=np.float64) / RATE
    source = (0.3 * np.sin(2.0 * np.pi * A2 * t)).astype(np.float32)
    for octaves in (1, 2, 3, 4):
        amp = _amp(crowd_octave=octaves)
        y = _run(amp, source)
        late = y[RATE // 2 :]
        found = _dominant(late, hi=9000.0)
        expected = A2 * (2**octaves)
        print(
            f"octave {octaves}: dominant={found:.1f} Hz expected={expected:.1f} "
            f"RMS={_rms(late):.4f} peak={np.max(np.abs(late)):.3f}"
        )
        assert abs(found - expected) <= max(6.0, 0.03 * expected), (octaves, found)
        assert _rms(late) > 0.08
        assert float(np.max(np.abs(late))) < 0.6


def main():
    tests = [
        test_off_path_is_passthrough,
        test_sustain_holds_through_silence,
        test_new_note_replaces_held_note,
        test_sustain_off_fades_without_click,
        test_laser_hold_envelope_smooth,
        test_octave_up_one_to_four,
    ]
    for test in tests:
        test()
        print(f"ok {test.__name__}")
    print(f"{len(tests)} tests passed")


if __name__ == "__main__":
    main()
