#!/usr/bin/env python3
"""Local browser UI for the guitar amp. Default bind 127.0.0.1 (override with AMP_UI_HOST)."""

import atexit
import base64
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parent
STATIC = ROOT / "static"


def _resolve_site(repo_root: Path) -> Path:
    """Checkout ``site/`` when present, else the copy shipped in the wheel."""
    checkout = repo_root / "site"
    if (checkout / "index.html").is_file():
        return checkout
    packaged = repo_root / "samsoundsvibes_data" / "site"
    if (packaged / "index.html").is_file():
        return packaged
    return checkout


SITE = _resolve_site(REPO_ROOT)
RECORDINGS = ROOT / "recordings"
RECORDINGS.mkdir(parents=True, exist_ok=True)
VIDEO_TAKES = ROOT / "video_takes"
VIDEO_TAKES.mkdir(parents=True, exist_ok=True)
VALID_TAKE_PARTS = ("rhythm", "lead", "solo", "bass", "vocals")


def _env_host():
    return os.environ.get("AMP_UI_HOST", "127.0.0.1").strip() or "127.0.0.1"


def _env_port():
    return int(os.environ.get("AMP_UI_PORT", "8790"))


try:
    from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
    from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
    from fastapi.staticfiles import StaticFiles
    import uvicorn
except ImportError as error:
    print("Install amp UI deps: bash scripts/install-linux.sh  (or scripts/start-amp-ui.sh)", file=sys.stderr)
    raise SystemExit(1) from error


def _multipart_installed() -> bool:
    import importlib.util

    return importlib.util.find_spec("multipart") is not None


MULTIPART_AVAILABLE = _multipart_installed()
if not MULTIPART_AVAILABLE:
    print(
        "Video upload: python-multipart is not installed — amp runs, upload returns 503. "
        "Run: bash scripts/start-amp-ui.sh",
        file=sys.stderr,
    )

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
try:
    from guitar_amp_engine import AmpSession, list_devices_json, validate_params
    from amp_presets import apply_overrides, engine_params, get_preset, list_presets
except ImportError as error:
    print(
        "Missing guitar_amp_engine.py — run from the SamSoundsVibes repo root "
        f"(expected {REPO_ROOT / 'guitar_amp_engine.py'}).",
        file=sys.stderr,
    )
    raise SystemExit(1) from error

from amp_ui.video_take import (  # noqa: E402
    MAX_UPLOAD_BYTES,
    VideoTakeStore,
    estimate_clock_offset_ms,
    new_take_id,
    probe_duration_seconds,
    validate_take_id,
)

app = FastAPI(title="SamSounds Guitar Amp")
video_store = VideoTakeStore(VIDEO_TAKES)
session = AmpSession()
_controller_lock = threading.Lock()
_controller_proc = None
_controller_mode = None

PARAM_DEFAULTS = {
    "drive": 18.0,
    "delay_ms": 380.0,
    "feedback": 0.35,
    "mix": 0.30,
    "chorus_mix": 0.0,
    "phaser_mix": 0.0,
    "volume": 0.35,
    "wah_freq": 900.0,
    "wah_q": 5.0,
    "wah_mix": 0.0,
    "bass": 0.5,
    "mid": 0.5,
    "treble": 0.5,
    "presence": 0.5,
    "ir_mix": 0.0,
    "low_cut": 80.0,
    "high_cut": 8000.0,
    "octave_down": 0.0,
    "autowah": 0.0,
    "aw_sens": 0.6,
    "aw_range": 0.7,
    "aw_q": 5.0,
    "aw_mix": 0.8,
    "crowd_scratch": 0.0,
    "crowd_sustain": 0,
    "crowd_octave": 0,
    "volume_swell": 0.0,
    "noise_gate": 0.25,
    "harmonize_scale": "off",
    "harmonize_root": 4,
    "harmonize_mix": 0.0,
}


def _engine_kwargs(payload, fill_defaults=False):
    """Slider updates send the keys they mean to change. Start fills the rest."""
    params = {}
    for key, default in PARAM_DEFAULTS.items():
        raw = payload.get(key)
        if raw is None or raw == "":
            if fill_defaults:
                params[key] = default
            continue
        if key == "crowd_octave":
            # 2.0 from JSON is the integer octave 2.
            params[key] = int(round(float(raw)))
        elif key == "crowd_sustain":
            params[key] = 1 if float(raw) >= 0.5 else 0
        elif key == "harmonize_scale":
            params[key] = str(raw).strip().lower()
        elif key == "harmonize_root":
            params[key] = int(round(float(raw)))
        else:
            params[key] = float(raw)
    if fill_defaults or payload.get("ir") is not None:
        params["ir"] = str(payload.get("ir") or "")
    if fill_defaults or payload.get("preset") is not None:
        params["preset"] = str(payload.get("preset") or "")
    return params


