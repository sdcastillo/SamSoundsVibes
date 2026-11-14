#!/usr/bin/env python3
"""One-off measurement helper for Signature preset loudness (run from repo root)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
os.environ.setdefault("AMP_GATE_OFF", "1")

from amp_presets import engine_params  # noqa: E402
from guitar_amp_engine import FastAmp, OUTPUT_CEILING  # noqa: E402

RATE = 48000
BLOCK = 256
FREQ = 196.0
BLOCKS = 96
NOTE_AMP = 0.25
CEIL = float(OUTPUT_CEILING) * 0.995


def _make_amp(row: dict, volume: float) -> FastAmp:
    params = engine_params(row)
    params.pop("preset", None)
    delay_ms = float(params.pop("delay_ms"))
    feedback = float(params.pop("feedback"))
    mix = float(params.pop("mix"))
    drive = float(params.pop("drive"))
    params.pop("volume", None)
    amp = FastAmp(RATE, delay_ms, feedback, mix, drive, volume, **params)
    amp.signaled = True
    amp.ring.fill(0)
    amp.write = 0
    amp._cab_tail = None
    return amp


def measure_preset(row: dict, volume: float) -> tuple[float, float, bool, bool]:
    amp = _make_amp(row, volume)
    chunks: list[np.ndarray] = []
    peak = 0.0
    for i in range(BLOCKS):
        t = (np.arange(BLOCK) + i * BLOCK) / RATE
        mono = (
            NOTE_AMP * np.sin(2.0 * np.pi * FREQ * t)
            + 0.12 * NOTE_AMP * np.sin(2.0 * np.pi * FREQ * 2.0 * t)
            + 0.06 * NOTE_AMP * np.sin(2.0 * np.pi * FREQ * 3.0 * t)
        ).astype(np.float32)
        out = amp.render(np.column_stack((mono, mono)), BLOCK)
        peak = max(peak, float(np.max(np.abs(out))))
        chunks.append(out[:, 0])
    audio = np.concatenate(chunks)
    tail = audio[-int(RATE * 0.2) :]
    rms = float(np.sqrt(np.mean(tail.astype(np.float64) ** 2)))
    clipped = peak > CEIL + 1e-4
    return rms, peak, clipped, bool(np.all(np.isfinite(audio)))


def search_volume(row: dict, target_rms: float) -> tuple[float, float, float, bool]:
    drive = float(row["play"]["drive"])
    vmax = 4.0
    vmin = 0.05
    if drive >= 18.0:
        vmax = 0.48
        vmin = 0.35
    elif drive >= 12.0:
        vmax = 0.55
        vmin = 0.35

    best_v = vmin
    best_rms = 0.0
    best_peak = 0.0
    # Find loudest unclipped volume, then pick closest to target under that cap.
    cap = vmax
    for _ in range(24):
        mid = (vmin + cap) / 2.0
        rms, peak, clip, ok = measure_preset(row, mid)
        if ok and not clip:
            best_v, best_rms, best_peak = mid, rms, peak
            vmin = mid
        else:
            cap = mid

    chosen = best_v
    chosen_rms = best_rms
    chosen_peak = best_peak
    lo, hi = 0.05, best_v
    for _ in range(22):
        mid = (lo + hi) / 2.0
        rms, peak, clip, ok = measure_preset(row, mid)
        if not ok or clip:
            lo = mid
            continue
        if rms <= target_rms:
            chosen, chosen_rms, chosen_peak = mid, rms, peak
            lo = mid
        else:
            hi = mid
    return round(chosen, 2), chosen_rms, chosen_peak, chosen_rms >= target_rms * 0.82


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write",
        action="store_true",
        help="Rewrite presets/signature.json with freshly searched volumes.",
    )
    args = parser.parse_args()
    path = REPO / "presets" / "signature.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    refs = [p for p in data["presets"] if p["name"] in ("Arena Rock Lead", "Slow Hand Blues Lead")]
    target = float(np.mean([measure_preset(p, 0.42)[0] for p in refs]))
    print(f"target_rms={target:.4f} (Arena/Slow Hand @ volume 0.42)")
    rows = []
    for preset in data["presets"]:
        vol, rms, peak, hit = search_volume(preset, target)
        rows.append((preset["name"], float(preset["play"]["drive"]), vol, rms, peak, hit))
        if args.write:
            preset["play"]["volume"] = vol
    for name, drive, vol, rms, peak, hit in rows:
        mark = "ok" if hit else "LOW"
        print(f"{name:<28} drive={drive:4.1f} vol={vol:5.2f} rms={rms:.4f} peak={peak:.4f} {mark}")
    if args.write:
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {path}")


if __name__ == "__main__":
    main()