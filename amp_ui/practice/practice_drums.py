"""Produced synthesized drums for practice backing tracks (CC0, no samples)."""

from __future__ import annotations

import math
from typing import Callable

import numpy as np

from generate_backing_tracks import SR, _at, midi_to_hz, note_pc, parse_chord, place, place_mono

from practice_mix import (
    chorus_start_bar,
    is_loud_bar,
    pink_noise,
    section_at_bar,
    texture_at_bar,
    _one_pole_lowpass,
)

ORCHESTRAL = frozenset({"moog-classical", "strings", "ambient"})
BRUSH_ONLY = frozenset({"bluegrass"})
HOUSE_FEELS = frozenset({"house"})
ELECTRONIC = frozenset({"moog-synthwave", "moog-prog", "house"})
ROCK_POP = frozenset({"rock", "pop", "moog-prog", "e-hard-rock"})


def _track_root_hz(track: dict) -> float:
    tonic = str(track.get("tonic") or "C")
    try:
        pc = note_pc(tonic)
    except ValueError:
        pc = 0
    return midi_to_hz(36 + pc)


def _soft_saturate(x: np.ndarray, drive: float = 1.15) -> np.ndarray:
    return np.tanh(x * drive) / math.tanh(drive)


def _one_pole_highpass(x: np.ndarray, sr: int, cutoff_hz: float) -> np.ndarray:
    if x.size == 0:
        return x
    low = _one_pole_lowpass(x, sr, cutoff_hz)
    return x - low


def _bp_noise(n: int, sr: int, rng: np.random.Generator, lo: float, hi: float) -> np.ndarray:
    raw = pink_noise(n, rng)
    mid = _one_pole_highpass(raw, sr, lo)
    return _one_pole_lowpass(mid, sr, hi)


def produced_kick(sr: int, rng: np.random.Generator, profile: str, root_hz: float) -> np.ndarray:
    dur = 0.26 if profile != "soft" else 0.32
    n = max(1, int(dur * sr))
    t = np.arange(n) / sr
    f0 = 118.0 if profile != "soft" else 92.0
    f1 = max(42.0, root_hz * 0.5) if profile == "soft" else 45.0
    if profile == "four4":
        f0, f1 = 125.0, 48.0
        dur = 0.22
        n = max(1, int(dur * sr))
        t = np.arange(n) / sr
    freq = f1 + (f0 - f1) * np.exp(-t * (38.0 if profile != "soft" else 22.0))
    phase = 2.0 * np.pi * np.cumsum(freq) / sr
    body = np.sin(phase) * np.exp(-t * (8.5 if profile != "soft" else 5.5))
    click_n = min(n, max(1, int(0.008 * sr)))
    click = rng.standard_normal(click_n)
    click = _one_pole_highpass(click, sr, 2200.0) * np.exp(-np.arange(click_n) / sr * 120.0)
    click = np.pad(click, (0, n - click_n))
    mix = body * (0.88 if profile != "soft" else 0.72) + click * (0.14 if profile != "soft" else 0.06)
    return _soft_saturate(mix, 1.12 if profile != "soft" else 1.05)


def produced_snare(sr: int, rng: np.random.Generator, tight: bool = False) -> np.ndarray:
    dur = 0.16 if tight else 0.2
    n = int(dur * sr)
    t = np.arange(n) / sr
    body_hz = 188.0 if tight else 196.0
    body = np.sin(2.0 * np.pi * body_hz * t) * np.exp(-t * (26.0 if tight else 20.0))
    noise = _bp_noise(n, sr, rng, 1200.0, 5200.0)
    noise *= np.exp(-t * (22.0 if tight else 16.0))
    room = np.zeros(n)
    delay = max(1, int(0.011 * sr))
    wet = noise * 0.35
    if delay < n:
        room[delay:] = wet[:-delay] * 0.22
    sig = body * 0.55 + noise * (0.65 if tight else 0.78) + room
    return _soft_saturate(sig, 1.08)


def produced_snare_brush(sr: int, rng: np.random.Generator) -> np.ndarray:
    n = int(0.14 * sr)
    t = np.arange(n) / sr
    noise = pink_noise(n, rng) * (0.5 + 0.5 * np.sin(np.pi * np.minimum(1.0, t / max(t[-1], 1e-4))))
    noise = _one_pole_highpass(noise, sr, 900.0)
    noise *= np.exp(-t * 9.0)
    return noise * 0.85


