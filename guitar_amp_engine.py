#!/usr/bin/env python3
"""Guitar amp DSP and audio I/O. Used by the CLI and the browser UI server."""

try:
    import fcntl
except ImportError:
    fcntl = None
import gc
import io
import os
import queue
import subprocess
import sys
import threading
import time
import wave

import numpy as np
import sounddevice as sd

_LASER_NUMBA_DISABLED = os.environ.get("SAMS_NO_NUMBA", "").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
_LASER_HOLD_FAST = None

SCALES = {
    "major_pentatonic": [0, 2, 4, 7, 9],
    "minor_pentatonic": [0, 3, 5, 7, 10],
    "major": [0, 2, 4, 5, 7, 9, 11],
    "minor": [0, 2, 3, 5, 7, 8, 10],
}
HARMONIZE_SCALES = frozenset((*SCALES.keys(), "off"))


def refresh_portaudio():
    """Re-scan PortAudio devices (USB replug / PipeWire grabbing hw after reboot)."""
    if getattr(sd, "_mock_skip_refresh", False):
        return
    qd = getattr(sd, "query_devices", None)
    if qd is not None and type(qd).__name__ in ("Mock", "MagicMock"):
        return
    if not (hasattr(sd, "_terminate") and hasattr(sd, "_initialize")):
        return
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass


def list_devices():
    devices = sd.query_devices()
    apis = sd.query_hostapis()
    for index, device in enumerate(devices):
        api = apis[device["hostapi"]]["name"]
        print(
            f"[{index}] {device['name']} | API: {api} | in: {device['max_input_channels']} | out: {device['max_output_channels']}"
        )


def list_devices_json():
    refresh_portaudio()
    devices = sd.query_devices()
    apis = sd.query_hostapis()
    rows = []
    for index, device in enumerate(devices):
        api = apis[device["hostapi"]]["name"]
        rows.append(
            {
                "index": index,
                "name": device["name"],
                "api": api,
                "max_input_channels": device["max_input_channels"],
                "max_output_channels": device["max_output_channels"],
            }
        )
    return rows


def _is_windows():
    return sys.platform == "win32"


_WINDOWS_HOSTAPI_RANK = {
    "windows wasapi": 0,
    "windows wdm-ks": 1,
    "windows directsound": 2,
    "mme": 3,
}


def _windows_hostapi_rank(device, api_names):
    try:
        api_name = str(api_names[device["hostapi"]]["name"]).strip().lower()
    except (IndexError, KeyError, TypeError):
        return 4
    return _WINDOWS_HOSTAPI_RANK.get(api_name, 4)


def _is_alsa_device(device, api_names):
    return api_names[device["hostapi"]]["name"].lower() == "alsa"


def _channel_count(device, direction):
    return device["max_input_channels"] if direction == "input" else device["max_output_channels"]


# PortAudio defaults to device "high" latency when unset; Pulse/ALSA paths can
# land at 100–400 ms. Try explicit low latency first, then 21 ms, then host default.
_PORTAUDIO_LATENCY_ATTEMPTS = ("low", 0.021, None)


def _stream_latency_seconds(stream, direction="input"):
    """Read back negotiated stream latency (seconds), if PortAudio exposes it."""
    try:
        lat = stream.latency
        if isinstance(lat, (int, float)):
            return float(lat)
        if isinstance(lat, dict):
            return float(lat.get(direction, lat.get("low", 0.0)))
        if hasattr(lat, direction):
            return float(getattr(lat, direction))
        if direction == "input" and hasattr(lat, "input"):
            return float(lat.input)
        if direction == "output" and hasattr(lat, "output"):
            return float(lat.output)
    except Exception:
        pass
    return None


def _latency_attempt_kwargs(latency):
    if latency is None:
        return {}
    return {"latency": latency}


def _heavy_preset_score(config) -> int:
    """Heuristic for DSP cost — used to pick 512-sample blocks at 48 kHz."""
    score = 0
    if float(config.get("volume_swell") or 0.0) > 0.05:
        score += 1
    if int(config.get("crowd_sustain") or 0):
        score += 2
    if int(config.get("crowd_octave") or 0) >= 2:
        score += 1
    if float(config.get("chorus_mix") or 0.0) > 0.25:
        score += 1
    if float(config.get("phaser_mix") or 0.0) > 0.25:
        score += 1
    if float(config.get("harmonize_mix") or 0.0) > 0.1:
        score += 1
    return score


def _config_prefers_large_block(config) -> bool:
    return _heavy_preset_score(config) >= 3


def input_stream_channels(input_info):
    """PortAudio channel count for capture — never exceed max_input_channels.

    Scarlett Solo on Linux reports in:2 (ch1 mic / ch2 Inst); capture both when
    available so FastAmp can use indata[:, 1] for guitar. Some hosts only allow 1.
    """
    max_in = int(input_info.get("max_input_channels") or 0)
    if max_in < 1:
        raise RuntimeError(
            f"Device {input_info.get('name', '?')!r} reports no input channels."
        )
    return min(2, max_in)


def _is_invalid_channels_error(exc):
    return "invalid number of channels" in str(exc).lower()


def _is_device_unavailable_error(exc):
    msg = str(exc).lower()
    return "-9985" in msg or "device unavailable" in msg


def _input_channel_attempts(primary):
    primary = int(primary)
    if primary in (1, 2):
        alternate = 2 if primary == 1 else 1
        return [primary, alternate]
    return [primary]


def _try_open_portaudio_input(device, rate, blocksize, channels, callback):
    """Try opening an input stream; retry channel count and latency when needed."""
    last_error = None
    for ch in _input_channel_attempts(channels):
        for latency in _PORTAUDIO_LATENCY_ATTEMPTS:
            try:
                kwargs = {
                    "device": device,
                    "samplerate": rate,
                    "blocksize": blocksize,
                    "channels": ch,
                    "dtype": "float32",
                    "callback": callback,
                }
                kwargs.update(_latency_attempt_kwargs(latency))
                stream = sd.InputStream(**kwargs)
                return stream, ch, _stream_latency_seconds(stream, "input")
            except Exception as error:
                last_error = error
                if _is_invalid_channels_error(error) and ch != _input_channel_attempts(channels)[-1]:
                    break
                if latency != _PORTAUDIO_LATENCY_ATTEMPTS[-1]:
                    continue
    raise last_error if last_error else RuntimeError("Could not open audio input.")


def _pulse_fallback_input_error(exc):
    if isinstance(exc, sd.PortAudioError):
        return True
    if _is_device_unavailable_error(exc):
        return True
    msg = str(exc).lower()
    return "error opening inputstream" in msg or "error opening input stream" in msg


def _parse_pactl_list_sources_metadata(stdout):
    """Map Pulse source ``Name:`` values to a lowercase metadata blob for ranking."""
    by_name = {}
    current_name = None
    blobs = []
    for line in stdout.splitlines():
        stripped = line.strip()
        if stripped.startswith("Source #"):
            if current_name is not None:
                by_name[current_name] = " ".join(blobs)
            current_name = None
            blobs = []
            continue
        if stripped.startswith("Name:"):
            current_name = stripped.split(":", 1)[1].strip()
            blobs.append(current_name)
            continue
        if current_name is None:
            continue
        if stripped.startswith("Description:"):
            blobs.append(stripped.split(":", 1)[1].strip())
        elif "node.description" in stripped or "device.product.name" in stripped:
            blobs.append(stripped)
    if current_name is not None:
        by_name[current_name] = " ".join(blobs)
    return by_name


