#!/usr/bin/env python3
"""Hardware-free Windows MVP tests: fcntl guard, WASAPI selection, DSP, and controller spawn/stop.

Run from the repo root: python3 amp_ui/test_windows_mvp.py
"""

import contextlib
import importlib
import io
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
os.environ["AMP_GATE_OFF"] = "1"

import guitar_amp_engine as engine  # noqa: E402
from amp_ui import server  # noqa: E402


HOSTAPIS = [
    {"name": "MME"},
    {"name": "Windows DirectSound"},
    {"name": "Windows WASAPI"},
    {"name": "Windows WDM-KS"},
]

DEVICES = [
    {"name": "Microsoft Sound Mapper - Output", "hostapi": 0, "max_input_channels": 0, "max_output_channels": 2},
    {"name": "Scarlett Solo USB", "hostapi": 0, "max_input_channels": 2, "max_output_channels": 2},
    {"name": "Headset Earphone (Logitech USB Headset)", "hostapi": 0, "max_input_channels": 1, "max_output_channels": 2},
    {"name": "Speakers (Realtek High Definition Audio)", "hostapi": 2, "max_input_channels": 0, "max_output_channels": 2},
    {"name": "Analogue 1 + 2 (Focusrite USB Audio)", "hostapi": 2, "max_input_channels": 2, "max_output_channels": 2},
    {"name": "Scarlett Solo USB", "hostapi": 2, "max_input_channels": 1, "max_output_channels": 2},
    {"name": "Headset Earphone (Logitech USB Headset)", "hostapi": 2, "max_input_channels": 1, "max_output_channels": 2},
    {"name": "Line (BEHRINGER UMC202HD)", "hostapi": 0, "max_input_channels": 2, "max_output_channels": 2},
    {"name": "Line (BEHRINGER UMC202HD)", "hostapi": 2, "max_input_channels": 2, "max_output_channels": 2},
]


def _mock_query_devices(devices):
    def _query(index=None):
        if index is None:
            return devices
        return devices[int(index)]

    return _query


def test_import_without_fcntl():
    had_fcntl = "fcntl" in sys.modules
    orig_fcntl = sys.modules.get("fcntl")
    try:
        sys.modules["fcntl"] = None
        reloaded = importlib.reload(engine)
        assert reloaded.fcntl is None
        reloaded._widen_playback_pipe(1, 4096)
    finally:
        if had_fcntl:
            sys.modules["fcntl"] = orig_fcntl
        else:
            sys.modules.pop("fcntl", None)
        importlib.reload(engine)


def test_effective_pw_sink_windows():
    with mock.patch.object(engine.sys, "platform", "win32"):
        assert engine.effective_pw_sink({}) is None
        assert engine.effective_pw_sink({"pw_sink": "@auto"}) is None
        assert engine.effective_pw_sink({"pw_sink": "alsa_output.foo"}) is None
    with mock.patch.object(engine.sys, "platform", "linux"):
        assert engine.effective_pw_sink({}) == engine.DEFAULT_PW_SINK


