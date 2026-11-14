#!/usr/bin/env python3
"""Per-track WAV invariants for Practice backing audio (duration, format, levels)."""

from __future__ import annotations

import json
import struct
import sys
import wave
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CATALOG = REPO / "amp_ui" / "static" / "practice" / "tracks.json"
AUDIO = REPO / "amp_ui" / "static" / "practice" / "audio"

LEGACY = {"house", "hard-rock", "strings", "bluegrass", "ambient"}
BYTE_CAP = 1_500_000


def analyze_wav(path: Path) -> dict:
    with wave.open(str(path), "rb") as wf:
        ch = wf.getnchannels()
        sr = wf.getframerate()
        frames = wf.getnframes()
        raw = wf.readframes(frames)
    samples = struct.unpack(f"<{len(raw) // 2}h", raw)
    if ch == 1:
        mono = [abs(s / 32768.0) for s in samples]
    else:
        mono = []
        for i in range(0, len(samples), ch):
            mono.append(max(abs(samples[i + c] / 32768.0) for c in range(ch)))
    peak = max(mono) if mono else 0.0
    rms = (sum(x * x for x in mono) / len(mono)) ** 0.5 if mono else 0.0
    return {
        "channels": ch,
        "sr": sr,
        "frames": frames,
        "duration": frames / sr,
        "peak": peak,
        "rms": rms,
        "bytes": path.stat().st_size,
    }


def main() -> int:
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    failed = False
    print(f"{'id':<28} {'feel':<16} {'ch':>2} {'sr':>6} {'bytes':>10} {'peak':>6} {'rms':>6} {'dur':>6}")
    for track in catalog["tracks"]:
        feel = track.get("feel") or "pop"
        wav = AUDIO / Path(track["file"]).name
        if not wav.is_file():
            print(f"MISSING {wav}", file=sys.stderr)
            failed = True
            continue
        info = analyze_wav(wav)
        expected = len(track["progression"]) * 4 * 60 / float(track["bpm"])
        ok_dur = abs(info["duration"] - expected) < 0.02
        ok_peak = 0.2 < info["peak"] <= 1.0
        ok_rms = info["rms"] > 0.02
        legacy = feel in LEGACY
        ok_fmt = (info["channels"] == 1 and info["sr"] == 22050) if legacy else (info["channels"] == 2 and info["sr"] == 44100)
        ok_sz = info["bytes"] < BYTE_CAP if legacy else True
        line_ok = ok_dur and ok_peak and ok_rms and ok_fmt and ok_sz
        if not line_ok:
            failed = True
        mark = "OK" if line_ok else "FAIL"
        print(
            f"{track['id']:<28} {feel:<16} {info['channels']:>2} {info['sr']:>6} "
            f"{info['bytes']:>10} {info['peak']:>6.3f} {info['rms']:>6.4f} {info['duration']:>6.2f} {mark}"
        )
    if failed:
        print("verify_practice_backing_audio: FAILED", file=sys.stderr)
        return 1
    print("verify_practice_backing_audio: all 25 tracks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())