def produced_hat_closed(sr: int, rng: np.random.Generator) -> np.ndarray:
    n = max(1, int(0.052 * sr))
    t = np.arange(n) / sr
    nse = _one_pole_highpass(pink_noise(n, rng), sr, 6000.0)
    metal = 0.06 * (np.sin(2.0 * np.pi * 7200.0 * t) + np.sin(2.0 * np.pi * 9400.0 * t))
    return (nse * 0.82 + metal) * np.exp(-t * 55.0)


def produced_hat_open(sr: int, rng: np.random.Generator) -> np.ndarray:
    n = max(1, int(0.30 * sr))
    t = np.arange(n) / sr
    nse = _one_pole_highpass(pink_noise(n, rng), sr, 5500.0)
    shimmer = 0.04 * np.sin(2.0 * np.pi * 6800.0 * t)
    env = np.exp(-t * 6.5) * (1.0 - np.exp(-t / 0.004))
    return (nse * 0.75 + shimmer) * env


def produced_shaker(sr: int, rng: np.random.Generator, dur: float = 0.04) -> np.ndarray:
    n = max(1, int(dur * sr))
    t = np.arange(n) / sr
    nse = pink_noise(n, rng)
    nse = _one_pole_highpass(nse, sr, 4000.0)
    return nse * np.exp(-t * 38.0) * 0.35


def produced_timpani(sr: int, root_hz: float) -> np.ndarray:
    n = int(0.45 * sr)
    t = np.arange(n) / sr
    f0 = max(55.0, min(100.0, root_hz * 0.85))
    freq = f0 * (1.0 + 0.35 * np.exp(-t * 6.0))
    phase = 2.0 * np.pi * np.cumsum(freq) / sr
    sig = np.sin(phase) * np.exp(-t * 2.8)
    return sig * 0.62


def produced_tom(sr: int, freq: float) -> np.ndarray:
    n = int(0.24 * sr)
    t = np.arange(n) / sr
    f = freq * (1.0 + 0.55 * np.exp(-t * 14.0))
    phase = 2.0 * np.pi * np.cumsum(f) / sr
    body = np.sin(phase)
    click = _bp_noise(min(n, int(0.012 * sr)), sr, np.random.default_rng(3), 800.0, 3000.0)
    click = np.pad(click, (0, n - len(click)))
    return (body * 0.7 + click * 0.12) * np.exp(-t * 5.5)


def produced_rim(sr: int, rng: np.random.Generator) -> np.ndarray:
    n = int(0.06 * sr)
    t = np.arange(n) / sr
    tone = np.sin(2.0 * np.pi * 520.0 * t) * np.exp(-t * 35.0)
    wood = _bp_noise(n, sr, rng, 2000.0, 4500.0) * np.exp(-t * 42.0)
    return (tone * 0.4 + wood * 0.55) * 0.9


def produced_clap(sr: int, rng: np.random.Generator) -> np.ndarray:
    n = int(0.14 * sr)
    t = np.arange(n) / sr
    bursts = np.zeros(n)
    for off, g in ((0.0, 1.0), (0.009, 0.72), (0.018, 0.48)):
        idx = int(off * sr)
        if idx < n:
            bursts[idx:] += g * pink_noise(n - idx, rng)[: n - idx] * np.exp(-np.maximum(0.0, t[idx:] - off) * 32.0)
    return _one_pole_highpass(bursts, sr, 700.0) * 0.75


def produced_cymbal_swell(sr: int, rng: np.random.Generator) -> np.ndarray:
    n = int(0.55 * sr)
    t = np.arange(n) / sr
    nse = _one_pole_highpass(pink_noise(n, rng), sr, 4500.0)
    swell = (0.5 - 0.5 * np.cos(np.pi * np.minimum(1.0, t / max(t[-1], 1e-4))))
    return nse * swell * np.exp(-t * 2.2) * 0.55


def _human_ms(rng: np.random.Generator, track_id: str, bar: int, step: int) -> float:
    seed = hash((track_id, bar, step, 7)) & 0xFFFFFFFF
    r = np.random.default_rng(seed)
    return float(r.uniform(-0.009, 0.009))


