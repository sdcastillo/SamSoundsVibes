"""Video Takes: sync math, audio align, mux pipeline (no Scarlett)."""
from __future__ import annotations

import json
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
AMP_UI = Path(__file__).resolve().parent
import sys

if str(AMP_UI) not in sys.path:
    sys.path.insert(0, str(AMP_UI))

from video_take import (  # noqa: E402
    VideoTakeStore,
    align_pcm16_mono,
    alignment_trim_pad_ms,
    estimate_clock_offset_ms,
    mono_float_to_wav_bytes,
    mux_mp4,
    probe_duration_seconds,
    probe_stream_count,
    validate_take_id,
    ffmpeg_path,
)


def test_clock_offset_picks_lowest_rtt():
    samples = [
        {"t0": 0.0, "t1": 50.0, "t2": 200.0},
        {"t0": 0.0, "t1": 12.0, "t2": 24.0},
    ]
    offset, rtt = estimate_clock_offset_ms(samples)
    assert rtt == pytest.approx(24.0)
    assert offset == pytest.approx(12.0 - 12.0)


def test_alignment_trim_and_pad():
    trim, pad = alignment_trim_pad_ms(1000.0, 1040.0, 0.0)
    assert trim == pytest.approx(40.0)
    assert pad == 0.0
    trim, pad = alignment_trim_pad_ms(1000.0, 970.0, 5.0)
    assert trim == 0.0
    assert pad == pytest.approx(35.0)  # video 30 ms early minus 5 ms nudge


def test_align_pcm16_mono_samples():
    rate = 48000
    pcm = np.arange(4800, dtype=np.int16)
    out = align_pcm16_mono(pcm, rate, trim_ms=50.0, pad_ms=0.0)
    assert out.shape[0] == 4800 - 2400
    out2 = align_pcm16_mono(pcm, rate, trim_ms=0.0, pad_ms=10.0)
    assert out2.shape[0] == pcm.shape[0] + 480


def test_mono_float_wav_length():
    blocks = [np.ones(480, dtype=np.float32) * 0.25, np.ones(480, dtype=np.float32) * 0.1]
    data, dur = mono_float_to_wav_bytes(blocks, rate=48000)
    assert dur == pytest.approx(0.02)
    with wave.open(__import__("io").BytesIO(data), "rb") as wf:
        assert wf.getnframes() == 960


def test_validate_take_id_rejects_traversal():
    with pytest.raises(ValueError):
        validate_take_id("../etc")
    with pytest.raises(ValueError):
        validate_take_id("zzzzzzzzzzzz")
    assert validate_take_id("a1b2c3d4e5f6") == "a1b2c3d4e5f6"


@pytest.fixture
def take_store(tmp_path):
    return VideoTakeStore(tmp_path)


def test_mux_pipeline_with_lavfi(tmp_path, take_store: VideoTakeStore):
    if not ffmpeg_path():
        pytest.skip("ffmpeg not installed")
    take_id = "abc123def456"
    directory = take_store.take_dir(take_id)
    directory.mkdir(parents=True, exist_ok=True)
    meta = {
        "audio_start_server_ms": 1000.0,
        "video_start_server_ms": 1000.0,
        "nudge_ms": 0.0,
    }
    take_store.save_meta(take_id, meta)
    tone = np.zeros(48000, dtype=np.int16)
    tone[1000:8000] = (np.sin(np.linspace(0, 40 * np.pi, 7000)) * 20000).astype(np.int16)
    raw = directory / "audio_raw.wav"
    with wave.open(str(raw), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(48000)
        wf.writeframes(tone.tobytes())
    video = directory / "video.webm"
    subprocess.run(
        [
            ffmpeg_path(),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x240:rate=15:duration=1",
            "-pix_fmt",
            "yuv420p",
            str(video),
        ],
        check=True,
        capture_output=True,
    )
    out = take_store.mux_take(take_id)
    assert out.is_file()
    vc, ac = probe_stream_count(out)
    assert vc == 1 and ac == 1
    duration = probe_duration_seconds(out)
    assert 0.7 <= duration <= 1.4


def test_nudge_changes_aligned_audio(tmp_path, take_store: VideoTakeStore):
    rate = 48000
    pcm = np.concatenate(
        (
            np.zeros(4800, dtype=np.int16),
            np.full(4800, 16000, dtype=np.int16),
        )
    )
    take_id = "feedfacecafe"
    directory = take_store.take_dir(take_id)
    directory.mkdir(parents=True, exist_ok=True)
    take_store.save_meta(
        take_id,
        {
            "audio_start_server_ms": 0.0,
            "video_start_server_ms": 0.0,
            "nudge_ms": 0.0,
        },
    )
    with wave.open(str(directory / "audio_raw.wav"), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm.tobytes())
    path0 = take_store.prepare_aligned_audio(take_id)
    pcm0, _ = _read_pcm(path0)
    meta = take_store.load_meta(take_id)
    meta["nudge_ms"] = 100.0
    take_store.save_meta(take_id, meta)
    path1 = take_store.prepare_aligned_audio(take_id)
    pcm1, _ = _read_pcm(path1)
    assert pcm1.shape[0] - pcm0.shape[0] == 4800


def _read_pcm(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        rate = wf.getframerate()
        frames = wf.readframes(wf.getnframes())
    return np.frombuffer(frames, dtype=np.int16), rate