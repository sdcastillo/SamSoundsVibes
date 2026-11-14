#!/usr/bin/env python3
"""Per-track Practice backing audio invariants (duration, format, levels)."""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CATALOG = REPO / "amp_ui" / "static" / "practice" / "tracks.json"
AUDIO = REPO / "amp_ui" / "static" / "practice" / "audio"
REPORT = AUDIO / "render_report.json"
BYTE_CAP = 6_000_000
LEGACY = {"house", "hard-rock", "strings", "bluegrass", "ambient"}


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


def ffprobe_info(path: Path) -> dict:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "a:0",
        "-show_entries",
        "stream=channels,sample_rate,duration",
        "-of",
        "json",
        str(path),
    ]
    raw = subprocess.check_output(cmd, text=True)
    data = json.loads(raw)
    stream = data["streams"][0]
    ch = int(stream["channels"])
    sr = int(stream["sample_rate"])
    duration = float(stream["duration"])
    return {"channels": ch, "sr": sr, "duration": duration, "bytes": path.stat().st_size}


def main() -> int:
    if not shutil.which("ffprobe"):
        print("ffprobe required for MP3 verification", file=sys.stderr)
        return 1
    report = json.loads(REPORT.read_text(encoding="utf-8")) if REPORT.is_file() else {"tracks": {}}
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    failed = False
    print(f"{'id':<28} {'feel':<16} {'ch':>2} {'sr':>6} {'bytes':>10} {'peak':>6} {'rms':>6} {'dur':>6}")
    for track in catalog["tracks"]:
        feel = track.get("feel") or "pop"
        audio_path = AUDIO / Path(track["file"]).name
        if not audio_path.is_file():
            print(f"MISSING {audio_path}", file=sys.stderr)
            failed = True
            continue
        ext = audio_path.suffix.lower()
        meta = report.get("tracks", {}).get(track["id"], {})
        if ext == ".wav":
            info = analyze_wav(audio_path)
            peak = info["peak"]
            rms = info["rms"]
        else:
            info = ffprobe_info(audio_path)
            peak = float(meta.get("peak", 0))
            rms = float(meta.get("rms", 0))
            if peak == 0:
                print(f"WARN {track['id']}: no render_report peak", file=sys.stderr)
        expected = len(track["progression"]) * 4 * 60 / float(track["bpm"])
        ok_dur = abs(info["duration"] - expected) < (0.12 if ext == ".mp3" else 0.05)
        ok_peak = 0.2 < peak <= 1.0
        ok_rms = rms > 0.02
        ok_min = info["duration"] >= 89.95
        legacy = feel in LEGACY
        if ext == ".mp3":
            if legacy:
                ok_fmt = info["channels"] == 1 and info["sr"] in (22050, 44100)
            else:
                ok_fmt = info["channels"] == 2 and info["sr"] >= 44100
            ok_sz = info["bytes"] < BYTE_CAP
        elif legacy:
            ok_fmt = info["channels"] == 1 and info["sr"] == 22050
            ok_sz = info["bytes"] < BYTE_CAP
        else:
            ok_fmt = info["channels"] == 2 and info["sr"] == 44100
            ok_sz = True
        line_ok = ok_dur and ok_peak and ok_rms and ok_fmt and ok_sz and ok_min
        if not line_ok:
            failed = True
        mark = "OK" if line_ok else "FAIL"
        print(
            f"{track['id']:<28} {feel:<16} {info['channels']:>2} {info['sr']:>6} "
            f"{info['bytes']:>10} {peak:>6.3f} {rms:>6.4f} {info['duration']:>6.2f} {mark}"
        )
    if failed:
        print("verify_practice_backing_audio: FAILED", file=sys.stderr)
        return 1
    print("verify_practice_backing_audio: all 25 tracks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())