def _pactl_source_metadata_by_name():
    try:
        result = subprocess.run(
            ["pactl", "list", "sources"],
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if result.returncode != 0 or not (result.stdout or "").strip():
        return {}
    return _parse_pactl_list_sources_metadata(result.stdout)


def resolve_pulse_guitar_source(prefer_query=None):
    """Pick a Pulse/PipeWire capture source (never a monitor)."""
    if _is_windows():
        return None
    result = subprocess.run(
        ["pactl", "list", "short", "sources"],
        capture_output=True,
        text=True,
        check=False,
    )
    sources = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        name = parts[1]
        if name.endswith(".monitor") or ".monitor" in name:
            continue
        sources.append(name)
    if not sources:
        return None

    metadata = _pactl_source_metadata_by_name()

    prefer = (prefer_query or "").strip().lower()
    if prefer and prefer not in ("auto", "scarlett"):
        for name in sources:
            blob = f"{name} {metadata.get(name, '')}".lower()
            if prefer in name.lower() or prefer in blob:
                return name

    def rank(name):
        meta = metadata.get(name, "")
        combined = f"{name} {meta}".lower()
        lower = name.lower()
        score = 0
        if "solo" in combined and ("scarlett" in combined or "focusrite" in combined):
            score += 100
        elif "scarlett" in combined or "focusrite" in combined:
            score += 80
        elif _matches_usb_interface(name) or _matches_usb_interface(meta):
            score += 40
        if any(
            tok in combined
            for tok in ("inst", "input 2", "input_2", "aux1", "hi-z", "guitar")
        ):
            score += 60
        elif any(tok in combined for tok in ("direct", "analog-stereo", "pro-input")):
            score += 30
        if any(tok in combined for tok in ("input 1", "input_1")):
            score -= 40
        elif (
            "mic" in combined
            and ("scarlett" in combined or "focusrite" in combined)
            and "inst" not in combined
        ):
            score -= 40
        if any(
            tok in combined for tok in ("built-in", "builtin", "internal", "headset")
        ):
            score -= 80
        return score

    usb = [
        name
        for name in sources
        if _matches_usb_interface(name) or _matches_usb_interface(metadata.get(name, ""))
    ]
    pool = usb if usb else sources
    pool.sort(key=lambda name: (-rank(name), name))
    return pool[0] if pool else None


def _linux_pw_input_device_candidates():
    pulse = None
    pipewire = None
    for index, device in enumerate(sd.query_devices()):
        if int(device.get("max_input_channels") or 0) < 1:
            continue
        name = str(device.get("name", "")).strip().lower()
        if name == "pulse":
            pulse = (index, device)
        elif name == "pipewire":
            pipewire = (index, device)
    ordered = []
    if pulse is not None:
        ordered.append(pulse)
    if pipewire is not None:
        ordered.append(pipewire)
    return ordered


def _find_pulse_or_pipewire_input():
    """PortAudio device index for PulseAudio or PipeWire capture."""
    candidates = _linux_pw_input_device_candidates()
    return candidates[0][0] if candidates else None


def _open_linux_input_stream(input_device, input_channels, rate, blocksize, callback, input_query=None):
    """Open ALSA capture; fall back to Pulse/PipeWire when the hw device is busy."""
    input_info = sd.query_devices(input_device)
    alsa_error = None
    try:
        stream, ch, lat_s = _try_open_portaudio_input(
            input_device, rate, blocksize, input_channels, callback
        )
        label = f"{input_info['name']} ({ch} ch)"
        return stream, label, lat_s
    except Exception as error:
        if not _pulse_fallback_input_error(error):
            raise
        alsa_error = error

    pw_src = resolve_pulse_guitar_source(input_query)
    candidates = _linux_pw_input_device_candidates()
    if not candidates:
        raise alsa_error

    last_error = alsa_error
    if pw_src:
        print(f"Pulse/PipeWire source: {pw_src}")
        os.environ["PULSE_SOURCE"] = pw_src

    for dev_index, dev_info in candidates:
        max_ch = min(2, int(dev_info.get("max_input_channels") or 1))
        ch_attempts = [max_ch]
        if max_ch == 2:
            ch_attempts.append(1)
        for ch in ch_attempts:
            for latency in _PORTAUDIO_LATENCY_ATTEMPTS:
                try:
                    kwargs = {
                        "device": dev_index,
                        "samplerate": rate,
                        "blocksize": blocksize,
                        "channels": ch,
                        "dtype": "float32",
                        "callback": callback,
                    }
                    kwargs.update(_latency_attempt_kwargs(latency))
                    stream = sd.InputStream(**kwargs)
                    label = f"PipeWire/Pulse: {pw_src or dev_info['name']} ({ch} ch)"
                    return stream, label, _stream_latency_seconds(stream, "input")
                except Exception as error:
                    last_error = error
                    if _is_invalid_channels_error(error) and ch != ch_attempts[-1]:
                        break
                    if latency != _PORTAUDIO_LATENCY_ATTEMPTS[-1]:
                        continue
    raise last_error


def _try_open_portaudio_output(device, rate, blocksize, channels):
    """Open a blocking output stream with the same latency negotiation order as input."""
    attempts = [(channels, lat) for lat in _PORTAUDIO_LATENCY_ATTEMPTS]
    if channels == 2:
        attempts.extend((1, lat) for lat in _PORTAUDIO_LATENCY_ATTEMPTS)
    elif channels == 1:
        attempts.extend((2, lat) for lat in _PORTAUDIO_LATENCY_ATTEMPTS)
    last_error = None
    for ch, lat in attempts:
        try:
            kwargs = {
                "device": device,
                "samplerate": rate,
                "blocksize": blocksize,
                "channels": ch,
                "dtype": "float32",
            }
            kwargs.update(_latency_attempt_kwargs(lat))
            stream = sd.OutputStream(**kwargs)
            if ch != channels or lat != _PORTAUDIO_LATENCY_ATTEMPTS[0]:
                print(
                    f"OutputStream fallback: device={device} channels={ch} latency={lat}",
                    file=sys.stderr,
                    flush=True,
                )
            return stream, ch, _stream_latency_seconds(stream, "output")
        except Exception as error:
            last_error = error
    raise last_error if last_error else RuntimeError("Could not open audio output.")


def _open_windows_input_stream(input_device, input_channels, rate, blocksize, callback):
    input_info = sd.query_devices(input_device)
    stream, ch, lat_s = _try_open_portaudio_input(
        input_device, rate, blocksize, input_channels, callback
    )
    return stream, f"{input_info['name']} ({ch} ch)", lat_s


def choose_device(query, channels, direction):
    api_names = sd.query_hostapis()
    if _is_windows():
        candidates = []
        for index, device in enumerate(sd.query_devices()):
            count = _channel_count(device, direction)
            if query.lower() in device["name"].lower() and count >= channels:
                candidates.append((_windows_hostapi_rank(device, api_names), index))
        if not candidates:
            raise RuntimeError(f"No Windows {direction} device matching '{query}'. Use --list-devices.")
        candidates.sort()
        return candidates[0][1]

    candidates = []
    for index, device in enumerate(sd.query_devices()):
        count = _channel_count(device, direction)
        if query.lower() in device["name"].lower() and count >= channels and _is_alsa_device(device, api_names):
            candidates.append(index)
    if not candidates:
        raise RuntimeError(f"No ALSA {direction} device matching '{query}'. Use --list-devices.")
    return candidates[0]


# The tested interface is the Scarlett Solo; other names are best-effort.
_USB_INTERFACE_TOKENS = (
    "focusrite",
    "behringer",
    "motu",
    "presonus",
    "pre sonus",
    "solid state logic",
    "audient",
    "universal audio",
    "roland",
    "yamaha",
    "ik multimedia",
    "arturia",
    "native instruments",
    "m-audio",
    "line 6",
    "line6",
    "umc",
    "scarlett",
    "clarett",
    "volt",
)


def _matches_usb_interface(name):
    lower = name.lower()
    return any(token in lower for token in _USB_INTERFACE_TOKENS)


def _first_class_compliant_usb(direction, min_channels, api_names):
    """First audio input whose name looks like a common class-compliant USB interface.

    One index only. Callers open a single input stream with that index.
    """
    if _is_windows():
        candidates = []
        for index, device in enumerate(sd.query_devices()):
            if _channel_count(device, direction) < min_channels:
                continue
            lower = device["name"].lower()
            if "monitor" in lower:
                continue
            if _matches_usb_interface(lower):
                candidates.append((_windows_hostapi_rank(device, api_names), index))
        if candidates:
            candidates.sort()
            return candidates[0][1]
        return None

    for index, device in enumerate(sd.query_devices()):
        if not _is_alsa_device(device, api_names):
            continue
        if _channel_count(device, direction) < min_channels:
            continue
        lower = device["name"].lower()
        if "monitor" in lower:
            continue
        if "usb" not in lower and "(hw:" not in lower:
            continue
        if _matches_usb_interface(lower):
            return index
    return None


def auto_select_scarlett(direction, min_channels=1, prefer_substrings=None):
    """Pick a Focusrite Scarlett device (Solo preferred, then any Scarlett with 2+ channels).

    If no Scarlett is present, use the first matching class-compliant USB interface.
    """
    api_names = sd.query_hostapis()
    prefer = [s.lower() for s in (prefer_substrings or []) if s]
    if _is_windows():
        candidates = []
        for index, device in enumerate(sd.query_devices()):
            name = device["name"]
            lower = name.lower()
            if "monitor" in lower:
                continue
            if "scarlett" not in lower and "focusrite" not in lower:
                continue
            count = _channel_count(device, direction)
            if count < min_channels:
                continue
            prefer_boost = sum(1 for token in prefer if token in lower)
            is_solo = 0 if "solo" in lower else 1
            candidates.append((_windows_hostapi_rank(device, api_names), -prefer_boost, is_solo, -count, index))
        if candidates:
            candidates.sort()
            return candidates[0][4]
        fallback = _first_class_compliant_usb(direction, min_channels, api_names)
        if fallback is not None:
            return fallback
        raise RuntimeError(
            "No Focusrite Scarlett Windows device found, and no class-compliant USB interface "
            "matched a known name (Focusrite, Behringer, MOTU, PreSonus, SSL, Audient, "
            "Universal Audio, Roland, Yamaha, IK Multimedia, Arturia, Native Instruments, "
            "M-Audio, Line 6, UMC, Scarlett, Clarett, Volt). The tested interface is the "
            "Scarlett Solo; other names are best-effort. Plug in an interface or use "
            "--list-devices / Advanced device fields."
        )

    solo = []
    stereo = []
    for index, device in enumerate(sd.query_devices()):
        if not _is_alsa_device(device, api_names):
            continue
        name = device["name"]
        lower = name.lower()
        if "scarlett" not in lower:
            continue
        count = _channel_count(device, direction)
        if count < min_channels:
            continue
        prefer_boost = sum(1 for token in prefer if token in lower)
        if "solo" in lower:
            solo.append((prefer_boost, count, index))
        elif count >= 2:
            stereo.append((prefer_boost, count, index))
    pool = solo if solo else stereo
    if pool:
        pool.sort(key=lambda row: (-row[0], -row[1], row[2]))
        return pool[0][2]
    fallback = _first_class_compliant_usb(direction, min_channels, api_names)
    if fallback is not None:
        return fallback
    if direction == "input":
        pw_src = resolve_pulse_guitar_source()
        pw_dev = _find_pulse_or_pipewire_input()
        if pw_src and pw_dev is not None:
            print(f"Pulse/PipeWire source: {pw_src}")
            os.environ["PULSE_SOURCE"] = pw_src
            return pw_dev
    raise RuntimeError(
        "No Focusrite Scarlett ALSA device found, and no class-compliant USB interface "
        "matched a known name (Focusrite, Behringer, MOTU, PreSonus, SSL, Audient, "
        "Universal Audio, Roland, Yamaha, IK Multimedia, Arturia, Native Instruments, "
        "M-Audio, Line 6, UMC, Scarlett, Clarett, Volt). The tested interface is the "
        "Scarlett Solo; other names are best-effort. Plug in an interface or use "
        "--list-devices / Advanced device fields."
    )


# Playback default. Scarlett Solo stays the preferred input. PipeWire output
# follows the system default sink (the Logitech headset when that is the
# default). A missing headset does not block playback: fall through to
# Scarlett/Focusrite, then any other real sink.
AUTO_PW_SINK = "@auto"
DEFAULT_PW_SINK = AUTO_PW_SINK

# Substrings that mark non-playback / virtual sinks we should not prefer.
_UNUSABLE_SINK_MARKERS = (
    "dummy",
    "null",
    "auto_null",
    "processed_guitar",
    ".monitor",
)


def _blank(value):
    if value is None:
        return True
    return not str(value).strip()


def _is_auto_pw_sink(query):
    if _blank(query):
        return True
    lowered = str(query).strip().lower()
    return lowered in (AUTO_PW_SINK, "@default", "auto", "default")


def _looks_like_logitech_sink(query):
    lowered = str(query or "").lower()
    return "logitech" in lowered or "logi_usb" in lowered or "logi usb" in lowered


def effective_pw_sink(config):
    """PipeWire playback sink query, or None when using direct audio output.

    On Windows, always returns None (no PipeWire / pw-cat on Windows).
    Default is AUTO_PW_SINK (system default sink, else Scarlett, else any real sink).
    A non-empty pw_sink overrides it. A non-empty output_device with no pw_sink
    uses ALSA and skips PipeWire playback.
    """
    if _is_windows():
        return None
    raw = config.get("pw_sink")
    if not _blank(raw):
        return str(raw).strip()
    if not _blank(config.get("output_device")):
        return None
    return DEFAULT_PW_SINK


_WINDOWS_VIRTUAL_OUTPUT_MARKERS = (
    "microsoft sound mapper",
    "primary sound driver",
    "dummy",
    "null",
)


def _looks_like_windows_headset(name):
    lowered = str(name or "").lower()
    return (
        _looks_like_logitech_sink(lowered)
        or "headphone" in lowered
        or "headset" in lowered
        or "earphone" in lowered
    )


def _is_real_windows_output(name):
    lowered = str(name or "").lower()
    return not any(marker in lowered for marker in _WINDOWS_VIRTUAL_OUTPUT_MARKERS)


def auto_select_windows_output():
    """Pick the Windows default output device, or best WASAPI/DirectSound/MME output."""
    devices = sd.query_devices()
    api_names = sd.query_hostapis()
    default_out = None
    try:
        default_pair = sd.default.device
        if default_pair is not None and len(default_pair) >= 2:
            default_out = default_pair[1]
    except Exception:
        default_out = None
    if isinstance(default_out, (int, np.integer)) and 0 <= int(default_out) < len(devices):
        idx = int(default_out)
        if _channel_count(devices[idx], "output") >= 1:
            return idx

    candidates = []
    for index, device in enumerate(devices):
        if _channel_count(device, "output") < 1:
            continue
        name = device["name"]
        is_virtual = 0 if _is_real_windows_output(name) else 1
        headset_rank = 0 if _looks_like_windows_headset(name) else 1
        api_rank = _windows_hostapi_rank(device, api_names)
        candidates.append((is_virtual, headset_rank, api_rank, index))
    if not candidates:
        raise RuntimeError(
            "No Windows output device with playback channels found. Use --list-devices."
        )
    candidates.sort()
    return candidates[0][3]


def _use_input_auto(config):
    """True when input should auto-detect a Scarlett Solo (output is independent)."""
    if not _blank(config.get("input_device")):
        return False
    device = config.get("device")
    if _blank(device):
        return True
    return str(device).strip().lower() == "auto"


def resolve_audio_devices(config):
    """Return (input_index, output_index, meta).

    Input is an explicit audio filter or Scarlett Solo auto-detect.
    Output index is None when playback goes to a PipeWire sink (the Linux default).
    """
    refresh_portaudio()
    pw_sink = effective_pw_sink(config)
    meta = {
        "auto_detected": False,
        "device": config.get("device"),
        "input_device": None,
        "output_device": None,
        "pw_sink": pw_sink,
    }

    if _use_input_auto(config):
        meta["auto_detected"] = True
        meta["device"] = "auto"
        input_device = auto_select_scarlett("input", 1)
        meta["input_device"] = sd.query_devices(input_device)["name"]
    else:
        device_query = config.get("device")
        device_query = str(device_query).strip() if not _blank(device_query) else "Scarlett"
        meta["device"] = device_query
        input_query = config.get("input_device")
        input_query = str(input_query).strip() if not _blank(input_query) else device_query
        meta["input_device"] = input_query
        input_device = choose_device(input_query, 1, "input")

    if pw_sink:
        return input_device, None, meta

    if _blank(config.get("output_device")) and _is_windows():
        output_device = auto_select_windows_output()
        meta["output_device"] = sd.query_devices(output_device)["name"]
        return input_device, output_device, meta

    output_query = str(config.get("output_device")).strip()
    meta["output_device"] = output_query
    return input_device, choose_device(output_query, 1, "output"), meta


_NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_LETTER_STEPS = {"C": 0, "D": 1, "E": 2, "F": 3, "G": 4, "A": 5, "B": 6}


def staff_from_tuner(note, octave):
    """Map a tuner note name to a grand-staff step (C4 = 0) and accidental."""
    raw = str(note or "")
    letter = raw[:1].upper() if raw else ""
    accidental = "#" if "#" in raw else ("b" if "b" in raw[1:].lower() else "")
    if letter not in _LETTER_STEPS:
        return {"step": 0, "accidental": "", "clef": "treble"}
    try:
        octv = int(octave)
    except (TypeError, ValueError):
        octv = 4
    step = (octv - 4) * 7 + _LETTER_STEPS[letter]
    return {
        "step": int(step),
        "accidental": accidental,
        "clef": "treble" if step >= 0 else "bass",
    }


# Standard guitar, low E to high E. MIDI note numbers.
_GUITAR_STRINGS = (
    {"name": "E2", "midi": 40},
    {"name": "A2", "midi": 45},
    {"name": "D3", "midi": 50},
    {"name": "G3", "midi": 55},
    {"name": "B3", "midi": 59},
    {"name": "E4", "midi": 64},
)


def _idle_tuner():
    return {
        "active": False,
        "hz": 0.0,
        "cents": 0.0,
        "note": "",
        "octave": 0,
        "midi": 0,
        "clarity": 0.0,
        "string": -1,
        "staff": staff_from_tuner("", 4),
    }


def estimate_pitch(samples, rate):
    """Fundamental frequency of one guitar note, or None when the frame is not a clear pitch.

    Uses the McLeod pitch method: normalized autocorrelation, then the earliest
    strong peak so a guitar's harmonics do not read as a higher note.
    """
    frame = np.asarray(samples, dtype=np.float64)
    if frame.size < 512:
        return None
    frame = frame - float(np.mean(frame))
    rms = float(np.sqrt(np.mean(frame * frame)))
    if rms < 0.008:
        return None
    frame = frame * np.hanning(frame.size)
    size = int(frame.size)
    fft_n = 1
    while fft_n < size * 2:
        fft_n *= 2
    spectrum = np.fft.rfft(frame, fft_n)
    acf = np.fft.irfft(spectrum * np.conjugate(spectrum), fft_n)[:size]
    squares = frame * frame
    cumulative = np.cumsum(squares)
    lags = np.arange(size)
    left = np.empty(size, dtype=np.float64)
    left[0] = cumulative[-1]
    if size > 1:
        left[1:] = cumulative[-2::-1]
    right = cumulative[-1] - np.concatenate((np.zeros(1), cumulative[:-1]))
    nsdf = (2.0 * acf) / (left + right + 1e-12)
    min_lag = max(2, int(rate / 1100.0))
    max_lag = min(size - 2, int(rate / 70.0))
    if max_lag <= min_lag + 2:
        return None
    peaks = []
    for lag in range(min_lag + 1, max_lag):
        height = nsdf[lag]
        if height >= 0.45 and height >= nsdf[lag - 1] and height > nsdf[lag + 1]:
            peaks.append(lag)
    if not peaks:
        return None
    best = max(float(nsdf[lag]) for lag in peaks)
    if best < 0.55:
        return None
    chosen = peaks[0]
    for lag in peaks:
        if float(nsdf[lag]) >= best * 0.9:
            chosen = lag
            break
    center = float(nsdf[chosen])
    left_y = float(nsdf[chosen - 1])
    right_y = float(nsdf[chosen + 1])
    denom = left_y - 2.0 * center + right_y
    shift = 0.0 if abs(denom) < 1e-9 else 0.5 * (left_y - right_y) / denom
    if shift < -0.5 or shift > 0.5:
        shift = 0.0
    period = chosen + shift
    if period < 1.0:
        return None
    hz = float(rate) / period
    midi_float = 69.0 + 12.0 * np.log2(hz / 440.0)
    midi = int(np.clip(int(round(midi_float)), 0, 127))
    cents = float((midi_float - midi) * 100.0)
    octave = midi // 12 - 1
    string_index = -1
    nearest = min(_GUITAR_STRINGS, key=lambda item: abs(item["midi"] - midi_float))
    if abs(nearest["midi"] - midi_float) <= 0.55:
        string_index = _GUITAR_STRINGS.index(nearest)
    note_name = _NOTE_NAMES[midi % 12]
    return {
        "active": True,
        "hz": round(hz, 2),
        "cents": round(cents, 1),
        "note": note_name,
        "octave": octave,
        "midi": midi,
        "clarity": round(best, 3),
        "string": string_index,
        "staff": staff_from_tuner(note_name, octave),
    }


# 4x oversampling lowpass. Cutoff sits just under the original Nyquist so the
# drive nonlinearity's images do not fold back into the guitar range.
_OS_FACTOR = 4
_OS_TAPS = 31
# About -6 dBFS. The browser backing track mixes in the same PipeWire sink,
# so the guitar leaves this much room before the sum reaches full scale.
OUTPUT_CEILING = np.float32(10.0 ** (-6.0 / 20.0))
INPUT_CLIP_LEVEL = np.float32(0.98)
# Scarlett input and the headset output are different USB clocks. 21 ms matches
# a safe PipeWire quantum and is enough to ride out a late block without
# splicing zeros into the guitar.
PW_PLAYBACK_LATENCY = "256/48000"
JITTER_TARGET_MS = 21.0
JITTER_MAX_MS = 85.0
JITTER_BLOCKS_INITIAL = 2.0
JITTER_BLOCKS_MIN = 1.25
JITTER_BLOCKS_MAX = 4.0
JITTER_BLOCKS_TARGET = JITTER_BLOCKS_INITIAL
_PW_CAT_CAPS = None


def _pipewire_latency_spec():
    return (
        os.environ.get("PIPEWIRE_LATENCY")
        or os.environ.get("PW_LATENCY")
        or PW_PLAYBACK_LATENCY
    ).strip()


def _parse_pw_latency_ms(spec, rate=48000):
    text = str(spec).strip().lower()
    if "/" in text:
        left, right = text.split("/", 1)
        try:
            frames = float(left.strip())
            denom = right.strip()
            if denom.replace(".", "", 1).isdigit() and float(denom) > 1000.0:
                hz = float(denom)
            else:
                hz = float(rate)
            return 1000.0 * frames / max(1.0, hz)
        except ValueError:
            pass
    if text.endswith("ms"):
        try:
            return float(text[:-2].strip())
        except ValueError:
            pass
    return 5.333


def _pw_playback_latency_ms(rate=48000):
    return _parse_pw_latency_ms(_pipewire_latency_spec(), rate)


def _pw_quantum_latency_ms(rate=48000):
    quantum = os.environ.get("PIPEWIRE_QUANTUM", "").strip()
    if quantum.isdigit():
        return 1000.0 * int(quantum) / float(max(1, rate))
    return _pw_playback_latency_ms(rate)


def _pipewire_child_env():
    env = os.environ.copy()
    if "PIPEWIRE_LATENCY" not in env:
        env["PIPEWIRE_LATENCY"] = _pipewire_latency_spec() or "256/48000"
    if "PIPEWIRE_QUANTUM" not in env:
        env["PIPEWIRE_QUANTUM"] = "256"
    return env


def _pw_cat_capabilities():
    global _PW_CAT_CAPS
    if _PW_CAT_CAPS is not None:
        return _PW_CAT_CAPS
    caps = {"record": False, "playback": False}
    try:
        result = subprocess.run(
            ["pw-cat", "--help"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
        text = f"{result.stdout or ''}\n{result.stderr or ''}"
        caps["record"] = "--record" in text
        caps["playback"] = "--playback" in text
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    _PW_CAT_CAPS = caps
    return caps


def _build_pw_cat_record_cmd(source, rate, channels, latency=None):
    latency = latency or _pipewire_latency_spec()
    ch = max(1, int(channels))
    channel_map = "FL,FR" if ch > 1 else "MONO"
    return [
        "pw-cat",
        "--record",
        "--raw",
        "--rate",
        str(rate),
        "--channels",
        str(ch),
        "--channel-map",
        channel_map,
        "--format",
        "f32",
        "--latency",
        latency,
        "--target",
        source,
        "--properties",
        "application.name=GuitarAmpCapture",
        "-",
    ]


def jitter_target_ms(blocksize, rate, target_blocks=None):
    rate = max(1, int(rate))
    blocksize = max(1, int(blocksize))
    blocks = float(JITTER_BLOCKS_INITIAL if target_blocks is None else target_blocks)
    return 1000.0 * float(blocksize) * blocks / float(rate)


def compose_total_latency_ms(audio_path, rate, blocksize, input_ms, output_ms, jitter_snap):
    rate = max(1, int(rate))
    blocksize = max(1, int(blocksize))
    block_ms = 1000.0 * blocksize / float(rate)
    in_ms = float(input_ms) if input_ms is not None else _pw_quantum_latency_ms(rate)
    if output_ms is not None:
        return round(in_ms + block_ms + float(output_ms), 2)
    jitter_ms = 0.0
    if jitter_snap:
        jitter_ms = float(jitter_snap.get("target_ms") or 0.0)
        if jitter_ms <= 0.0:
            target = int(jitter_snap.get("target") or 0)
            if target > 0:
                jitter_ms = 1000.0 * target / float(rate)
    path = str(audio_path or "")
    if path in ("pipewire-native", "split-pw"):
        out_ms = _pw_playback_latency_ms(rate) + jitter_ms
    elif path == "pulse-duplex":
        out_ms = jitter_ms
    else:
        out_ms = jitter_ms
    return round(in_ms + block_ms + out_ms, 2)


def _bench_render_budget(config, rate, blocksize, warmup=8, blocks=28):
    """Return True if mean render time stays under ~85% of block duration."""
    try:
        amp = FastAmp(
            rate,
            config["delay_ms"],
            config["feedback"],
            config["mix"],
            config["drive"],
            config["volume"],
            wah_mix=float(config.get("wah_mix", 0.0)),
            wah_q=float(config.get("wah_q", 5.0)),
            wah_freq=float(config.get("wah_freq", 900.0)),
            bass=float(config.get("bass", 0.5)),
            mid=float(config.get("mid", 0.5)),
            treble=float(config.get("treble", 0.5)),
            presence=float(config.get("presence", 0.5)),
            ir=str(config.get("ir") or ""),
            ir_mix=float(config.get("ir_mix", 0.0)),
            low_cut=float(config.get("low_cut", 80.0)),
            high_cut=float(config.get("high_cut", 8000.0)),
            crowd_octave=int(config.get("crowd_octave", 0) or 0),
            crowd_sustain=int(config.get("crowd_sustain", 0) or 0),
            volume_swell=float(config.get("volume_swell", 0.0) or 0.0),
            chorus_mix=float(config.get("chorus_mix", 0.0)),
            phaser_mix=float(config.get("phaser_mix", 0.0)),
            noise_gate=float(config.get("noise_gate", 0.25)),
        )
    except Exception:
        return False
    amp.blocksize = blocksize
    amp.signaled = True
    amp.signaled_out = True
    budget_s = blocksize / float(rate)
    phase = 0.0
    for burst in (False, True):
        for _ in range(warmup if not burst else blocks):
            t = (np.arange(blocksize) + phase) / float(rate)
            mono = (np.sin(2 * np.pi * 220 * t) * (0.25 if burst else 0.05)).astype(np.float32)
            phase += blocksize
            indata = np.column_stack((mono, mono * 0.02)).astype(np.float32)
            amp._run_render_block(indata, blocksize)
    with amp._cb_lock:
        count = amp._cb_count
        total = amp._cb_total_s
    if count < blocks:
        return True
    mean_s = total / float(count)
    return mean_s <= budget_s * 0.85


def select_session_blocksize(config, rate):
    requested = config.get("blocksize")
    env_block = os.environ.get("AMP_BLOCKSIZE")
    base = int(requested if requested is not None else (env_block if env_block else 256))
    if base not in (256, 512):
        base = 256
    if base == 512:
        return 512
    if not _config_prefers_large_block(config):
        return 256
    if not laser_numba_active():
        print("Heavy preset without numba LASER: blocksize=512", flush=True)
        return 512
    if _bench_render_budget(config, rate, 256):
        return 256
    print("Heavy preset: render bench exceeded 256 budget; blocksize=512", flush=True)
    return 512


def _lowpass_kernel(factor, taps):
    fc = 0.45 / float(factor)
    mid = (taps - 1) / 2.0
    n = np.arange(taps, dtype=np.float64) - mid
    kernel = (2.0 * fc) * np.sinc(2.0 * fc * n)
    kernel *= np.hamming(taps)
    total = float(np.sum(kernel))
    if total != 0.0:
        kernel /= total
    return kernel.astype(np.float32)


_OS_KERNEL = _lowpass_kernel(_OS_FACTOR, _OS_TAPS)


def _ftz(value):
    """Flush denormals so filter tails cannot stall the audio callback."""
    number = float(value)
    if -1e-15 < number < 1e-15:
        return np.float32(0.0)
    return np.float32(number)


def _stream_fir(samples, kernel, state):
    if samples.size == 0:
        return samples, state
    padded = np.concatenate((state, np.asarray(samples, dtype=np.float32)))
    filtered = np.convolve(padded, kernel, mode="valid").astype(np.float32, copy=False)
    new_state = padded[-(len(kernel) - 1) :].astype(np.float32, copy=True)
    new_state[np.abs(new_state) < np.float32(1e-15)] = np.float32(0.0)
    return filtered, new_state


# Linear trim after the cabinet, before the delay taps see the signal.
# The impulse is already energy-normalized; this leaves room for the tone
# stack, the Haas pair, and delay feedback to sum without crossing full scale.
POST_CAB_GAIN = np.float32(0.5)
# Dtar acoustics hit the L1 cap harder than electric IRs, so their trimmed impulse
# leaves much less energy after convolution. Makeup keeps Signature jazz volumes near
# electric presets without touching the shared energy/L1 normalization.
DTAR_POST_CAB_MAKEUP = np.float32(6.75)


def _output_limit(samples, ceiling=None):
    """Linear below the knee, then a soft approach to the ceiling.

    ceiling * tanh(x / ceiling) bends every peak and, once the cabinet has
    overshot, flattens the wave into a buzz. This curve leaves quieter samples
    alone and only rounds the tips that are already near the ceiling.
    """
    if ceiling is None:
        ceiling = OUTPUT_CEILING
    ceiling = np.float32(ceiling)
    knee = ceiling * np.float32(0.85)
    span = ceiling - knee
    out = np.asarray(samples, dtype=np.float32)
    if out.size == 0 or span <= 0:
        return out
    hot = np.abs(out) > knee
    if not np.any(hot):
        return out
    shaped = np.array(out, copy=True)
    excess = np.abs(out[hot]) - knee
    limited = ceiling - span * np.exp(-excess / span)
    shaped[hot] = np.sign(out[hot]) * limited.astype(np.float32)
    return shaped


def _resample_rows(block, count):
    """Linear resample so a one-sample clock correction does not click."""
    rows = int(block.shape[0])
    count = int(count)
    if rows == count:
        return block
    if rows <= 1:
        if rows == 1:
            return np.repeat(block, count, axis=0)
        return np.zeros((count, block.shape[1]), dtype=np.float32)
    positions = np.linspace(0.0, rows - 1.0, count)
    left = np.floor(positions).astype(np.int64)
    right = np.minimum(left + 1, rows - 1)
    frac = (positions - left).astype(np.float32).reshape(-1, 1)
    return (block[left] * (1.0 - frac) + block[right] * frac).astype(np.float32)


def _conceal_underrun(got, count, last):
    """Continue from the last played sample and fade out.

    A block of zeros in the middle of a note is a click. Decaying from the
    last sample keeps the wave continuous until the next real block arrives.
    """
    last = np.asarray(last, dtype=np.float32).reshape(-1)
    channels = int(last.shape[0])
    count = int(count)
    out = np.empty((count, channels), dtype=np.float32)
    have = int(got.shape[0]) if getattr(got, "size", 0) else 0
    anchor = np.asarray(got[-1], dtype=np.float32) if have else last
    fade = np.exp(-np.linspace(0.0, 6.0, count, dtype=np.float32)).reshape(-1, 1)
    out[:] = anchor.reshape(1, -1) * fade
    if have <= 0:
        return out
    blend = min(32, have, count)
    head = have - blend
    if head > 0:
        out[:head] = got[:head, :channels]
    if blend:
        ramp = np.linspace(0.0, 1.0, blend, dtype=np.float32).reshape(-1, 1)
        start = have - blend
        real = got[start:have, :channels]
        out[start:have] = real * (1.0 - ramp) + out[start:have] * ramp
    return out


def _fade_in(block, anchor):
    ramp_n = min(32, int(block.shape[0]))
    if ramp_n <= 0:
        return block
    out = np.array(block, dtype=np.float32, copy=True)
    ramp = np.linspace(0.0, 1.0, ramp_n, dtype=np.float32).reshape(-1, 1)
    origin = np.asarray(anchor, dtype=np.float32).reshape(1, -1)
    out[:ramp_n] = origin * (1.0 - ramp) + out[:ramp_n] * ramp
    return out


def _widen_playback_pipe(fd, frame_bytes):
    """Keep several blocks in the kernel pipe.

    Shrinking the pipe to a single block makes pw-cat underrun on any hiccup,
    and the old pumps then filled that hole with silence.
    """
    if fcntl is None:
        return
    size = max(int(frame_bytes) * 8, 16384)
    try:
        fcntl.fcntl(fd, 1031, size)  # F_SETPIPE_SZ
    except OSError as error:
        print(f"Pipe buffer left at default size: {error}", flush=True)


class JitterBuffer:
    """Sample FIFO between the capture clock and the PipeWire playback clock.

    Target depth starts near two blocks and adapts: shrinks toward ~1.25 blocks
    when stable, grows in half-block steps on underrun (cap ~4 blocks).
    """

    def __init__(self, rate, channels=2, target_ms=JITTER_TARGET_MS, max_ms=JITTER_MAX_MS, blocksize=0):
        self.rate = max(1, int(rate))
        self.channels = int(channels)
        self._blocksize = max(0, int(blocksize))
        self._target_blocks = float(JITTER_BLOCKS_INITIAL)
        if blocksize > 0:
            target_ms = jitter_target_ms(blocksize, self.rate, self._target_blocks)
        self.target = max(1, int(round(self.rate * float(target_ms) / 1000.0)))
        raw_cap = max(self.target * 4, int(round(self.rate * float(max_ms) / 1000.0)))
        capacity = 1
        while capacity < raw_cap:
            capacity *= 2
        self.capacity = capacity
        self.mask = capacity - 1
        self.buf = np.zeros((capacity, self.channels), dtype=np.float32)
        self.read = 0
        self.fill = 0
        self.lock = threading.Lock()
        self.underruns = 0
        self.overruns = 0
        self.drift_adds = 0
        self.drift_drops = 0
        self.drift_samples_trimmed = 0
        self.drift_samples_stretched = 0
        self.last = np.zeros(self.channels, dtype=np.float32)
        self.primed = False
        self._need_resume = False
        self._stable_pulls = 0

    def set_initial_target_blocks(self, blocks):
        self._target_blocks = float(np.clip(blocks, JITTER_BLOCKS_MIN, JITTER_BLOCKS_MAX))
        if self._blocksize > 0:
            self._apply_target_samples(self._blocksize)

    def _apply_target_samples(self, blocksize):
        blocksize = max(1, int(blocksize))
        target = max(1, int(round(blocksize * self._target_blocks)))
        with self.lock:
            self.target = target

    def retarget_for_blocksize(self, blocksize):
        blocksize = max(1, int(blocksize))
        self._blocksize = blocksize
        self._apply_target_samples(blocksize)

    def _adapt_after_pull(self, mode):
        if mode == "underrun":
            self._target_blocks = min(JITTER_BLOCKS_MAX, self._target_blocks + 0.5)
            self._stable_pulls = 0
            if self._blocksize > 0:
                self._apply_target_samples(self._blocksize)
            return
        if mode == "wait":
            return
        self._stable_pulls += 1
        if self._stable_pulls >= 48 and self._target_blocks > JITTER_BLOCKS_MIN:
            self._target_blocks = max(JITTER_BLOCKS_MIN, self._target_blocks - 0.25)
            self._stable_pulls = 0
            if self._blocksize > 0:
                self._apply_target_samples(self._blocksize)

    def snapshot(self):
        with self.lock:
            fill = self.fill
            target = self.target
            return {
                "underruns": self.underruns,
                "overruns": self.overruns,
                "drift_adds": self.drift_adds,
                "drift_drops": self.drift_drops,
                "drift_samples_trimmed": self.drift_samples_trimmed,
                "drift_samples_stretched": self.drift_samples_stretched,
                "fill": fill,
                "target": target,
                "target_blocks": round(self._target_blocks, 3),
                "target_ms": 1000.0 * target / float(self.rate),
                "fill_ms": 1000.0 * fill / float(self.rate),
                "fill_ratio": (fill / float(target)) if target else 0.0,
            }

    def push(self, block):
        block = np.asarray(block, dtype=np.float32)
        if block.ndim == 1:
            block = block.reshape(-1, 1)
        if block.shape[1] != self.channels:
            fitted = np.zeros((block.shape[0], self.channels), dtype=np.float32)
            count = min(self.channels, block.shape[1])
            fitted[:, :count] = block[:, :count]
            if block.shape[1] == 1 and self.channels == 2:
                fitted[:, 1] = block[:, 0]
            block = fitted
        count = int(block.shape[0])
        if count <= 0:
            return 0
        with self.lock:
            if count > self.capacity:
                discarded = self.fill + count - self.capacity
                block = np.ascontiguousarray(block[-self.capacity :], dtype=np.float32)
                self.buf[:] = block
                self.read = 0
                self.fill = self.capacity
                self.overruns += 1
                self.primed = True
                return discarded
            overrun_samples = 0
            if self.fill + count > self.capacity:
                overrun_samples = self.fill + count - self.capacity
                new_read = (self.read + overrun_samples) & self.mask
                join = min(16, self.fill - overrun_samples)
                if join > 0:
                    edge = self.buf[(new_read - 1) & self.mask].copy()
                    for i in range(join):
                        mix = (i + 1) / float(join + 1)
                        pos = (new_read + i) & self.mask
                        self.buf[pos] = edge * (1.0 - mix) + self.buf[pos] * mix
                self.read = new_read
                self.fill -= overrun_samples
                self.overruns += 1
            start = (self.read + self.fill) & self.mask
            first = min(count, self.capacity - start)
            self.buf[start : start + first] = block[:first]
            rest = count - first
            if rest:
                self.buf[:rest] = block[first:]
            self.fill += count
            if self.fill >= self.target:
                self.primed = True
            return overrun_samples

    def _read_unlocked(self, count):
        if count <= 0:
            return np.zeros((0, self.channels), dtype=np.float32)
        start = self.read
        first = min(count, self.capacity - start)
        if count - first > 0:
            got = np.concatenate((self.buf[start : start + first], self.buf[: count - first]), axis=0)
        else:
            got = self.buf[start : start + first].copy()
        self.read = (self.read + count) & self.mask
        self.fill -= count
        return got

    def pull(self, count):
        count = int(count)
        with self.lock:
            if not self.primed:
                return np.zeros((count, self.channels), dtype=np.float32), "wait"
            fill = self.fill
            error = (fill - self.target) / float(max(1, self.target))
            ratio = 1.0 + float(np.clip(error * 0.10, -0.002, 0.002))
            src_n = int(round(count * ratio))
            src_n = max(1, min(src_n, fill))
            mode = "ok"
            if ratio > 1.0005:
                mode = "trim"
            elif ratio < 0.9995:
                mode = "stretch"
            if fill < count:
                have = fill
                partial = self._read_unlocked(have) if have else np.zeros((0, self.channels), dtype=np.float32)
                self.underruns += 1
                got = _conceal_underrun(partial, count, self.last)
                if got.shape[0]:
                    self.last = got[-1].copy()
                self._need_resume = True
                mode = "underrun"
                resume = False
                anchor = self.last.copy()
            else:
                got = self._read_unlocked(src_n)
                adjust = src_n - count
                if adjust > 0:
                    self.drift_samples_trimmed += adjust
                    self.drift_drops += 1
                elif adjust < 0:
                    self.drift_samples_stretched += -adjust
                    self.drift_adds += 1
                resume = self._need_resume
                anchor = self.last.copy()
        if mode != "underrun" and src_n != count:
            got = _resample_rows(got, count)
        if resume:
            got = _fade_in(got, anchor)
        if got.shape[0]:
            with self.lock:
                self.last = got[-1].copy()
                self._need_resume = False
        self._adapt_after_pull(mode)
        return got, mode


def _laser_hold_core_py(
    source,
    out,
    loop,
    length,
    pos,
    lp_state,
    lp_a,
    comb_bufs,
    comb_idx,
    comb_lp,
    comb_fb,
    comb_damp,
    ap_x,
    ap_y,
    ap_idx,
    ap_g,
    wet_gain,
    gain,
    infade_left,
    infade_total,
    release_left,
    release_total,
    release,
):
    """Pure-Python Schroeder hold (fallback when numba is unavailable)."""
    n = source.shape[0]
    for i in range(n):
        held = float(loop[pos])
        pos += 1
        if pos >= length:
            pos = 0
        lp_state = lp_state + lp_a * (held - lp_state)
        held = lp_state
        comb_sum = 0.0
        for c in range(4):
            cbuf = comb_bufs[c]
            ci = comb_idx[c]
            delayed = float(cbuf[ci])
            lp = float(comb_lp[c]) + comb_damp * (delayed - float(comb_lp[c]))
            comb_lp[c] = np.float32(lp)
            cbuf[ci] = np.float32(held + comb_fb * lp)
            ci += 1
            if ci >= cbuf.shape[0]:
                ci = 0
            comb_idx[c] = ci
            comb_sum += delayed
        wet = comb_sum * 0.25
        for a in range(2):
            xbuf = ap_x[a]
            ybuf = ap_y[a]
            ai = ap_idx[a]
            wet_out = -ap_g * wet + float(xbuf[ai]) + ap_g * float(ybuf[ai])
            xbuf[ai] = np.float32(wet)
            ybuf[ai] = np.float32(wet_out)
            ai += 1
            if ai >= xbuf.shape[0]:
                ai = 0
            ap_idx[a] = ai
            wet = wet_out
        sample = held + wet_gain * wet
        if release:
            if release_left > 0:
                done = 1.0 - float(release_left) / float(release_total)
                gain = 0.5 * (1.0 + float(np.cos(np.pi * done)))
                release_left -= 1
            else:
                gain = 0.0
            out[i] = np.float32((1.0 - gain) * float(source[i]) + gain * sample)
        elif infade_left > 0:
            done = 1.0 - float(infade_left) / float(infade_total)
            w = done * done * (3.0 - 2.0 * done)
            infade_left -= 1
            out[i] = np.float32((1.0 - w) * float(source[i]) + w * sample * gain)
        else:
            if gain < 1.0:
                gain = min(1.0, gain + 1.0 / float(infade_total))
            out[i] = np.float32(sample * gain)
    return pos, lp_state, gain, infade_left, release_left, comb_idx, comb_lp, ap_idx


def _build_laser_hold_numba():
    from numba import njit

    @njit(cache=True)
    def _fast(
        source,
        out,
        loop,
        length,
        pos,
        lp_state,
        lp_a,
        comb_bufs,
        comb_idx,
        comb_lp,
        comb_fb,
        comb_damp,
        ap_x,
        ap_y,
        ap_idx,
        ap_g,
        wet_gain,
        gain,
        infade_left,
        infade_total,
        release_left,
        release_total,
        release,
    ):
        n = source.shape[0]
        for i in range(n):
            held = loop[pos]
            pos += 1
            if pos >= length:
                pos = 0
            lp_state = lp_state + lp_a * (held - lp_state)
            held = lp_state
            comb_sum = 0.0
            for c in range(4):
                cbuf = comb_bufs[c]
                ci = comb_idx[c]
                delayed = cbuf[ci]
                lp = comb_lp[c] + comb_damp * (delayed - comb_lp[c])
                comb_lp[c] = lp
                cbuf[ci] = held + comb_fb * lp
                ci += 1
                if ci >= cbuf.shape[0]:
                    ci = 0
                comb_idx[c] = ci
                comb_sum = comb_sum + delayed
            wet = comb_sum * 0.25
            for a in range(2):
                xbuf = ap_x[a]
                ybuf = ap_y[a]
                ai = ap_idx[a]
                wet_out = -ap_g * wet + xbuf[ai] + ap_g * ybuf[ai]
                xbuf[ai] = wet
                ybuf[ai] = wet_out
                ai += 1
                if ai >= xbuf.shape[0]:
                    ai = 0
                ap_idx[a] = ai
                wet = wet_out
            sample = held + wet_gain * wet
            if release:
                if release_left > 0:
                    done = 1.0 - float(release_left) / float(release_total)
                    gain = 0.5 * (1.0 + np.cos(np.pi * done))
                    release_left -= 1
                else:
                    gain = 0.0
                out[i] = (1.0 - gain) * source[i] + gain * sample
            elif infade_left > 0:
                done = 1.0 - float(infade_left) / float(infade_total)
                w = done * done * (3.0 - 2.0 * done)
                infade_left -= 1
                out[i] = (1.0 - w) * source[i] + w * sample * gain
            else:
                if gain < 1.0:
                    gain = min(1.0, gain + 1.0 / float(infade_total))
                out[i] = sample * gain
        return pos, lp_state, gain, infade_left, release_left, comb_idx, comb_lp, ap_idx

    return _fast


def _laser_hold_core_fast():
    """Return the numba LASER core callable, or None if disabled or unavailable.

    _LASER_HOLD_FAST is tri-state: None (not built yet), False (tried and failed),
    or the compiled function. Never return bare False — bool is not None.
    """
    global _LASER_HOLD_FAST
    if _LASER_NUMBA_DISABLED:
        return None
    if _LASER_HOLD_FAST is False:
        return None
    if callable(_LASER_HOLD_FAST):
        return _LASER_HOLD_FAST
    try:
        built = _build_laser_hold_numba()
    except Exception:
        _LASER_HOLD_FAST = False
        return None
    if not callable(built):
        _LASER_HOLD_FAST = False
        return None
    _LASER_HOLD_FAST = built
    return _LASER_HOLD_FAST


def laser_numba_active():
    return _laser_hold_core_fast() is not None


def laser_render_backend_label():
    if _LASER_NUMBA_DISABLED:
        return "python (SAMS_NO_NUMBA=1)"
    if laser_numba_active():
        return "numba"
    return "python (numba not installed)"


def warmup_laser_numba(blocksize=256, rate=48000):
    """JIT-compile the LASER hold path before the audio callback runs (no-op without numba)."""
    try:
        core = _laser_hold_core_fast()
        if core is None:
            return
        n = max(64, int(blocksize))
        source = np.zeros(n, dtype=np.float32)
        out = np.zeros(n, dtype=np.float32)
        loop = np.ones(512, dtype=np.float32) * np.float32(0.02)
        comb_bufs = [np.zeros(64, dtype=np.float32) for _ in range(4)]
        comb_idx = np.zeros(4, dtype=np.int64)
        comb_lp = np.zeros(4, dtype=np.float32)
        ap_x = [np.zeros(32, dtype=np.float32) for _ in range(2)]
        ap_y = [np.zeros(32, dtype=np.float32) for _ in range(2)]
        ap_idx = np.zeros(2, dtype=np.int64)
        core(
            source,
            out,
            loop,
            512,
            0,
            0.0,
            0.05,
            comb_bufs,
            comb_idx,
            comb_lp,
            0.84,
            0.28,
            ap_x,
            ap_y,
            ap_idx,
            0.5,
            0.55,
            1.0,
            0,
            32,
            0,
            32,
            False,
        )
    except Exception as error:
        global _LASER_HOLD_FAST
        _LASER_HOLD_FAST = False
        print(
            f"LASER numba warmup failed ({type(error).__name__}: {error}); Python fallback for hold.",
            flush=True,
        )


def _pulse_duplex_device_index():
    """PortAudio device that can capture and play through PipeWire/Pulse."""
    for dev_index, _dev_info in _linux_pw_input_device_candidates():
        info = sd.query_devices(dev_index)
        if int(info.get("max_input_channels") or 0) >= 1 and int(info.get("max_output_channels") or 0) >= 1:
            return dev_index
    return None


def _try_open_pulse_duplex_stream(device, in_ch, out_ch, rate, blocksize, callback):
    last_error = None
    for latency in _PORTAUDIO_LATENCY_ATTEMPTS:
        try:
            kwargs = {
                "device": device,
                "samplerate": rate,
                "blocksize": blocksize,
                "dtype": "float32",
                "channels": (in_ch, out_ch),
                "callback": callback,
            }
            kwargs.update(_latency_attempt_kwargs(latency))
            stream = sd.Stream(**kwargs)
            lat = _stream_latency_seconds(stream, "input")
            out_lat = _stream_latency_seconds(stream, "output")
            return stream, lat, out_lat
        except Exception as error:
            last_error = error
    raise last_error if last_error else RuntimeError("Could not open duplex Pulse stream.")


class FastAmp:
    def __init__(
        self,
        rate,
        delay_ms,
        feedback,
        mix,
        drive,
        volume,
        wah_freq=900.0,
        wah_q=5.0,
        wah_mix=0.0,
        bass=0.5,
        mid=0.5,
        treble=0.5,
        presence=0.5,
        ir="",
        ir_mix=0.0,
        low_cut=80.0,
        high_cut=8000.0,
        preset="",
        octave_down=0.0,
        autowah=0.0,
        aw_sens=0.6,
        aw_range=0.7,
        aw_q=5.0,
        aw_mix=0.8,
        crowd_scratch=0.0,
        crowd_octave=0,
        crowd_sustain=0,
        volume_swell=0.0,
        noise_gate=0.25,
        harmonize_scale="off",
        harmonize_root=4,
        harmonize_mix=0.0,
        chorus_mix=0.0,
        phaser_mix=0.0,
    ):
        self.rate = rate
        self.drive = drive
        self.feedback = feedback
        self.mix = mix
        self.volume = volume
        self.wah_freq = float(wah_freq)
        self.wah_q = float(wah_q)
        self.wah_mix = float(wah_mix)
        self.bass = float(bass)
        self.mid = float(mid)
        self.treble = float(treble)
        self.presence = float(presence)
        self.ir = ""
        self.ir_mix = float(ir_mix)
        self.low_cut = float(low_cut)
        self.high_cut = float(high_cut)
        self.preset = str(preset or "")
        self.octave_down = float(np.clip(float(octave_down or 0.0), 0.0, 1.0))
        self.autowah = float(autowah or 0.0)
        self.aw_sens = float(aw_sens)
        self.aw_range = float(aw_range)
        self.aw_q = float(aw_q)
        self.aw_mix = float(aw_mix)
        self.crowd_scratch = float(np.clip(float(crowd_scratch or 0.0), 0.0, 1.0))
        self.crowd_octave = int(np.clip(int(round(float(crowd_octave or 0))), 0, 4))
        self.crowd_sustain = 1 if float(crowd_sustain or 0) >= 0.5 else 0
        self.volume_swell = float(np.clip(float(volume_swell or 0.0), 0.0, 1.0))
        self.noise_gate = float(np.clip(float(noise_gate if noise_gate is not None else 0.25), 0.0, 1.0))
        self.harmonize_scale = str(harmonize_scale or "off").strip().lower()
        if self.harmonize_scale not in HARMONIZE_SCALES:
            self.harmonize_scale = "off"
        self.harmonize_root = int(np.clip(int(harmonize_root if harmonize_root is not None else 4), 0, 11))
        self.harmonize_mix = float(np.clip(float(harmonize_mix or 0.0), 0.0, 1.0))
        self.chorus_mix = float(np.clip(float(chorus_mix or 0.0), 0.0, 1.0))
        self.phaser_mix = float(np.clip(float(phaser_mix or 0.0), 0.0, 1.0))
        self._chorus_buf = np.zeros(2048, dtype=np.float32)
        self._chorus_write = 0
        self._chorus_phase = 0.0
        self._phaser_phase = 0.0
        self._phaser_x1 = [np.float32(0.0)] * 4
        self._phaser_y1 = [np.float32(0.0)] * 4
        self._phaser_fb_y = np.float32(0.0)
        self._swell_progress = 1.0
        self._swell_env = np.float32(0.0)
        self._swell_prev_env = np.float32(0.0)
        self._swell_quiet_left = 0
        self._swell_armed = True
        self._swell_smooth_left = 0
        self._aw_env = 0.0
        self._aw_state = (np.float32(0.0),) * 4
        self._oct_lp1 = np.float32(0.0)
        self._oct_prev = np.float32(0.0)
        self._oct_sign = np.float32(1.0)
        self._oct_sub1 = np.float32(0.0)
        self._oct_sub2 = np.float32(0.0)
        self._crowd_scratch_n = max(8, int(round(self.rate * 0.28)))
        self._crowd_scratch_ring = np.zeros(self._crowd_scratch_n, dtype=np.float32)
        self._crowd_scratch_write = 0
        self._crowd_scratch_read = 0.0
        self._crowd_scratch_run = 0
        self._crowd_noise = 0xA5A5F00D
        self._crowd_hp_a = np.float32(np.exp(-2.0 * np.pi * 35.0 / float(self.rate)))
        self._crowd_hp_state = [(np.float32(0.0), np.float32(0.0)) for _ in range(4)]
        # Per-stage tracking bandpass state for crowd octave-up (see there).
        self._octup_buf = np.zeros(2048, dtype=np.float32)
        self._octup_fill = 0
        self._octup_period = 0
        self._octup_wait = 0
        self._octup_lp = [[np.float32(0.0), np.float32(0.0)] for _ in range(4)]
        self._octup_hp = [[np.float32(0.0), np.float32(0.0)] for _ in range(4)]
        self._crowd_sus_n = max(8, int(round(self.rate * 0.090)))
        # Loop capacity leaves room for a whole number of low-note periods.
        self._crowd_sus_buf = np.zeros(
            self._crowd_sus_n + int(self.rate / 70.0) + 64, dtype=np.float32
        )
        self._crowd_sus_fill = 0
        self._crowd_sus_pos = 0
        self._crowd_sus_looping = False
        self._crowd_sus_period = 0
        self._crowd_sus_phase = 0.0
        self._crowd_sus_env = np.float32(0.0)
        self._crowd_pitch_buf = np.zeros(2048, dtype=np.float32)
        self._crowd_pitch_fill = 0
        self._harm_buf = np.zeros(2048, dtype=np.float32)
        self._harm_fill = 0
        self._harm_wait = 0
        self._harm_period = 0
        self._harm_shift = 12
        harm_n = max(64, int(round(self.rate * 0.086)))
        self._harm_ring = np.zeros(harm_n, dtype=np.float32)
        self._harm_write = 0
        self._harm_read_a = 0.0
        self._harm_read_b = 0.0
        self._harm_grain = max(16, int(round(self.rate * 0.036)))
        self._harm_hann = np.hanning(self._harm_grain).astype(np.float32)
        # LASER sustain state. Every buffer here is allocated once; the audio
        # path only writes into them, so a block never pays for a big alloc.
        self._laser_cap = np.zeros(max(16, int(self.rate * 0.25)), dtype=np.float32)
        self._laser_cap_pos = 0
        self._laser_cap_fill = 0
        self._laser_state = "capture"  # capture -> hold -> release -> capture
        self._crowd_sus_len = 0
        self._laser_loud = 0
        self._laser_gain = np.float32(1.0)
        self._laser_infade_left = 0
        self._laser_infade_total = max(1, int(self.rate * 0.015))
        self._laser_outfade_left = 0
        self._laser_outfade_total = max(1, int(self.rate * 0.015))
        self._laser_release_left = 0
        self._laser_release_total = max(1, int(self.rate * 0.25))
        self._laser_pitch_wait = 0
        self._laser_pitch_period = 0
        self._laser_pitch_confirm = 0
        self._laser_hold_rms = np.float32(0.0)
        # Schroeder-style artificial reverb for the held tone only: four
        # lowpass-damped feedback combs (all feedback gains < 1) diffused by
        # two allpasses. Delay lengths in samples, scaled from 44.1 kHz.
        scale = float(self.rate) / 44100.0
        self._laser_comb_bufs = [
            np.zeros(max(8, int(round(n * scale))), dtype=np.float32)
            for n in (1557, 1617, 1491, 1422)
        ]
        self._laser_comb_idx = [0, 0, 0, 0]
        self._laser_comb_lp = [np.float32(0.0)] * 4
        self._laser_comb_fb = np.float32(0.84)
        self._laser_comb_damp = np.float32(0.28)
        self._laser_lp = np.float32(0.0)
        self._laser_lp_a = np.float32(np.exp(-2.0 * np.pi * 3400.0 / float(self.rate)))
        self._laser_ap_x = [
            np.zeros(max(8, int(round(n * scale))), dtype=np.float32) for n in (556, 441)
        ]
        self._laser_ap_y = [
            np.zeros(max(8, int(round(n * scale))), dtype=np.float32) for n in (556, 441)
        ]
        self._laser_ap_idx = [0, 0]
        self._laser_ap_g = np.float32(0.5)
        self._laser_wet = np.float32(0.55)
        self._rec_lock = threading.Lock()
        self._rec_active = False
        self._rec_part = ""
        self._rec_chunks = []
        self._rec_samples = 0
        self._rec_max_samples = int(self.rate * 300)
        self._vt_lock = threading.Lock()
        self._vt_active = False
        self._vt_chunks: list = []
        self._vt_samples = 0
        self._vt_max_samples = int(self.rate * 600)
        self._wah_x1 = np.float32(0.0)
        self._wah_x2 = np.float32(0.0)
        self._wah_y1 = np.float32(0.0)
        self._wah_y2 = np.float32(0.0)
        self._wah_coeffs = None
        self._wah_coeff_key = None
        self._tone_coeffs = None
        self._tone_state = [(np.float32(0.0), np.float32(0.0), np.float32(0.0), np.float32(0.0)) for _ in range(4)]
        # Cabinet FFT bank is published as one tuple. The audio thread owns the
        # overlap tail so a preset change cannot replace it mid-block.
        self._cab_bank = ("", None, {})
        self._cab_tail = None
        self._cab_tail_name = ""
        self._cab_fft_frame = {}
        self._rumble_kernel = np.full(64, np.float32(1.0 / 64.0), dtype=np.float32)
        self._render_error = None
        self._cb_lock = threading.Lock()
        self._cb_count = 0
        self._cb_total_s = 0.0
        self._cb_max_s = 0.0
        self._cb_overruns = 0
        self.blocksize = 0
        self.samplerate = int(rate)
        self.input_latency_ms = None
        self.output_latency_ms = None
        self._hp_x = np.float32(0.0)
        self._hp_y = np.float32(0.0)
        self._lp_y = np.float32(0.0)
        self._set_delay_ms(delay_ms)
        self._update_wah_coeffs(force=True)
        self._update_tone_coeffs()
        if ir:
            self._set_ir(ir)
        self.ring_size = self.delay_frames * 5 + 4096
        self.ring = np.zeros(self.ring_size, dtype=np.float32)
        self.write = 0
        self.offsets = np.arange(4096, dtype=np.int64)
        self.input_energy = np.zeros(2, dtype=np.float32)
        self.signaled = False
        self.signaled_out = False
        self.gate = np.float32(0.0)
        self.pending = JitterBuffer(rate)
        self.obs_pending = JitterBuffer(rate)
        self.running = True
        self.xruns = 0
        self._in_clip_hold = 0
        self._out_clip_hold = 0
        self._os_up_state = np.zeros(_OS_TAPS - 1, dtype=np.float32)
        self._os_down_state = np.zeros(_OS_TAPS - 1, dtype=np.float32)
        self.meters = {
            "mic": 0.0,
            "inst": 0.0,
            "gate": 0.0,
            "out": 0.0,
            "in": 0.0,
            "in_clip": 0.0,
            "out_clip": 0.0,
            "xruns": 0,
            "underruns": 0,
            "overruns": 0,
            "obs_underruns": 0,
            "obs_overruns": 0,
            "drift_adds": 0,
            "drift_drops": 0,
            "drift_samples_trimmed": 0,
            "drift_samples_stretched": 0,
            "jitter_ms": 0.0,
            "jitter": 0.0,
            "pre": 0.0,
        }
        self._duplex_mode = False
        self.audio_path = "unknown"
        self._native_pw_capture = False
        self.pre_peak = 0.0
        self.cab_peak = 0.0
        self._tune_len = 16384
        self._tune_buf = np.zeros(self._tune_len, dtype=np.float32)
        self._tune_pos = 0
        self._tune_fill = 0
        self._tune_since = 0
        self._tune_hold = 0
        self.tuner = _idle_tuner()

    def callback_diagnostics(self):
        with self._cb_lock:
            count = self._cb_count
            total = self._cb_total_s
            mx = self._cb_max_s
            over = self._cb_overruns
        avg_ms = (total / count * 1000.0) if count else 0.0
        return {
            "samplerate": self.samplerate,
            "blocksize": self.blocksize,
            "input_latency_ms": self.input_latency_ms,
            "output_latency_ms": self.output_latency_ms,
            "callback_avg_ms": round(avg_ms, 4),
            "callback_max_ms": round(mx * 1000.0, 4),
            "overruns": int(over),
        }

    def _set_delay_ms(self, delay_ms):
        self.delay_ms = float(delay_ms)
        self.delay_frames = max(1, round(self.rate * self.delay_ms / 1000.0))
        self.haas_frames = max(1, round(self.rate * 0.020))

    def apply_params(self, **kwargs):
        if "drive" in kwargs and kwargs["drive"] is not None:
            self.drive = float(kwargs["drive"])
        if "feedback" in kwargs and kwargs["feedback"] is not None:
            self.feedback = float(kwargs["feedback"])
        if "mix" in kwargs and kwargs["mix"] is not None:
            self.mix = float(kwargs["mix"])
        if "volume" in kwargs and kwargs["volume"] is not None:
            self.volume = float(kwargs["volume"])
        if "delay_ms" in kwargs and kwargs["delay_ms"] is not None:
            new_ms = float(kwargs["delay_ms"])
            if abs(new_ms - self.delay_ms) > 0.01:
                self._set_delay_ms(new_ms)
        wah_changed = False
        if "wah_freq" in kwargs and kwargs["wah_freq"] is not None:
            self.wah_freq = float(kwargs["wah_freq"])
            wah_changed = True
        if "wah_q" in kwargs and kwargs["wah_q"] is not None:
            self.wah_q = float(kwargs["wah_q"])
            wah_changed = True
        if "wah_mix" in kwargs and kwargs["wah_mix"] is not None:
            self.wah_mix = float(kwargs["wah_mix"])
        if wah_changed:
            self._update_wah_coeffs(force=True)
        tone_changed = False
        for name in ("bass", "mid", "treble", "presence"):
            if name in kwargs and kwargs[name] is not None:
                setattr(self, name, float(kwargs[name]))
                tone_changed = True
        if tone_changed:
            self._update_tone_coeffs()
        if "low_cut" in kwargs and kwargs["low_cut"] is not None:
            self.low_cut = float(kwargs["low_cut"])
        if "high_cut" in kwargs and kwargs["high_cut"] is not None:
            self.high_cut = float(kwargs["high_cut"])
        if "ir_mix" in kwargs and kwargs["ir_mix"] is not None:
            self.ir_mix = float(kwargs["ir_mix"])
        if "ir" in kwargs and kwargs["ir"] is not None:
            self._set_ir(kwargs["ir"])
        if "preset" in kwargs and kwargs["preset"] is not None:
            self.preset = str(kwargs["preset"])
        if "octave_down" in kwargs and kwargs["octave_down"] is not None:
            self.octave_down = float(np.clip(float(kwargs["octave_down"]), 0.0, 1.0))
        for name in ("autowah", "aw_sens", "aw_range", "aw_mix"):
            if name in kwargs and kwargs[name] is not None:
                setattr(self, name, float(np.clip(float(kwargs[name]), 0.0, 1.0)))
        if "aw_q" in kwargs and kwargs["aw_q"] is not None:
            self.aw_q = float(np.clip(float(kwargs["aw_q"]), 1.0, 12.0))
        if "crowd_scratch" in kwargs and kwargs["crowd_scratch"] is not None:
            self.crowd_scratch = float(np.clip(float(kwargs["crowd_scratch"]), 0.0, 1.0))
        if "crowd_octave" in kwargs and kwargs["crowd_octave"] is not None:
            # JSON numbers arrive as 2.0. The engine stores an int 0-4.
            self.crowd_octave = int(np.clip(int(round(float(kwargs["crowd_octave"]))), 0, 4))
        if "crowd_sustain" in kwargs and kwargs["crowd_sustain"] is not None:
            self.crowd_sustain = 1 if float(kwargs["crowd_sustain"]) >= 0.5 else 0
        if "volume_swell" in kwargs and kwargs["volume_swell"] is not None:
            self.volume_swell = float(np.clip(float(kwargs["volume_swell"]), 0.0, 1.0))
        if "noise_gate" in kwargs and kwargs["noise_gate"] is not None:
            self.noise_gate = float(np.clip(float(kwargs["noise_gate"]), 0.0, 1.0))
        if "harmonize_scale" in kwargs and kwargs["harmonize_scale"] is not None:
            scale = str(kwargs["harmonize_scale"]).strip().lower()
            self.harmonize_scale = scale if scale in HARMONIZE_SCALES else "off"
        if "harmonize_root" in kwargs and kwargs["harmonize_root"] is not None:
            self.harmonize_root = int(np.clip(int(kwargs["harmonize_root"]), 0, 11))
        if "harmonize_mix" in kwargs and kwargs["harmonize_mix"] is not None:
            self.harmonize_mix = float(np.clip(float(kwargs["harmonize_mix"]), 0.0, 1.0))
        if "chorus_mix" in kwargs and kwargs["chorus_mix"] is not None:
            self.chorus_mix = float(np.clip(float(kwargs["chorus_mix"]), 0.0, 1.0))
        if "phaser_mix" in kwargs and kwargs["phaser_mix"] is not None:
            self.phaser_mix = float(np.clip(float(kwargs["phaser_mix"]), 0.0, 1.0))

    def params_snapshot(self):
        return {
            "drive": self.drive,
            "delay_ms": self.delay_ms,
            "feedback": self.feedback,
            "mix": self.mix,
            "volume": self.volume,
            "wah_freq": self.wah_freq,
            "wah_q": self.wah_q,
            "wah_mix": self.wah_mix,
            "bass": self.bass,
            "mid": self.mid,
            "treble": self.treble,
            "presence": self.presence,
            "ir": self.ir,
            "ir_mix": self.ir_mix,
            "low_cut": self.low_cut,
            "high_cut": self.high_cut,
            "preset": self.preset,
            "octave_down": self.octave_down,
            "autowah": self.autowah,
            "aw_sens": self.aw_sens,
            "aw_range": self.aw_range,
            "aw_q": self.aw_q,
            "aw_mix": self.aw_mix,
            "crowd_scratch": self.crowd_scratch,
            "crowd_octave": int(self.crowd_octave),
            "crowd_sustain": int(self.crowd_sustain),
            "volume_swell": float(self.volume_swell),
            "noise_gate": float(self.noise_gate),
            "harmonize_scale": str(self.harmonize_scale),
            "harmonize_root": int(self.harmonize_root),
            "harmonize_mix": float(self.harmonize_mix),
            "chorus_mix": float(self.chorus_mix),
            "phaser_mix": float(self.phaser_mix),
        }

    def _gate_threshold(self):
        ng = float(self.noise_gate)
        return np.float32(0.004 + 0.076 * (ng**1.5))

    def _laser_hiss_floor(self):
        if self.noise_gate <= 1e-4:
            return np.float32(0.04)
        return np.float32(max(0.04, float(self._gate_threshold()) * 1.4))

    def _apply_noise_gate(self, source):
        if self.noise_gate <= 1e-4 or os.environ.get("AMP_GATE_OFF") == "1":
            peak = float(np.max(np.abs(source))) if source.size else 0.0
            self.meters["gate"] = max(float(self.meters["gate"]) * 0.85, peak)
            return source
        thresh = float(self._gate_threshold())
        knee_hi = thresh + max(0.012, thresh * 0.8)
        floor = thresh * 0.85
        attack = 0.9
        release = 0.04
        env = float(self.gate)
        out = np.empty_like(source)
        for i, x in enumerate(source):
            peak = abs(float(x))
            coeff = attack if peak > env else release
            env = env + (peak - env) * coeff
            if env <= floor:
                gain = 0.0
            elif env <= knee_hi:
                gain = (env - floor) / max(knee_hi - floor, 1e-9)
            else:
                gain = 1.0
            out[i] = np.float32(float(x) * gain)
        self.gate = np.float32(env)
        self.meters["gate"] = env
        return out

    def _harm_shift_semitones(self, midi_note):
        scale = SCALES.get(self.harmonize_scale)
        if not scale:
            return 12
        root = int(self.harmonize_root) % 12
        rel = (int(midi_note) - root) % 12
        best_i = 0
        best_d = 99
        for i, deg in enumerate(scale):
            d = min((rel - deg) % 12, (deg - rel) % 12)
            if d < best_d:
                best_d = d
                best_i = i
        steps = 1 if len(scale) <= 5 else 2
        target_deg = scale[(best_i + steps) % len(scale)]
        shift = 12 + ((target_deg - rel) % 12)
        if shift < 12:
            shift += 12
        return int(np.clip(shift, 12, 20))

    def _apply_harmonizer(self, source):
        mix = float(self.harmonize_mix)
        if self.harmonize_scale == "off" or mix <= 1e-4 or source.size == 0:
            return source
        buf = self._harm_buf
        count = int(source.shape[0])
        if count >= buf.size:
            buf[:] = source[-buf.size :]
            self._harm_fill = buf.size
        elif count:
            buf[:-count] = buf[count:]
            buf[-count:] = source
            self._harm_fill = min(buf.size, self._harm_fill + count)
        self._harm_wait += count
        if self._harm_wait >= 1024 and self._harm_fill >= 512:
            self._harm_wait = 0
            period = self._crowd_period(buf[-self._harm_fill :])
            if period:
                self._harm_period = int(period)
                freq = float(self.rate) / float(period)
                if freq > 20.0:
                    midi = 69.0 + 12.0 * np.log2(freq / 440.0)
                    self._harm_shift = self._harm_shift_semitones(int(round(midi)))
        ratio = 2.0 ** (float(self._harm_shift) / 12.0)
        ring = self._harm_ring
        n = int(ring.shape[0])
        grain = int(self._harm_grain)
        hann = self._harm_hann
        write = int(self._harm_write)
        read_a = float(self._harm_read_a)
        read_b = float(self._harm_read_b)
        phase_b = float(grain) * 0.5
        harmony = np.empty_like(source)
        for i, x in enumerate(source):
            ring[write % n] = x
            write += 1
            ia = int(read_a) % n
            ib = int(read_b) % n
            fa = np.float32(read_a - np.floor(read_a))
            fb = np.float32(read_b - np.floor(read_b))
            sa = ring[ia] * (np.float32(1.0) - fa) + ring[(ia + 1) % n] * fa
            sb = ring[ib] * (np.float32(1.0) - fb) + ring[(ib + 1) % n] * fb
            ga = int(read_a) % grain
            gb = int(read_b) % grain
            wa = hann[ga] if ga < hann.size else np.float32(1.0)
            wb = hann[gb] if gb < hann.size else np.float32(1.0)
            wsum = float(wa) + float(wb) + 1e-9
            harmony[i] = (sa * wa + sb * wb) / np.float32(wsum)
            read_a += ratio
            read_b += ratio
            if read_a >= write:
                read_a = float(write - grain)
            if read_b >= write:
                read_b = float(write - grain) - phase_b
        self._harm_write = write
        self._harm_read_a = read_a
        self._harm_read_b = read_b
        dry_gain = np.float32(1.0 - mix * 0.45)
        wet_gain = np.float32(mix * 0.95)
        return (dry_gain * source + wet_gain * harmony).astype(np.float32, copy=False)

    def _cab_nfft(self, frames, kernel_len):
        need = int(frames) + int(kernel_len) - 1
        nfft = 1
        while nfft < need:
            nfft *= 2
        return nfft

    def _set_ir(self, name):
        from amp_presets import ir_samples

        text = str(name or "").strip()
        if not text:
            self._cab_bank = ("", None, {})
            self.ir = ""
            return
        kernel = np.ascontiguousarray(ir_samples(text), dtype=np.float32)
        spectra = {}
        for frames in (128, 256, 512, 1024):
            nfft = self._cab_nfft(frames, kernel.size)
            if nfft in spectra:
                continue
            padded = np.zeros(nfft, dtype=np.float32)
            padded[: kernel.size] = kernel
            spectra[nfft] = np.fft.rfft(padded)
        # One assignment so the callback never sees a name without its spectra.
        self._cab_bank = (text, kernel, spectra)
        self.ir = text

    def _update_wah_coeffs(self, force=False):
        """RBJ constant-peak-gain bandpass for wah / sweeping EQ."""
        freq = float(np.clip(self.wah_freq, 120.0, min(12000.0, self.rate * 0.45)))
        q = float(np.clip(self.wah_q, 0.4, 16.0))
        key = (round(freq, 2), round(q, 3))
        if not force and key == self._wah_coeff_key and self._wah_coeffs is not None:
            return
        w0 = 2.0 * np.pi * freq / float(self.rate)
        cos_w0 = np.cos(w0)
        sin_w0 = np.sin(w0)
        alpha = sin_w0 / (2.0 * q)
        b0 = alpha
        b1 = 0.0
        b2 = -alpha
        a0 = 1.0 + alpha
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha
        inv_a0 = 1.0 / a0
        self._wah_coeffs = (
            np.float32(b0 * inv_a0),
            np.float32(b1 * inv_a0),
            np.float32(b2 * inv_a0),
            np.float32(a1 * inv_a0),
            np.float32(a2 * inv_a0),
        )
        self._wah_coeff_key = key

    def _apply_octave_down(self, source):
        """Classic OC-2 style analog sub-octave divider (-1 octave) for playing bass parts on guitar."""
        mix = float(np.clip(self.octave_down, 0.0, 1.0))
        if mix <= 1e-4 or source.size == 0:
            return source
        track_a = np.float32(np.exp(-2.0 * np.pi * 220.0 / float(self.rate)))
        track_b = np.float32(1.0) - track_a
        sub_a = np.float32(np.exp(-2.0 * np.pi * 165.0 / float(self.rate)))
        sub_b = np.float32(1.0) - sub_a
        lp1 = self._oct_lp1
        prev = self._oct_prev
        sign = self._oct_sign
        sub1 = self._oct_sub1
        sub2 = self._oct_sub2
        out = np.empty_like(source)
        dry_gain = np.float32(1.0 - 0.82 * mix)
        wet_gain = np.float32(1.35 * mix)
        for i, x0 in enumerate(source):
            lp1 = track_b * x0 + track_a * lp1
            if prev <= 0.0 and lp1 > 0.0:
                sign = -sign
            prev = lp1
            raw_sub = x0 * sign
            sub1 = sub_b * raw_sub + sub_a * sub1
            sub2 = sub_b * sub1 + sub_a * sub2
            out[i] = dry_gain * x0 + wet_gain * sub2
        self._oct_lp1 = _ftz(lp1)
        self._oct_prev = _ftz(prev)
        self._oct_sign = sign
        self._oct_sub1 = _ftz(sub1)
        self._oct_sub2 = _ftz(sub2)
        return out

    def _crowd_highpass(self, block, stage):
        """One-pole highpass. Removes the DC that full-wave rectification adds."""
        a = self._crowd_hp_a
        x1, y1 = self._crowd_hp_state[stage]
        out = np.empty_like(block)
        for i, x0 in enumerate(block):
            y0 = a * (y1 + x0 - x1)
            out[i] = y0
            x1 = x0
            y1 = y0
        self._crowd_hp_state[stage] = (_ftz(x1), _ftz(y1))
        return out

    def _apply_crowd_octave(self, source, octaves):
        """Each abs folds the wave up an octave. Highpass between folds so the next abs still bites.

        A full-wave fold keeps only 4/(3*pi) of the sine amplitude at the new
        fundamental, so without makeup gain the wet path falls ~7.5 dB per
        stage and the 0.25 dry path wins again from two octaves up. Restoring
        that factor per stage keeps every stage at the input's level.
        """
        makeup = np.float32(3.0 * np.pi / 4.0)
        # Track the input fundamental so each fold can be cleaned up before
        # the next one: a raw fold's harmonics intermodulate on the next abs
        # and, by the fourth stage, a spurious harmonic outweighs the target.
        buf = self._octup_buf
        count = int(source.shape[0])
        if count >= buf.size:
            buf[:] = source[-buf.size :]
            self._octup_fill = buf.size
        elif count:
            buf[:-count] = buf[count:]
            buf[-count:] = source
            self._octup_fill = min(buf.size, self._octup_fill + count)
        self._octup_wait += count
        if self._octup_wait >= 1024 and self._octup_fill >= 512:
            self._octup_wait = 0
            found = self._crowd_period(buf[-self._octup_fill :])
            if found:
                self._octup_period = int(found)
        period = int(self._octup_period)
        wet = source
        for stage in range(int(octaves)):
            wet = np.abs(wet)
            wet = self._crowd_highpass(wet, stage)
            wet = (wet * makeup).astype(np.float32, copy=False)
            # The makeup gain restores the fundamental but also grows the
            # waveform's peaks stage by stage; a soft knee keeps each fold
            # bounded, and the tracking bandpass below strips the harmonics
            # the knee adds before they can intermodulate on the next fold.
            clip_ceiling = np.float32(0.55 if int(octaves) >= 1 else 0.45)
            wet = (clip_ceiling * np.tanh(wet / clip_ceiling)).astype(np.float32, copy=False)
            if period:
                target = (float(self.rate) / float(period)) * float(2 ** (stage + 1))
                if target < float(self.rate) * 0.42:
                    wet = self._octup_track(
                        wet, stage, target, self._octup_track_gain(target, int(octaves) >= 1)
                    )
        if int(octaves) >= 1:
            wet_gain = np.float32(1.15)
            dry_gain = np.float32(0.08)
        else:
            wet_gain = np.float32(0.75)
            dry_gain = np.float32(0.25)
        return (dry_gain * source + wet_gain * wet).astype(np.float32, copy=False)

    def _octup_track_gain(self, freq, loud_octave=False):
        """Inverse of the tracking bandpass magnitude at its centre, capped."""
        rate = float(self.rate)
        omega = 2.0 * np.pi * float(freq) / rate
        cos_w = float(np.cos(omega))
        pole = float(np.exp(-2.0 * np.pi * min(1.35 * freq, rate * 0.45) / rate))
        lp_mag = (1.0 - pole) / np.sqrt(max(1e-9, 1.0 + pole * pole - 2.0 * pole * cos_w))
        hp_a = float(np.exp(-2.0 * np.pi * max(0.55 * freq, 20.0) / rate))
        hp_mag = hp_a * np.sqrt(2.0 - 2.0 * cos_w) / np.sqrt(max(1e-9, 1.0 + hp_a * hp_a - 2.0 * hp_a * cos_w))
        mag = float(lp_mag) ** 2 * float(hp_mag)
        cap = 5.0 if loud_octave else 4.0
        return np.float32(min(cap, 1.0 / max(mag, 0.2)))

    def _octup_track(self, block, stage, freq, gain):
        """Mild bandpass around one fold's new fundamental (2xLP + 1xHP, one-pole sections)."""
        rate = float(self.rate)
        lp_a = np.float32(1.0 - np.exp(-2.0 * np.pi * min(1.35 * freq, rate * 0.45) / rate))
        hp_a = np.float32(np.exp(-2.0 * np.pi * max(0.55 * freq, 20.0) / rate))
        lp1, lp2 = self._octup_lp[stage]
        hp_x, hp_y = self._octup_hp[stage]
        out = np.empty_like(block)
        for i, x0 in enumerate(block):
            lp1 = lp1 + lp_a * (x0 - lp1)
            lp2 = lp2 + lp_a * (lp1 - lp2)
            y0 = hp_a * (hp_y + lp2 - hp_x)
            hp_x = lp2
            hp_y = y0
            out[i] = y0 * gain
        self._octup_lp[stage] = [_ftz(lp1), _ftz(lp2)]
        self._octup_hp[stage] = [_ftz(hp_x), _ftz(hp_y)]
        return out

    def _crowd_crackle(self, count, amount):
        noise = int(self._crowd_noise) & 0xFFFFFFFF
        out = np.zeros(count, dtype=np.float32)
        scale = np.float32(0.08 * amount)
        for i in range(count):
            noise = (1664525 * noise + 1013904223) & 0xFFFFFFFF
            if noise & 0x3FF == 0:
                sample = np.float32(((noise >> 16) & 0xFFFF) / 32768.0 - 1.0)
                out[i] = sample * scale
        self._crowd_noise = noise
        return out

    def _apply_crowd_scratch(self, source, amount):
        """Read a 0.28 s ring forward, then jump the play head backward like a record scratch."""
        ring = self._crowd_scratch_ring
        n = self._crowd_scratch_n
        write = int(self._crowd_scratch_write)
        read = float(self._crowd_scratch_read)
        run = int(self._crowd_scratch_run)
        forward = max(1, int(self.rate * 0.045))
        backward = max(1, int(self.rate * 0.090))
        out = np.empty_like(source)
        span = n - 2
        for i, x0 in enumerate(source):
            ring[write % n] = x0
            write += 1
            base = write - span
            if read < base:
                read = float(base)
            if read > write - 2:
                read = float(write - 2)
            i0 = int(read) % n
            i1 = (i0 + 1) % n
            frac = np.float32(read - np.floor(read))
            out[i] = ring[i0] * (np.float32(1.0) - frac) + ring[i1] * frac
            read += 1.0
            run += 1
            if run >= forward:
                read -= float(backward)
                run = 0
        self._crowd_scratch_write = write
        self._crowd_scratch_read = read
        self._crowd_scratch_run = run
        mix = np.float32(np.clip(amount, 0.0, 1.0))
        cracked = out + self._crowd_crackle(source.shape[0], float(mix))
        return ((np.float32(1.0) - mix) * source + mix * cracked).astype(np.float32, copy=False)

    def _crowd_period(self, samples):
        window = np.asarray(samples, dtype=np.float32)
        if window.size < 256:
            return 0
        if window.size > 2048:
            window = window[-2048:]
        centered = window - np.float32(np.mean(window))
        energy = float(np.dot(centered, centered))
        if energy < 1e-5:
            return 0
        min_lag = max(8, int(self.rate / 1000.0))
        max_lag = min(int(window.size) - 2, int(self.rate / 70.0))
        if max_lag <= min_lag:
            return 0
        corr = np.correlate(centered, centered, mode="full")
        corr = corr[window.size - 1 :]
        # Normalise by overlap: raw autocorrelation favours tiny lags, which
        # made low notes (period near the window size) read as ~1000 Hz.
        corr = corr / np.arange(window.size, 0, -1, dtype=np.float64)
        # Every period multiple correlates about equally, so take the
        # earliest local peak that is nearly as strong as the best one
        # (same rule the tuner uses), not the global maximum.
        peaks = [
            lag
            for lag in range(min_lag + 1, max_lag - 1)
            if corr[lag] >= corr[lag - 1] and corr[lag] > corr[lag + 1]
        ]
        if not peaks:
            return 0
        best = max(float(corr[lag]) for lag in peaks)
        if best < 0.35 * float(corr[0]):
            return 0
        for lag in peaks:
            if float(corr[lag]) >= 0.9 * best:
                return int(lag)
        return int(peaks[0])

    def _push_crowd_pitch(self, source):
        buf = self._crowd_pitch_buf
        count = int(source.shape[0])
        if count >= buf.size:
            buf[:] = source[-buf.size :]
            self._crowd_pitch_fill = buf.size
            return
        shift = count
        buf[:-shift] = buf[shift:]
        buf[-shift:] = source
        self._crowd_pitch_fill = min(buf.size, self._crowd_pitch_fill + count)

    # -- LASER sustain -------------------------------------------------
    def _laser_push_capture(self, source):
        cap = self._laser_cap
        size = int(cap.shape[0])
        pos = int(self._laser_cap_pos)
        count = int(source.shape[0])
        if count >= size:
            cap[:] = source[-size:]
            self._laser_cap_pos = 0
            self._laser_cap_fill = size
            return
        end = pos + count
        if end <= size:
            cap[pos:end] = source
        else:
            first = size - pos
            cap[pos:] = source[:first]
            cap[: count - first] = source[first:]
        self._laser_cap_pos = end % size
        self._laser_cap_fill = min(size, self._laser_cap_fill + count)

    def _laser_flatten_envelope(self, segment):
        """Gentle slow-envelope removal so loop start/end carry even energy."""
        win = max(8, int(round(float(self.rate) * 0.015)))
        n = int(segment.shape[0])
        if n < win:
            return segment
        seg = segment.astype(np.float64, copy=False)
        nblocks = (n + win - 1) // win
        block_rms = np.empty(nblocks, dtype=np.float64)
        for b in range(nblocks):
            chunk = seg[b * win : min((b + 1) * win, n)]
            block_rms[b] = float(np.sqrt(np.mean(chunk * chunk)) + 1e-8)
        idx = np.arange(n, dtype=np.float64)
        block_pos = (idx + 0.5) / float(win) - 0.5
        block_lo = np.floor(block_pos).astype(np.int64)
        block_hi = np.minimum(block_lo + 1, nblocks - 1)
        frac = (block_pos - block_lo).astype(np.float64)
        env = (1.0 - frac) * block_rms[block_lo] + frac * block_rms[block_hi]
        gain = np.clip(env / float(np.median(env) + 1e-8), 0.5, 2.0)
        return (seg / gain).astype(np.float32)

    def _laser_freeze(self, period):
        """Build a click-free held loop from the newest captured samples.

        Short period-aligned loops (~16–30 ms) with equal-power seams and a
        flattened capture envelope avoid the slow ~11 Hz ripple from long loops.
        """
        fill = int(self._laser_cap_fill)
        target = int(self._crowd_sus_n)
        if period and period > 0:
            cycles = max(2, min(4, int(round(0.025 * float(self.rate) / float(period)))))
            length = int(cycles * period)
        else:
            length = min(target, fill)
        if length <= 0 or length > fill or length > int(self._crowd_sus_buf.shape[0]):
            return False
        cap = self._laser_cap
        start = int(self._laser_cap_pos) - length
        if start >= 0:
            segment = np.array(cap[start : start + length], dtype=np.float32)
        else:
            segment = np.concatenate((cap[start:], cap[: int(self._laser_cap_pos)]))
        segment = segment - np.float32(np.mean(segment))
        segment = self._laser_flatten_envelope(segment)
        rms_before = float(np.sqrt(np.mean(segment.astype(np.float64) ** 2)))
        if rms_before < 1e-4:
            return False
        if period and 0 < int(period) <= length // 2:
            fade = int(period)
            w = (np.arange(fade, dtype=np.float64) + 0.5) / float(fade)
            wt = np.sqrt(1.0 - w).astype(np.float32)
            wh = np.sqrt(w).astype(np.float32)
            segment[-fade:] = segment[-fade:] * wt + segment[:fade] * wh
        else:
            fade = length // 2
            if fade > 4:
                w = (np.arange(fade, dtype=np.float64) + 0.5) / float(fade)
                wt = np.cos(0.5 * np.pi * w).astype(np.float32)
                wh = np.sin(0.5 * np.pi * w).astype(np.float32)
                segment[-fade:] = segment[-fade:] * wt + segment[:fade] * wh
        rms_after = float(np.sqrt(np.mean(segment.astype(np.float64) ** 2)))
        if rms_after > 1e-6:
            scale = float(np.clip(rms_before / rms_after, 0.8, 1.25))
            segment = (segment * np.float32(scale)).astype(np.float32, copy=False)
        peak = float(np.max(np.abs(segment))) if segment.size else 0.0
        if peak > 0.55:
            segment = (segment * np.float32(0.55 / peak)).astype(np.float32, copy=False)
        self._crowd_sus_buf[:length] = segment
        self._crowd_sus_len = length
        self._crowd_sus_fill = length
        self._crowd_sus_period = int(period) if period else 0
        self._crowd_sus_pos = 0
        self._laser_hold_rms = np.float32(rms_before)
        self._laser_lp = np.float32(0.0)
        return True

    def _laser_reset_reverb(self):
        for buf in self._laser_comb_bufs:
            buf[:] = 0.0
        for buf in self._laser_ap_x:
            buf[:] = 0.0
        for buf in self._laser_ap_y:
            buf[:] = 0.0
        self._laser_comb_idx = [0, 0, 0, 0]
        self._laser_ap_idx = [0, 0]
        self._laser_comb_lp = [np.float32(0.0)] * 4

    def _laser_held_block(self, source, release=False):
        """Held loop plus Schroeder reverb (numba when available)."""
        buf = self._crowd_sus_buf
        length = int(self._crowd_sus_len)
        out = np.empty_like(source)
        if length <= 0:
            return out
        pos = int(self._crowd_sus_pos)
        gain = float(self._laser_gain)
        infade_left = int(self._laser_infade_left)
        infade_total = max(1, int(self._laser_infade_total))
        release_left = int(self._laser_release_left)
        release_total = max(1, int(self._laser_release_total))
        comb_bufs = self._laser_comb_bufs
        comb_fb = float(self._laser_comb_fb)
        comb_damp = float(self._laser_comb_damp)
        ap_x = self._laser_ap_x
        ap_y = self._laser_ap_y
        ap_g = float(self._laser_ap_g)
        wet_gain = float(self._laser_wet)
        lp_a = float(self._laser_lp_a)
        lp_state = float(self._laser_lp)
        core = _laser_hold_core_fast()
        if core is not None:
            comb_idx = np.array(self._laser_comb_idx, dtype=np.int64)
            comb_lp = np.array(self._laser_comb_lp, dtype=np.float32)
            ap_idx = np.array(self._laser_ap_idx, dtype=np.int64)
            (
                pos,
                lp_state,
                gain,
                infade_left,
                release_left,
                comb_idx,
                comb_lp,
                ap_idx,
            ) = core(
                source,
                out,
                buf,
                length,
                pos,
                lp_state,
                lp_a,
                comb_bufs,
                comb_idx,
                comb_lp,
                comb_fb,
                comb_damp,
                ap_x,
                ap_y,
                ap_idx,
                ap_g,
                wet_gain,
                gain,
                infade_left,
                infade_total,
                release_left,
                release_total,
                release,
            )
            self._laser_comb_idx = [int(x) for x in comb_idx]
            self._laser_comb_lp = [_ftz(np.float32(x)) for x in comb_lp]
            self._laser_ap_idx = [int(x) for x in ap_idx]
        else:
            comb_idx = list(self._laser_comb_idx)
            comb_lp = list(self._laser_comb_lp)
            ap_idx = list(self._laser_ap_idx)
            (
                pos,
                lp_state,
                gain,
                infade_left,
                release_left,
                comb_idx,
                comb_lp,
                ap_idx,
            ) = _laser_hold_core_py(
                source,
                out,
                buf,
                length,
                pos,
                lp_state,
                lp_a,
                comb_bufs,
                comb_idx,
                comb_lp,
                comb_fb,
                comb_damp,
                ap_x,
                ap_y,
                ap_idx,
                ap_g,
                wet_gain,
                gain,
                infade_left,
                infade_total,
                release_left,
                release_total,
                release,
            )
            self._laser_comb_idx = [int(x) for x in comb_idx]
            self._laser_comb_lp = [_ftz(np.float32(x)) for x in comb_lp]
            self._laser_ap_idx = [int(x) for x in ap_idx]
        self._crowd_sus_pos = int(pos)
        self._laser_lp = _ftz(np.float32(lp_state))
        self._laser_gain = _ftz(np.float32(gain))
        self._laser_infade_left = int(infade_left)
        self._laser_release_left = int(release_left)
        if release and release_left <= 0:
            self._laser_state = "capture"
            self._crowd_sus_looping = False
            self._crowd_sus_len = 0
            self._crowd_sus_fill = 0
            self._laser_loud = 0
            self._laser_gain = np.float32(1.0)
            self._laser_reset_reverb()
        return out

    def _laser_start_capture(self, with_outfade):
        self._laser_state = "capture"
        self._crowd_sus_looping = False
        self._laser_loud = 0
        self._laser_pitch_confirm = 0
        self._laser_infade_left = 0
        if with_outfade and self._crowd_sus_len > 0:
            self._laser_outfade_left = int(self._laser_outfade_total)
        else:
            self._laser_outfade_left = 0

    def _apply_crowd_sustain(self, source):
        """LASER sustain: freeze the sounding note and hold it forever.

        While a note sounds, its newest samples fill a capture ring. Once it
        has sounded ~110 ms a period-aligned loop is frozen and crossfaded
        in; the loop (plus artificial reverb) then plays at a constant level
        through silence. A level-jump attack, or a pitch shift over about a
        semitone confirmed on two checks, captures the new note instead.
        Turning sustain off is handled in _apply_crowd as a release fade.
        """
        if self._laser_state == "release":
            # Sustain switched back on mid-fade: resume the held note.
            self._laser_state = "hold"
            self._crowd_sus_looping = True
        self._push_crowd_pitch(source)
        self._laser_push_capture(source)
        peak = np.float32(np.max(np.abs(source))) if source.size else np.float32(0.0)
        hiss = self._laser_hiss_floor()
        env = self._crowd_sus_env
        attack = bool(peak > hiss and peak > env * np.float32(2.4) and (peak - env) > np.float32(0.03))
        env = env * np.float32(0.92) + peak * np.float32(0.08)
        self._crowd_sus_env = _ftz(env)
        # Pitch checks run every ~1024 input samples, not per block/FFT.
        self._laser_pitch_wait += int(source.shape[0])
        if self._laser_pitch_wait >= 1024 and self._crowd_pitch_fill >= 512:
            self._laser_pitch_wait = 0
            found = self._crowd_period(self._crowd_pitch_buf[-self._crowd_pitch_fill :])
            if found:
                self._laser_pitch_period = int(found)
        if self._laser_state == "hold":
            frozen = int(self._crowd_sus_period)
            period_now = int(self._laser_pitch_period)
            pitch_jump = False
            # Only a sounding input can be a new note. A decaying tail cut to
            # silence makes the period estimate jump spuriously, and that
            # must never recapture (the old code froze silence that way).
            if period_now and frozen and peak > hiss:
                semitones = abs(float(np.log2(float(period_now) / float(frozen))))
                if semitones > (1.0 / 12.0):
                    self._laser_pitch_confirm += 1
                    pitch_jump = self._laser_pitch_confirm >= 2
                else:
                    self._laser_pitch_confirm = 0
            elif peak <= hiss:
                self._laser_pitch_confirm = 0
            if attack or pitch_jump:
                self._laser_start_capture(with_outfade=True)
            else:
                return self._laser_held_block(source)
        # Capture: keep the dry note (crossfading any old held note out over
        # ~15 ms) until the new note has sounded long enough to freeze.
        if peak > hiss:
            self._laser_loud += int(source.shape[0])
        else:
            self._laser_loud = 0
        outfade = int(self._laser_outfade_left)
        out = source
        if outfade > 0 and self._crowd_sus_len > 0:
            held = self._laser_held_block(source)
            total = max(1, int(self._laser_outfade_total))
            count = int(source.shape[0])
            done = np.clip(1.0 - (float(outfade) - np.arange(count, dtype=np.float32)) / float(total), 0.0, 1.0)
            w = (done * done * (3.0 - 2.0 * done)).astype(np.float32)
            out = ((np.float32(1.0) - w) * held + w * source).astype(np.float32, copy=False)
            self._laser_outfade_left = max(0, outfade - count)
        need = max(int(self.rate * 0.11), int(self._crowd_sus_n))
        if self._laser_loud >= need and self._laser_cap_fill >= self._crowd_sus_n:
            period = int(self._laser_pitch_period)
            waited_long = self._laser_loud >= int(self.rate * 0.30)
            if (period or waited_long) and self._laser_freeze(period):
                self._laser_state = "hold"
                self._crowd_sus_looping = True
                self._laser_outfade_left = 0
                self._laser_infade_left = int(self._laser_infade_total)
                self._laser_gain = np.float32(1.0)
                self._laser_pitch_confirm = 0
                return self._laser_held_block(source)
        return out

    def _apply_crowd(self, source):
        if source.size == 0:
            return source
        octaves = int(self.crowd_octave)
        scratch = float(self.crowd_scratch)
        sustain = int(self.crowd_sustain)
        releasing = not sustain and self._crowd_sus_len > 0 and self._laser_state in ("hold", "release", "capture")
        if octaves <= 0 and scratch <= 1e-4 and sustain <= 0 and not releasing:
            self._crowd_sus_looping = False
            self._crowd_sus_fill = 0
            self._laser_state = "capture"
            self._crowd_sus_len = 0
            self._laser_loud = 0
            self._laser_outfade_left = 0
            return source
        if octaves >= 1:
            source = self._apply_crowd_octave(source, octaves)
        if scratch > 1e-4:
            source = self._apply_crowd_scratch(source, scratch)
        if sustain:
            source = self._apply_crowd_sustain(source)
        elif releasing:
            # Sustain off: held tone + reverb tail fade to dry over ~250 ms.
            if self._laser_state != "release":
                self._laser_state = "release"
                self._laser_release_left = int(self._laser_release_total)
                self._laser_infade_left = 0
            source = self._laser_held_block(source, release=True)
        else:
            self._crowd_sus_looping = False
            self._crowd_sus_fill = 0
            self._laser_state = "capture"
            self._crowd_sus_len = 0
            self._laser_loud = 0
            self._laser_outfade_left = 0
        return source

    def start_recording(self, part_id="guitar"):
        with self._rec_lock:
            self._rec_chunks = []
            self._rec_samples = 0
            self._rec_part = str(part_id or "guitar")
            self._rec_active = True

    def stop_recording(self):
        with self._rec_lock:
            self._rec_active = False
            chunks = list(self._rec_chunks)
            self._rec_chunks = []
            self._rec_samples = 0
            part = self._rec_part
        if not chunks:
            return b"", 0.0, part
        audio = np.concatenate(chunks, axis=0)
        pcm = np.clip(audio * 32767.0, -32768.0, 32767.0).astype(np.int16)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(int(pcm.shape[1]) if pcm.ndim == 2 else 1)
            wf.setsampwidth(2)
            wf.setframerate(int(self.rate))
            wf.writeframes(pcm.tobytes())
        duration = float(audio.shape[0]) / float(self.rate)
        return buf.getvalue(), round(duration, 2), part

    def recording_status(self):
        with self._rec_lock:
            return {
                "active": bool(self._rec_active),
                "part": self._rec_part,
                "seconds": round(float(self._rec_samples) / float(self.rate), 2) if self.rate else 0.0,
            }

    def start_video_take_recording(self):
        with self._vt_lock:
            self._vt_chunks = []
            self._vt_samples = 0
            self._vt_active = True

    def stop_video_take_recording(self):
        with self._vt_lock:
            self._vt_active = False
            chunks = list(self._vt_chunks)
            self._vt_chunks = []
            self._vt_samples = 0
        if not chunks:
            return b"", 0.0
        mono = np.concatenate(chunks, axis=0).astype(np.float32)
        pcm = np.clip(mono * 32767.0, -32768.0, 32767.0).astype(np.int16)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(int(self.rate))
            wf.writeframes(pcm.tobytes())
        duration = float(mono.shape[0]) / float(self.rate)
        return buf.getvalue(), round(duration, 3)

    def video_take_status(self):
        with self._vt_lock:
            return {
                "active": bool(self._vt_active),
                "seconds": round(float(self._vt_samples) / float(self.rate), 2) if self.rate else 0.0,
            }

    def _apply_wah(self, source):
        mix = float(np.clip(self.wah_mix, 0.0, 1.0))
        if mix <= 1e-4:
            return source
        self._update_wah_coeffs()
        b0, b1, b2, a1, a2 = self._wah_coeffs
        x1 = self._wah_x1
        x2 = self._wah_x2
        y1 = self._wah_y1
        y2 = self._wah_y2
        out = np.empty_like(source)
        # Per-sample biquad so XY sweeps stay stable mid-block.
        for i, x0 in enumerate(source):
            y0 = _ftz(b0 * x0 + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2)
            out[i] = y0
            x2, x1 = x1, x0
            y2, y1 = y1, y0
        self._wah_x1 = _ftz(x1)
        self._wah_x2 = _ftz(x2)
        self._wah_y1 = _ftz(y1)
        self._wah_y2 = _ftz(y2)
        # Mild makeup so high-Q sweeps stay audible into the drive stage.
        wet = out * np.float32(1.35)
        dry = source
        return (np.float32(1.0 - mix) * dry + np.float32(mix) * wet).astype(np.float32, copy=False)

    def _bandpass_coeffs(self, freq, q):
        w0 = 2.0 * np.pi * float(freq) / float(self.rate)
        alpha = np.sin(w0) / (2.0 * float(q))
        inv = 1.0 / (1.0 + alpha)
        return (
            np.float32(alpha * inv),
            np.float32(-alpha * inv),
            np.float32(-2.0 * np.cos(w0) * inv),
            np.float32((1.0 - alpha) * inv),
        )

    def _apply_autowah(self, source):
        """Envelope wah: RMS of each 32-sample slice sweeps a resonant bandpass (~400 Hz–2.5 kHz)."""
        if self.autowah < 0.5 or source.size == 0:
            return source
        mix = float(np.clip(self.aw_mix, 0.0, 1.0))
        q = float(np.clip(self.aw_q, 1.0, 12.0))
        sens = float(np.clip(self.aw_sens, 0.0, 1.0))
        rng = float(np.clip(self.aw_range, 0.0, 1.0))
        lo = 400.0
        hi = lo + (2500.0 - lo) * max(0.1, rng)
        gain = 2.0 + 28.0 * sens
        slice_len = 32
        att = 1.0 - np.exp(-slice_len / (0.004 * self.rate))
        rel = 1.0 - np.exp(-slice_len / (0.120 * self.rate))
        env = self._aw_env
        x1, x2, y1, y2 = self._aw_state
        out = np.empty_like(source)
        for start in range(0, source.size, slice_len):
            seg = source[start:start + slice_len]
            rms = float(np.sqrt(np.mean(seg * seg))) if seg.size else 0.0
            target = min(1.0, rms * gain)
            env += (target - env) * (att if target > env else rel)
            freq = lo * (hi / lo) ** env
            b0, b2, a1, a2 = self._bandpass_coeffs(freq, q)
            for i, x0 in enumerate(seg):
                y0 = _ftz(b0 * x0 + b2 * x2 - a1 * y1 - a2 * y2)
                out[start + i] = y0
                x2, x1 = x1, x0
                y2, y1 = y1, y0
        self._aw_env = env
        self._aw_state = (_ftz(x1), _ftz(x2), _ftz(y1), _ftz(y2))
        wet = out * np.float32(1.0 + 0.25 * q)
        return (np.float32(1.0 - mix) * source + np.float32(mix) * wet).astype(np.float32, copy=False)

    def _biquad(self, kind, freq, db, q=0.707):
        if abs(db) < 0.25:
            return None
        amp = 10.0 ** (db / 40.0)
        w0 = 2.0 * np.pi * float(freq) / float(self.rate)
        cos_w0 = float(np.cos(w0))
        sin_w0 = float(np.sin(w0))
        if kind == "peak":
            alpha = sin_w0 / (2.0 * q)
            b0 = 1.0 + alpha * amp
            b1 = -2.0 * cos_w0
            b2 = 1.0 - alpha * amp
            a0 = 1.0 + alpha / amp
            a1 = -2.0 * cos_w0
            a2 = 1.0 - alpha / amp
        else:
            alpha = sin_w0 / 2.0 * np.sqrt(2.0)
            root = 2.0 * np.sqrt(amp) * alpha
            if kind == "lowshelf":
                b0 = amp * ((amp + 1) - (amp - 1) * cos_w0 + root)
                b1 = 2 * amp * ((amp - 1) - (amp + 1) * cos_w0)
                b2 = amp * ((amp + 1) - (amp - 1) * cos_w0 - root)
                a0 = (amp + 1) + (amp - 1) * cos_w0 + root
                a1 = -2 * ((amp - 1) + (amp + 1) * cos_w0)
                a2 = (amp + 1) + (amp - 1) * cos_w0 - root
            else:
                b0 = amp * ((amp + 1) + (amp - 1) * cos_w0 + root)
                b1 = -2 * amp * ((amp - 1) + (amp + 1) * cos_w0)
                b2 = amp * ((amp + 1) + (amp - 1) * cos_w0 - root)
                a0 = (amp + 1) - (amp - 1) * cos_w0 + root
                a1 = 2 * ((amp - 1) - (amp + 1) * cos_w0)
                a2 = (amp + 1) - (amp - 1) * cos_w0 - root
        inv = 1.0 / a0
        return (
            np.float32(b0 * inv),
            np.float32(b1 * inv),
            np.float32(b2 * inv),
            np.float32(a1 * inv),
            np.float32(a2 * inv),
        )

    def _update_tone_coeffs(self):
        specs = (
            self._biquad("lowshelf", 120.0, (self.bass - 0.5) * 18.0),
            self._biquad("peak", 800.0, (self.mid - 0.5) * 14.0, 0.8),
            self._biquad("highshelf", 3200.0, (self.treble - 0.5) * 14.0),
            self._biquad("highshelf", 4800.0, (self.presence - 0.5) * 10.0),
        )
        self._tone_coeffs = tuple(coeff for coeff in specs if coeff is not None)

    def _apply_tone(self, source):
        coeffs = self._tone_coeffs
        if not coeffs:
            return source
        states = list(self._tone_state)
        out = source
        for index, (b0, b1, b2, a1, a2) in enumerate(coeffs):
            x1, x2, y1, y2 = states[index]
            block = np.empty_like(out)
            for i, x0 in enumerate(out):
                y0 = _ftz(b0 * x0 + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2)
                block[i] = y0
                x2 = x1
                x1 = x0
                y2 = y1
                y1 = y0
            states[index] = (_ftz(x1), _ftz(x2), _ftz(y1), _ftz(y2))
            out = block
        self._tone_state = states
        return out

    def _apply_cuts(self, source):
        low = float(self.low_cut)
        high = float(self.high_cut)
        do_hp = low > 30.0
        do_lp = high < 18000.0
        if not do_hp and not do_lp:
            return source
        hp_a = np.float32(np.exp(-2.0 * np.pi * min(low, self.rate * 0.45) / float(self.rate))) if do_hp else None
        lp_a = np.float32(np.exp(-2.0 * np.pi * min(high, self.rate * 0.45) / float(self.rate))) if do_lp else None
        hp_x = self._hp_x
        hp_y = self._hp_y
        lp_y = self._lp_y
        out = np.empty_like(source)
        for i, x0 in enumerate(source):
            sample = x0
            if do_hp:
                hp_y = hp_a * (hp_y + sample - hp_x)
                hp_x = sample
                sample = hp_y
            if do_lp:
                lp_y = (np.float32(1.0) - lp_a) * sample + lp_a * lp_y
                sample = lp_y
            out[i] = sample
        self._hp_x = _ftz(hp_x)
        self._hp_y = _ftz(hp_y)
        self._lp_y = _ftz(lp_y)
        return out

    def _apply_cab(self, source):
        bank = self._cab_bank
        if not bank or not bank[0] or self.ir_mix <= 1e-4:
            return source
        name, kernel, spectra = bank
        frames = int(source.shape[0])
        nfft = self._cab_nfft(frames, kernel.size)
        spectrum = spectra.get(nfft)
        if spectrum is None:
            padded = np.zeros(nfft, dtype=np.float32)
            padded[: kernel.size] = kernel
            spectrum = np.fft.rfft(padded)
        frame = self._cab_fft_frame.get(nfft)
        if frame is None or frame.shape[0] != nfft:
            frame = np.zeros(nfft, dtype=np.float32)
            self._cab_fft_frame[nfft] = frame
        else:
            frame.fill(0.0)
        frame[:frames] = source
        wet = np.fft.irfft(np.fft.rfft(frame) * spectrum, nfft).astype(np.float32, copy=False)
        tail = self._cab_tail
        if (
            self._cab_tail_name == name
            and isinstance(tail, np.ndarray)
            and tail.shape == wet.shape
            and tail.dtype == np.float32
        ):
            wet = np.add(wet, tail, dtype=np.float32)
        heard = self._apply_cuts(np.ascontiguousarray(wet[:frames], dtype=np.float32))
        new_tail = np.zeros(nfft, dtype=np.float32)
        if nfft > frames:
            new_tail[: nfft - frames] = wet[frames:]
        self._cab_tail = new_tail
        self._cab_tail_name = name
        mix = np.float32(np.clip(self.ir_mix, 0.0, 1.0))
        mixed = (np.float32(1.0) - mix) * source + mix * heard
        # Fixed headroom, not a per-block peak duck. Ducking the block to fit
        # a hot impulse changes gain every 5 ms and clicks.
        trim = POST_CAB_GAIN
        if name and "Dtar" in name:
            trim = np.float32(float(trim) * float(DTAR_POST_CAB_MAKEUP))
        return (mixed * trim).astype(np.float32)

    def source(self, indata):
        if indata.shape[1] < 2:
            source = indata[:, 0]
            mic = float(np.max(np.abs(source)))
            inst = 0.0
        else:
            peaks = np.max(np.abs(indata), axis=0).astype(np.float32)
            self.input_energy += (peaks - self.input_energy) * np.float32(0.15)
            mic = float(self.input_energy[0])
            inst = float(self.input_energy[1])
            if mic > max(0.02, inst * 3.0):
                source = indata[:, 0]
            else:
                source = indata[:, 1]
        self.meters["mic"] = mic
        self.meters["inst"] = inst
        peak = float(np.max(np.abs(source)))
        if peak > 0.03 and not self.signaled:
            self.signaled = True
            print(f"Input signal peak={peak:.3f} mic={mic:.3f} inst={inst:.3f}", flush=True)
        return source

    def _push_tuner(self, source):
        """Track pitch on the clean guitar, a few times a second, off the hot path's worst case."""
        n = int(source.shape[0])
        if n <= 0:
            return
        buf = self._tune_buf
        pos = self._tune_pos
        end = pos + n
        if end <= buf.size:
            buf[pos:end] = source
        else:
            first = buf.size - pos
            buf[pos:] = source[:first]
            buf[: n - first] = source[first:]
        self._tune_pos = (pos + n) % buf.size
        self._tune_fill = min(buf.size, self._tune_fill + n)
        self._tune_since += n
        peak = float(np.max(np.abs(source)))
        if peak < 0.012:
            self._tune_hold -= n
            if self._tune_hold <= 0:
                self.tuner = _idle_tuner()
            return
        if self._tune_fill < buf.size or self._tune_since < 2048:
            return
        self._tune_since = 0
        if self._tune_pos == 0:
            frame = buf
        else:
            frame = np.concatenate((buf[self._tune_pos :], buf[: self._tune_pos]))
        found = estimate_pitch(frame, self.rate)
        if found is None:
            self._tune_hold -= n
            if self._tune_hold <= 0:
                self.tuner = _idle_tuner()
            return
        if self.octave_down >= 0.5:
            found = dict(found)
            found["midi"] = max(0, int(found["midi"]) - 12)
            found["octave"] = int(found["octave"]) - 1
            found["hz"] = round(float(found["hz"]) * 0.5, 2)
            found["staff"] = staff_from_tuner(found["note"], found["octave"])
            found["octave_shifted"] = True
        self._tune_hold = int(0.35 * self.rate)
        self.tuner = found

    def _latch_flag(self, hold_name, key, active, frames, seconds):
        hold = int(getattr(self, hold_name))
        if active:
            hold = int(float(seconds) * float(self.rate))
        else:
            hold = max(0, hold - int(frames))
        setattr(self, hold_name, hold)
        self.meters[key] = 1.0 if hold else 0.0

    def _apply_volume_swell(self, source):
        """Pedal-style volume swell: log-taper fade-in after each pick."""
        if self.volume_swell <= 1e-4:
            return source
        swell_s = 0.18 + 1.02 * float(self.volume_swell)
        step = 1.0 / (swell_s * float(self.rate))
        quiet_need = max(1, int(self.rate * 0.025))
        smooth_n = max(1, int(self.rate * 0.003))
        base = 10.0 ** (-2.4)
        denom = 1.0 - base
        out = np.empty_like(source)
        progress = float(self._swell_progress)
        env = float(self._swell_env)
        prev_env = float(self._swell_prev_env)
        quiet_left = int(self._swell_quiet_left)
        armed = bool(self._swell_armed)
        smooth_left = int(self._swell_smooth_left)
        for i, x in enumerate(source):
            peak = abs(float(x))
            env = env * 0.92 + peak * 0.08
            if env < 0.018:
                quiet_left += 1
            else:
                quiet_left = 0
            if quiet_left >= quiet_need:
                armed = True
            attack = peak > max(0.045, prev_env * 2.4) and (peak - prev_env) > 0.03
            if armed and (env > 0.028 or attack):
                progress = 0.0
                smooth_left = smooth_n
                armed = False
                quiet_left = 0
            if progress < 1.0:
                progress = min(1.0, progress + step)
            raw_gain = (10.0 ** (2.4 * (progress - 1.0)) - base) / denom
            if smooth_left > 0:
                done = 1.0 - float(smooth_left) / float(smooth_n)
                raw_gain *= done * done * (3.0 - 2.0 * done)
                smooth_left -= 1
            out[i] = np.float32(float(x) * raw_gain)
            prev_env = env
        self._swell_progress = progress
        self._swell_env = _ftz(np.float32(env))
        self._swell_prev_env = _ftz(np.float32(prev_env))
        self._swell_quiet_left = quiet_left
        self._swell_armed = armed
        self._swell_smooth_left = smooth_left
        return out

    def _apply_chorus(self, source):
        if self.chorus_mix <= 1e-4:
            return source
        mix = float(self.chorus_mix)
        dry_gain = np.float32(1.0 - 0.35 * mix)
        wet_gain = np.float32(0.75 * mix)
        buf = self._chorus_buf
        size = int(buf.shape[0])
        wp = int(self._chorus_write)
        count = int(source.shape[0])
        if count <= 0:
            return source
        lfo_hz = 0.45
        two_pi = 2.0 * np.pi
        inv_rate = 1.0 / float(self.rate)
        min_delay = 0.010 * float(self.rate)
        max_delay = 0.021 * float(self.rate)
        span = max_delay - min_delay
        idx = np.arange(count, dtype=np.float64)
        phase_inc = two_pi * lfo_hz * inv_rate
        phases = float(self._chorus_phase) + phase_inc * (idx + 1.0)
        phases = np.mod(phases, two_pi)
        mod = 0.5 * (1.0 + np.sin(phases))
        delays = (min_delay + mod * span).astype(np.float64)
        write_pos = (wp + idx) % size
        read_pos = np.mod(write_pos.astype(np.float64) - delays, float(size))
        i0 = read_pos.astype(np.int64) % size
        frac = (read_pos - np.floor(read_pos)).astype(np.float32)
        i1 = (i0 + 1) % size
        wet = (np.float32(1.0) - frac) * buf[i0] + frac * buf[i1]
        x = source.astype(np.float32, copy=False)
        buf[write_pos.astype(np.int64)] = x
        out = dry_gain * x + wet_gain * wet
        self._chorus_write = int(write_pos[-1] + 1) % size
        self._chorus_phase = float(phases[-1])
        return out.astype(np.float32, copy=False)

    def _phaser_coeff(self, center_hz):
        w = np.tan(np.pi * float(center_hz) / float(self.rate))
        return np.float32((w - 1.0) / (w + 1.0))

    def _apply_phaser(self, source):
        if self.phaser_mix <= 1e-4:
            return source
        mix = float(self.phaser_mix)
        dry_gain = np.float32(1.0 - 0.45 * mix)
        wet_gain = np.float32(0.75 * mix)
        fb = _ftz(np.float32(min(0.69, 0.62 * mix)))
        phase = float(self._phaser_phase)
        lfo_hz = 0.42
        two_pi = 2.0 * np.pi
        inv_rate = 1.0 / float(self.rate)
        f_lo = 260.0
        f_hi = 2400.0
        f_ratio = f_hi / f_lo
        x1 = self._phaser_x1
        y1 = self._phaser_y1
        fb_y = self._phaser_fb_y
        out = np.empty_like(source)
        for i in range(source.shape[0]):
            phase += two_pi * lfo_hz * inv_rate
            if phase >= two_pi:
                phase -= two_pi
            mod = 0.5 * (1.0 + np.sin(phase))
            center = f_lo * (f_ratio ** mod)
            a = self._phaser_coeff(center)
            x = np.float32(source[i]) + fb * fb_y
            y = x
            for stage in range(4):
                x0 = y
                y = a * x0 + x1[stage] - a * y1[stage]
                x1[stage] = x0
                y1[stage] = y
            fb_y = y
            out[i] = dry_gain * np.float32(source[i]) + wet_gain * y
        self._phaser_phase = phase
        self._phaser_x1 = x1
        self._phaser_y1 = y1
        self._phaser_fb_y = _ftz(fb_y)
        return out

    def _distort(self, source):
        """Asymmetric soft clip at 4x, then lowpass before returning to 48 kHz.

        The old path ran tanh twice at the sample rate, and the second stage
        (tanh of 3.5x) was nearly a square wave. Those harmonics folded back
        and sounded like static on some frets.
        """
        if self.noise_gate > 1e-4 and source.size:
            peak = float(np.max(np.abs(source)))
            if peak <= float(self._laser_hiss_floor()):
                return source
        factor = _OS_FACTOR
        kernel = _OS_KERNEL
        up = np.zeros(int(source.shape[0]) * factor, dtype=np.float32)
        up[::factor] = source
        up, self._os_up_state = _stream_fir(up, kernel, self._os_up_state)
        up *= np.float32(factor)
        driven = up * np.float32(self.drive)
        shaped = driven + np.float32(0.18) * driven * np.abs(driven)
        clipped = np.tanh(shaped).astype(np.float32)
        clipped, self._os_down_state = _stream_fir(clipped, kernel, self._os_down_state)
        return np.ascontiguousarray(clipped[::factor], dtype=np.float32)

    def _sync_handoff_meters(self):
        play = self.pending.snapshot()
        obs = self.obs_pending.snapshot()
        self.meters["underruns"] = play["underruns"]
        self.meters["overruns"] = play["overruns"]
        self.meters["obs_underruns"] = obs["underruns"]
        self.meters["obs_overruns"] = obs["overruns"]
        self.meters["drift_adds"] = play["drift_adds"] + obs["drift_adds"]
        self.meters["drift_drops"] = play["drift_drops"] + obs["drift_drops"]
        self.meters["drift_samples_trimmed"] = play.get("drift_samples_trimmed", 0) + obs.get(
            "drift_samples_trimmed", 0
        )
        self.meters["drift_samples_stretched"] = play.get("drift_samples_stretched", 0) + obs.get(
            "drift_samples_stretched", 0
        )
        self.meters["jitter_ms"] = play["fill_ms"]
        self.meters["jitter"] = play["fill_ratio"]
        if not self._duplex_mode and not self._native_pw_capture:
            jitter_ms = float(play.get("target_ms") or play["fill_ms"])
            self.output_latency_ms = round(_pw_playback_latency_ms(self.samplerate) + jitter_ms, 3)
        elif self._native_pw_capture:
            jitter_ms = float(play.get("target_ms") or play["fill_ms"])
            self.output_latency_ms = round(_pw_playback_latency_ms(self.samplerate) + jitter_ms, 3)
        self.meters["jitter_target_blocks"] = play.get("target_blocks", JITTER_BLOCKS_INITIAL)
        self.meters["xruns"] = self.xruns

    def _note_output_peak(self, block):
        peak = float(np.max(np.abs(block))) if block.size else 0.0
        self.meters["out"] = max(float(self.meters["out"]) * 0.85, peak)
        if peak >= 0.98:
            self._latch_flag("_out_clip_hold", "out_clip", True, 0, 0.4)
        if peak > 0.2 and not self.signaled_out:
            self.signaled_out = True
            print(f"Wrote output peak={peak:.3f}", flush=True)

    def _wait_primed(self, buffer, timeout):
        deadline = time.monotonic() + float(timeout)
        while self.running and time.monotonic() < deadline:
            if buffer.primed:
                return True
            time.sleep(0.002)
        return bool(buffer.primed)

    def render(self, indata, frames):
        source = self.source(indata).astype(np.float32, copy=False)
        self._push_tuner(source)
        raw_peak = float(np.max(np.abs(source))) if source.size else 0.0
        self.meters["in"] = max(float(self.meters["in"]) * 0.85, raw_peak)
        self._latch_flag("_in_clip_hold", "in_clip", raw_peak >= float(INPUT_CLIP_LEVEL), source.shape[0], 0.5)
        # Cheap rumble scrub: subtract a 64-sample boxcar (~1.3 ms @ 48 kHz). Vectorized, no per-sample Python.
        if source.shape[0] >= 8:
            pad = np.pad(source, (63, 0), mode="edge")
            low = np.convolve(pad, self._rumble_kernel, mode="valid")
            source = source - low
        source = self._apply_noise_gate(source)
        source = self._apply_volume_swell(source)
        # Sub-octave divider (-1 octave) so a regular guitar can track bass parts.
        source = self._apply_octave_down(source)
        # Crowd Fx rides the same headphone path: octave folds, record scratch, then a held note.
        source = self._apply_crowd(source)
        source = self._apply_harmonizer(source)
        # Manual wah, then envelope Wah Wah, both before drive.
        source = self._apply_wah(source)
        source = self._apply_autowah(source)
        distorted = self._distort(source)
        distorted = self._apply_tone(distorted)
        distorted = self._apply_phaser(distorted)
        distorted = self._apply_cab(distorted)
        distorted = self._apply_chorus(distorted)
        self.cab_peak = float(np.max(np.abs(distorted))) if distorted.size else 0.0
        self.meters["cab"] = self.cab_peak
        frames = int(distorted.shape[0])
        positions = (self.write + self.offsets[:frames]) % self.ring_size
        echo1 = self.ring[(positions - self.delay_frames) % self.ring_size]
        echo2 = self.ring[(positions - 2 * self.delay_frames) % self.ring_size]
        echo3 = self.ring[(positions - 3 * self.delay_frames) % self.ring_size]
        doubled = self.ring[(positions - self.haas_frames) % self.ring_size]
        # 0.80 + 0.45 = 1.25; scale so the Haas pair cannot exceed the dry sample.
        wide_l = (np.float32(0.80) * distorted + np.float32(0.45) * doubled) * np.float32(0.8)
        wide_r = (np.float32(0.45) * distorted + np.float32(0.80) * doubled) * np.float32(0.8)
        # echo1 + fb²·echo3 would exceed the stored sample. Divide by 1+fb² so
        # the feedback sum stays at or below the post-cab level. fb itself is
        # at most 0.9, so the repeats decay.
        feedback = np.float32(min(0.9, max(0.0, float(self.feedback))))
        feedback_sq = feedback * feedback
        wet_scale = np.float32(1.0) / (np.float32(1.0) + feedback_sq)
        wet_l = wet_scale * (echo1 + feedback_sq * echo3)
        wet_r = feedback * echo2
        dry_mix = np.float32(1.0 - self.mix)
        left = (dry_mix * wide_l + np.float32(self.mix) * wet_l) * np.float32(self.volume)
        right = (dry_mix * wide_r + np.float32(self.mix) * wet_r) * np.float32(self.volume)
        pre_peak = 0.0
        if left.size:
            pre_peak = float(max(np.max(np.abs(left)), np.max(np.abs(right))))
        self.pre_peak = pre_peak
        self.meters["pre"] = pre_peak
        self._latch_flag(
            "_out_clip_hold",
            "out_clip",
            pre_peak > float(OUTPUT_CEILING),
            frames,
            0.4,
        )
        ears = np.column_stack((_output_limit(left), _output_limit(right))).astype(np.float32)
        if self._rec_active:
            with self._rec_lock:
                if self._rec_active and self._rec_samples < self._rec_max_samples:
                    self._rec_chunks.append(ears.copy())
                    self._rec_samples += int(ears.shape[0])
        self.ring[positions] = distorted
        self.write = (self.write + frames) % self.ring_size
        out_peak = float(np.max(np.abs(ears))) if ears.size else 0.0
        self.meters["out"] = max(float(self.meters["out"]) * 0.85, out_peak)
        return ears

    def _run_render_block(self, indata, frames):
        budget_s = float(frames) / float(self.rate) if self.rate else 0.0
        t0 = time.perf_counter()
        try:
            result = self.render(indata, frames)
        except Exception as error:
            message = f"{type(error).__name__}: {error}"
            if message != self._render_error:
                self._render_error = message
                print(f"Amp render error: {message}", file=sys.stderr, flush=True)
            self.xruns += 1
            self.meters["xruns"] = self.xruns
            result = np.zeros((frames, 2), dtype=np.float32)
        elapsed = time.perf_counter() - t0
        with self._cb_lock:
            self._cb_count += 1
            self._cb_total_s += elapsed
            if elapsed > self._cb_max_s:
                self._cb_max_s = elapsed
            if budget_s > 0.0 and elapsed > budget_s:
                self._cb_overruns += 1
        return result

    def feed_input_block(self, indata, frames, status=0):
        if status:
            self.xruns += 1
            self.meters["xruns"] = self.xruns
        result = self._run_render_block(indata, frames)
        dropped = self.pending.push(result)
        if dropped and self.pending.overruns <= 3:
            print(
                f"Playback overrun #{self.pending.overruns}: dropped {dropped} unread samples",
                flush=True,
            )
        self._sync_handoff_meters()

    def input_callback(self, indata, frames, time_info, status):
        self.feed_input_block(indata, frames, status=status)

    def duplex_callback(self, indata, outdata, frames, time_info, status):
        if status:
            self.xruns += 1
            self.meters["xruns"] = self.xruns
        ears = self._run_render_block(indata, frames)
        self.publish_obs(ears)
        block = self.headset_block(ears)
        count = min(int(frames), int(block.shape[0]), int(outdata.shape[0]))
        if count:
            outdata[:count, : block.shape[1]] = block[:count]
        if count < outdata.shape[0]:
            outdata[count:] = 0.0

    def as_ears(self, result, blocksize):
        if result.ndim == 1:
            result = np.column_stack((result, result))
        if result.shape[1] == 1:
            result = np.column_stack((result[:, 0], result[:, 0]))
        if result.shape[0] == blocksize:
            return np.ascontiguousarray(result[:, :2], dtype=np.float32)
        count = min(blocksize, result.shape[0])
        head = np.zeros((count, 2), dtype=np.float32)
        if count:
            head[:] = result[:count, :2]
        anchor = head[-1] if count else np.zeros(2, dtype=np.float32)
        return _conceal_underrun(head, blocksize, anchor)

    def headset_block(self, ears):
        left = ears[:, 0]
        right = ears[:, 1]
        block = np.empty((ears.shape[0], 2), dtype=np.float32)
        block[:, 1] = right * np.float32(0.5)
        block[:, 0] = (left + right) * np.float32(0.5)
        return block

    def _playback_block(self, ears, blocksize, channels, music, headset=False):
        if ears.shape[0] != blocksize or ears.ndim != 2 or ears.shape[1] < 2:
            ears = self.as_ears(ears, blocksize)
        if music is not None:
            bed = np.asarray(music.take(blocksize), dtype=np.float32).reshape(-1)
            if bed.shape[0] != blocksize:
                count = min(blocksize, int(bed.shape[0]))
                head = bed[:count] if count else np.zeros((0,), dtype=np.float32)
                anchor = head[-1:] if count else np.zeros((0,), dtype=np.float32)
                bed = _conceal_underrun(head.reshape(-1, 1), blocksize, anchor if count else np.zeros(1, np.float32))[:, 0]
            ears = np.column_stack(
                (
                    ears[:, 0] + np.float32(0.35) * bed,
                    ears[:, 1] + np.float32(0.35) * bed,
                )
            ).astype(np.float32)
            peak = float(np.max(np.abs(ears))) if ears.size else 0.0
            if peak > 0.98:
                ears *= np.float32(0.98 / peak)
                self._latch_flag("_out_clip_hold", "out_clip", True, 0, 0.4)
        if self._vt_active:
            with self._vt_lock:
                if self._vt_active and self._vt_samples < self._vt_max_samples:
                    mono = ((ears[:, 0] + ears[:, 1]) * np.float32(0.5)).astype(np.float32)
                    self._vt_chunks.append(mono.copy())
                    self._vt_samples += int(mono.shape[0])
        self.publish_obs(ears)
        if headset and channels > 1:
            block = self.headset_block(ears)
        elif channels > 1:
            block = ears[:, :2]
        else:
            block = ears[:, 0].reshape(-1, 1)
        return np.ascontiguousarray(block, dtype=np.float32)

    def _next_playback(self, blocksize, channels, music, headset=False):
        ears, mode = self.pending.pull(blocksize)
        if mode == "wait":
            return None, mode
        if mode == "underrun" and (self.pending.underruns <= 3 or self.pending.underruns % 25 == 0):
            print(
                f"Playback underrun #{self.pending.underruns}: faded out instead of inserting silence",
                flush=True,
            )
        block = self._playback_block(ears, blocksize, channels, music, headset=headset)
        self._note_output_peak(block)
        self._sync_handoff_meters()
        return block, mode

    def _open_output_stream_windows(self, device, rate, blocksize, channels):
        try:
            stream, active_channels, lat_s = _try_open_portaudio_output(device, rate, blocksize, channels)
            return stream, active_channels, lat_s
        except Exception as error:
            print(
                f"Could not open Windows audio output stream (device={device}, rate={rate}, "
                f"blocksize={blocksize}, channels={channels}): {error}",
                file=sys.stderr,
                flush=True,
            )
            raise

    def pump_output(self, device, rate, blocksize, channels, music=None):
        self._wait_primed(self.pending, 0.6)
        if not _is_windows():
            try:
                stream, active_channels, lat_s = _try_open_portaudio_output(
                    device, rate, blocksize, channels
                )
            except Exception as error:
                print(f"Playback stopped: {error}", file=sys.stderr, flush=True)
                self.running = False
                return
            if lat_s is not None:
                self.output_latency_ms = round(float(lat_s) * 1000.0, 3)
            with stream:
                while self.running:
                    block, mode = self._next_playback(
                        blocksize, active_channels, music, headset=True
                    )
                    if mode == "wait":
                        time.sleep(max(0.001, blocksize / float(rate) * 0.5))
                        continue
                    stream.write(block)
            return
        try:
            stream, active_channels, lat_s = self._open_output_stream_windows(
                device, rate, blocksize, channels
            )
            if lat_s is not None:
                self.output_latency_ms = round(float(lat_s) * 1000.0, 3)
        except Exception as error:
            print(f"Playback stopped: {error}", file=sys.stderr, flush=True)
            self.running = False
            return
        try:
            with stream:
                while self.running:
                    block, mode = self._next_playback(blocksize, active_channels, music, headset=True)
                    if mode == "wait":
                        time.sleep(max(0.001, blocksize / float(rate) * 0.5))
                        continue
                    stream.write(block)
        except Exception as error:
            print(f"Windows playback stream error: {error}", file=sys.stderr, flush=True)
            self.running = False

    def publish_obs(self, ears):
        heard = np.ascontiguousarray(ears * np.float32(0.5), dtype=np.float32)
        self.obs_pending.push(heard)

    def pump_obs(self, rate, blocksize):
        sink = "processed_guitar"
        frame_bytes = blocksize * 2 * 4
        while self.running:
            self._wait_primed(self.obs_pending, 0.6)
            ensure_processed_guitar_sink()
            cmd = [
                "pw-cat",
                "--playback",
                "--raw",
                "--rate",
                str(rate),
                "--channels",
                "2",
                "--channel-map",
                "FL,FR",
                "--format",
                "f32",
                "--latency",
                _pipewire_latency_spec(),
                "--volume",
                "1",
                "--target",
                sink,
                "--properties",
                "application.name=GuitarAmp",
                "-",
            ]
            print(f"OBS capture: {sink}.monitor", flush=True)
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                env=_pipewire_child_env(),
            )
            threading.Thread(target=_drain_stderr, args=(proc,), daemon=True).start()
            _widen_playback_pipe(proc.stdin.fileno(), frame_bytes)
            try:
                while self.running and proc.poll() is None:
                    heard, mode = self.obs_pending.pull(blocksize)
                    if mode == "wait":
                        time.sleep(max(0.001, blocksize / float(rate) * 0.5))
                        continue
                    if mode == "underrun" and self.obs_pending.underruns <= 3:
                        print(
                            f"OBS underrun #{self.obs_pending.underruns}: faded out instead of inserting silence",
                            flush=True,
                        )
                    try:
                        proc.stdin.write(np.ascontiguousarray(heard, dtype=np.float32).tobytes())
                    except (BrokenPipeError, OSError):
                        break
                    self._sync_handoff_meters()
            finally:
                if proc.poll() is None:
                    try:
                        proc.stdin.close()
                    except OSError:
                        pass
                    proc.terminate()
                    try:
                        proc.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            if self.running:
                print("OBS capture stopped; retrying.", flush=True)
                time.sleep(0.4)

    def pump_pipewire(self, rate, blocksize, channels, sink_query, music=None):
        frame_bytes = blocksize * channels * 4
        while self.running:
            self._wait_primed(self.pending, 0.6)
            sink = wait_for_sink(sink_query, self)
            if sink is None:
                return
            cmd = [
                "pw-cat",
                "--playback",
                "--raw",
                "--rate",
                str(rate),
                "--channels",
                str(channels),
                "--channel-map",
                "FL,FR" if channels > 1 else "MONO",
                "--format",
                "f32",
                "--latency",
                _pipewire_latency_spec(),
                "--volume",
                "1",
                "--target",
                sink,
                "--properties",
                "application.name=GuitarAmp",
                "-",
            ]
            latency_label = _pipewire_latency_spec()
            print(f"PipeWire output: {sink} ({latency_label})", flush=True)
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                env=_pipewire_child_env(),
            )
            threading.Thread(target=_drain_stderr, args=(proc,), daemon=True).start()
            _widen_playback_pipe(proc.stdin.fileno(), frame_bytes)
            try:
                while self.running and proc.poll() is None:
                    block, mode = self._next_playback(blocksize, channels, music, headset=False)
                    if mode == "wait":
                        time.sleep(max(0.001, blocksize / float(rate) * 0.5))
                        continue
                    try:
                        proc.stdin.write(block.tobytes())
                    except (BrokenPipeError, OSError):
                        break
            finally:
                if proc.poll() is None:
                    try:
                        proc.stdin.close()
                    except OSError:
                        pass
                    proc.terminate()
                    try:
                        proc.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            if self.running:
                self.signaled_out = False
                print("PipeWire output stopped; retrying.", flush=True)
                time.sleep(0.4)


def list_pipewire_sink_names():
    result = subprocess.run(["pactl", "list", "short", "sinks"], capture_output=True, text=True, check=False)
    names = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            names.append(parts[1])
    return names


def _is_usable_playback_sink(name):
    lowered = name.lower()
    return not any(marker in lowered for marker in _UNUSABLE_SINK_MARKERS)


def _rank_sink_name(name):
    lowered = name.lower()
    if "pro-output" in lowered:
        return 0
    if "analog" in lowered:
        return 1
    if "iec958" in lowered:
        return 2
    return 3


def _match_sink_among(names, query):
    if _blank(query):
        return None
    for name in names:
        if name == query:
            return name
    query_l = str(query).lower()
    matches = [name for name in names if query_l in name.lower()]
    if not matches:
        return None
    matches.sort(key=_rank_sink_name)
    return matches[0]


def _system_default_sink():
    result = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True, check=False)
    name = (result.stdout or "").strip()
    return name or None