@app.get("/api/devices")
def api_devices():
    try:
        return {"devices": list_devices_json()}
    except Exception as error:
        return JSONResponse(status_code=500, content={"error": str(error)})


GESTURE_MAP = [
    {"play": "E A D", "cue": "hello", "tab": "e|--0--5--10--|", "emoji": "👋", "emotion": "warm", "feel": "bright (major chord)"},
    {"play": "G B E", "cue": "thank you", "tab": "e|--3--7--12--|", "emoji": "🙏", "emotion": "grateful", "feel": "bright (major chord)"},
    {"play": "A C E", "cue": "I'm sad", "tab": "e|--5--8--12--|", "emoji": "🌧️", "emotion": "sad", "feel": "heavy (minor chord)"},
    {"play": "E G B", "cue": "I'm tired", "tab": "e|--0--3--7---|", "emoji": "😴", "emotion": "tired", "feel": "heavy (minor chord)"},
    {"play": "D F# A", "cue": "good morning", "tab": "D|--0--4--7---|", "emoji": "☀️", "emotion": "cheerful", "feel": "bright (major chord)"},
    {"play": "C E G", "cue": "let's go", "tab": "e|--8--12--15-|", "emoji": "🚀", "emotion": "excited", "feel": "bright (major chord)"},
    {"play": "G B D", "cue": "good job", "tab": "e|--3--7--10--|", "emoji": "👍", "emotion": "proud", "feel": "bright (major chord)"},
    {"play": "A C# E", "cue": "I love it", "tab": "e|--5--9--12--|", "emoji": "❤️", "emotion": "joyful", "feel": "bright (major chord)"},
    {"play": "E G# B", "cue": "we did it", "tab": "e|--0--4--7---|", "emoji": "🎉", "emotion": "triumphant", "feel": "bright (major chord)"},
    {"play": "D F A", "cue": "I don't understand", "tab": "D|--0--3--7---|", "emoji": "🤔", "emotion": "confused", "feel": "heavy (minor chord)"},
    {"play": "B D F#", "cue": "I'm frustrated", "tab": "e|--7--10--14-|", "emoji": "😤", "emotion": "frustrated", "feel": "heavy (minor chord)"},
    {"play": "Hold E2 ~1.5s", "cue": "help me", "tab": "E|--0--|", "emoji": "🆘", "emotion": "urgent", "feel": "calm (one held note)"},
    {"play": "Hold A2 ~1.5s", "cue": "please", "tab": "A|--0--|", "emoji": "🥺", "emotion": "asking", "feel": "calm (one held note)"},
    {"play": "Hold D3 ~1.5s", "cue": "say that again", "tab": "D|--0--|", "emoji": "🔁", "emotion": "patient", "feel": "calm (one held note)"},
    {"play": "Hold G3 ~1.5s", "cue": "slow down", "tab": "G|--0--|", "emoji": "🐢", "emotion": "too fast", "feel": "calm (one held note)"},
    {"play": "Hold B3 ~1.5s", "cue": "take a break", "tab": "B|--0--|", "emoji": "🌙", "emotion": "resting", "feel": "calm (one held note)"},
    {"play": "Hold E4 ~1.5s", "cue": "I'm here", "tab": "e|--0--|", "emoji": "📍", "emotion": "present", "feel": "calm (one held note)"},
    {"play": "E picked 3 times", "cue": "yes", "tab": "e|--0--0--0--|", "emoji": "✅", "emotion": "glad", "feel": "plain (same note three times)"},
    {"play": "B picked 3 times", "cue": "no", "tab": "B|--0--0--0--|", "emoji": "✋", "emotion": "firm", "feel": "plain (same note three times)"},
]

_CUE_BY_TEXT = {}
for _row in GESTURE_MAP:
    _CUE_BY_TEXT.setdefault(_row["cue"], _row)


def _cue_enrichment(text):
    row = _CUE_BY_TEXT.get(text)
    if row is None:
        return {"emoji": "🎸", "emotion": "listening", "feel": ""}
    return {"emoji": row["emoji"], "emotion": row["emotion"], "feel": row["feel"]}


def _guitar_controller_home() -> Path:
    raw = os.environ.get("GUITAR_CONTROLLER_HOME", "").strip()
    if raw:
        return Path(os.path.expanduser(raw))
    return Path.home() / "guitar_controller"


_share_lock = threading.Lock()
_share_state = {
    "webhook": "",
    "last_sent": None,
    "last_error": None,
    "seen_key": None,
}