def _human_gain(rng: np.random.Generator, track_id: str, bar: int, step: int, base: float) -> float:
    seed = hash((track_id, bar, step, 13)) & 0xFFFFFFFF
    r = np.random.default_rng(seed)
    return base * float(r.uniform(0.9, 1.1))


def _major_section_starts(track: dict) -> set[int]:
    out: set[int] = {0}
    for sec in track.get("sections") or []:
        name = str(sec.get("name", "")).lower()
        if any(
            k in name
            for k in (
                "chorus",
                "final",
                "recapitulation",
                "development",
                "bridge",
                "return",
                "theme return",
                "contrasting",
            )
        ):
            out.add(int(sec.get("startBar", sec.get("start", 0))))
        elif float(sec.get("gainDb", -99)) >= 2.0:
            out.add(int(sec.get("startBar", sec.get("start", 0))))
    return out


def _drum_hf_shelf(sig: np.ndarray, sr: int) -> np.ndarray:
    if sig.ndim == 1:
        low = _one_pole_lowpass(sig, sr, 9000.0)
        return low + (sig - low) * 0.62
    out = sig.copy()
    for ch in range(sig.shape[1]):
        low = _one_pole_lowpass(sig[:, ch], sr, 9000.0)
        out[:, ch] = low + (sig[:, ch] - low) * 0.62
    return out


def _drum_bus_compress(sig: np.ndarray, sr: int) -> np.ndarray:
    if sig.size == 0:
        return sig
    block = max(64, int(0.006 * sr))
    mono = np.abs(sig) if sig.ndim == 1 else np.max(np.abs(sig), axis=1)
    gains = np.ones(len(mono))
    env = float(np.max(mono)) if mono.size else 0.0
    threshold = 0.11
    for start in range(0, len(mono), block):
        end = min(len(mono), start + block)
        peak = float(np.max(mono[start:end]))
        env = env * 0.5 + peak * 0.5
        if env > threshold:
            g = (threshold / max(env, 1e-9)) ** 0.22
        else:
            g = 1.0
        gains[start:end] = g
    if sig.ndim == 1:
        return sig * gains
    return sig * gains[:, None]


def _place_drum(
    bus: np.ndarray,
    sig: np.ndarray,
    sample: int,
    gain: float,
    pan: float,
    stereo: bool,
    track_id: str,
    bar: int,
    step: int,
    sr: int,
) -> None:
    off = int(round(sample + _human_ms(np.random.default_rng(0), track_id, bar, step) * sr))
    g = _human_gain(np.random.default_rng(0), track_id, bar, step, gain)
    if stereo:
        place(bus, sig, off, pan=pan, gain=g)
    else:
        place_mono(bus, sig, off, gain=g)


class ProducedKit:
    def __init__(self, sr: int, rng: np.random.Generator, track: dict, feel: str) -> None:
        self.sr = sr
        self.rng = rng
        self.track = track
        self.feel = feel
        self.tid = str(track.get("id") or "x")
        root = _track_root_hz(track)
        prof = "soft" if feel in ORCHESTRAL or feel == "moog-swell" else "four4" if feel in HOUSE_FEELS else "punchy"
        self.kick = produced_kick(sr, rng, prof, root)
        self.kick_soft = produced_kick(sr, rng, "soft", root)
        self.snare = produced_snare(sr, rng, tight=feel in ("funk", "moog-funk"))
        self.brush = produced_snare_brush(sr, rng)
        self.hat_c = produced_hat_closed(sr, rng)
        self.hat_o = produced_hat_open(sr, rng)
        self.shaker = produced_shaker(sr, rng)
        self.timp = produced_timpani(sr, root)
        self.toms = (produced_tom(sr, 165.0), produced_tom(sr, 128.0))
        self.rim = produced_rim(sr, rng)
        self.clap = produced_clap(sr, rng)
        self.cymbal = produced_cymbal_swell(sr, rng)
        self.section_starts = _major_section_starts(track)


