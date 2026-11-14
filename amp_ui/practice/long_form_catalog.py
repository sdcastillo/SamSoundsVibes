#!/usr/bin/env python3
"""Expand practice tracks to long-form sonata/song arcs (progression + sections only)."""

from __future__ import annotations

import json
import math
import re
from copy import deepcopy
from pathlib import Path

from generate_backing_tracks import parse_chord, note_pc

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "static" / "practice" / "tracks.json"
BASE = Path(__file__).resolve().parent / "base_progressions.json"

_NOTE_PC = {
    "C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5,
    "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11,
}


def _chord_root_pc(symbol: str) -> int:
    root, _ = parse_chord(symbol)
    return root


def _is_minor_chord(symbol: str) -> bool:
    _, intervals = parse_chord(symbol)
    return 3 in intervals and 4 not in intervals


def _slice_cycle(cycle: list[str], start: int, length: int) -> list[str]:
    n = len(cycle)
    return [cycle[(start + i) % n] for i in range(length)]


def _repeat_to_length(chords: list[str], length: int) -> list[str]:
    if not chords:
        return []
    out: list[str] = []
    while len(out) < length:
        need = length - len(out)
        out.extend(chords[:need])
    return out[:length]


def _find_vi(cycle: list[str], tonic: str, mode: str) -> int:
    tonic_pc = note_pc(tonic)
    if mode == "major":
        target = (tonic_pc + 9) % 12
    else:
        target = (tonic_pc + 3) % 12
    for i, sym in enumerate(cycle):
        if _chord_root_pc(sym) % 12 == target:
            return i
    for i, sym in enumerate(cycle):
        if _is_minor_chord(sym):
            return i
    return len(cycle) // 2


def _find_iii_or_v(cycle: list[str], tonic: str, mode: str) -> int:
    tonic_pc = note_pc(tonic)
    if mode == "major":
        targets = ((tonic_pc + 7) % 12, (tonic_pc + 5) % 12)
    else:
        targets = ((tonic_pc + 3) % 12, (tonic_pc + 7) % 12)
    for i, sym in enumerate(cycle):
        if _chord_root_pc(sym) % 12 in targets:
            return i
    return (len(cycle) * 3) // 4


def _min_bars_for_duration(bpm: float, seconds: float = 90.0) -> int:
    return int(math.ceil(seconds * bpm / 240.0))


def target_bars(track: dict) -> int:
    bpm = float(track["bpm"])
    feel = str(track.get("feel") or "pop")
    min_b = _min_bars_for_duration(bpm, 90.0)
    if feel in ("ambient", "strings"):
        return min(48, max(36, min_b))
    if feel == "moog-classical":
        mozart = track.get("id") == "mozart-k545"
        cap = int(120 * bpm / 240.0)
        want = max(min_b, 56 if not mozart else 60)
        want = min(want, cap if cap >= min_b else min_b)
        return min(64, want)
    return min(80, max(52, min_b))


def _dyn(name: str, db: float, texture: str = "full") -> dict:
    return {"dynamic": name, "gainDb": db, "texture": texture}


def _section_lengths(part_lengths: list[int], total: int) -> list[int]:
    lengths = part_lengths[:]
    while sum(lengths) > total:
        mid = len(lengths) // 2
        if lengths[mid] > 4:
            lengths[mid] -= 1
        else:
            lengths[-1] -= 1
    while sum(lengths) < total:
        mid = len(lengths) // 2
        lengths[mid] += 1
    return lengths


