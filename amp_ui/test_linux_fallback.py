#!/usr/bin/env python3
"""Hardware-free Linux PipeWire/Pulse input fallback tests.

Run from the repo root: python3 amp_ui/test_linux_fallback.py
"""

import os
import subprocess
import sys
import threading
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
os.environ["AMP_GATE_OFF"] = "1"

import guitar_amp_engine as engine  # noqa: E402

PACTL_SOURCES = (
    "0\talsa_output.pci-builtin.HDMI.monitor\tPipeWire\ts32le 2ch 48000Hz\n"
    "1\talsa_input.pci-builtin.Microphone\tPipeWire\ts16le 2ch 48000Hz\n"
    "2\talsa_input.usb-Focusrite_Scarlett_Solo-00.analog-stereo\tPipeWire\ts32le 2ch 48000Hz\n"
)

MIC_NAME = "alsa_input.usb-Focusrite_Scarlett_Solo_3rd_Gen-00.input-1"
INST_NAME = "alsa_input.usb-Focusrite_Scarlett_Solo_3rd_Gen-00.input-2"
DIRECT_NAME = "alsa_input.usb-Focusrite_Scarlett_Solo_3rd_Gen-00.Direct_Scarlett_Solo_USB"

PACTL_SCARLETT_SPLIT_SHORT = (
    f"0\t{MIC_NAME}\tPipeWire\ts32le 2ch 48000Hz\n"
    f"1\t{INST_NAME}\tPipeWire\ts32le 2ch 48000Hz\n"
    f"2\t{DIRECT_NAME}\tPipeWire\ts32le 2ch 48000Hz\n"
)

PACTL_SCARLETT_SPLIT_FULL = f"""Source #0
\tName: {MIC_NAME}
\tDescription: Input 1 Mic - Scarlett Solo (3rd Gen.)
\tProperties:
\t\tnode.description = "Input 1 Mic - Scarlett Solo (3rd Gen.)"
\t\tdevice.product.name = "Scarlett Solo 3rd Gen"

Source #1
\tName: {INST_NAME}
\tDescription: Input 2 Inst/Line - Scarlett Solo (3rd Gen.)
\tProperties:
\t\tnode.description = "Input 2 Inst/Line - Scarlett Solo (3rd Gen.)"
\t\tdevice.product.name = "Scarlett Solo 3rd Gen"

Source #2
\tName: {DIRECT_NAME}
\tDescription: Direct Scarlett Solo USB - Scarlett Solo (3rd Gen.)
\tProperties:
\t\tnode.description = "Direct Scarlett Solo USB - Scarlett Solo (3rd Gen.)"
\t\tdevice.product.name = "Scarlett Solo 3rd Gen"
"""

PACTL_SCARLETT_MIC_DIRECT_SHORT = (
    f"0\t{MIC_NAME}\tPipeWire\ts32le 2ch 48000Hz\n"
    f"1\t{DIRECT_NAME}\tPipeWire\ts32le 2ch 48000Hz\n"
)

PACTL_SCARLETT_MIC_DIRECT_FULL = f"""Source #0
\tName: {MIC_NAME}
\tDescription: Input 1 Mic - Scarlett Solo (3rd Gen.)
\tProperties:
\t\tnode.description = "Input 1 Mic - Scarlett Solo (3rd Gen.)"
\t\tdevice.product.name = "Scarlett Solo 3rd Gen"

Source #1
\tName: {DIRECT_NAME}
\tDescription: Direct Scarlett Solo USB - Scarlett Solo (3rd Gen.)
\tProperties:
\t\tnode.description = "Direct Scarlett Solo USB - Scarlett Solo (3rd Gen.)"
\t\tdevice.product.name = "Scarlett Solo 3rd Gen"
"""