def pick_playback_sink(query=None):
    """Choose a live PipeWire playback sink.

    Explicit query: match if that sink is present. A missing device, including
    an unplugged Logitech headset, falls back instead of failing.
    Auto order: system default sink, then a connected Logitech headset, then
    Scarlett/Focusrite out, then the first non-dummy sink.
    """
    names = list_pipewire_sink_names()
    usable = [name for name in names if _is_usable_playback_sink(name)]

    if not _is_auto_pw_sink(query):
        hit = _match_sink_among(names, query)
        if hit and _is_usable_playback_sink(hit):
            return hit

    default = _system_default_sink()
    if default and default in names and _is_usable_playback_sink(default):
        return default

    headsets = [name for name in usable if _looks_like_logitech_sink(name)]
    if headsets:
        headsets.sort(key=_rank_sink_name)
        return headsets[0]

    for token in ("scarlett solo", "scarlett", "focusrite"):
        preferred = [name for name in usable if token in name.lower()]
        if preferred:
            preferred.sort(key=_rank_sink_name)
            return preferred[0]

    if usable:
        return sorted(usable, key=_rank_sink_name)[0]
    return None


def wait_for_sink(query, amp):
    announced = False
    while amp.running:
        sink = resolve_pipewire_sink(query)
        if sink:
            return sink
        if not announced:
            if _is_auto_pw_sink(query):
                print("Waiting for a usable PipeWire playback sink.", flush=True)
            else:
                print(
                    f"Waiting for PipeWire sink matching '{query}' "
                    "(will use system default / Scarlett if that device is gone).",
                    flush=True,
                )
            announced = True
        time.sleep(0.4)
    return None


