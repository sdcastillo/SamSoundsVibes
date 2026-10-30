#!/usr/bin/env python3
"""
Offline process a raw m4a through the SamSoundsVibes amp
with the Marshall cabinet IR (077 LX TDR Marshall 4)
and a high-gain lead setting similar to "MK IV lead 7 — Cali IV Lead · IR 6".
"""

import sys
from pathlib import Path

import numpy as np
import soundfile as sf

# Adjust path if you run the script from elsewhere
sys.path.insert(0, str(Path(__file__).resolve().parent))

from guitar_amp_engine import FastAmp
from amp_presets import get_preset, engine_params


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 process_marshall.py <input.m4a> [output.wav]")
        sys.exit(1)

    input_path = Path(sys.argv[1])
    output_path = Path(sys.argv[2]) if len(sys.argv) > 2 else input_path.with_name(
        input_path.stem + "_marshall.wav"
    )

    print(f"Loading {input_path}")
    audio, sr = sf.read(str(input_path), always_2d=True)
    if audio.ndim == 1:
        audio = audio[:, None]
    # Engine expects float32, roughly -1..1
    if audio.dtype != np.float32:
        audio = audio.astype(np.float32)

    print(f"Sample rate: {sr}, channels: {audio.shape[1]}, frames: {len(audio)}")

    # Create engine
    amp = FastAmp(rate=sr)

    # Try to load the exact preset you were using; fall back to manual Marshall settings
    preset_name = "MK IV lead 7 — Cali IV Lead · IR 6"
    try:
        preset = get_preset(name=preset_name)
        params = engine_params(preset)
        print(f"Loaded preset: {preset_name}")
    except Exception as e:
        print(f"Could not load preset ({e}); using manual Marshall high-gain settings")
        params = {
            "drive": 0.75,
            "bass": 0.20,
            "mid": 0.85,
            "treble": 0.73,
            "presence": 0.65,
            "volume": 0.9,
            "delay_ms": 0.0,
            "feedback": 0.0,
            "mix": 0.0,
            "ir": "077 LX TDR Marshall 4",
            "ir_mix": 1.0,
            "low_cut": 80.0,
            "high_cut": 6500.0,
        }

    # Force the Marshall cab even if the preset didn’t set it
    params["ir"] = "077 LX TDR Marshall 4"
    params["ir_mix"] = 1.0

    amp.apply_params(**params)
    print("Applied parameters:", {k: params.get(k) for k in ("ir", "ir_mix", "drive", "bass", "mid", "treble", "presence")})

    # Process in blocks
    block_size = 512
    out = np.zeros((len(audio), 2), dtype=np.float32)

    print("Processing…")
    for i in range(0, len(audio), block_size):
        chunk = audio[i : i + block_size]
        # render expects (frames, channels) or (frames,) — pass the block
        processed = amp.render(chunk, len(chunk))
        if processed.ndim == 1:
            processed = processed[:, None]
        if processed.shape[1] == 1:
            processed = np.repeat(processed, 2, axis=1)
        n = min(len(processed), len(out) - i)
        out[i : i + n] = processed[:n]

    # Normalize lightly to avoid clipping
    peak = np.max(np.abs(out))
    if peak > 0.98:
        out *= 0.98 / peak

    sf.write(str(output_path), out, sr)
    print(f"Wrote {output_path}")


if __name__ == "__main__":
    main()