def render_drums_stereo(
    mix: np.ndarray,
    track: dict,
    feel: str,
    bars: int,
    bar_samples: int,
    beat_samples: float,
    sr: int,
    rng: np.random.Generator,
) -> None:
    if feel in BRUSH_ONLY:
        return
    kit = ProducedKit(sr, rng, track, feel)
    bus = np.zeros_like(mix)
    chorus = chorus_start_bar(track, bars)
    tid = kit.tid

    def at_h(bar: int, beat: float, step: int) -> int:
        return _at(bar, beat, bar_samples, beat_samples)

    if feel in ORCHESTRAL:
        for bar in range(bars):
            tex = texture_at_bar(track, bar)
            if tex == "sparse" and bar % 4 != 0:
                continue
            if bar in kit.section_starts or bar % 4 == 0:
                g = 0.22 if tex != "full" else 0.32
                if bar in kit.section_starts and feel != "ambient":
                    g *= 1.15
                _place_drum(bus, kit.timp, at_h(bar, 0, 0), g, -0.1, True, tid, bar, 0, sr)
            if tex != "full":
                _place_drum(bus, kit.brush, at_h(bar, 2.0, 2), 0.14, 0.15, True, tid, bar, 2, sr)
        _merge_drum_bus(mix, bus, sr)
        return

    for bar in range(bars):
        loud = is_loud_bar(track, bar)
        tex = texture_at_bar(track, bar)
        sparse = tex == "sparse"
        medium = tex == "medium"
        kit_level = 0.0 if sparse else (0.55 if medium else 1.0)

        if bar in kit.section_starts and bar > 0:
            for i, beat in enumerate((0.0, 0.5)):
                _place_drum(bus, kit.toms[i], at_h(bar, beat, 90 + i), 0.28, 0.2 if i else -0.2, True, tid, bar, 90 + i, sr)

        if loud and feel in ("rock", "pop", "moog-prog", "moog-synthwave") and bar in kit.section_starts:
            _place_drum(bus, kit.cymbal, at_h(bar, 0, 1), 0.22, 0.05, True, tid, bar, 1, sr)

        if feel == "shuffle":
            for beat in range(4):
                trip = beat_samples / 3.0
                base = at_h(bar, beat, beat)
                _place_drum(bus, kit.hat_c, base, 0.16 * kit_level, 0.35, True, tid, bar, beat, sr)
                _place_drum(bus, kit.hat_c, base + int(2.0 * trip), 0.11 * kit_level, 0.38, True, tid, bar, beat + 10, sr)
            kick = kit.kick_soft if sparse else kit.kick
            if not sparse:
                _place_drum(bus, kick, at_h(bar, 0, 50), 0.78, 0.0, True, tid, bar, 50, sr)
                _place_drum(bus, kick, at_h(bar, 2, 51), 0.62, 0.0, True, tid, bar, 51, sr)
            _place_drum(bus, kit.brush, at_h(bar, 1, 52), 0.42 * kit_level, 0.05, True, tid, bar, 52, sr)
            _place_drum(bus, kit.brush, at_h(bar, 3, 53), 0.38 * kit_level, 0.05, True, tid, bar, 53, sr)
        elif feel in ("funk", "moog-funk"):
            if not sparse:
                for step in (0, 6, 10, 14):
                    g = (0.86, 0.68, 0.6, 0.32)[(step // 4) % 4] if step < 12 else 0.32
                    _place_drum(bus, kit.kick, at_h(bar, step / 4.0, step), g, 0.0, True, tid, bar, step, sr)
            for step in range(16):
                acc = 1.0 if step % 4 == 0 else (0.48 if step % 2 == 0 else 0.2)
                _place_drum(bus, kit.hat_c, at_h(bar, step / 4.0, 100 + step), 0.14 * acc * kit_level, 0.4, True, tid, bar, 100 + step, sr)
                if step % 7 == 6 and loud:
                    _place_drum(bus, kit.hat_o, at_h(bar, step / 4.0, 200 + step), 0.08 * kit_level, 0.28, True, tid, bar, 200 + step, sr)
                if step % 4 == 2 and kit_level > 0.3:
                    _place_drum(bus, kit.rim, at_h(bar, step / 4.0, 300 + step), 0.12, 0.25, True, tid, bar, 300 + step, sr)
            if loud:
                _place_drum(bus, kit.snare, at_h(bar, 1, 60), 0.48, 0.05, True, tid, bar, 60, sr)
                _place_drum(bus, kit.snare, at_h(bar, 3, 61), 0.48, 0.05, True, tid, bar, 61, sr)
        elif feel in ("rock", "moog-prog"):
            if loud:
                for eighth in range(8):
                    acc = 1.0 if eighth % 2 == 0 else 0.38
                    _place_drum(bus, kit.hat_c, at_h(bar, eighth / 2.0, 110 + eighth), 0.15 * acc * kit_level, 0.36, True, tid, bar, 110 + eighth, sr)
                _place_drum(bus, kit.kick, at_h(bar, 0, 70), 0.8, 0.0, True, tid, bar, 70, sr)
                _place_drum(bus, kit.kick, at_h(bar, 2, 71), 0.64, 0.0, True, tid, bar, 71, sr)
                _place_drum(bus, kit.snare, at_h(bar, 1, 72), 0.46, 0.04, True, tid, bar, 72, sr)
                _place_drum(bus, kit.snare, at_h(bar, 3, 73), 0.46, 0.04, True, tid, bar, 73, sr)
                _place_drum(bus, kit.hat_o, at_h(bar, 3.5, 74), 0.1 * kit_level, 0.3, True, tid, bar, 74, sr)
            elif not sparse:
                _place_drum(bus, kit.shaker, at_h(bar, 0, 80), 0.1, 0.2, True, tid, bar, 80, sr)
                _place_drum(bus, kit.kick_soft, at_h(bar, 0, 81), 0.35, 0.0, True, tid, bar, 81, sr)
        elif feel in ("pop", "moog-synthwave") or feel == "pop":
            kick = kit.kick if loud else kit.kick_soft
            if not sparse:
                _place_drum(bus, kick, at_h(bar, 0, 40), 0.76 if loud else 0.38, 0.0, True, tid, bar, 40, sr)
                _place_drum(bus, kick, at_h(bar, 2, 41), 0.6 if loud else 0.3, 0.0, True, tid, bar, 41, sr)
            for eighth in range(8):
                acc = 1.0 if eighth % 2 == 0 else 0.35
                _place_drum(bus, kit.hat_c, at_h(bar, eighth / 2.0, 120 + eighth), 0.13 * acc * kit_level, 0.38, True, tid, bar, 120 + eighth, sr)
            if loud:
                _place_drum(bus, kit.snare, at_h(bar, 1, 42), 0.44, 0.04, True, tid, bar, 42, sr)
                _place_drum(bus, kit.snare, at_h(bar, 3, 43), 0.44, 0.04, True, tid, bar, 43, sr)
                _place_drum(bus, kit.clap, at_h(bar, 1, 44), 0.2, 0.12, True, tid, bar, 44, sr)
                _place_drum(bus, kit.clap, at_h(bar, 3, 45), 0.2, 0.12, True, tid, bar, 45, sr)
                _place_drum(bus, kit.hat_o, at_h(bar, 3.5, 46), 0.11 * kit_level, 0.32, True, tid, bar, 46, sr)
            else:
                for step in range(16):
                    if step % 2 == 0:
                        _place_drum(bus, kit.shaker, at_h(bar, step / 4.0, 150 + step), 0.07, 0.15, True, tid, bar, 150 + step, sr)
        elif feel == "moog-swell":
            if not sparse:
                _place_drum(bus, kit.kick_soft, at_h(bar, 0, 0), 0.28, 0.0, True, tid, bar, 0, sr)
                _place_drum(bus, kit.shaker, at_h(bar, 1, 1), 0.06, 0.1, True, tid, bar, 1, sr)
        else:
            if not sparse:
                for eighth in range(8):
                    acc = 1.0 if eighth % 2 == 0 else 0.4
                    _place_drum(bus, kit.hat_c, at_h(bar, eighth / 2.0, eighth), 0.14 * acc * kit_level, 0.36, True, tid, bar, eighth, sr)
                _place_drum(bus, kit.kick, at_h(bar, 0, 60), 0.76, 0.0, True, tid, bar, 60, sr)
                _place_drum(bus, kit.kick, at_h(bar, 2, 61), 0.6, 0.0, True, tid, bar, 61, sr)
                if loud:
                    _place_drum(bus, kit.snare, at_h(bar, 1, 62), 0.44, 0.04, True, tid, bar, 62, sr)
                    _place_drum(bus, kit.snare, at_h(bar, 3, 63), 0.44, 0.04, True, tid, bar, 63, sr)

    _merge_drum_bus(mix, bus, sr)


def render_drums_mono(
    mix: np.ndarray,
    track: dict,
    feel: str,
    bars: int,
    bar_samples: int,
    beat_samples: float,
    sr: int,
    rng: np.random.Generator,
) -> None:
    bus = np.zeros_like(mix)
    kit = ProducedKit(sr, rng, track, feel)
    tid = kit.tid
    chorus = chorus_start_bar(track, bars)

    def at_h(bar: int, beat: float, step: int) -> int:
        return _at(bar, beat, bar_samples, beat_samples)

    if feel == "house":
        for bar in range(bars):
            loud = is_loud_bar(track, bar)
            tex = texture_at_bar(track, bar)
            lv = 0.0 if tex == "sparse" else (0.5 if tex == "medium" else 1.0)
            if bar in kit.section_starts:
                _place_drum(bus, kit.cymbal, at_h(bar, 0, 0), 0.18, 0.0, False, tid, bar, 0, sr)
            for step in range(4):
                _place_drum(bus, kit.kick, at_h(bar, step, step), 0.88 * lv, 0.0, False, tid, bar, step, sr)
                _place_drum(bus, kit.hat_o, at_h(bar, step + 0.5, 10 + step), 0.16 * lv, 0.0, False, tid, bar, 10 + step, sr)
            for step in range(16):
                _place_drum(bus, kit.hat_c, at_h(bar, step / 4.0, 20 + step), 0.055 * (1.0 if step % 2 == 0 else 0.45) * lv, 0.0, False, tid, bar, 20 + step, sr)
            if loud:
                _place_drum(bus, kit.clap, at_h(bar, 1, 30), 0.34, 0.0, False, tid, bar, 30, sr)
                _place_drum(bus, kit.clap, at_h(bar, 3, 31), 0.34, 0.0, False, tid, bar, 31, sr)
    elif feel == "hard-rock":
        for bar in range(bars):
            loud = is_loud_bar(track, bar)
            tex = texture_at_bar(track, bar)
            if tex == "sparse":
                _place_drum(bus, kit.shaker, at_h(bar, 0, 0), 0.08, 0.0, False, tid, bar, 0, sr)
                continue
            for eighth in range(8):
                acc = 1.0 if eighth % 2 == 0 else 0.5
                _place_drum(bus, kit.hat_c, at_h(bar, eighth / 2.0, eighth), 0.11 * acc, 0.0, False, tid, bar, eighth, sr)
            _place_drum(bus, kit.kick, at_h(bar, 0, 50), 0.86, 0.0, False, tid, bar, 50, sr)
            _place_drum(bus, kit.kick, at_h(bar, 2, 51), 0.7, 0.0, False, tid, bar, 51, sr)
            if loud:
                _place_drum(bus, kit.kick, at_h(bar, 3.5, 52), 0.26, 0.0, False, tid, bar, 52, sr)
            _place_drum(bus, kit.snare, at_h(bar, 1, 53), 0.44, 0.0, False, tid, bar, 53, sr)
            _place_drum(bus, kit.snare, at_h(bar, 3, 54), 0.44, 0.0, False, tid, bar, 54, sr)
    elif feel == "strings":
        for bar in range(bars):
            if bar % 4 == 0 and not texture_at_bar(track, bar) == "sparse":
                _place_drum(bus, kit.timp, at_h(bar, 0, 0), 0.26, 0.0, False, tid, bar, 0, sr)
    elif feel == "ambient":
        for bar in range(bars):
            if texture_at_bar(track, bar) != "sparse" and bar % 8 == 0:
                _place_drum(bus, kit.timp, at_h(bar, 0, 0), 0.18, 0.0, False, tid, bar, 0, sr)
            elif texture_at_bar(track, bar) == "sparse":
                _place_drum(bus, kit.brush, at_h(bar, 2, 1), 0.1, 0.0, False, tid, bar, 1, sr)
    elif feel == "bluegrass":
        for bar in range(bars):
            if not is_loud_bar(track, bar):
                _place_drum(bus, kit.brush, at_h(bar, 1, 0), 0.12, 0.0, False, tid, bar, 0, sr)
                _place_drum(bus, kit.brush, at_h(bar, 3, 1), 0.1, 0.0, False, tid, bar, 1, sr)
    _merge_drum_bus(mix, bus, sr, stereo=False)


def _merge_drum_bus(mix: np.ndarray, bus: np.ndarray, sr: int, stereo: bool = True) -> None:
    if not np.any(bus):
        return
    wet = _drum_hf_shelf(bus, sr)
    wet = _drum_bus_compress(wet, sr)
    mix[:] += wet