def resolve_pipewire_sink(query):
    """Resolve a sink query, with auto-pick and soft fallback for missing devices."""
    return pick_playback_sink(query)


class MusicBus:
    """Backing-track audio for headset channel 2. Guitar stays on channel 1."""

    def __init__(self, source_query, rate, blocksize, amp):
        self.source_query = source_query
        self.rate = rate
        self.blocksize = blocksize
        self.amp = amp
        self.pending = queue.Queue(maxsize=8)
        self.signaled = False

    def take(self, frames):
        try:
            block = self.pending.get_nowait()
        except queue.Empty:
            return np.zeros(frames, dtype=np.float32)
        if block.shape[0] == frames:
            return block
        fitted = np.zeros(frames, dtype=np.float32)
        count = min(frames, block.shape[0])
        fitted[:count] = block[:count]
        return fitted

    def run(self):
        frame_bytes = self.blocksize * 2 * 4
        announced = False
        while self.amp.running:
            source = resolve_pipewire_source(self.source_query)
            if not source:
                if not announced:
                    print(f"Waiting for music source matching '{self.source_query}'.", flush=True)
                    announced = True
                time.sleep(0.4)
                continue
            announced = False
            cmd = [
                "parec",
                "-d",
                source,
                "--format=float32le",
                "--rate",
                str(self.rate),
                "--channels",
                "2",
                "--latency-msec=20",
                "--client-name=GuitarAmpMusic",
            ]
            print(f"Music channel 2: {source}", flush=True)
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
            threading.Thread(target=_drain_stderr, args=(proc,), daemon=True).start()
            try:
                while self.amp.running and proc.poll() is None:
                    chunks = []
                    got = 0
                    while got < frame_bytes and proc.poll() is None:
                        piece = proc.stdout.read(frame_bytes - got)
                        if not piece:
                            break
                        chunks.append(piece)
                        got += len(piece)
                    raw = b"".join(chunks)
                    if len(raw) < frame_bytes:
                        break
                    stereo = np.frombuffer(raw, dtype=np.float32).reshape(-1, 2)
                    mono = np.mean(stereo, axis=1).astype(np.float32)
                    peak = float(np.max(np.abs(mono)))
                    if peak > 0.02 and not self.signaled:
                        self.signaled = True
                        print(f"Music signal peak={peak:.3f}", flush=True)
                    try:
                        self.pending.put_nowait(mono.copy())
                    except queue.Full:
                        try:
                            self.pending.get_nowait()
                        except queue.Empty:
                            pass
                        try:
                            self.pending.put_nowait(mono.copy())
                        except queue.Full:
                            pass
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            if self.amp.running:
                print("Music channel stopped; retrying.", flush=True)
                time.sleep(0.4)


