"""Video Takes: clock sync, audio align, ffmpeg mux (server-side)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
import uuid
import wave
from pathlib import Path
from typing import Any

import numpy as np

TAKE_ID_RE = re.compile(r"^[a-f0-9]{12}$")
MAX_UPLOAD_BYTES = 420 * 1024 * 1024
SAMPLE_RATE = 48000
H264_CACHE_NAME = "video_h264.mp4"
MP4_COPY_VIDEO_CODECS = frozenset({"h264", "hevc", "mpeg4"})
RAW_VIDEO_NAMES = ("video.webm", "video.mp4", "video.mov", "video.mkv")


def new_take_id() -> str:
    return uuid.uuid4().hex[:12]


def validate_take_id(take_id: str) -> str:
    text = str(take_id or "").strip().lower()
    if not TAKE_ID_RE.match(text):
        raise ValueError("Invalid take id")
    return text


def estimate_clock_offset_ms(samples: list[dict[str, float]]) -> tuple[float, float]:
    """NTP-style offset from ping triples (t0 send, t1 server, t2 recv), all ms."""
    if not samples:
        return 0.0, 0.0
    best_offset = 0.0
    best_rtt = float("inf")
    for row in samples:
        t0 = float(row.get("t0", 0.0))
        t1 = float(row.get("t1", 0.0))
        t2 = float(row.get("t2", 0.0))
        if t2 <= t0 or t1 <= 0:
            continue
        rtt = t2 - t0
        offset = t1 - (t0 + t2) * 0.5
        if rtt < best_rtt:
            best_rtt = rtt
            best_offset = offset
    if best_rtt == float("inf"):
        return 0.0, 0.0
    return best_offset, best_rtt


def alignment_trim_pad_ms(
    audio_start_server_ms: float,
    video_start_server_ms: float,
    nudge_ms: float = 0.0,
) -> tuple[float, float]:
    """
    Return (trim_ms, pad_ms) to apply to server audio before mux.
    Positive delta means video started after audio (trim audio head).
    """
    delta = float(video_start_server_ms) - float(audio_start_server_ms) - float(nudge_ms)
    if delta > 0:
        return delta, 0.0
    if delta < 0:
        return 0.0, -delta
    return 0.0, 0.0


def align_pcm16_mono(
    pcm: np.ndarray,
    rate: int,
    trim_ms: float,
    pad_ms: float,
) -> np.ndarray:
    """Trim from start and/or prepend silence (int16 mono)."""
    if pcm.ndim != 1:
        pcm = pcm.reshape(-1)
    out = pcm
    if trim_ms > 0 and rate > 0:
        cut = int(round(trim_ms * rate / 1000.0))
        if cut >= out.shape[0]:
            out = np.zeros(0, dtype=np.int16)
        else:
            out = out[cut:]
    if pad_ms > 0 and rate > 0:
        lead = int(round(pad_ms * rate / 1000.0))
        if lead > 0:
            out = np.concatenate((np.zeros(lead, dtype=np.int16), out))
    return out.astype(np.int16, copy=False)


def mono_float_to_wav_bytes(blocks: list[np.ndarray], rate: int = SAMPLE_RATE) -> tuple[bytes, float]:
    if not blocks:
        return b"", 0.0
    mono = np.concatenate(blocks, axis=0).astype(np.float32)
    pcm = np.clip(mono * 32767.0, -32768.0, 32767.0).astype(np.int16)
    buf = __import__("io").BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(rate))
        wf.writeframes(pcm.tobytes())
    duration = float(pcm.shape[0]) / float(rate)
    return buf.getvalue(), duration


def write_wav(path: Path, pcm: np.ndarray, rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(rate))
        wf.writeframes(np.asarray(pcm, dtype=np.int16).tobytes())


def read_wav_mono_int16(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        rate = wf.getframerate()
        channels = wf.getnchannels()
        frames = wf.readframes(wf.getnframes())
    pcm = np.frombuffer(frames, dtype=np.int16)
    if channels > 1:
        pcm = pcm.reshape(-1, channels)[:, 0]
    return pcm, int(rate)


def ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


def ffprobe_path() -> str | None:
    return shutil.which("ffprobe")


def _run_ffmpeg(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "ffmpeg failed")


def find_raw_video(directory: Path) -> Path | None:
    for name in RAW_VIDEO_NAMES:
        candidate = directory / name
        if candidate.is_file():
            return candidate
    return None


def probe_video_codec(path: Path) -> str | None:
    fp = ffprobe_path()
    if not fp or not path.is_file():
        return None
    proc = subprocess.run(
        [
            fp,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_name",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None
    name = proc.stdout.strip().lower()
    return name or None


def _video_input_flags(ff: str) -> list[str]:
    """Prep WebKit WebM with missing duration / odd timestamps."""
    proc = subprocess.run([ff, "-h"], capture_output=True, text=True)
    if "-fps_mode" in proc.stdout or "-fps_mode" in proc.stderr:
        return ["-fflags", "+genpts"]
    return ["-fflags", "+genpts"]


def _cfr_flags(ff: str) -> list[str]:
    proc = subprocess.run([ff, "-h"], capture_output=True, text=True)
    help_text = proc.stdout + proc.stderr
    if "-fps_mode" in help_text:
        return ["-fps_mode", "cfr"]
    return ["-vsync", "cfr"]


def ensure_h264_video_cache(
    raw_video: Path,
    cache_path: Path,
) -> str:
    """
    Build video-only H.264 MP4 for fast nudge remuxes.
    Returns "copy" if stream-copied, "transcode" if re-encoded.
    """
    ff = ffmpeg_path()
    if not ff:
        raise RuntimeError("ffmpeg not found on PATH")
    codec = probe_video_codec(raw_video)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if codec in MP4_COPY_VIDEO_CODECS:
        cmd = [
            ff,
            "-y",
            "-i",
            str(raw_video),
            "-map",
            "0:v:0",
            "-an",
            "-c:v",
            "copy",
            "-movflags",
            "+faststart",
            str(cache_path),
        ]
        _run_ffmpeg(cmd)
        return "copy"
    cmd = [
        ff,
        "-y",
        *_video_input_flags(ff),
        "-i",
        str(raw_video),
        "-map",
        "0:v:0",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        *_cfr_flags(ff),
        "-movflags",
        "+faststart",
        str(cache_path),
    ]
    _run_ffmpeg(cmd)
    if probe_video_codec(cache_path) != "h264":
        raise RuntimeError("H.264 cache transcode did not produce h264")
    return "transcode"


def refresh_h264_cache_from_take(take_mp4: Path, cache_path: Path) -> bool:
    """If take.mp4 video is H.264, refresh cache via stream copy (no re-encode)."""
    if not take_mp4.is_file():
        return False
    if probe_video_codec(take_mp4) not in MP4_COPY_VIDEO_CODECS:
        return False
    ff = ffmpeg_path()
    if not ff:
        return False
    cmd = [
        ff,
        "-y",
        "-i",
        str(take_mp4),
        "-map",
        "0:v:0",
        "-an",
        "-c:v",
        "copy",
        "-movflags",
        "+faststart",
        str(cache_path),
    ]
    try:
        _run_ffmpeg(cmd)
    except RuntimeError:
        return False
    return cache_path.is_file()


def mux_mp4(video_path: Path, audio_wav: Path, output_path: Path) -> None:
    """Mux video (H.264-compatible) + WAV into MP4; video stream copy, AAC audio."""
    ff = ffmpeg_path()
    if not ff:
        raise RuntimeError("ffmpeg not found on PATH")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    vcodec = probe_video_codec(video_path)
    video_args: list[str]
    if vcodec in MP4_COPY_VIDEO_CODECS:
        video_args = ["-c:v", "copy"]
    else:
        video_args = [
            *_video_input_flags(ff),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            *_cfr_flags(ff),
        ]
    cmd = [
        ff,
        "-y",
    ]
    if vcodec not in MP4_COPY_VIDEO_CODECS:
        cmd.extend(_video_input_flags(ff))
    cmd.extend(
        [
            "-i",
            str(video_path),
            "-i",
            str(audio_wav),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            *video_args,
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(output_path),
        ]
    )
    _run_ffmpeg(cmd)


def probe_duration_seconds(path: Path) -> float:
    fp = ffprobe_path()
    if not fp or not path.is_file():
        return 0.0

    def _probe(entries: str) -> float:
        cmd = [
            fp,
            "-v",
            "error",
            "-show_entries",
            entries,
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            return 0.0
        best = 0.0
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line or line.upper() == "N/A":
                continue
            try:
                best = max(best, float(line))
            except ValueError:
                continue
        return best

    duration = _probe("format=duration")
    if duration > 0:
        return duration
    duration = _probe("stream=duration")
    if duration > 0:
        return duration
    vc, _ = probe_stream_count(path)
    if vc > 0:
        proc = subprocess.run(
            [
                fp,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            try:
                val = float(proc.stdout.strip())
                if val > 0:
                    return val
            except ValueError:
                pass
    return 0.0


def probe_pixel_format(path: Path) -> str | None:
    fp = ffprobe_path()
    if not fp or not path.is_file():
        return None
    proc = subprocess.run(
        [
            fp,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=pix_fmt",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def probe_stream_count(path: Path) -> tuple[int, int]:
    fp = ffprobe_path()
    if not fp or not path.is_file():
        return 0, 0
    v = subprocess.run(
        [fp, "-v", "error", "-select_streams", "v", "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
    )
    a = subprocess.run(
        [fp, "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
    )
    vc = len([line for line in v.stdout.splitlines() if line.strip()])
    ac = len([line for line in a.stdout.splitlines() if line.strip()])
    return vc, ac


class VideoTakeStore:
    """Per-take files under a gitignored directory."""

    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def take_dir(self, take_id: str) -> Path:
        tid = validate_take_id(take_id)
        path = (self.root / tid).resolve()
        if self.root.resolve() not in path.parents and path != self.root.resolve():
            raise ValueError("Invalid take path")
        return path

    def meta_path(self, take_id: str) -> Path:
        return self.take_dir(take_id) / "meta.json"

    def load_meta(self, take_id: str) -> dict[str, Any]:
        path = self.meta_path(take_id)
        if not path.is_file():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def save_meta(self, take_id: str, meta: dict[str, Any]) -> None:
        directory = self.take_dir(take_id)
        directory.mkdir(parents=True, exist_ok=True)
        self.meta_path(take_id).write_text(json.dumps(meta, indent=2), encoding="utf-8")

    def drop_take(self, take_id: str) -> None:
        directory = self.take_dir(take_id)
        if directory.is_dir():
            shutil.rmtree(directory, ignore_errors=True)

    def prepare_aligned_audio(self, take_id: str) -> Path:
        meta = self.load_meta(take_id)
        raw = self.take_dir(take_id) / "audio_raw.wav"
        if not raw.is_file():
            raise FileNotFoundError("audio_raw.wav missing")
        pcm, rate = read_wav_mono_int16(raw)
        trim_ms, pad_ms = alignment_trim_pad_ms(
            float(meta.get("audio_start_server_ms", 0)),
            float(meta.get("video_start_server_ms", meta.get("audio_start_server_ms", 0))),
            float(meta.get("nudge_ms", 0)),
        )
        aligned = align_pcm16_mono(pcm, rate, trim_ms, pad_ms)
        aligned_path = self.take_dir(take_id) / "audio_aligned.wav"
        write_wav(aligned_path, aligned, rate)
        meta["trim_ms"] = trim_ms
        meta["pad_ms"] = pad_ms
        self.save_meta(take_id, meta)
        return aligned_path

    def ensure_video_h264_cache(self, take_id: str) -> tuple[Path, str]:
        directory = self.take_dir(take_id)
        raw = find_raw_video(directory)
        if raw is None:
            raise FileNotFoundError("uploaded video missing")
        cache = directory / H264_CACHE_NAME
        if cache.is_file() and probe_video_codec(cache) == "h264":
            return cache, str(self.load_meta(take_id).get("h264_cache_mode") or "cache")
        take_mp4 = directory / "take.mp4"
        if take_mp4.is_file() and refresh_h264_cache_from_take(take_mp4, cache):
            return cache, "copy"
        mode = ensure_h264_video_cache(raw, cache)
        return cache, mode

    def mux_take(self, take_id: str) -> Path:
        directory = self.take_dir(take_id)
        raw = find_raw_video(directory)
        if raw is None:
            raise FileNotFoundError("uploaded video missing")
        aligned = self.prepare_aligned_audio(take_id)
        cache, cache_mode = self.ensure_video_h264_cache(take_id)
        output = directory / "take.mp4"
        mux_mp4(cache, aligned, output)
        meta = self.load_meta(take_id)
        meta["muxed"] = True
        meta["mp4_mtime"] = int(time.time() * 1000)
        meta["h264_cache_mode"] = cache_mode
        meta["raw_video_codec"] = probe_video_codec(raw) or "unknown"
        self.save_meta(take_id, meta)
        return output