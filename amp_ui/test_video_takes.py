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
    H264_CACHE_NAME,
    VideoTakeStore,
    align_pcm16_mono,
    alignment_trim_pad_ms,
    estimate_clock_offset_ms,
    mono_float_to_wav_bytes,
    mux_mp4,
    probe_duration_seconds,
    probe_pixel_format,
    probe_stream_count,
    probe_video_codec,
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


def _has_encoder(name: str) -> bool:
    ff = ffmpeg_path()
    if not ff:
        return False
    proc = subprocess.run([ff, "-hide_banner", "-encoders"], capture_output=True, text=True)
    return name in proc.stdout


def _write_tone_wav(path: Path, seconds: float = 1.0, rate: int = 48000) -> None:
    tone = np.zeros(int(seconds * rate), dtype=np.int16)
    tone[1000:8000] = (np.sin(np.linspace(0, 40 * np.pi, 7000)) * 20000).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(tone.tobytes())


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
    _write_tone_wav(directory / "audio_raw.wav")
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


def test_vp8_webm_muxes_to_h264_mp4(tmp_path, take_store: VideoTakeStore):
    if not ffmpeg_path():
        pytest.skip("ffmpeg not installed")
    if not _has_encoder("libvpx"):
        pytest.skip("libvpx encoder not available")
    if not _has_encoder("libx264"):
        pytest.skip("libx264 encoder not available")
    take_id = "aabbccddeeff"
    directory = take_store.take_dir(take_id)
    directory.mkdir(parents=True, exist_ok=True)
    take_store.save_meta(
        take_id,
        {
            "audio_start_server_ms": 1000.0,
            "video_start_server_ms": 1000.0,
            "nudge_ms": 0.0,
        },
    )
    _write_tone_wav(directory / "audio_raw.wav", seconds=1.2)
    video = directory / "video.webm"
    subprocess.run(
        [
            ffmpeg_path(),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x240:rate=15:duration=1.1",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libvpx",
            "-f",
            "webm",
            str(video),
        ],
        check=True,
        capture_output=True,
    )
    assert probe_video_codec(video) == "vp8"
    out = take_store.mux_take(take_id)
    assert out.is_file()
    assert probe_video_codec(out) == "h264"
    assert probe_pixel_format(out) == "yuv420p"
    _, ac = probe_stream_count(out)
    assert ac == 1
    audio_dur = probe_duration_seconds(directory / "audio_aligned.wav")
    mp4_dur = probe_duration_seconds(out)
    assert mp4_dur > 0
    assert abs(mp4_dur - min(audio_dur, probe_duration_seconds(directory / H264_CACHE_NAME))) < 0.35
    meta = take_store.load_meta(take_id)
    assert meta.get("h264_cache_mode") == "transcode"
    cache = directory / H264_CACHE_NAME
    assert cache.is_file()
    assert probe_video_codec(cache) == "h264"


def test_vp8_nudge_reuses_h264_cache_without_retranscode(tmp_path, take_store: VideoTakeStore):
    if not ffmpeg_path():
        pytest.skip("ffmpeg not installed")
    if not _has_encoder("libvpx") or not _has_encoder("libx264"):
        pytest.skip("libvpx/libx264 not available")
    take_id = "112233445566"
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
    _write_tone_wav(directory / "audio_raw.wav", seconds=0.8)
    video = directory / "video.webm"
    subprocess.run(
        [
            ffmpeg_path(),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=160x120:rate=10:duration=0.75",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libvpx",
            str(video),
        ],
        check=True,
        capture_output=True,
    )
    take_store.mux_take(take_id)
    cache = directory / H264_CACHE_NAME
    assert cache.is_file()
    cache_mtime = cache.stat().st_mtime_ns
    meta = take_store.load_meta(take_id)
    meta["nudge_ms"] = 10.0
    take_store.save_meta(take_id, meta)
    take_store.mux_take(take_id)
    assert cache.stat().st_mtime_ns == cache_mtime
    assert take_store.load_meta(take_id).get("h264_cache_mode") == "transcode"


def test_h264_mp4_upload_uses_copy_cache(tmp_path, take_store: VideoTakeStore):
    if not ffmpeg_path():
        pytest.skip("ffmpeg not installed")
    if not _has_encoder("libx264"):
        pytest.skip("libx264 encoder not available")
    take_id = "deadbeefcafe"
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
    _write_tone_wav(directory / "audio_raw.wav", seconds=0.6)
    video = directory / "video.mp4"
    subprocess.run(
        [
            ffmpeg_path(),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=240x180:rate=24:duration=0.55",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            str(video),
        ],
        check=True,
        capture_output=True,
    )
    assert probe_video_codec(video) == "h264"
    take_store.mux_take(take_id)
    meta = take_store.load_meta(take_id)
    assert meta.get("h264_cache_mode") == "copy"
    assert probe_video_codec(directory / "take.mp4") == "h264"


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