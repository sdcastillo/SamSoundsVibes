#!/usr/bin/env python3
"""Render one original synthetic riff through every amp preset for the website."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from amp_presets import engine_params, load_factory, load_signature
from guitar_amp_engine import FastAmp

RATE = 48_000
BLOCK_SIZE = 1024
RIFF_SECONDS = 6.5
NOTE_PITCHES = (50, 55, 53, 60, 57, 62, 55, 50)
NOTE_STARTS = tuple(0.15 + index * 0.5 for index in range(len(NOTE_PITCHES)))


def _pluck(frequency: float, seconds: float, rng: np.random.Generator) -> np.ndarray:
    period = max(2, round(RATE / frequency))
    string = rng.uniform(-1.0, 1.0, period).astype(np.float32)
    string -= np.mean(string, dtype=np.float64).astype(np.float32)
    samples = np.empty(round(RATE * seconds), dtype=np.float32)
    position = 0
    for index in range(samples.size):
        sample = string[position]
        next_position = (position + 1) % period
        string[position] = np.float32((sample + string[next_position]) * np.float32(0.5) * np.float32(0.996))
        samples[index] = sample
        position = next_position
    attack = min(round(RATE * 0.004), samples.size)
    samples[:attack] *= np.linspace(0.0, 1.0, attack, dtype=np.float32)
    return samples


def make_synthetic_riff() -> np.ndarray:
    """Create the same repeatable, plucked-string phrase for every profile."""
    riff = np.zeros(round(RATE * RIFF_SECONDS), dtype=np.float32)
    rng = np.random.default_rng(20251204)
    for pitch, start in zip(NOTE_PITCHES, NOTE_STARTS):
        frequency = 440.0 * 2.0 ** ((pitch - 69) / 12.0)
        note = _pluck(frequency, 0.72, rng)
        offset = round(start * RATE)
        end = min(offset + note.size, riff.size)
        riff[offset:end] += note[: end - offset] * np.float32(0.7)
    peak = float(np.max(np.abs(riff)))
    if peak == 0.0:
        raise RuntimeError("Synthetic riff generation produced silence.")
    return np.ascontiguousarray(riff * np.float32(0.28 / peak), dtype=np.float32)


def render_preset(riff: np.ndarray, preset: dict) -> np.ndarray:
    amp = FastAmp(rate=RATE, **engine_params(preset))
    rendered = []
    for offset in range(0, riff.size, BLOCK_SIZE):
        source = np.zeros((BLOCK_SIZE, 1), dtype=np.float32)
        count = min(BLOCK_SIZE, riff.size - offset)
        source[:count, 0] = riff[offset : offset + count]
        rendered.append(amp.render(source, BLOCK_SIZE))
    return np.ascontiguousarray(np.concatenate(rendered), dtype="<f4")


def encode_mp3(samples: np.ndarray, destination: Path, ffmpeg: str) -> None:
    partial = destination.with_name(destination.name + ".part")
    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-f",
        "f32le",
        "-ar",
        str(RATE),
        "-ac",
        "2",
        "-i",
        "pipe:0",
        "-codec:a",
        "libmp3lame",
        "-b:a",
        "96k",
        "-f",
        "mp3",
        str(partial),
    ]
    try:
        result = subprocess.run(command, input=samples.tobytes(), capture_output=True, check=False)
        if result.returncode:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"ffmpeg failed for {destination.name}: {detail}")
        if not partial.is_file() or partial.stat().st_size == 0:
            raise RuntimeError(f"ffmpeg produced an empty preview: {destination.name}")
        partial.replace(destination)
    finally:
        partial.unlink(missing_ok=True)


def preset_rows() -> list[tuple[str, dict]]:
    signature = load_signature().get("presets") or []
    factory = load_factory()["presets"]
    return [
        *((f"curated-{preset['slot']}", preset) for preset in signature),
        *((f"factory-{preset['slot']}", preset) for preset in factory),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True, help="Website preset-previews directory")
    parser.add_argument("--limit", type=int, help="Render only the first N profiles (for validation)")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required to encode MP3 previews.")

    rows = preset_rows()
    if args.limit is not None:
        rows = rows[: args.limit]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    riff = make_synthetic_riff()
    for index, (profile_id, preset) in enumerate(rows, start=1):
        destination = args.output_dir / f"{profile_id}.mp3"
        samples = render_preset(riff, preset)
        peak = float(np.max(np.abs(samples)))
        if not np.isfinite(samples).all() or peak == 0.0:
            raise RuntimeError(f"Invalid or silent audio produced for {profile_id}.")
        encode_mp3(samples, destination, ffmpeg)
        print(f"[{index}/{len(rows)}] {profile_id} peak={peak:.3f} {destination.stat().st_size} bytes", flush=True)


if __name__ == "__main__":
    main()