def _fake_pactl_scarlett_split(short_text, full_text):
    def _fake_pactl(*args, **kwargs):
        argv = args[0] if args else kwargs.get("args")
        if len(argv) >= 4 and argv[:4] == ["pactl", "list", "short", "sources"]:
            return subprocess.CompletedProcess(argv, 0, short_text, "")
        if len(argv) >= 3 and argv[:3] == ["pactl", "list", "sources"]:
            return subprocess.CompletedProcess(argv, 0, full_text, "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    return _fake_pactl

HOSTAPIS = [{"name": "ALSA"}, {"name": "PulseAudio"}]

DEVICES = [
    {
        "name": "Scarlett Solo USB: Audio (hw:2,0)",
        "hostapi": 0,
        "max_input_channels": 2,
        "max_output_channels": 2,
    },
    {
        "name": "pulse",
        "hostapi": 1,
        "max_input_channels": 32,
        "max_output_channels": 32,
    },
]


def _mock_query_devices(devices):
    def _query(index=None):
        if index is None:
            return devices
        return devices[int(index)]

    return _query


class _DummyStream:
    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_resolve_pulse_guitar_source_prefers_inst_line_over_mic():
    with (
        mock.patch.object(engine.sys, "platform", "linux"),
        mock.patch(
            "guitar_amp_engine.subprocess.run",
            side_effect=_fake_pactl_scarlett_split(
                PACTL_SCARLETT_SPLIT_SHORT,
                PACTL_SCARLETT_SPLIT_FULL,
            ),
        ),
    ):
        picked = engine.resolve_pulse_guitar_source()
    assert picked == INST_NAME


def test_resolve_pulse_guitar_source_direct_beats_mic_without_inst():
    with (
        mock.patch.object(engine.sys, "platform", "linux"),
        mock.patch(
            "guitar_amp_engine.subprocess.run",
            side_effect=_fake_pactl_scarlett_split(
                PACTL_SCARLETT_MIC_DIRECT_SHORT,
                PACTL_SCARLETT_MIC_DIRECT_FULL,
            ),
        ),
    ):
        picked = engine.resolve_pulse_guitar_source()
    assert picked == DIRECT_NAME


def test_input_stream_channels_scarlett_solo_two_channels():
    info = {
        "name": "Scarlett Solo USB: Audio (hw:0,0)",
        "max_input_channels": 2,
    }
    assert engine.input_stream_channels(info) == 2


def test_auto_select_scarlett_pulse_when_alsa_stale():
    stale_devices = [
        {
            "name": "HDA Intel PCH: ALC892 Analog (hw:1,0)",
            "hostapi": 0,
            "max_input_channels": 2,
            "max_output_channels": 2,
        },
        {
            "name": "pulse",
            "hostapi": 1,
            "max_input_channels": 32,
            "max_output_channels": 32,
        },
    ]

    def _fake_pactl(*args, **kwargs):
        argv = args[0] if args else kwargs.get("args")
        if len(argv) >= 4 and argv[:4] == ["pactl", "list", "short", "sources"]:
            return subprocess.CompletedProcess(argv, 0, PACTL_SOURCES, "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    old_pulse = os.environ.pop("PULSE_SOURCE", None)
    try:
        with (
            mock.patch.object(engine.sys, "platform", "linux"),
            mock.patch.object(engine.sd, "query_hostapis", return_value=HOSTAPIS),
            mock.patch.object(engine.sd, "query_devices", side_effect=_mock_query_devices(stale_devices)),
            mock.patch("guitar_amp_engine.subprocess.run", side_effect=_fake_pactl),
        ):
            idx = engine.auto_select_scarlett("input", 1)
        assert idx == 1
        assert os.environ.get("PULSE_SOURCE") == (
            "alsa_input.usb-Focusrite_Scarlett_Solo-00.analog-stereo"
        )
    finally:
        if old_pulse is None:
            os.environ.pop("PULSE_SOURCE", None)
        else:
            os.environ["PULSE_SOURCE"] = old_pulse


def test_open_linux_input_stream_pulse_fallback():
    alsa_err = RuntimeError("Error opening InputStream: Device unavailable [PaErrorCode -9985]")
    calls = []

    def _fake_input_stream(**kwargs):
        calls.append(kwargs)
        if kwargs.get("device") == 0:
            raise alsa_err
        return _DummyStream(**kwargs)

    def _fake_pactl(*args, **kwargs):
        argv = args[0] if args else kwargs.get("args")
        if len(argv) >= 4 and argv[:4] == ["pactl", "list", "short", "sources"]:
            return subprocess.CompletedProcess(argv, 0, PACTL_SOURCES, "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    old_pulse = os.environ.pop("PULSE_SOURCE", None)
    try:
        with (
            mock.patch.object(engine.sys, "platform", "linux"),
            mock.patch.object(engine.sd, "query_hostapis", return_value=HOSTAPIS),
            mock.patch.object(engine.sd, "query_devices", side_effect=_mock_query_devices(DEVICES)),
            mock.patch.object(engine.sd, "InputStream", side_effect=_fake_input_stream),
            mock.patch("guitar_amp_engine.subprocess.run", side_effect=_fake_pactl),
        ):
            stream, label, lat_s = engine._open_linux_input_stream(
                0,
                2,
                48000,
                512,
                lambda *a, **k: None,
                input_query="scarlett",
            )
        assert isinstance(stream, _DummyStream)
        assert os.environ.get("PULSE_SOURCE") == (
            "alsa_input.usb-Focusrite_Scarlett_Solo-00.analog-stereo"
        )
        assert "PipeWire/Pulse" in label
        assert "Focusrite_Scarlett_Solo" in label or "Scarlett" in label
        assert calls[-1]["device"] == 1
        assert calls[-1]["channels"] == 2
        assert calls[0].get("latency") == "low"
        assert lat_s is None or lat_s >= 0.0
    finally:
        if old_pulse is None:
            os.environ.pop("PULSE_SOURCE", None)
        else:
            os.environ["PULSE_SOURCE"] = old_pulse


def test_amp_session_linux_input_fallback_updates_name():
    alsa_err = RuntimeError("Error opening InputStream: Device unavailable [PaErrorCode -9985]")
    opened = threading.Event()

    def _fake_input_stream(**kwargs):
        if kwargs.get("device") == 0:
            raise alsa_err
        opened.set()
        return _DummyStream(**kwargs)

    def _fake_pactl(*args, **kwargs):
        argv = args[0] if args else kwargs.get("args")
        if len(argv) >= 4 and argv[:4] == ["pactl", "list", "short", "sources"]:
            return subprocess.CompletedProcess(argv, 0, PACTL_SOURCES, "")
        if len(argv) >= 4 and argv[:4] == ["pactl", "list", "short", "sinks"]:
            return subprocess.CompletedProcess(argv, 0, "0\talsa_output.usb-Logi\tPipeWire\n", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    with (
        mock.patch.object(engine.sys, "platform", "linux"),
        mock.patch.object(engine.sd, "query_hostapis", return_value=HOSTAPIS),
        mock.patch.object(engine.sd, "query_devices", side_effect=_mock_query_devices(DEVICES)),
        mock.patch.object(engine.sd, "InputStream", side_effect=_fake_input_stream),
        mock.patch.object(engine.sd, "default", device=(0, None)),
        mock.patch("guitar_amp_engine.subprocess.run", side_effect=_fake_pactl),
        mock.patch.object(engine.FastAmp, "pump_pipewire", lambda *a, **k: None),
        mock.patch.object(engine.FastAmp, "pump_obs", lambda *a, **k: None),
        mock.patch.object(engine, "auto_select_scarlett", return_value=0),
    ):
        sess = engine.AmpSession()
        sess.start(
            {
                "drive": 18.0,
                "delay_ms": 380.0,
                "feedback": 0.35,
                "mix": 0.30,
                "volume": 0.35,
                "blocksize": 256,
            }
        )
        try:
            assert sess.running is True
            assert opened.wait(timeout=2.0)
            assert "PipeWire/Pulse" in sess.config["input_name"]
            assert os.environ.get("PULSE_SOURCE") == (
                "alsa_input.usb-Focusrite_Scarlett_Solo-00.analog-stereo"
            )
        finally:
            sess.stop()


def test_amp_session_linux_input_all_fail_raises():
    def _always_fail(**kwargs):
        raise RuntimeError("Error opening InputStream: Device unavailable [PaErrorCode -9985]")

    def _fake_pactl(*args, **kwargs):
        argv = args[0] if args else kwargs.get("args")
        if len(argv) >= 4 and argv[:4] == ["pactl", "list", "short", "sources"]:
            return subprocess.CompletedProcess(argv, 0, PACTL_SOURCES, "")
        if len(argv) >= 4 and argv[:4] == ["pactl", "list", "short", "sinks"]:
            return subprocess.CompletedProcess(argv, 0, "0\talsa_output.usb-Logi\tPipeWire\n", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    with (
        mock.patch.object(engine.sys, "platform", "linux"),
        mock.patch.object(engine.sd, "query_hostapis", return_value=HOSTAPIS),
        mock.patch.object(engine.sd, "query_devices", side_effect=_mock_query_devices(DEVICES)),
        mock.patch.object(engine.sd, "InputStream", side_effect=_always_fail),
        mock.patch.object(engine.sd, "default", device=(0, None)),
        mock.patch("guitar_amp_engine.subprocess.run", side_effect=_fake_pactl),
        mock.patch.object(engine.FastAmp, "pump_pipewire", lambda *a, **k: None),
        mock.patch.object(engine.FastAmp, "pump_obs", lambda *a, **k: None),
        mock.patch.object(engine, "auto_select_scarlett", return_value=0),
    ):
        sess = engine.AmpSession()
        try:
            sess.start(
                {
                    "drive": 18.0,
                    "delay_ms": 380.0,
                    "feedback": 0.35,
                    "mix": 0.30,
                    "volume": 0.35,
                    "blocksize": 256,
                }
            )
            raise AssertionError("expected RuntimeError")
        except RuntimeError as error:
            assert "-9985" in str(error) or "Device unavailable" in str(error)
        assert sess.running is False


def main():
    tests = [
        test_resolve_pulse_guitar_source_prefers_inst_line_over_mic,
        test_resolve_pulse_guitar_source_direct_beats_mic_without_inst,
        test_input_stream_channels_scarlett_solo_two_channels,
        test_auto_select_scarlett_pulse_when_alsa_stale,
        test_open_linux_input_stream_pulse_fallback,
        test_amp_session_linux_input_fallback_updates_name,
        test_amp_session_linux_input_all_fail_raises,
    ]
    for test in tests:
        test()
        print(f"ok {test.__name__}")
    print(f"{len(tests)} tests passed")


if __name__ == "__main__":
    main()