def build_sonata(cycle: list[str], tonic: str, mode: str, total: int) -> tuple[list[str], list[dict], str]:
    n = len(cycle)
    half = max(4, n // 2)
    part_lengths = _section_lengths([half, half, max(8, total // 4), half, half, max(4, total // 8)], total)
    t2_start = _find_iii_or_v(cycle, tonic, mode)
    labels = [
        ("Exposition · Theme 1", 0, _dyn("forte", 2.0, "full")),
        ("Exposition · Theme 2", t2_start, _dyn("mezzo", 0.0, "medium")),
        ("Development", 0, _dyn("crescendo", 1.0, "full")),
        ("Recapitulation · Theme 1", 0, _dyn("forte", 2.5, "full")),
        ("Recapitulation · Theme 2", t2_start, _dyn("mezzo", 0.5, "medium")),
        ("Coda", 0, _dyn("piano", -5.0, "sparse")),
    ]
    prog: list[str] = []
    sections: list[dict] = []
    bar = 0
    dev_idx = 0
    for (name, start_idx, meta), length in zip(labels, part_lengths):
        if "Development" in name:
            chords = [cycle[(dev_idx + i) % n] for i in range(length)]
            dev_idx += length
        else:
            chords = _repeat_to_length(_slice_cycle(cycle, start_idx, min(length, n)), length)
        if name == "Coda" and chords:
            chords[-1] = cycle[0]
        sections.append({
            "name": name,
            "startBar": bar,
            "bars": length,
            "start": bar,
            "end": bar + length,
            **meta,
        })
        prog.extend(chords)
        bar += length
    assert len(prog) == total
    return prog, sections, "Sonata"


def build_song(cycle: list[str], tonic: str, mode: str, total: int) -> tuple[list[str], list[dict], str]:
    n = len(cycle)
    vi = _find_vi(cycle, tonic, mode)
    half = max(4, n // 2)
    part_lengths = _section_lengths([4, half, half, half, half, half, half, 4], total)
    plan = [
        ("Soft Intro", "intro", _dyn("piano", -4.0, "sparse")),
        ("Verse · Theme A", "theme", _dyn("mezzo", -1.0, "medium")),
        ("Chorus", "theme", _dyn("forte", 2.5, "full")),
        ("Verse variation", "variation", _dyn("mezzo", -0.5, "medium")),
        ("Chorus", "theme", _dyn("forte", 2.5, "full")),
        ("Bridge · contrast", "bridge", _dyn("minor theme", 1.0, "medium")),
        ("Final Chorus", "theme", _dyn("fortissimo", 3.5, "full")),
        ("Soft Outro", "outro", _dyn("piano", -5.0, "sparse")),
    ]
    prog: list[str] = []
    sections: list[dict] = []
    bar = 0
    for (name, kind, meta), length in zip(plan, part_lengths):
        if kind == "bridge":
            chords = _repeat_to_length(_slice_cycle(cycle, vi, length), length)
        elif kind in ("intro", "outro"):
            chords = _repeat_to_length(_slice_cycle(cycle, 0, min(2, n)), length)
        elif kind == "variation":
            chords = _repeat_to_length(_slice_cycle(cycle, (n // 4) % n, length), length)
        else:
            chords = _repeat_to_length(_slice_cycle(cycle, 0, min(n, length)), length)
        sections.append({
            "name": name,
            "startBar": bar,
            "bars": length,
            "start": bar,
            "end": bar + length,
            **meta,
        })
        prog.extend(chords)
        bar += length
    assert len(prog) == total
    return prog, sections, "Theme & Contrast"


def build_arc(cycle: list[str], tonic: str, mode: str, total: int) -> tuple[list[str], list[dict], str]:
    n = len(cycle)
    lengths = [max(4, total // 5)] * 5
    lengths[0] = max(4, total // 6)
    lengths[-1] = max(4, total // 6)
    while sum(lengths) > total:
        lengths[2] -= 1
    while sum(lengths) < total:
        lengths[2] += 1
    names = [
        ("Emergence", _dyn("piano", -5.0, "sparse")),
        ("Theme", _dyn("mezzo", -1.0, "medium")),
        ("Contrasting theme", _dyn("mezzo", 0.5, "medium")),
        ("Theme return", _dyn("forte", 2.0, "full")),
        ("Dissolve", _dyn("piano", -5.0, "sparse")),
    ]
    prog: list[str] = []
    sections: list[dict] = []
    bar = 0
    contrast = _find_vi(cycle, tonic, mode)
    for i, (name, meta) in enumerate(names):
        length = lengths[i]
        start_idx = 0 if i < 2 else contrast if i == 2 else 0
        chords = _repeat_to_length(_slice_cycle(cycle, start_idx % n, length), length)
        sections.append({
            "name": name,
            "startBar": bar,
            "bars": length,
            "start": bar,
            "end": bar + length,
            **meta,
        })
        prog.extend(chords)
        bar += length
    prog = prog[:total]
    sections[-1]["bars"] = total - sections[-1]["startBar"]
    sections[-1]["end"] = total
    return prog, sections, "Evolving Arc"


def expand_track(track: dict, base: list[str]) -> None:
    feel = str(track.get("feel") or "pop")
    mode = str(track.get("mode") or "major")
    tonic = str(track.get("tonic") or "C")
    total = target_bars(track)
    if feel == "moog-classical":
        prog, sections, form = build_sonata(base, tonic, mode, total)
    elif feel in ("ambient", "strings"):
        prog, sections, form = build_arc(base, tonic, mode, total)
    else:
        prog, sections, form = build_song(base, tonic, mode, total)
    track["progression"] = prog
    track["sections"] = sections
    track["form"] = form


def apply_catalog(path: Path = CATALOG, base_path: Path = BASE) -> None:
    base_data = json.loads(base_path.read_text(encoding="utf-8"))
    catalog = json.loads(path.read_text(encoding="utf-8"))
    for track in catalog["tracks"]:
        bid = track["id"]
        if bid not in base_data:
            raise KeyError(bid)
        expand_track(track, list(base_data[bid]["progression"]))
    catalog["version"] = 2
    path.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    apply_catalog()
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    print(f"{'id':<28} {'form':<20} {'bars':>4} {'bpm':>4} {'dur':>7}")
    for t in catalog["tracks"]:
        dur = len(t["progression"]) * 240 / float(t["bpm"])
        print(f"{t['id']:<28} {t.get('form','?'):<20} {len(t['progression']):>4} {t['bpm']:>4} {dur:>7.1f}")