def _share_public():
    with _share_lock:
        return {
            "webhook": _share_state["webhook"],
            "last_sent": _share_state["last_sent"],
            "last_error": _share_state["last_error"],
        }


def _forward_newest_cue(payload):
    """POST the newest cue when it changed since the last poll. Never raises."""
    cues = payload.get("cues") or []
    if not cues:
        return payload
    newest = cues[-1]
    text = newest.get("text") or ""
    stamp = newest.get("time") or ""
    key = (stamp, text)
    with _share_lock:
        webhook = _share_state["webhook"]
        changed = key != _share_state["seen_key"]
        if changed:
            _share_state["seen_key"] = key
    if not changed or not webhook:
        return payload
    enrichment = _cue_enrichment(text)
    emoji = newest.get("emoji") or enrichment["emoji"]
    emotion = newest.get("emotion") or enrichment["emotion"]
    body = json.dumps(
        {
            "text": text,
            "time": stamp,
            "source": "guitar",
            "emoji": emoji,
            "emotion": emotion,
            "message": f"{text} {emoji}",
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        webhook,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            response.read(512)
    except Exception as error:
        message = str(error) or error.__class__.__name__
        with _share_lock:
            _share_state["last_error"] = message
        payload["webhook_error"] = message
        return payload
    with _share_lock:
        _share_state["last_sent"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        _share_state["last_error"] = None
    return payload


def _gesture_payload():
    """Read the controller's cue log. Never creates the directory and never raises."""
    home = _guitar_controller_home()
    payload = {"listening": False, "home": str(home), "cues": [], "map": GESTURE_MAP}
    try:
        if not home.is_dir():
            return payload
        # LISTENING is independent of the cue log: a controller that has
        # started but not yet logged a cue must still report listening.
        payload["listening"] = bool((home / "LISTENING").exists())
        log_path = home / "commands.log"
        if not log_path.is_file():
            return payload
        raw = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return payload
    cues = []
    for line in raw.splitlines():
        if "\t" not in line:
            continue
        stamp, text = line.split("\t", 1)
        stamp = stamp.strip()
        text = text.strip()
        if not stamp or not text:
            continue
        cues.append({"time": stamp, "text": text, **_cue_enrichment(text)})
    payload["cues"] = cues[-12:]
    return payload


@app.get("/api/gestures")
def api_gestures():
    try:
        payload = _gesture_payload()
    except Exception:
        payload = {"listening": False, "home": "", "cues": [], "map": GESTURE_MAP}
    return _forward_newest_cue(payload)


@app.get("/api/share")
def api_share_get():
    return _share_public()


@app.post("/api/share")
async def api_share_set(payload: dict):
    if not isinstance(payload, dict) or "webhook" not in payload:
        return JSONResponse(status_code=400, content={"error": "webhook is required"})
    webhook = str(payload.get("webhook") if payload.get("webhook") is not None else "").strip()
    if webhook and not (webhook.startswith("https://") or webhook.startswith("http://")):
        return JSONResponse(status_code=400, content={"error": "webhook must be an http(s) URL"})
    with _share_lock:
        _share_state["webhook"] = webhook
        if not webhook:
            _share_state["last_error"] = None
    return _share_public()


def _riff_control_script():
    """First existing riff_control.py. A missing script is not an error."""
    candidates = []
    override = os.environ.get("RIFF_CONTROL", "").strip()
    if override:
        candidates.append(Path(os.path.expanduser(override)))
    candidates.append(Path.home() / "guitar_controller" / "riff_control.py")
    candidates.append(Path.home() / "neural_guitar_controller" / "riff_control.py")
    candidates.append(Path("/home/sandcastle/guitar_controller/riff_control.py"))
    candidates.append(REPO_ROOT.parent / "neural_guitar_controller" / "riff_control.py")
    for path in candidates:
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


def _controller_running():
    proc = _controller_proc
    return proc is not None and proc.poll() is None


def _controller_fields():
    global _controller_mode
    with _controller_lock:
        if _controller_running():
            return {
                "controller": "running",
                "controller_pid": _controller_proc.pid,
                "controller_mode": _controller_mode or "log",
            }
        _controller_mode = None
        if _riff_control_script() is None:
            return {"controller": "missing", "controller_mode": None}
        return {"controller": "stopped", "controller_mode": None}


def _with_controller(payload):
    data = dict(payload)
    data.update(_controller_fields())
    return data


def _spawn_controller(type_at_cursor=False):
    """Start riff_control.py once. The amp has already started; this must not raise."""
    global _controller_mode, _controller_proc
    try:
        with _controller_lock:
            if _controller_running():
                return
            script = _riff_control_script()
            if script is None:
                return
            home = Path.home() / "guitar_controller"
            home.mkdir(parents=True, exist_ok=True)
            log = open(home / "riff_control.out", "a", encoding="utf-8")
            env = os.environ.copy()
            env["GUITAR_CONTROLLER_HOME"] = str(home)
            argv = [sys.executable or "python3", str(script)]
            if type_at_cursor:
                argv.append("--type")
            popen_kwargs = {
                "cwd": str(script.parent),
                "stdout": log,
                "stderr": subprocess.STDOUT,
                "env": env,
            }
            if os.name == "nt":
                popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            else:
                popen_kwargs["start_new_session"] = True
            _controller_proc = subprocess.Popen(argv, **popen_kwargs)
            _controller_mode = "type" if type_at_cursor else "log"
            log.close()
    except OSError:
        return


def _stop_controller():
    """Terminate the child this server spawned, then force-kill if it is still alive."""
    global _controller_mode, _controller_proc
    with _controller_lock:
        proc = _controller_proc
        if proc is None or proc.poll() is not None:
            _controller_proc = None
            _controller_mode = None
            return
        if os.name == "nt":
            try:
                proc.terminate()
            except OSError:
                pass
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
        else:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError, OSError):
                pass
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    pass
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
        _controller_proc = None
        _controller_mode = None


atexit.register(_stop_controller)


@app.on_event("shutdown")
def _shutdown_controller():
    _stop_controller()


@app.get("/api/status")
def api_status():
    return _with_controller(session.status())


@app.post("/api/start")
async def api_start(payload: dict):
    if session.running:
        return JSONResponse(status_code=409, content={"error": "Amp is already running."})
    def _optional_str(key):
        value = payload.get(key)
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    requested_block = int(payload.get("blocksize") or 256)
    config = {
        "device": _optional_str("device"),
        "input_device": _optional_str("input_device"),
        "output_device": _optional_str("output_device"),
        "pw_sink": _optional_str("pw_sink"),
        "music_source": _optional_str("music_source"),
        "rate": int(payload.get("rate") or 48000),
        "blocksize": requested_block if requested_block in (256, 512) else 256,
        "drive": float(payload.get("drive") if payload.get("drive") is not None else 18.0),
        "delay_ms": float(payload.get("delay_ms") if payload.get("delay_ms") is not None else 380.0),
        "feedback": float(payload.get("feedback") if payload.get("feedback") is not None else 0.35),
        "mix": float(payload.get("mix") if payload.get("mix") is not None else 0.30),
        "volume": float(payload.get("volume") if payload.get("volume") is not None else 0.35),
    }
    config.update(_engine_kwargs(payload, fill_defaults=True))
    try:
        validate_params(
            config["feedback"],
            config["mix"],
            config["volume"],
            wah_mix=config["wah_mix"],
            wah_q=config["wah_q"],
            wah_freq=config["wah_freq"],
            bass=config["bass"],
            mid=config["mid"],
            treble=config["treble"],
            presence=config["presence"],
            ir_mix=config["ir_mix"],
            low_cut=config["low_cut"],
            high_cut=config["high_cut"],
            octave_down=config["octave_down"],
            autowah=config["autowah"],
            aw_sens=config["aw_sens"],
            aw_range=config["aw_range"],
            aw_q=config["aw_q"],
            aw_mix=config["aw_mix"],
            crowd_scratch=config["crowd_scratch"],
            crowd_octave=config["crowd_octave"],
            crowd_sustain=config["crowd_sustain"],
            volume_swell=config.get("volume_swell", 0.0),
            noise_gate=config.get("noise_gate", 0.25),
            harmonize_scale=config.get("harmonize_scale", "off"),
            harmonize_root=config.get("harmonize_root", 4),
            harmonize_mix=config.get("harmonize_mix", 0.0),
        )
        session.start(config)
    except (ValueError, RuntimeError) as error:
        return JSONResponse(status_code=400, content={"error": str(error)})
    raw_type = payload.get("type_at_cursor", payload.get("riff_type"))
    if isinstance(raw_type, str):
        type_at_cursor = raw_type.strip().lower() in ("1", "true", "yes", "on")
    else:
        type_at_cursor = bool(raw_type)
    _spawn_controller(type_at_cursor=type_at_cursor)
    return _with_controller(session.status())


@app.post("/api/stop")
def api_stop():
    session.stop()
    _stop_controller()
    return _with_controller(session.status())


@app.post("/api/params")
async def api_params(payload: dict):
    if not session.running:
        return JSONResponse(status_code=409, content={"error": "Amp is not running."})
    try:
        session.apply_params(**_engine_kwargs(payload))
    except (ValueError, RuntimeError) as error:
        return JSONResponse(status_code=400, content={"error": str(error)})
    return _with_controller(session.status())


@app.websocket("/ws")
async def ws_control(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_json({"error": "Expected JSON."})
                continue
            kind = message.get("type")
            if kind == "ping":
                await websocket.send_json({"type": "status", **_with_controller(session.status())})
                continue
            if kind == "video_ping":
                t_client = float(message.get("client_ms") or 0.0)
                await websocket.send_json(
                    {
                        "type": "video_pong",
                        "server_ms": time.time() * 1000.0,
                        "client_ms": t_client,
                    }
                )
                continue
            if kind == "params":
                if session.running:
                    try:
                        session.apply_params(**_engine_kwargs(message))
                    except (ValueError, RuntimeError) as error:
                        await websocket.send_json({"type": "error", "error": str(error)})
                        continue
                await websocket.send_json({"type": "status", **_with_controller(session.status())})
                continue
            await websocket.send_json({"error": f"Unknown type: {kind}"})
    except WebSocketDisconnect:
        return


@app.get("/api/presets")
def api_presets():
    try:
        return list_presets()
    except Exception as error:
        return JSONResponse(status_code=500, content={"error": str(error)})


@app.post("/api/preset")
async def api_preset(payload: dict):
    try:
        preset = get_preset(slot=payload.get("slot"), name=payload.get("name"))
    except KeyError as error:
        return JSONResponse(status_code=404, content={"error": str(error)})
    except (TypeError, ValueError) as error:
        return JSONResponse(status_code=400, content={"error": str(error)})
    try:
        params = apply_overrides(engine_params(preset), payload.get("overrides"), payload.get("ir"))
    except (TypeError, ValueError) as error:
        return JSONResponse(status_code=400, content={"error": str(error)})
    if session.running:
        try:
            session.apply_params(**params)
        except (ValueError, RuntimeError) as error:
            return JSONResponse(status_code=400, content={"error": str(error)})
    view = {
        "slot": preset["slot"],
        "name": preset["name"],
        "amp": preset.get("amp") or "",
        "cab": preset.get("cab") or "",
        "chain": preset.get("chain") or "",
        "ir": params.get("ir") or "",
    }
    return {"preset": view, "params": params, **_with_controller(session.status())}


def _clean_part_id(part_id):
    cleaned = re.sub(r"[^a-z0-9_-]", "", str(part_id or "").strip().lower())
    return cleaned if cleaned in VALID_TAKE_PARTS else "rhythm"


def _wav_duration(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            return round(float(frames) / float(rate), 2) if rate else 0.0
    except Exception:
        return 0.0


def _take_meta(part: str) -> dict:
    path = RECORDINGS / f"{part}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        return {}


_PENDING_TAKE_META = {}


def _clean_take_meta(part: str, payload: dict) -> dict:
    meta = {"part": part}
    for key, cast, low, high in (
        ("start_bar", int, 0, 64),
        ("end_bar", int, 1, 64),
        ("bpm", float, 30.0, 300.0),
        ("count_in_beats", int, 0, 16),
        ("latency_ms", float, 0.0, 1000.0),
    ):
        try:
            value = cast(payload.get(key))
        except (TypeError, ValueError):
            continue
        meta[key] = min(high, max(low, value))
    return meta


def _save_take_meta(part: str, payload: dict):
    """Which bars / tempo / count-in a take covers, so the browser can line it up with the drums."""
    meta = _clean_take_meta(part, payload)
    (RECORDINGS / f"{part}.json").write_text(json.dumps(meta), encoding="utf-8")


def _drop_take_files(part: str, keep_meta=False):
    for ext in (".wav", ".webm", ".ogg") + (() if keep_meta else (".json",)):
        target = RECORDINGS / f"{part}{ext}"
        if target.exists():
            target.unlink()


def _list_takes():
    takes = {}
    for part in VALID_TAKE_PARTS:
        for ext in (".wav", ".webm", ".ogg"):
            candidate = RECORDINGS / f"{part}{ext}"
            if candidate.is_file() and candidate.stat().st_size > 44:
                mtime = int(candidate.stat().st_mtime * 1000)
                takes[part] = {
                    "part": part,
                    "url": f"api/takes/{part}{ext}?t={mtime}",
                    "duration": _wav_duration(candidate) if ext == ".wav" else 0.0,
                    "size": candidate.stat().st_size,
                    "updated_ms": mtime,
                    "meta": _take_meta(part),
                }
                break
    return takes


@app.post("/api/video/ping")
def api_video_ping(payload: dict):
    t_client = float(payload.get("client_ms") or 0.0)
    return {"server_ms": time.time() * 1000.0, "client_ms": t_client}


@app.post("/api/video/sync")
def api_video_sync(payload: dict):
    samples = payload.get("samples") or []
    if not isinstance(samples, list):
        return JSONResponse(status_code=400, content={"error": "samples must be a list"})
    offset_ms, rtt_ms = estimate_clock_offset_ms(samples)
    return {"offset_ms": round(offset_ms, 3), "rtt_ms": round(rtt_ms, 3)}


def _video_take_view(take_id: str) -> dict:
    meta = video_store.load_meta(take_id)
    if not meta:
        return {}
    mp4 = video_store.take_dir(take_id) / "take.mp4"
    out = dict(meta)
    out["take_id"] = take_id
    out["ready"] = mp4.is_file()
    if mp4.is_file():
        out["mp4_url"] = f"/api/video/{take_id}/take.mp4"
        out["duration_s"] = probe_duration_seconds(mp4)
    return out


@app.post("/api/video/start")
async def api_video_start(payload: dict):
    if not session.running:
        return JSONResponse(status_code=409, content={"error": "Start the amp first, then arm a video take."})
    source = str(payload.get("source") or "browser").strip().lower()
    if source not in ("browser", "external"):
        source = "browser"
    take_id = new_take_id()
    audio_start_ms = time.time() * 1000.0
    clock_offset_ms = float(payload.get("clock_offset_ms") or 0.0)
    amp_capturing = session.start_video_take_audio()
    meta = {
        "take_id": take_id,
        "source": source,
        "audio_start_server_ms": audio_start_ms,
        "clock_offset_ms": clock_offset_ms,
        "nudge_ms": 0.0,
        "video_start_server_ms": audio_start_ms,
        "muxed": False,
    }
    video_store.save_meta(take_id, meta)
    return {
        "ok": True,
        "take_id": take_id,
        "audio_start_server_ms": audio_start_ms,
        "amp_capturing": amp_capturing,
    }


@app.post("/api/video/{take_id}/stop")
async def api_video_stop(take_id: str, payload: dict = None):
    payload = payload or {}
    try:
        take_id = validate_take_id(take_id)
    except ValueError as error:
        return JSONResponse(status_code=400, content={"error": str(error)})
    meta = video_store.load_meta(take_id)
    if not meta:
        return JSONResponse(status_code=404, content={"error": "Take not found"})
    wav_bytes, duration = session.stop_video_take_audio()
    directory = video_store.take_dir(take_id)
    directory.mkdir(parents=True, exist_ok=True)
    if wav_bytes:
        (directory / "audio_raw.wav").write_bytes(wav_bytes)
        meta["audio_duration_s"] = duration
    if payload.get("client_video_start_ms") is not None:
        offset = float(meta.get("clock_offset_ms") or 0.0)
        client_ms = float(payload.get("client_video_start_ms"))
        meta["video_start_server_ms"] = client_ms + offset
    meta["audio_stop_ms"] = time.time() * 1000.0
    video_store.save_meta(take_id, meta)
    return {"ok": True, "take": _video_take_view(take_id), "audio_duration_s": duration}


async def _process_video_upload(take_id: str, file, client_video_start_ms):
    try:
        take_id = validate_take_id(take_id)
    except ValueError as error:
        return JSONResponse(status_code=400, content={"error": str(error)})
    meta = video_store.load_meta(take_id)
    if not meta:
        return JSONResponse(status_code=404, content={"error": "Take not found"})
    ext = Path(file.filename or "video.webm").suffix.lower()
    if ext not in (".webm", ".mp4", ".mov", ".mkv"):
        ext = ".webm"
    directory = video_store.take_dir(take_id)
    target = directory / f"video{ext}"
    written = 0
    try:
        with target.open("wb") as handle:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_UPLOAD_BYTES:
                    handle.close()
                    target.unlink(missing_ok=True)
                    return JSONResponse(status_code=413, content={"error": "Video file too large"})
                handle.write(chunk)
    except OSError as error:
        return JSONResponse(status_code=500, content={"error": f"Could not save upload: {error}"})
    if client_video_start_ms is not None:
        offset = float(meta.get("clock_offset_ms") or 0.0)
        meta["video_start_server_ms"] = float(client_video_start_ms) + offset
    meta["video_upload_bytes"] = written
    video_store.save_meta(take_id, meta)
    raw_audio = directory / "audio_raw.wav"
    if not raw_audio.is_file():
        wav_bytes, duration = session.stop_video_take_audio()
        if wav_bytes:
            raw_audio.write_bytes(wav_bytes)
            meta["audio_duration_s"] = duration
            video_store.save_meta(take_id, meta)
    try:
        video_store.mux_take(take_id)
    except Exception as error:
        return JSONResponse(status_code=500, content={"error": f"Mux failed: {error}"})
    return {"ok": True, "take": _video_take_view(take_id)}


if MULTIPART_AVAILABLE:
    from fastapi import File, Form, UploadFile

    @app.post("/api/video/{take_id}/upload")
    async def api_video_upload(
        take_id: str,
        file: UploadFile = File(...),
        client_video_start_ms: float | None = Form(default=None),
    ):
        return await _process_video_upload(take_id, file, client_video_start_ms)
else:

    @app.post("/api/video/{take_id}/upload")
    async def api_video_upload_degraded(take_id: str):
        return JSONResponse(
            status_code=503,
            content={
                "error": "Video upload needs python-multipart. Re-run: bash scripts/start-amp-ui.sh",
                "video_upload_degraded": True,
            },
        )


@app.get("/api/video/{take_id}")
def api_video_status(take_id: str):
    try:
        take_id = validate_take_id(take_id)
    except ValueError as error:
        return JSONResponse(status_code=400, content={"error": str(error)})
    view = _video_take_view(take_id)
    if not view:
        return JSONResponse(status_code=404, content={"error": "Take not found"})
    return view


@app.post("/api/video/{take_id}/nudge")
async def api_video_nudge(take_id: str, payload: dict):
    try:
        take_id = validate_take_id(take_id)
    except ValueError as error:
        return JSONResponse(status_code=400, content={"error": str(error)})
    meta = video_store.load_meta(take_id)
    if not meta:
        return JSONResponse(status_code=404, content={"error": "Take not found"})
    step = float(payload.get("shift_ms") or 0.0)
    meta["nudge_ms"] = float(meta.get("nudge_ms") or 0.0) + step
    video_store.save_meta(take_id, meta)
    try:
        video_store.mux_take(take_id)
    except Exception as error:
        return JSONResponse(status_code=500, content={"error": f"Remux failed: {error}"})
    return {"ok": True, "take": _video_take_view(take_id), "nudge_ms": meta["nudge_ms"]}


@app.post("/api/video/{take_id}/remux")
async def api_video_remux(take_id: str, payload: dict = None):
    payload = payload or {}
    try:
        take_id = validate_take_id(take_id)
    except ValueError as error:
        return JSONResponse(status_code=400, content={"error": str(error)})
    meta = video_store.load_meta(take_id)
    if not meta:
        return JSONResponse(status_code=404, content={"error": "Take not found"})
    if payload.get("shift_ms") is not None:
        meta["nudge_ms"] = float(payload.get("shift_ms"))
        video_store.save_meta(take_id, meta)
    try:
        video_store.mux_take(take_id)
    except Exception as error:
        return JSONResponse(status_code=500, content={"error": f"Remux failed: {error}"})
    return {"ok": True, "take": _video_take_view(take_id), "nudge_ms": meta.get("nudge_ms", 0.0)}


@app.delete("/api/video/{take_id}")
def api_video_delete(take_id: str):
    try:
        take_id = validate_take_id(take_id)
    except ValueError as error:
        return JSONResponse(status_code=400, content={"error": str(error)})
    video_store.drop_take(take_id)
    return {"ok": True}


@app.get("/api/video/{take_id}/take.mp4")
def api_video_file(take_id: str):
    try:
        take_id = validate_take_id(take_id)
    except ValueError as error:
        return JSONResponse(status_code=400, content={"error": str(error)})
    target = video_store.take_dir(take_id) / "take.mp4"
    if not target.is_file():
        return JSONResponse(status_code=404, content={"error": "MP4 not ready"})
    return FileResponse(
        target,
        media_type="video/mp4",
        filename=f"video-take-{take_id}.mp4",
        headers={"Accept-Ranges": "bytes", "Cache-Control": "no-store"},
    )


@app.get("/api/takes")
def api_takes():
    return {"takes": _list_takes(), "recording": session.status().get("recording")}


@app.post("/api/takes/start")
async def api_takes_start(payload: dict):
    part = _clean_part_id(payload.get("part"))
    amp_started = session.start_take(part)
    if amp_started:
        # Written only once the take is actually saved, so a failed re-record keeps the old take's timing.
        _PENDING_TAKE_META[part] = dict(payload)
    return {
        "ok": True,
        "part": part,
        "amp_capturing": amp_started,
        "takes": _list_takes(),
    }


@app.post("/api/takes/stop")
async def api_takes_stop(payload: dict = None):
    payload = payload or {}
    wav_bytes, duration, amp_part = session.stop_take()
    part = _clean_part_id(payload.get("part") or amp_part)
    saved_from_amp = False
    if wav_bytes and duration >= 0.15:
        for ext in (".webm", ".ogg"):
            old = RECORDINGS / f"{part}{ext}"
            if old.exists():
                old.unlink()
        target = RECORDINGS / f"{part}.wav"
        target.write_bytes(wav_bytes)
        _save_take_meta(part, _PENDING_TAKE_META.pop(part, {}))
        saved_from_amp = True
    return {
        "ok": True,
        "part": part,
        "saved_from_amp": saved_from_amp,
        "duration": duration,
        "takes": _list_takes(),
    }


@app.post("/api/takes/upload")
async def api_takes_upload(payload: dict):
    part = _clean_part_id(payload.get("part"))
    raw_b64 = str(payload.get("audio_base64") or "").strip()
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    if not raw_b64:
        return JSONResponse(status_code=400, content={"error": "Missing audio_base64"})
    if len(raw_b64) > 120 * 1024 * 1024:
        return JSONResponse(status_code=413, content={"error": "Take too large"})
    ext = str(payload.get("ext") or ".wav").lower()
    if ext not in (".wav", ".webm", ".ogg"):
        ext = ".wav"
    try:
        audio_bytes = base64.b64decode(raw_b64)
    except Exception as error:
        return JSONResponse(status_code=400, content={"error": f"Invalid base64: {error}"})
    _drop_take_files(part, keep_meta=False)
    target = RECORDINGS / f"{part}{ext}"
    target.write_bytes(audio_bytes)
    if isinstance(payload.get("meta"), dict):
        _save_take_meta(part, payload["meta"])
    return {"ok": True, "part": part, "takes": _list_takes()}


@app.delete("/api/takes/{part_id}")
def api_takes_delete(part_id: str):
    part = _clean_part_id(part_id)
    _drop_take_files(part)
    return {"ok": True, "part": part, "takes": _list_takes()}


@app.get("/api/takes/{filename}")
def api_takes_file(filename: str):
    match = re.match(r"^([a-z0-9_-]+)\.(wav|webm|ogg)$", filename.strip().lower())
    if not match:
        return JSONResponse(status_code=404, content={"error": "Invalid take filename"})
    part = _clean_part_id(match.group(1))
    ext = "." + match.group(2)
    target = RECORDINGS / f"{part}{ext}"
    if not target.is_file():
        return JSONResponse(status_code=404, content={"error": "Take not found"})
    media = "audio/wav" if ext == ".wav" else ("audio/webm" if ext == ".webm" else "audio/ogg")
    return FileResponse(target, media_type=media, headers={"Cache-Control": "no-store"})


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


def _crowd_redirect_target(request: Request, *, fragment: str = "") -> str:
    query = request.url.query
    path = "/crowd"
    if query:
        path = f"{path}?{query}"
    if fragment:
        path = f"{path}{fragment}"
    return path


@app.get("/c")
def crowd_short(request: Request):
    return RedirectResponse(url=_crowd_redirect_target(request), status_code=307)


@app.get("/v")
def crowd_video_short(request: Request):
    return RedirectResponse(url=_crowd_redirect_target(request, fragment="#video-take"), status_code=307)


@app.get("/crowd")
def crowd_fx():
    return FileResponse(
        STATIC / "crowd" / "index.html",
        headers={"Cache-Control": "no-cache, must-revalidate", "Pragma": "no-cache"},
    )


@app.get("/music")
def music_landing():
    return FileResponse(SITE / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/download")
def download_page():
    return FileResponse(SITE / "download.html", headers={"Cache-Control": "no-cache"})


@app.get("/music/guitar-controller")
def guitar_controller_page():
    return FileResponse(SITE / "guitar-controller.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")
if SITE.is_dir():
    app.mount("/site", StaticFiles(directory=SITE), name="site")


def main():
    import argparse

    parser = argparse.ArgumentParser(description="SamSounds guitar amp browser UI")
    parser.add_argument("--host", default=_env_host(), help="Bind address (default 127.0.0.1 or AMP_UI_HOST)")
    parser.add_argument("--port", type=int, default=_env_port(), help="Port (default 8790 or AMP_UI_PORT)")
    args = parser.parse_args()
    url_host = "127.0.0.1" if args.host in ("127.0.0.1", "::") else args.host
    print(f"Guitar Amp UI → http://{url_host}:{args.port}/")
    print(f"Repo root: {REPO_ROOT}")
    print("Leave this terminal open. Use Ctrl+C to stop.")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()