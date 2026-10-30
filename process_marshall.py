#!/usr/bin/env python3
"""
Offline process a raw m4a through the SamSoundsVibes amp
with the Marshall cabinet IR "087 LX TDR Marshall 1"
Uses ffmpeg raw float32 pipes — no soundfile or wave module required.
"""

import sys
import subprocess
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from guitar_amp_engine import FastAmp
from amp_presets import get_preset, engine_params


def load_audio(path: str):
    """Load audio via ffmpeg → float32 numpy array + sample rate."""
    # Get sample rate and channel count first
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-select_streams", "a:0",
            "-show_entries", "stream=sample_rate,channels",
            "-of", "csv=p=0",
            path,
        ],
        capture_output=True, text=True, check=True,
    )
    sr_str, ch_str = probe.stdout.strip().split(",")
    sr = int(sr_str)
    nch = int(ch_str)

    # Decode to raw float32 little-endian
    proc = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-i", path,
            "-f", "f32le", "-acodec", "pcm_f32le",
            "-ar", str(sr), "-ac", str(nch),
            "-",
        ],
        capture_output=True, check=True,
    )
    audio = np.frombuffer(proc.stdout, dtype=np.float32).reshape(-1, nch)
    return audio, sr


def save_audio(path: str, audio: np.ndarray, sr: int):
    """Save float32 numpy array as 16-bit WAV via ffmpeg."""
    proc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "f32le", "-ar", str(sr), "-ac", str(audio.shape[1]),
            "-i", "pipe:0",
            "-c:a", "pcm_s16le",
            path,
        ],
        stdin=subprocess.PIPE,
    )
    proc.stdin.write(audio.astype(np.float32).tobytes())
    proc.stdin.close()
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg failed to write output")


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 process_marshall.py <input.m4a> [output.wav]")
        sys.exit(1)

    input_path = Path(sys.argv[1])
    output_path = Path(sys.argv[2]) if len(sys.argv) > 2 else input_path.with_name(
        input_path.stem + "_marshall.wav"
    )

    print(f"Loading {input_path}")
    audio, sr = load_audio(str(input_path))
    print(f"Sample rate: {sr}, channels: {audio.shape[1]}, frames: {len(audio)}")


    amp = FastAmp(
    rate=sr,
    delay_ms=0.0,
    feedback=0.0,
    mix=0.0,
    drive=0.75,
    volume=0.9,
)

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
            "ir": "087 LX TDR Marshall 1.wav",
            "ir_mix": 1.0,
            "low_cut": 80.0,
            "high_cut": 6500.0,
        }

    params["ir"] = "087 LX TDR Marshall 1.wav"
    params["ir_mix"] = 1.0

    amp.apply_params(**params)
    print("Applied parameters:", {k: params.get(k) for k in ("ir", "ir_mix", "drive", "bass", "mid", "treble", "presence")})

    block_size = 512
    out = np.zeros((len(audio), 2), dtype=np.float32)

    print("Processing…")
    for i in range(0, len(audio), block_size):
        chunk = audio[i : i + block_size]
        processed = amp.render(chunk, len(chunk))
        if processed.ndim == 1:
            processed = processed[:, None]
        if processed.shape[1] == 1:
            processed = np.repeat(processed, 2, axis=1)
        n = min(len(processed), len(out) - i)
        out[i : i + n] = processed[:n]

    peak = np.max(np.abs(out))
    if peak > 0.98:
        out *= 0.98 / peak

    print(f"Writing {output_path}")
    save_audio(str(output_path), out, sr)
    print("Done.")


if __name__ == "__main__":
    main()