def test_windows_device_selection_and_no_pactl():
    def _forbid_subprocess(*args, **kwargs):
        raise AssertionError(f"subprocess.run should not be called on Windows: {args}")

    with (
        mock.patch.object(engine.sys, "platform", "win32"),
        mock.patch.object(engine.sd, "query_hostapis", return_value=HOSTAPIS),
        mock.patch.object(engine.sd, "query_devices", side_effect=_mock_query_devices(DEVICES)),
        mock.patch.object(engine.sd, "default", types.SimpleNamespace(device=(5, 6))),
        mock.patch.object(engine.subprocess, "run", side_effect=_forbid_subprocess),
    ):
        in_idx, out_idx, meta = engine.resolve_audio_devices({})
        assert in_idx == 5  # WASAPI Scarlett Solo USB
        assert out_idx == 6  # Windows default output (Logitech WASAPI)
        assert meta["pw_sink"] is None
        assert meta["auto_detected"] is True
        assert meta["output_device"] == "Headset Earphone (Logitech USB Headset)"

        # When default output is unset (-1), prefer WASAPI headset over speakers and MME.
        with mock.patch.object(engine.sd, "default", types.SimpleNamespace(device=(-1, -1))):
            in_idx2, out_idx2, _ = engine.resolve_audio_devices({})
            assert in_idx2 == 5
            assert out_idx2 == 6

        # Explicit output query prefers WASAPI over MME.
        assert engine.choose_device("Logitech", 1, "output") == 6
        assert engine.choose_device("BEHRINGER", 1, "input") == 8

    # Focusrite Windows name without "scarlett" or "(hw:"/"usb" tokens: still wins via WASAPI.
    focusrite_only = [
        {"name": "Speakers (Realtek High Definition Audio)", "hostapi": 0, "max_input_channels": 0, "max_output_channels": 2},
        {"name": "Analogue 1 + 2 (Focusrite USB Audio)", "hostapi": 0, "max_input_channels": 2, "max_output_channels": 2},
        {"name": "Analogue 1 + 2 (Focusrite USB Audio)", "hostapi": 2, "max_input_channels": 2, "max_output_channels": 2},
        {"name": "Speakers (Realtek High Definition Audio)", "hostapi": 2, "max_input_channels": 0, "max_output_channels": 2},
    ]
    with (
        mock.patch.object(engine.sys, "platform", "win32"),
        mock.patch.object(engine.sd, "query_hostapis", return_value=HOSTAPIS),
        mock.patch.object(engine.sd, "query_devices", side_effect=_mock_query_devices(focusrite_only)),
        mock.patch.object(engine.sd, "default", types.SimpleNamespace(device=(-1, -1))),
    ):
        in_idx, out_idx, _ = engine.resolve_audio_devices({})
        assert in_idx == 2  # WASAPI Focusrite USB Audio
        assert out_idx == 2  # First real WASAPI output (beats MME at index 0)

    # No Scarlett/Focusrite: class-compliant USB interface without "(hw:" or "usb" still matches WASAPI first.
    behringer_only = [
        {"name": "Line (BEHRINGER UMC202HD)", "hostapi": 0, "max_input_channels": 2, "max_output_channels": 2},
        {"name": "Line (BEHRINGER UMC202HD)", "hostapi": 2, "max_input_channels": 2, "max_output_channels": 2},
    ]
    with (
        mock.patch.object(engine.sys, "platform", "win32"),
        mock.patch.object(engine.sd, "query_hostapis", return_value=HOSTAPIS),
        mock.patch.object(engine.sd, "query_devices", side_effect=_mock_query_devices(behringer_only)),
    ):
        assert engine.auto_select_scarlett("input", 1) == 1


def test_validate_and_fastamp_dsp():
    engine.validate_params(
        0.35,
        0.30,
        0.35,
        wah_mix=0.2,
        wah_q=5.0,
        wah_freq=900.0,
        bass=0.6,
        mid=0.5,
        treble=0.6,
        presence=0.5,
        ir_mix=0.0,
        low_cut=80.0,
        high_cut=8000.0,
        octave_down=0.0,
        autowah=1.0,
        aw_sens=0.6,
        aw_range=0.7,
        aw_q=5.0,
        aw_mix=0.8,
        crowd_scratch=0.0,
        crowd_octave=0,
        crowd_sustain=0,
    )
    amp = engine.FastAmp(48000, 380.0, 0.35, 0.30, 18.0, 0.35)
    t = np.arange(256, dtype=np.float64) / 48000.0
    mono = (0.25 * np.sin(2.0 * np.pi * 196.0 * t)).astype(np.float32)
    indata = np.column_stack((np.zeros(256, dtype=np.float32), mono))
    ears = amp.render(indata, 256)
    assert ears.shape == (256, 2)
    assert np.all(np.isfinite(ears))
    assert float(np.max(np.abs(ears))) <= float(engine.OUTPUT_CEILING) + 1e-3


def test_amp_session_windows_skips_obs_and_musicbus():
    import threading

    out_opened = threading.Event()

    class _DummyStream:
        def __init__(self, *args, **kwargs):
            self.writes = 0

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def write(self, block):
            self.writes += 1

    obs_called = []
    music_called = []
    out_streams = []

    def _make_out_stream(*args, **kwargs):
        stream = _DummyStream(*args, **kwargs)
        out_streams.append(kwargs)
        out_opened.set()
        return stream

    with (
        mock.patch.object(engine.sys, "platform", "win32"),
        mock.patch.object(engine.sd, "query_hostapis", return_value=HOSTAPIS),
        mock.patch.object(engine.sd, "query_devices", side_effect=_mock_query_devices(DEVICES)),
        mock.patch.object(engine.sd, "default", types.SimpleNamespace(device=(5, 6))),
        mock.patch.object(engine.sd, "InputStream", side_effect=lambda *a, **kw: _DummyStream()),
        mock.patch.object(engine.sd, "OutputStream", side_effect=_make_out_stream),
        mock.patch.object(engine.FastAmp, "pump_obs", side_effect=lambda *a, **kw: obs_called.append(True)),
        mock.patch.object(engine, "MusicBus", side_effect=lambda *a, **kw: music_called.append(True)),
        mock.patch.object(engine.subprocess, "run", side_effect=AssertionError("pactl should not run")),
    ):
        sess = engine.AmpSession()
        sess.start(
            {
                "drive": 18.0,
                "delay_ms": 380.0,
                "feedback": 0.35,
                "mix": 0.30,
                "volume": 0.35,
                "music_source": "ignored_on_windows",
                "blocksize": 256,
            }
        )
        assert sess.running is True
        assert sess.config["pw_sink"] is None
        assert out_opened.wait(timeout=2.0)
        sess.stop()
        assert sess.running is False
        assert obs_called == []
        assert music_called == []
        assert len(out_streams) >= 1
        assert out_streams[0]["device"] == 6


