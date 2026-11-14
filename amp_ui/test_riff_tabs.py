"""Famous riff tab data: layout, pitch verification, preset slots."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

from amp_presets import engine_params, get_preset, list_presets  # noqa: E402
from guitar_amp_engine import validate_params  # noqa: E402

RIFF_TABS = REPO / "amp_ui" / "static" / "practice" / "riff_tabs.json"
STRING_LABELS = ("e", "B", "G", "D", "A", "E")
STRING_PREFIXES = tuple(f"{s}|" for s in STRING_LABELS)

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

# Standard E open-string MIDI (E2=40 … e6=64 simplified as pitch class + octave)
OPEN_MIDI_STANDARD = {
    "e": 64,
    "B": 59,
    "G": 55,
    "D": 50,
    "A": 45,
    "E": 40,
}

FRET_RE = re.compile(r"(\d+)")

PITCH_TOKEN = re.compile(r"^[A-G](?:#|♭|b)?(?:-?\d+)?$")


def _parse_tuning_offset(tuning: str) -> int:
    text = (tuning or "").strip().lower()
    if "e♭" in text or "e\u266d" in text or "eb" in text or "eflat" in text.replace(" ", ""):
        return -1
    if "drop d" in text:
        return 0  # handled per-string below
    return 0


def _open_midi(label: str, tuning: str) -> int:
    if "drop d" in (tuning or "").lower() and label == "E":
        return 38  # D2
    return OPEN_MIDI_STANDARD[label] + _parse_tuning_offset(tuning)


def _midi_to_token(midi: int) -> str:
    name = NOTE_NAMES[midi % 12]
    octave = midi // 12 - 1
    return f"{name}{octave}"


def _parse_tab_lines(tab: str) -> list[str]:
    lines = [line.rstrip() for line in str(tab).strip().splitlines() if line.strip()]
    assert len(lines) == 6
    return lines


def _columns_from_tab(lines: list[str]) -> int:
    """Number of character columns after the label prefix on the first line."""
    body = lines[0].split("|", 1)[1] if "|" in lines[0] else lines[0][2:]
    return len(body)


def tab_pitch_sequence(tab: str, tuning: str) -> list[str]:
    """Ordered list of sounded pitches (left→right), skipping rests/dashes."""
    lines = _parse_tab_lines(tab)
    width = _columns_from_tab(lines)
    frets_by_string: list[list[int | None]] = []
    for line in lines:
        assert "|" in line
        content = line.split("|", 1)[1]
        row: list[int | None] = [None] * width
        for match in FRET_RE.finditer(content):
            fret = int(match.group(1))
            col = match.start()
            if 0 <= col < width:
                row[col] = fret
        frets_by_string.append(row)
    pitches: list[str] = []
    for col in range(width):
        # Bass → treble within a column (pedal riffs read more naturally).
        for str_idx in range(5, -1, -1):
            label = STRING_LABELS[str_idx]
            fret = frets_by_string[str_idx][col]
            if fret is not None:
                midi = _open_midi(label, tuning) + fret
                pitches.append(_midi_to_token(midi))
    return pitches


def _normalize_pitch_token(token: str) -> str:
    token = token.replace("♭", "b").replace("#", "#")
    if not PITCH_TOKEN.match(token):
        return token
    # Normalize Bb vs A# for matching — keep spellings from riff_pitches
    return token


def pitches_contain(sequence: list[str], pattern: list[str]) -> bool:
    """True if pattern appears as a subsequence in sequence (spellings must match)."""
    if not pattern:
        return True
    idx = 0
    for pitch in sequence:
        if pitch == pattern[idx]:
            idx += 1
            if idx == len(pattern):
                return True
    return False


@pytest.fixture(scope="module")
def riff_data():
    raw = json.loads(RIFF_TABS.read_text(encoding="utf-8"))
    return raw.get("riffs") or []


def test_riff_tabs_file_loads():
    assert RIFF_TABS.is_file()
    data = json.loads(RIFF_TABS.read_text(encoding="utf-8"))
    assert data.get("version") == 1
    assert len(data.get("riffs") or []) == 17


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
        "riff_pitches",
    }
    for entry in riff_data:
        missing = required - set(entry)
        assert not missing, (entry.get("song"), missing)
        assert entry["difficulty"] in ("Easy", "Medium", "Hard")
        assert isinstance(entry["riff_pitches"], list) and len(entry["riff_pitches"]) >= 3


def test_riff_tab_layout_invariants(riff_data):
    for entry in riff_data:
        lines = _parse_tab_lines(entry["tab"])
        for line, prefix in zip(lines, STRING_PREFIXES):
            assert line.startswith(prefix), (entry["song"], line)
        bodies = [line[len(prefix) :] for line in lines]
        assert len({len(b) for b in bodies}) == 1, (entry["song"], [len(b) for b in bodies])
        # Bar lines align across strings at same columns
        pipe_cols = None
        for body in bodies:
            cols = {i for i, ch in enumerate(body) if ch == "|"}
            if pipe_cols is None:
                pipe_cols = cols
            else:
                assert cols == pipe_cols, entry["song"]


def test_riff_tab_pitches_match_derived_sequence(riff_data):
    for entry in riff_data:
        sounded = tab_pitch_sequence(entry["tab"], entry["tuning"])
        pattern = entry["riff_pitches"]
        assert pitches_contain(sounded, pattern), (
            entry["song"],
            pattern,
            sounded[: max(20, len(pattern))],
        )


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