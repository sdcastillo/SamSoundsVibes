"""Famous riff tab data and Barracuda (Heart Gallop) preset validation."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

from amp_presets import engine_params, get_preset, list_presets  # noqa: E402
from guitar_amp_engine import validate_params  # noqa: E402

RIFF_TABS = REPO / "amp_ui" / "static" / "practice" / "riff_tabs.json"
STRING_PREFIXES = ("e|", "B|", "G|", "D|", "A|", "E|")


@pytest.fixture(scope="module")
def riff_data():
    raw = json.loads(RIFF_TABS.read_text(encoding="utf-8"))
    return raw.get("riffs") or []


def test_riff_tabs_file_loads():
    assert RIFF_TABS.is_file()
    data = json.loads(RIFF_TABS.read_text(encoding="utf-8"))
    assert data.get("version") == 1
    assert len(data.get("riffs") or []) >= 10


def test_every_riff_tab_entry_has_required_fields(riff_data):
    required = {
        "preset_slot",
        "song",
        "artist",
        "riff_name",
        "tuning",
        "key",
        "tempo_bpm",
        "difficulty",
        "tab",
        "tip",
    }
    for entry in riff_data:
        missing = required - set(entry)
        assert not missing, (entry.get("song"), missing)
        assert entry["difficulty"] in ("Easy", "Medium", "Hard")


def test_riff_tab_ascii_has_six_strings(riff_data):
    for entry in riff_data:
        lines = [line for line in str(entry["tab"]).strip().splitlines() if line.strip()]
        assert len(lines) == 6, (entry["song"], len(lines))
        for line, prefix in zip(lines, STRING_PREFIXES):
            assert line.startswith(prefix), (entry["song"], line)


def test_riff_tabs_preset_slots_exist(riff_data):
    slots = {int(row["slot"]) for row in list_presets()["presets"]}
    for entry in riff_data:
        assert int(entry["preset_slot"]) in slots, entry["song"]


def test_barracuda_heart_gallop_preset_loads():
    preset = get_preset(slot=239)
    assert preset["name"] == "Barracuda (Heart Gallop)"
    params = engine_params(preset)
    validate_params(
        params["feedback"],
        params["mix"],
        params["volume"],
        noise_gate=params["noise_gate"],
        chorus_mix=params["chorus_mix"],
        phaser_mix=params["phaser_mix"],
    )
    assert float(params["phaser_mix"]) == 0.0
    assert float(params["chorus_mix"]) == 0.0
    assert float(params["crowd_octave"]) == 0
    assert float(params["low_cut"]) >= 120.0
    assert float(params["delay_ms"]) < 120.0