def test_pump_output_windows_fallback_and_failure_logging():
    amp = engine.FastAmp(48000, 380.0, 0.35, 0.30, 18.0, 0.35)
    amp.pending.push(np.zeros((amp.pending.target, 2), dtype=np.float32))
    calls = []

    class _FakeOut:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def write(self, block):
            amp.running = False

    def _flaky_output_stream(**kwargs):
        calls.append(dict(kwargs))
        if kwargs.get("latency") in ("low", 0.021):
            raise RuntimeError(f"WASAPI rejected latency={kwargs.get('latency')!r}")
        return _FakeOut()

    stderr_buf = io.StringIO()
    with (
        mock.patch.object(engine.sys, "platform", "win32"),
        mock.patch.object(engine.sd, "OutputStream", side_effect=_flaky_output_stream),
        contextlib.redirect_stderr(stderr_buf),
    ):
        amp.pump_output(6, 48000, 256, 2)
    assert len(calls) >= 2
    assert calls[0]["latency"] == "low"
    assert any("latency" not in call for call in calls)
    assert "OutputStream fallback" in stderr_buf.getvalue() or any(
        "latency" not in call for call in calls
    )

    amp2 = engine.FastAmp(48000, 380.0, 0.35, 0.30, 18.0, 0.35)
    amp2.pending.push(np.zeros((amp2.pending.target, 2), dtype=np.float32))
    stderr_fail = io.StringIO()
    with (
        mock.patch.object(engine.sys, "platform", "win32"),
        mock.patch.object(engine.sd, "OutputStream", side_effect=RuntimeError("driver exploded")),
        contextlib.redirect_stderr(stderr_fail),
    ):
        amp2.pump_output(6, 48000, 256, 2)
    assert amp2.running is False
    assert "Could not open Windows audio output stream" in stderr_fail.getvalue()


def test_server_controller_windows_spawn_stop_and_paths():
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        home_dir = tmp / "home"
        neural_dir = home_dir / "neural_guitar_controller"
        neural_dir.mkdir(parents=True)
        script = neural_dir / "riff_control.py"
        script.write_text("# stub\n", encoding="utf-8")

        fake_proc = mock.MagicMock()
        fake_proc.pid = 4242
        fake_proc.poll.return_value = None
        fake_proc.wait.side_effect = [subprocess.TimeoutExpired("python", 2), 0]
        popen_calls = []

        def _fake_popen(argv, **kwargs):
            popen_calls.append((argv, kwargs))
            return fake_proc

        orig_proc = server._controller_proc
        orig_mode = server._controller_mode
        try:
            server._controller_proc = None
            server._controller_mode = None
            with (
                mock.patch.dict(os.environ, {"RIFF_CONTROL": ""}, clear=False),
                mock.patch.object(server.Path, "home", return_value=home_dir),
                mock.patch.object(server, "REPO_ROOT", tmp / "repo"),
                mock.patch.object(server.os, "name", "nt"),
                mock.patch.object(server.subprocess, "Popen", side_effect=_fake_popen),
            ):
                found = server._riff_control_script()
                assert found == script

                server._spawn_controller(type_at_cursor=True)
                assert len(popen_calls) == 1
                argv, kwargs = popen_calls[0]
                assert argv[0] == sys.executable
                assert argv[1] == str(script)
                assert "--type" in argv
                assert "creationflags" in kwargs
                assert "start_new_session" not in kwargs

                server._stop_controller()
                fake_proc.terminate.assert_called_once()
                fake_proc.kill.assert_called_once()
                assert server._controller_proc is None
                assert server._controller_mode is None
        finally:
            server._controller_proc = orig_proc
            server._controller_mode = orig_mode


def main():
    tests = [
        test_import_without_fcntl,
        test_effective_pw_sink_windows,
        test_windows_device_selection_and_no_pactl,
        test_validate_and_fastamp_dsp,
        test_amp_session_windows_skips_obs_and_musicbus,
        test_pump_output_windows_fallback_and_failure_logging,
        test_server_controller_windows_spawn_stop_and_paths,
    ]
    for test in tests:
        test()
        print(f"ok {test.__name__}")
    print(f"{len(tests)} tests passed")


if __name__ == "__main__":
    main()