def resolve_pipewire_source(query):
    result = subprocess.run(["pactl", "list", "short", "sources"], capture_output=True, text=True, check=False)
    names = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            names.append(parts[1])
    for name in names:
        if name == query:
            return name
    query_l = query.lower()
    matches = [name for name in names if query_l in name.lower()]
    return matches[0] if matches else None


def ensure_processed_guitar_sink():
    listed = subprocess.run(["pactl", "list", "short", "sinks"], capture_output=True, text=True, check=False)
    if any(line.split()[1:2] == ["processed_guitar"] for line in listed.stdout.splitlines()):
        return
    subprocess.run(
        [
            "pactl",
            "load-module",
            "module-null-sink",
            "sink_name=processed_guitar",
            "sink_properties=device.description=ProcessedGuitar",
            "rate=48000",
            "channels=2",
        ],
        capture_output=True,
        check=False,
    )


def _drain_stderr(proc):
    if proc.stderr is None:
        return
    for raw in iter(proc.stderr.readline, b""):
        line = raw.decode(errors="replace").rstrip()
        if line:
            print(line, file=sys.stderr, flush=True)


def validate_params(
    feedback,
    mix,
    volume,
    wah_mix=None,
    wah_q=None,
    wah_freq=None,
    bass=None,
    mid=None,
    treble=None,
    presence=None,
    ir_mix=None,
    low_cut=None,
    high_cut=None,
    octave_down=None,
    autowah=None,
    aw_sens=None,
    aw_range=None,
    aw_q=None,
    aw_mix=None,
    crowd_scratch=None,
    crowd_octave=None,
    crowd_sustain=None,
    volume_swell=None,
    noise_gate=None,
    harmonize_scale=None,
    harmonize_root=None,
    harmonize_mix=None,
    chorus_mix=None,
    phaser_mix=None,
):
    if not 0.0 <= feedback <= 0.9 or not 0.0 <= mix <= 1.0 or not 0.0 <= volume <= 4.0:
        raise ValueError("feedback must be 0-0.9; mix must be 0-1; volume must be 0-4")
    if wah_mix is not None and not 0.0 <= float(wah_mix) <= 1.0:
        raise ValueError("wah_mix must be 0-1")
    if wah_q is not None and not 0.4 <= float(wah_q) <= 16.0:
        raise ValueError("wah_q must be 0.4-16")
    if wah_freq is not None and not 120.0 <= float(wah_freq) <= 12000.0:
        raise ValueError("wah_freq must be 120-12000 Hz")
    for name, value in (
        ("bass", bass),
        ("mid", mid),
        ("treble", treble),
        ("presence", presence),
        ("ir_mix", ir_mix),
        ("octave_down", octave_down),
        ("autowah", autowah),
        ("aw_sens", aw_sens),
        ("aw_range", aw_range),
        ("aw_mix", aw_mix),
    ):
        if value is not None and not 0.0 <= float(value) <= 1.0:
            raise ValueError(f"{name} must be 0-1")
    if aw_q is not None and not 1.0 <= float(aw_q) <= 12.0:
        raise ValueError("aw_q must be 1-12")
    if low_cut is not None and not 20.0 <= float(low_cut) <= 800.0:
        raise ValueError("low_cut must be 20-800 Hz")
    if high_cut is not None and not 1000.0 <= float(high_cut) <= 20000.0:
        raise ValueError("high_cut must be 1000-20000 Hz")
    if crowd_scratch is not None and not 0.0 <= float(crowd_scratch) <= 1.0:
        raise ValueError("crowd_scratch must be 0-1")
    if crowd_octave is not None:
        octave = float(crowd_octave)
        if octave != int(octave) or not 0 <= int(octave) <= 4:
            raise ValueError("crowd_octave must be an integer 0-4")
    if crowd_sustain is not None and float(crowd_sustain) not in (0.0, 1.0):
        raise ValueError("crowd_sustain must be 0 or 1")
    if volume_swell is not None and not 0.0 <= float(volume_swell) <= 1.0:
        raise ValueError("volume_swell must be 0-1")
    if noise_gate is not None and not 0.0 <= float(noise_gate) <= 1.0:
        raise ValueError("noise_gate must be 0-1")
    if harmonize_scale is not None:
        scale = str(harmonize_scale).strip().lower()
        if scale not in HARMONIZE_SCALES:
            raise ValueError("harmonize_scale must be off or a supported scale name")
    if harmonize_root is not None:
        root = int(harmonize_root)
        if root != float(harmonize_root) or not 0 <= root <= 11:
            raise ValueError("harmonize_root must be an integer 0-11")
    if harmonize_mix is not None and not 0.0 <= float(harmonize_mix) <= 1.0:
        raise ValueError("harmonize_mix must be 0-1")
    if chorus_mix is not None and not 0.0 <= float(chorus_mix) <= 1.0:
        raise ValueError("chorus_mix must be 0-1")
    if phaser_mix is not None and not 0.0 <= float(phaser_mix) <= 1.0:
        raise ValueError("phaser_mix must be 0-1")


