#!/usr/bin/env python3
"""Benchmark FastAmp.render() block times (hardware-free)."""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from amp_presets import engine_params, get_preset  # noqa: E402
from guitar_amp_engine import FastAmp, laser_render_backend_label  # noqa: E402


def _stereo(mono: np.ndarray) -> np.ndarray:
    return np.column_stack((mono, mono * 0.02)).astype(np.float32)


def _guitar_block(blocksize: int, rate: int, phase: float, burst: bool) -> tuple[np.ndarray, float]:
    t = (np.arange(blocksize) + phase) / rate
    tone = np.sin(2.0 * np.pi * 220.0 * t).astype(np.float32)
    noise = (np.random.randn(blocksize).astype(np.float32) * (0.008 if burst else 0.002))
    mono = np.clip(tone * (0.35 if burst else 0.08) + noise, -1.0, 1.0)
    return _stereo(mono), phase + blocksize


def _make_amp(play: dict, rate: int = 48000) -> FastAmp:
    return FastAmp(
        rate,
        play["delay_ms"],
        play["feedback"],
        play["mix"],
        play["drive"],
        play["volume"],
        wah_freq=float(play.get("wah_freq", 900.0)),
        wah_q=float(play.get("wah_q", 5.0)),
        wah_mix=float(play.get("wah_mix", 0.0)),
        bass=float(play.get("bass", 0.5)),
        mid=float(play.get("mid", 0.5)),
        treble=float(play.get("treble", 0.5)),
        presence=float(play.get("presence", 0.5)),
        ir=str(play.get("ir") or ""),
        ir_mix=float(play.get("ir_mix", 0.0)),
        low_cut=float(play.get("low_cut", 80.0)),
        high_cut=float(play.get("high_cut", 8000.0)),
        preset=str(play.get("preset") or ""),
        octave_down=float(play.get("octave_down", 0.0)),
        autowah=float(play.get("autowah", 0.0)),
        aw_sens=float(play.get("aw_sens", 0.6)),
        aw_range=float(play.get("aw_range", 0.7)),
        aw_q=float(play.get("aw_q", 5.0)),
        aw_mix=float(play.get("aw_mix", 0.8)),
        crowd_scratch=float(play.get("crowd_scratch", 0.0)),
        crowd_octave=int(play.get("crowd_octave", 0)),
        crowd_sustain=int(play.get("crowd_sustain", 0) or 0),
        volume_swell=float(play.get("volume_swell", 0.0)),
        noise_gate=float(play.get("noise_gate", 0.25)),
        harmonize_scale=str(play.get("harmonize_scale") or "off"),
        harmonize_root=int(play.get("harmonize_root", 4)),
        harmonize_mix=float(play.get("harmonize_mix", 0.0)),
        chorus_mix=float(play.get("chorus_mix", 0.0)),
        phaser_mix=float(play.get("phaser_mix", 0.0)),
    )


def _prime_laser_hold(amp: FastAmp, rate: int, blocksize: int) -> None:
    """Drive LASER into hold so sustain presets measure steady-state cost."""
    if not amp.crowd_sustain:
        return
    phase = 0.0
    for n in range(80):
        burst = n % 3 == 0
        block, phase = _guitar_block(blocksize, rate, phase, burst=burst)
        amp.render(block, blocksize)
    amp._laser_state = "hold"
    amp._crowd_sus_len = max(amp._crowd_sus_len, 256, int(rate * 0.08))
    amp._crowd_sus_looping = True
    amp._crowd_sus_pos = 0
    amp._laser_infade_left = 0


def bench_preset(slot: int, blocksize: int, blocks: int, warmup: int, rate: int = 48000) -> dict:
    preset = get_preset(slot=slot)
    play = engine_params(preset)
    amp = _make_amp(play, rate)
    amp.signaled = True
    amp.signaled_out = True
    _prime_laser_hold(amp, rate, blocksize)

    phase = 0.0
    for n in range(warmup):
        burst = n % 4 == 0
        block, phase = _guitar_block(blocksize, rate, phase, burst=burst)
        amp.render(block, blocksize)

    times_ms = []
    phase = 0.0
    for n in range(blocks):
        burst = n % 4 == 0
        block, phase = _guitar_block(blocksize, rate, phase, burst=burst)
        t0 = time.perf_counter()
        amp.render(block, blocksize)
        times_ms.append((time.perf_counter() - t0) * 1000.0)

    budget_ms = blocksize / rate * 1000.0
    times_ms.sort()
    def pct(p):
        return times_ms[int(p * (len(times_ms) - 1))]

    return {
        "slot": slot,
        "name": preset["name"],
        "blocksize": blocksize,
        "budget_ms": round(budget_ms, 3),
        "mean_ms": round(statistics.mean(times_ms), 4),
        "p50_ms": round(statistics.median(times_ms), 4),
        "p95_ms": round(pct(0.95), 4),
        "p99_ms": round(pct(0.99), 4),
        "max_ms": round(max(times_ms), 4),
        "over_budget_pct": round(100.0 * sum(1 for t in times_ms if t > budget_ms) / len(times_ms), 2),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blocksize", type=int, default=256)
    parser.add_argument("--blocks", type=int, default=400)
    parser.add_argument("--warmup", type=int, default=60)
    parser.add_argument("--slots", type=int, nargs="*", default=[217, 209, 218, 1])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    results = [bench_preset(slot, args.blocksize, args.blocks, args.warmup) for slot in args.slots]
    if args.json:
        print(json.dumps(results, indent=2))
        return

    print(f"blocksize={args.blocksize} blocks={args.blocks} warmup={args.warmup}")
    print(f"LASER backend: {laser_render_backend_label()}")
    for row in results:
        print(
            f"slot {row['slot']:3d} {row['name'][:32]:32s}  "
            f"mean={row['mean_ms']:.2f}ms p95={row['p95_ms']:.2f}ms p99={row['p99_ms']:.2f}ms max={row['max_ms']:.2f}ms  "
            f"budget={row['budget_ms']:.2f}ms over={row['over_budget_pct']:.1f}%"
        )


if __name__ == "__main__":
    main()