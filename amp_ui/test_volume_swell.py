#!/usr/bin/env python3
"""Volume swell (pedal pulse) envelope tests.

Run from the repo root: python3 amp_ui/test_volume_swell.py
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


def _amp(**kwargs):
    return FastAmp(RATE, 380.0, 0.0, 0.0, 6.0, 0.35, **kwargs)


def _run_swell(amp, mono):
    mono = np.asarray(mono, dtype=np.float32)
    out = []
    for i in range(0, mono.size, BLOCK):
        out.append(amp._apply_volume_swell(mono[i : i + BLOCK]))
    return np.concatenate(out)


def _rms(signal):
    return float(np.sqrt(np.mean(np.asarray(signal, dtype=np.float64) ** 2)))


def _burst(freq, seconds, decay=3.0, amp=0.3):
    t = np.arange(int(RATE * seconds), dtype=np.float64) / RATE
    return (amp * np.sin(2.0 * np.pi * freq * t) * np.exp(-decay * t)).astype(np.float32)


def test_off_passthrough():
    amp = _amp(volume_swell=0.0)
    x = _burst(A2, 0.2)
    y = _run_swell(amp, x)
    assert np.allclose(y, x, atol=1e-6)


def test_swell_ramp_and_retrigger():
    amp = _amp(volume_swell=0.6)
    dry = _burst(A2, 1.2, decay=0.7, amp=0.35)
    y1 = _run_swell(amp, dry)
    early = _rms(y1[: int(0.010 * RATE)])
    late_start = int(0.90 * RATE)
    late = _rms(y1[late_start : late_start + int(0.08 * RATE)])
    dry_late = _rms(dry[late_start : late_start + int(0.08 * RATE)])
    print(f"swell early={early:.4f} late={late:.4f} dry_late={dry_late:.4f}")
    assert early < 0.15 * max(late, 1e-6)
    assert late >= 0.9 * dry_late
    hop = max(1, int(RATE * 0.012))
    env = [_rms(y1[i : i + hop]) for i in range(0, int(0.85 * RATE), hop)]
    increases = sum(1 for a, b in zip(env, env[1:]) if b >= a * 0.92)
    assert increases >= int(0.55 * max(1, len(env) - 1))
    gap = np.zeros(int(RATE * 0.2), dtype=np.float32)
    _run_swell(amp, gap)
    y2 = _run_swell(amp, dry)
    early2 = _rms(y2[: int(0.010 * RATE)])
    assert early2 < 0.15 * max(late, 1e-6)


def main():
    tests = [test_off_passthrough, test_swell_ramp_and_retrigger]
    for test in tests:
        test()
        print(f"ok {test.__name__}")
    print(f"{len(tests)} tests passed")


if __name__ == "__main__":
    main()