class AmpSession:
    """Runs the amp in background threads until stop() is called."""

    def __init__(self):
        self._lock = threading.Lock()
        self.amp = None
        self._input_stream = None
        self._threads = []
        self._error = None
        self.config = {}
        self._audio_io = {}

    @property
    def running(self):
        with self._lock:
            return self.amp is not None and self.amp.running

    def status(self):
        idle_audio = {
            "samplerate": self.config.get("rate"),
            "blocksize": self.config.get("blocksize"),
            "input_latency_ms": self._audio_io.get("input_latency_ms"),
            "output_latency_ms": self._audio_io.get("output_latency_ms"),
            "audio_path": self._audio_io.get("audio_path"),
            "total_latency_ms": self._audio_io.get("total_latency_ms"),
            "jitter_target_blocks": self._audio_io.get("jitter_target_blocks"),
            "callback_avg_ms": 0.0,
            "callback_max_ms": 0.0,
            "overruns": 0,
        }
        with self._lock:
            if not self.amp:
                return {
                    "running": False,
                    "error": self._error,
                    "config": self.config,
                    **idle_audio,
                }
            meters = dict(self.amp.meters)
            tuner = dict(self.amp.tuner)
            jitter = self.amp.pending.snapshot()
            rate = int(self.config.get("rate") or self.amp.samplerate or 48000)
            blocksize = int(self.config.get("blocksize") or self.amp.blocksize or 256)
            total_ms = compose_total_latency_ms(
                self.amp.audio_path,
                rate,
                blocksize,
                self._audio_io.get("input_latency_ms") or self.amp.input_latency_ms,
                self._audio_io.get("output_latency_ms") or self.amp.output_latency_ms,
                jitter,
            )
            out = {
                "running": self.amp.running,
                "error": self._error,
                "config": self.config,
                "params": self.amp.params_snapshot(),
                "meters": meters,
                "tuner": tuner,
                "recording": self.amp.recording_status(),
                "audio_path": self.amp.audio_path,
                "total_latency_ms": total_ms,
                "jitter_target_blocks": jitter.get("target_blocks"),
            }
            out.update(self.amp.callback_diagnostics())
            audio_io = dict(self._audio_io)
            audio_io["audio_path"] = self.amp.audio_path
            audio_io["total_latency_ms"] = total_ms
            audio_io["jitter_target_blocks"] = jitter.get("target_blocks")
            audio_io["input_latency_ms"] = audio_io.get("input_latency_ms") or self.amp.input_latency_ms
            audio_io["output_latency_ms"] = audio_io.get("output_latency_ms") or self.amp.output_latency_ms
            out.update(audio_io)
            return out

    def start_take(self, part_id="guitar"):
        with self._lock:
            if not self.amp or not self.amp.running:
                return False
            self.amp.start_recording(part_id)
            return True

    def stop_take(self):
        with self._lock:
            if not self.amp:
                return b"", 0.0, ""
            return self.amp.stop_recording()

    def start_video_take_audio(self) -> bool:
        with self._lock:
            if not self.amp or not self.amp.running:
                return False
            self.amp.start_video_take_recording()
            return True

    def stop_video_take_audio(self):
        with self._lock:
            if not self.amp:
                return b"", 0.0
            return self.amp.stop_video_take_recording()

    def apply_params(self, **kwargs):
        with self._lock:
            if not self.amp:
                raise RuntimeError("Amp is not running.")
            # Treat explicit None as "leave unchanged" (WS/REST often pass all keys).
            feedback = kwargs["feedback"] if kwargs.get("feedback") is not None else self.amp.feedback
            mix = kwargs["mix"] if kwargs.get("mix") is not None else self.amp.mix
            volume = kwargs["volume"] if kwargs.get("volume") is not None else self.amp.volume
            wah_mix = kwargs["wah_mix"] if kwargs.get("wah_mix") is not None else self.amp.wah_mix
            wah_q = kwargs["wah_q"] if kwargs.get("wah_q") is not None else self.amp.wah_q
            wah_freq = kwargs["wah_freq"] if kwargs.get("wah_freq") is not None else self.amp.wah_freq
            bass = kwargs["bass"] if kwargs.get("bass") is not None else self.amp.bass
            mid = kwargs["mid"] if kwargs.get("mid") is not None else self.amp.mid
            treble = kwargs["treble"] if kwargs.get("treble") is not None else self.amp.treble
            presence = kwargs["presence"] if kwargs.get("presence") is not None else self.amp.presence
            ir_mix = kwargs["ir_mix"] if kwargs.get("ir_mix") is not None else self.amp.ir_mix
            low_cut = kwargs["low_cut"] if kwargs.get("low_cut") is not None else self.amp.low_cut
            high_cut = kwargs["high_cut"] if kwargs.get("high_cut") is not None else self.amp.high_cut
            octave_down = kwargs["octave_down"] if kwargs.get("octave_down") is not None else self.amp.octave_down
            autowah = kwargs["autowah"] if kwargs.get("autowah") is not None else self.amp.autowah
            aw_sens = kwargs["aw_sens"] if kwargs.get("aw_sens") is not None else self.amp.aw_sens
            aw_range = kwargs["aw_range"] if kwargs.get("aw_range") is not None else self.amp.aw_range
            aw_q = kwargs["aw_q"] if kwargs.get("aw_q") is not None else self.amp.aw_q
            aw_mix = kwargs["aw_mix"] if kwargs.get("aw_mix") is not None else self.amp.aw_mix
            crowd_scratch = kwargs["crowd_scratch"] if kwargs.get("crowd_scratch") is not None else self.amp.crowd_scratch
            crowd_octave = kwargs["crowd_octave"] if kwargs.get("crowd_octave") is not None else self.amp.crowd_octave
            crowd_sustain = kwargs["crowd_sustain"] if kwargs.get("crowd_sustain") is not None else self.amp.crowd_sustain
            volume_swell = kwargs["volume_swell"] if kwargs.get("volume_swell") is not None else self.amp.volume_swell
            noise_gate = kwargs["noise_gate"] if kwargs.get("noise_gate") is not None else self.amp.noise_gate
            harmonize_scale = (
                kwargs["harmonize_scale"]
                if kwargs.get("harmonize_scale") is not None
                else self.amp.harmonize_scale
            )
            harmonize_root = (
                kwargs["harmonize_root"] if kwargs.get("harmonize_root") is not None else self.amp.harmonize_root
            )
            harmonize_mix = (
                kwargs["harmonize_mix"] if kwargs.get("harmonize_mix") is not None else self.amp.harmonize_mix
            )
            chorus_mix = kwargs["chorus_mix"] if kwargs.get("chorus_mix") is not None else self.amp.chorus_mix
            phaser_mix = kwargs["phaser_mix"] if kwargs.get("phaser_mix") is not None else self.amp.phaser_mix
            validate_params(
                feedback,
                mix,
                volume,
                wah_mix=wah_mix,
                wah_q=wah_q,
                wah_freq=wah_freq,
                bass=bass,
                mid=mid,
                treble=treble,
                presence=presence,
                ir_mix=ir_mix,
                low_cut=low_cut,
                high_cut=high_cut,
                octave_down=octave_down,
                autowah=autowah,
                aw_sens=aw_sens,
                aw_range=aw_range,
                aw_q=aw_q,
                aw_mix=aw_mix,
                crowd_scratch=crowd_scratch,
                crowd_octave=crowd_octave,
                crowd_sustain=crowd_sustain,
                volume_swell=volume_swell,
                noise_gate=noise_gate,
                harmonize_scale=harmonize_scale,
                harmonize_root=harmonize_root,
                harmonize_mix=harmonize_mix,
                chorus_mix=chorus_mix,
                phaser_mix=phaser_mix,
            )
            self.amp.apply_params(**kwargs)

    def start(self, config):
        with self._lock:
            if self.amp and self.amp.running:
                raise RuntimeError("Amp is already running.")
            self._error = None
        validate_params(
            config["feedback"],
            config["mix"],
            config["volume"],
            wah_mix=config.get("wah_mix", 0.0),
            wah_q=config.get("wah_q", 5.0),
            wah_freq=config.get("wah_freq", 900.0),
            bass=config.get("bass", 0.5),
            mid=config.get("mid", 0.5),
            treble=config.get("treble", 0.5),
            presence=config.get("presence", 0.5),
            ir_mix=config.get("ir_mix", 0.0),
            low_cut=config.get("low_cut", 80.0),
            high_cut=config.get("high_cut", 8000.0),
            octave_down=config.get("octave_down", 0.0),
            autowah=config.get("autowah", 0.0),
            aw_sens=config.get("aw_sens", 0.6),
            aw_range=config.get("aw_range", 0.7),
            aw_q=config.get("aw_q", 5.0),
            aw_mix=config.get("aw_mix", 0.8),
            crowd_scratch=config.get("crowd_scratch", 0.0),
            crowd_octave=config.get("crowd_octave", 0),
            crowd_sustain=config.get("crowd_sustain", 0),
            volume_swell=config.get("volume_swell", 0.0),
            noise_gate=config.get("noise_gate", 0.25),
            harmonize_scale=config.get("harmonize_scale", "off"),
            harmonize_root=config.get("harmonize_root", 4),
            harmonize_mix=config.get("harmonize_mix", 0.0),
            chorus_mix=config.get("chorus_mix", 0.0),
            phaser_mix=config.get("phaser_mix", 0.0),
        )
        rate = int(config.get("rate", 48000))
        blocksize = select_session_blocksize(config, rate)
        input_device, output_device, dev_meta = resolve_audio_devices(config)
        pw_sink = dev_meta["pw_sink"]
        input_info = sd.query_devices(input_device)
        input_channels = input_stream_channels(input_info)
        if pw_sink:
            resolved = resolve_pipewire_sink(pw_sink)
            if resolved:
                output_label = f"PipeWire: {resolved}"
            elif _is_auto_pw_sink(pw_sink):
                output_label = "PipeWire: auto (system default / headset)"
            else:
                output_label = f"PipeWire sink matching '{pw_sink}' (fallback if missing)"
            output_channels = 2
            output_device = None
        else:
            output_info = sd.query_devices(output_device)
            output_channels = 2 if output_info["max_output_channels"] >= 2 else 1
            output_label = f"{output_info['name']} ({output_channels} ch)"
        amp = FastAmp(
            rate,
            config["delay_ms"],
            config["feedback"],
            config["mix"],
            config["drive"],
            config["volume"],
            wah_freq=float(config.get("wah_freq", 900.0)),
            wah_q=float(config.get("wah_q", 5.0)),
            wah_mix=float(config.get("wah_mix", 0.0)),
            bass=float(config.get("bass", 0.5)),
            mid=float(config.get("mid", 0.5)),
            treble=float(config.get("treble", 0.5)),
            presence=float(config.get("presence", 0.5)),
            ir=str(config.get("ir") or ""),
            ir_mix=float(config.get("ir_mix", 0.0)),
            low_cut=float(config.get("low_cut", 80.0)),
            high_cut=float(config.get("high_cut", 8000.0)),
            preset=str(config.get("preset") or ""),
            octave_down=float(config.get("octave_down", 0.0)),
            autowah=float(config.get("autowah", 0.0)),
            aw_sens=float(config.get("aw_sens", 0.6)),
            aw_range=float(config.get("aw_range", 0.7)),
            aw_q=float(config.get("aw_q", 5.0)),
            aw_mix=float(config.get("aw_mix", 0.8)),
            crowd_scratch=float(config.get("crowd_scratch", 0.0)),
            crowd_octave=int(round(float(config.get("crowd_octave", 0)))),
            crowd_sustain=int(config.get("crowd_sustain", 0) or 0),
            volume_swell=float(config.get("volume_swell", 0.0) or 0.0),
            noise_gate=float(config.get("noise_gate", 0.25)),
            harmonize_scale=str(config.get("harmonize_scale") or "off"),
            harmonize_root=int(config.get("harmonize_root", 4)),
            harmonize_mix=float(config.get("harmonize_mix", 0.0)),
            chorus_mix=float(config.get("chorus_mix", 0.0)),
            phaser_mix=float(config.get("phaser_mix", 0.0)),
        )
        amp.blocksize = blocksize
        amp.samplerate = rate
        amp.pending.retarget_for_blocksize(blocksize)
        amp.obs_pending.retarget_for_blocksize(blocksize)
        print(f"LASER hold render: {laser_render_backend_label()}", flush=True)
        try:
            warmup_laser_numba(blocksize=blocksize, rate=rate)
        except Exception as error:
            global _LASER_HOLD_FAST
            _LASER_HOLD_FAST = False
            print(
                f"LASER warmup skipped ({type(error).__name__}: {error}); amp will use Python hold.",
                flush=True,
            )
        use_duplex = (
            not _is_windows()
            and pw_sink
            and not config.get("music_source")
            and _pulse_duplex_device_index() is not None
        )
        if config.get("music_source") and pw_sink:
            print(
                "Background music active: skipping PipeWire-native capture "
                "(split capture + pw playback keeps music on channel 2).",
                flush=True,
            )
        stored = {
            "device": dev_meta["device"],
            "auto_detected": dev_meta["auto_detected"],
            "input_device": dev_meta["input_device"],
            "output_device": dev_meta["output_device"],
            "pw_sink": pw_sink,
            "music_source": config.get("music_source"),
            "rate": rate,
            "blocksize": blocksize,
            "input_name": input_info["name"],
            "output_label": output_label,
        }
        stored.update(amp.params_snapshot())

        input_ready = threading.Event()
        input_fail = [None]
        input_query = (
            config.get("input_device")
            or dev_meta.get("input_device")
            or dev_meta.get("device")
        )

        def run_capture():
            nonlocal amp
            gc_was = gc.isenabled()
            try:
                gc.disable()
                if (
                    not _is_windows()
                    and pw_sink
                    and not config.get("music_source")
                    and _pw_cat_capabilities().get("record")
                ):
                    pw_src = resolve_pulse_guitar_source(input_query)
                    if pw_src:
                        try:
                            cap_ch = min(2, int(input_channels))
                            frame_bytes = blocksize * cap_ch * 4
                            amp._native_pw_capture = True
                            amp.audio_path = "pipewire-native"
                            amp.pending.set_initial_target_blocks(JITTER_BLOCKS_MIN)
                            in_ms = round(_pw_quantum_latency_ms(rate), 3)
                            amp.input_latency_ms = in_ms
                            label = f"PipeWire native: {pw_src} ({cap_ch} ch)"
                            print(
                                "Audio path: pipewire-native "
                                "(pw-cat record → DSP → pw-cat playback)",
                                flush=True,
                            )
                            print(
                                f"PipeWire capture: {pw_src} ({_pipewire_latency_spec()})",
                                flush=True,
                            )
                            with self._lock:
                                self.config["input_name"] = label
                                stored["input_name"] = label
                                self._audio_io.update(
                                    {
                                        "input_latency_ms": in_ms,
                                        "audio_path": amp.audio_path,
                                    }
                                )
                            input_ready.set()
                            latency = _pipewire_latency_spec()
                            while amp.running:
                                cmd = _build_pw_cat_record_cmd(pw_src, rate, cap_ch, latency)
                                proc = subprocess.Popen(
                                    cmd,
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE,
                                    bufsize=0,
                                    env=_pipewire_child_env(),
                                )
                                threading.Thread(
                                    target=_drain_stderr, args=(proc,), daemon=True
                                ).start()
                                try:
                                    while amp.running and proc.poll() is None:
                                        raw = proc.stdout.read(frame_bytes)
                                        if not raw or len(raw) < frame_bytes:
                                            if not amp.running:
                                                break
                                            continue
                                        flat = np.frombuffer(raw, dtype=np.float32)
                                        if cap_ch == 1:
                                            mono = flat.reshape(-1, 1)
                                            indata = np.column_stack(
                                                (mono[:, 0] * np.float32(0.02), mono[:, 0])
                                            ).astype(np.float32)
                                        else:
                                            indata = flat.reshape(-1, cap_ch).astype(np.float32)
                                        amp.feed_input_block(indata, blocksize)
                                finally:
                                    if proc.poll() is None:
                                        proc.terminate()
                                        try:
                                            proc.wait(timeout=1)
                                        except subprocess.TimeoutExpired:
                                            proc.kill()
                                if amp.running:
                                    print("PipeWire capture stopped; retrying.", flush=True)
                                    time.sleep(0.35)
                            return
                        except Exception as error:
                            amp._native_pw_capture = False
                            amp.audio_path = "unknown"
                            print(
                                f"PipeWire native capture failed ({error}); "
                                "trying next I/O path.",
                                flush=True,
                            )
                    else:
                        print("No PipeWire guitar source resolved; trying next I/O path.", flush=True)
                if use_duplex:
                    try:
                        sink = resolve_pipewire_sink(pw_sink)
                        if sink:
                            os.environ["PULSE_SINK"] = sink
                            print(f"Pulse playback sink: {sink}", flush=True)
                        pw_src = resolve_pulse_guitar_source(input_query)
                        if pw_src:
                            os.environ["PULSE_SOURCE"] = pw_src
                            print(f"Pulse capture source: {pw_src}", flush=True)
                        dev = _pulse_duplex_device_index()
                        dev_info = sd.query_devices(dev)
                        in_ch = min(input_channels, int(dev_info.get("max_input_channels") or 2))
                        out_ch = min(output_channels, int(dev_info.get("max_output_channels") or 2))
                        stream, lat_in, lat_out = _try_open_pulse_duplex_stream(
                            dev,
                            in_ch,
                            out_ch,
                            rate,
                            blocksize,
                            amp.duplex_callback,
                        )
                        amp._duplex_mode = True
                        amp.audio_path = "pulse-duplex"
                        with stream:
                            if lat_in is not None:
                                amp.input_latency_ms = round(float(lat_in) * 1000.0, 3)
                            if lat_out is not None:
                                amp.output_latency_ms = round(float(lat_out) * 1000.0, 3)
                            fill_ms = 1000.0 * blocksize / float(rate)
                            amp.output_latency_ms = round(
                                float(amp.output_latency_ms or 0.0) + fill_ms * 0.5, 3
                            )
                            label = f"Pulse duplex in/out ({in_ch}/{out_ch} ch)"
                            with self._lock:
                                self.config["input_name"] = label
                                stored["input_name"] = label
                                self._audio_io.update(
                                    {
                                        "input_latency_ms": amp.input_latency_ms,
                                        "output_latency_ms": amp.output_latency_ms,
                                        "audio_path": amp.audio_path,
                                    }
                                )
                            print(
                                f"Audio path: pulse-duplex "
                                f"(in={amp.input_latency_ms} ms out≈{amp.output_latency_ms} ms)",
                                flush=True,
                            )
                            input_ready.set()
                            while amp.running:
                                time.sleep(0.2)
                        return
                    except Exception as error:
                        amp._duplex_mode = False
                        print(
                            f"Duplex Pulse failed ({error}); using split capture + PipeWire playback.",
                            flush=True,
                        )
                if _is_windows():
                    stream, input_label, lat_s = _open_windows_input_stream(
                        input_device,
                        input_channels,
                        rate,
                        blocksize,
                        amp.input_callback,
                    )
                    amp.audio_path = "windows-wasapi"
                else:
                    stream, input_label, lat_s = _open_linux_input_stream(
                        input_device,
                        input_channels,
                        rate,
                        blocksize,
                        amp.input_callback,
                        input_query=input_query,
                    )
                    if pw_sink:
                        amp.audio_path = "split-pw"
                    else:
                        amp.audio_path = "alsa-direct"
                with stream:
                    if lat_s is not None:
                        input_ms = round(float(lat_s) * 1000.0, 3)
                        amp.input_latency_ms = input_ms
                        with self._lock:
                            self._audio_io["input_latency_ms"] = input_ms
                    with self._lock:
                        self.config["input_name"] = input_label
                        stored["input_name"] = input_label
                        self._audio_io["audio_path"] = amp.audio_path
                    print(f"Audio path: {amp.audio_path}", flush=True)
                    print(
                        f"Input stream latency: {amp.input_latency_ms} ms (blocksize={blocksize}, rate={rate})",
                        flush=True,
                    )
                    input_ready.set()
                    while amp.running:
                        time.sleep(0.2)
            except Exception as error:
                input_fail[0] = error
                with self._lock:
                    self._error = str(error)
                amp.running = False
                input_ready.set()
            finally:
                if gc_was:
                    gc.enable()

        def run_pipewire_if_needed():
            input_ready.wait(timeout=3.0)
            if not amp.running or amp._duplex_mode:
                return
            amp.pump_pipewire(rate, blocksize, output_channels, pw_sink, music)

        music = None
        threads = []
        if config.get("music_source") and not _is_windows():
            if output_channels < 2:
                raise RuntimeError("Background music needs a stereo headset.")
            music = MusicBus(config["music_source"], rate, blocksize, amp)
            threads.append(threading.Thread(target=music.run, daemon=True))
        if pw_sink:
            threads.append(threading.Thread(target=run_pipewire_if_needed, daemon=True))
        elif output_device is not None:
            threads.append(
                threading.Thread(
                    target=amp.pump_output,
                    args=(output_device, rate, blocksize, output_channels, music),
                    daemon=True,
                )
            )
        if not _is_windows():
            threads.append(threading.Thread(target=amp.pump_obs, args=(rate, blocksize), daemon=True))
        threads.append(threading.Thread(target=run_capture, daemon=True))
        with self._lock:
            self.amp = amp
            self.config = stored
            self._threads = threads
        for thread in threads:
            thread.start()
        if not input_ready.wait(timeout=2.5):
            self.stop()
            raise RuntimeError("Timed out opening audio input.")
        if input_fail[0] is not None:
            self.stop()
            raise RuntimeError(str(input_fail[0]))
        with self._lock:
            input_label = self.config.get("input_name", f"{input_info['name']} ({input_channels} ch)")
        if _is_windows():
            print("Windows WASAPI Guitar Amp (UI session)", flush=True)
        else:
            print("Fast Direct ALSA Guitar Amp (UI session)", flush=True)
        print(f"Input:  {input_label}", flush=True)
        print(f"Output: {output_label}", flush=True)
        with self._lock:
            jitter = self.amp.pending.snapshot() if self.amp else {}
            total_ms = compose_total_latency_ms(
                self.amp.audio_path if self.amp else None,
                rate,
                blocksize,
                self._audio_io.get("input_latency_ms"),
                self._audio_io.get("output_latency_ms"),
                jitter,
            )
            self._audio_io.update(
                {
                    "samplerate": rate,
                    "blocksize": blocksize,
                    "audio_path": self.amp.audio_path if self.amp else None,
                    "total_latency_ms": total_ms,
                    "jitter_target_blocks": jitter.get("target_blocks"),
                }
            )

    def stop(self):
        with self._lock:
            amp = self.amp
            if not amp:
                return
            amp.running = False
            self.amp = None
        for thread in self._threads:
            thread.join(timeout=2.0)
        self._threads = []