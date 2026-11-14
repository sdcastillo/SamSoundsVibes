"""Stereo Moog backing layers and enhanced drum kits (imported by generate_backing_tracks.py)."""

from __future__ import annotations

import math
from typing import Callable

import numpy as np

from generate_backing_tracks import (
    SR,
    _at,
    _chord_midis,
    _exp_env,
    _kick_lo,
    _noise_hit,
    _pan,
    _root_midi,
    _seed,
    chord_freqs,
    midi_to_hz,
    parse_chord,
    place,
    synth_bass,
    synth_chord,
    synth_hat,
    synth_kick,
    synth_snare,
)


def _chorus_start(track: dict, bars: int) -> int:
    sections = track.get("sections") or []
    for sec in sections:
        if str(sec.get("name", "")).lower() == "chorus":
            return int(sec.get("start", 8))
    return min(8, bars)


def _cutoff_sweep(n: int, sr: int, start_hz: float, end_hz: float, decay: float = 9.0) -> np.ndarray:
    t = np.arange(n) / sr
    return end_hz + (start_hz - end_hz) * np.exp(-t * decay)


def _moog_saw_voice(
    freq: float,
    n: int,
    sr: int,
    cutoff_start: float,
    cutoff_end: float,
    pulse: float = 0.85,
    harmonics: int = 14,
) -> np.ndarray:
    t = np.arange(n) / sr
    cutoff = _cutoff_sweep(n, sr, cutoff_start, cutoff_end)
    lfo = 1.0 + 0.04 * np.sin(2.0 * np.pi * 5.3 * t)
    cut = np.maximum(40.0, cutoff * lfo)
    voice = np.zeros(n)
    for h in range(1, harmonics + 1):
        g = (pulse if h % 2 else (1.0 - pulse)) / h
        ratio = (h * freq) / cut
        weight = 1.0 / (1.0 + ratio**4)
        log_d = np.log(np.maximum(h * freq, 1.0)) - np.log(cut)
        res = 1.0 + 0.32 * np.exp(-(log_d**2) / 0.55)
        voice += g * np.sin(2.0 * np.pi * h * freq * t) * weight * res
    env = (1.0 - np.exp(-t / 0.004)) * np.exp(-t * 2.8)
    return voice * env


def _moog_bass_note(freq: float, dur_beats: float, beat_samples: float, sr: int) -> np.ndarray:
    n = max(1, int(dur_beats * beat_samples))
    sig = _moog_saw_voice(freq, n, sr, 1400.0, 240.0, pulse=0.7)
    sub = np.sin(2.0 * np.pi * (freq * 0.5) * np.arange(n) / sr) * 0.55
    return np.tanh((sig + sub) * 0.55)


def _moog_pad_swell(freqs: list[float], n: int, sr: int, chorus: bool) -> np.ndarray:
    t = np.arange(n) / sr
    swell = 0.45 + 0.55 * (0.5 - 0.5 * np.cos(np.pi * np.minimum(1.0, t / max(t[-1], 1e-4))))
    if chorus:
        swell *= 1.0 + 0.12 * np.sin(2.0 * np.pi * 0.125 * t)
    left = np.zeros(n)
    right = np.zeros(n)
    cents = (-7.0, 7.0)
    for midi in freqs:
        for pan, cent in zip((-0.85, 0.85), cents):
            f = midi_to_hz(midi) * (2.0 ** (cent / 1200.0))
            v = _moog_saw_voice(f, n, sr, 900.0 if chorus else 520.0, 2400.0 if chorus else 1200.0, pulse=0.5)
            vl, vr = _pan(pan)
            left += v * vl
            right += v * vr
    stereo = np.stack([left, right], axis=1) * swell[:, None] / max(1, len(freqs))
    return stereo


def _moog_arp(
    symbol: str,
    bar: int,
    beat_samples: float,
    bar_samples: int,
    sr: int,
    sixteenth: bool,
    pan_side: float,
) -> list[tuple[np.ndarray, int, float]]:
    midis = _chord_midis(symbol, 64 if sixteenth else 60)
    if len(midis) < 3:
        midis = _chord_midis(symbol, 55)
    order = midis + [midis[0] + 12]
    steps = 16 if sixteenth else 8
    hits: list[tuple[np.ndarray, int, float]] = []
    step_len = beat_samples / (4.0 if sixteenth else 2.0)
    n_note = max(1, int(step_len * 0.82))
    for step in range(steps):
        midi = order[step % len(order)]
        sig = _moog_saw_voice(midi_to_hz(midi), n_note, sr, 3200.0, 900.0, pulse=0.9)
        sig *= np.exp(-np.arange(n_note) / sr * 14.0)
        t0 = _at(bar, step / (4.0 if sixteenth else 2.0), bar_samples, beat_samples)
        pan = pan_side if step % 2 == 0 else -pan_side * 0.6
        hits.append((sig, t0, pan))
    return hits


def _synth_crash(rng: np.random.Generator, sr: int, dur: float = 0.35) -> np.ndarray:
    n = int(dur * sr)
    t = np.arange(n) / sr
    noise = rng.uniform(-1.0, 1.0, n)
    bright = np.diff(noise, prepend=noise[0])
    shimmer = np.sin(2.0 * np.pi * 4200.0 * t) * 0.15 + np.sin(2.0 * np.pi * 6800.0 * t) * 0.1
    return (bright * 0.8 + shimmer) * np.exp(-t * 4.5)


def _synth_tom(rng: np.random.Generator, sr: int, freq: float) -> np.ndarray:
    n = int(0.22 * sr)
    t = np.arange(n) / sr
    tone = np.sin(2.0 * np.pi * freq * t * (1.0 + 0.8 * np.exp(-t * 18.0)))
    noise = rng.uniform(-1.0, 1.0, n) * np.exp(-t * 35.0) * 0.08
    return (tone + noise) * np.exp(-t * 7.0)


def _add_styled_drums(
    mix: np.ndarray,
    rng: np.random.Generator,
    bars: int,
    bar_samples: int,
    beat_samples: float,
    feel: str,
    chorus_start: int,
    sr: int,
    track: dict | None = None,
) -> None:
    import practice_mix

    kick = synth_kick(rng) if sr == SR else _kick_lo(sr, rng)
    snare = synth_snare(rng)
    hat_c = practice_mix.synth_hat_pink(rng, sr, False)
    hat_o = practice_mix.synth_hat_pink(rng, sr, True)
    crash = _synth_crash(rng, sr)
    toms = (_synth_tom(rng, sr, 120.0), _synth_tom(rng, sr, 95.0), _synth_tom(rng, sr, 72.0))
    clap_fn = None
    if feel in ("pop", "house", "moog-synthwave"):
        clap = _noise_hit(sr, rng, 0.12, 20.0)

        def clap_fn(bar: int, beat: float) -> None:
            place(mix, clap, _at(bar, beat, bar_samples, beat_samples), gain=0.32)

    for bar in range(bars):
        is_chorus = practice_mix.is_loud_bar(track, bar) if track else bar >= chorus_start
        texture = practice_mix.texture_at_bar(track, bar) if track else "full"
        hat_scale = 0.0 if texture == "sparse" else (0.5 if texture == "medium" else 1.0)
        if bar == 0 or bar == chorus_start:
            place(mix, crash, _at(bar, 0, bar_samples, beat_samples), gain=0.42)
        if bar == chorus_start - 1 or bar == bars - 1:
            for i, beat in enumerate((1.5, 2.0, 2.5, 3.0, 3.5)):
                place(mix, toms[i % 3], _at(bar, beat, bar_samples, beat_samples), gain=0.38)

        if feel == "shuffle":
            for beat in range(4):
                base = _at(bar, beat, bar_samples, beat_samples)
                trip = beat_samples / 3.0
                place(mix, hat_c, base, pan=0.35, gain=0.22 * hat_scale)
                place(mix, hat_c, base + 2.0 * trip, pan=0.4, gain=0.15 * hat_scale)
            place(mix, kick, _at(bar, 0, bar_samples, beat_samples), gain=0.92)
            place(mix, kick, _at(bar, 2, bar_samples, beat_samples), gain=0.75)
            place(mix, snare, _at(bar, 1, bar_samples, beat_samples), pan=0.04, gain=0.54)
            place(mix, snare, _at(bar, 3, bar_samples, beat_samples), pan=0.04, gain=0.54)
        elif feel == "funk" or feel == "moog-funk":
            for step in range(16):
                accent = 1.0 if step % 4 == 0 else (0.45 if step % 2 else 0.22)
                place(mix, hat_c, _at(bar, step / 4.0, bar_samples, beat_samples), pan=0.42, gain=0.17 * accent * hat_scale)
                if step % 7 == 6:
                    place(mix, hat_o, _at(bar, step / 4.0, bar_samples, beat_samples), pan=0.3, gain=0.1 * hat_scale)
            for step, gain in ((0, 0.9), (6, 0.72), (10, 0.64), (14, 0.35)):
                place(mix, kick, _at(bar, step / 4.0, bar_samples, beat_samples), gain=gain)
            place(mix, snare, _at(bar, 1.0, bar_samples, beat_samples), pan=0.05, gain=0.52)
            place(mix, snare, _at(bar, 3.0, bar_samples, beat_samples), pan=0.05, gain=0.52)
            place(mix, snare, _at(bar, 3.5, bar_samples, beat_samples), pan=0.08, gain=0.18)
        elif feel == "rock" or feel == "moog-prog":
            for eighth in range(8):
                accent = 1.0 if eighth % 2 == 0 else 0.65
                place(mix, hat_c, _at(bar, eighth / 2.0, bar_samples, beat_samples), pan=0.38, gain=0.19 * accent * hat_scale)
            place(mix, kick, _at(bar, 0, bar_samples, beat_samples), gain=0.86)
            place(mix, kick, _at(bar, 2, bar_samples, beat_samples), gain=0.7)
            if is_chorus:
                place(mix, kick, _at(bar, 1.5, bar_samples, beat_samples), gain=0.55)
                place(mix, kick, _at(bar, 3.25, bar_samples, beat_samples), gain=0.4)
            elif feel == "rock" and bar % 2 == 1:
                place(mix, kick, _at(bar, 1.5, bar_samples, beat_samples), gain=0.48)
            place(mix, snare, _at(bar, 1, bar_samples, beat_samples), pan=0.04, gain=0.5)
            place(mix, snare, _at(bar, 3, bar_samples, beat_samples), pan=0.04, gain=0.5)
            if is_chorus and feel == "moog-prog":
                ride = _noise_hit(sr, rng, 0.08, 55.0)
                for eighth in range(8):
                    place(mix, ride, _at(bar, eighth / 2.0, bar_samples, beat_samples), pan=-0.2, gain=0.08)
        elif feel == "pop" or feel == "moog-synthwave":
            for eighth in range(8):
                accent = 1.0 if eighth % 2 == 0 else 0.62
                place(mix, hat_c, _at(bar, eighth / 2.0, bar_samples, beat_samples), pan=0.38, gain=0.14 * accent * hat_scale)
            place(mix, kick, _at(bar, 0, bar_samples, beat_samples), gain=0.84)
            place(mix, kick, _at(bar, 2, bar_samples, beat_samples), gain=0.68)
            place(mix, snare, _at(bar, 1, bar_samples, beat_samples), pan=0.04, gain=0.48)
            place(mix, snare, _at(bar, 3, bar_samples, beat_samples), pan=0.04, gain=0.48)
            if clap_fn and is_chorus:
                clap_fn(bar, 1.0)
                clap_fn(bar, 3.0)
            place(mix, hat_o, _at(bar, 3.5, bar_samples, beat_samples), pan=0.32, gain=0.14 * hat_scale)
        elif feel == "moog-swell":
            pulse = _noise_hit(sr, rng, 0.06, 70.0)
            for beat in (0.0, 2.0):
                place(mix, kick, _at(bar, beat, bar_samples, beat_samples), gain=0.35)
                place(mix, pulse, _at(bar, beat, bar_samples, beat_samples), gain=0.06)
            place(mix, hat_c, _at(bar, 3.5, bar_samples, beat_samples), pan=0.2, gain=0.05)
        elif feel == "moog-classical":
            brush = _noise_hit(sr, rng, 0.09, 24.0)
            if bar % 2 == 0:
                place(mix, kick, _at(bar, 0, bar_samples, beat_samples), gain=0.25)
            place(mix, brush, _at(bar, 2, bar_samples, beat_samples), gain=0.12)
            place(mix, hat_c, _at(bar, 1, bar_samples, beat_samples), pan=0.1, gain=0.04)
        else:
            for eighth in range(8):
                accent = 1.0 if eighth % 2 == 0 else 0.62
                place(mix, hat_c, _at(bar, eighth / 2.0, bar_samples, beat_samples), pan=0.38, gain=0.18 * accent)
            place(mix, kick, _at(bar, 0, bar_samples, beat_samples), gain=0.82)
            place(mix, kick, _at(bar, 2, bar_samples, beat_samples), gain=0.66)
            place(mix, snare, _at(bar, 1, bar_samples, beat_samples), pan=0.04, gain=0.48)
            place(mix, snare, _at(bar, 3, bar_samples, beat_samples), pan=0.04, gain=0.48)


def _finish_stereo(track: dict, mix: np.ndarray, sr: int, bar_samples: int, beat_samples: float, rng: np.random.Generator) -> np.ndarray:
    from generate_backing_tracks import _lush_finish

    return _lush_finish(track, mix, sr, bar_samples, beat_samples, rng)


def _bass_intervals(symbol: str, bar_index: int) -> list[int]:
    _root, intervals = parse_chord(symbol)
    minor = 3 in intervals and 4 not in intervals
    dominant = 10 in intervals and 4 in intervals
    if minor:
        patterns = ([0, 7, 0, 10], [0, 0, 3, 7], [0, 10, 7, 3], [0, 3, 7, 0])
    elif dominant:
        patterns = ([0, 4, 7, 10], [0, 0, 10, 7], [0, 7, 4, 10], [0, 4, 0, 7])
    else:
        patterns = ([0, 7, 0, 4], [0, 0, 7, 4], [0, 4, 7, 0], [0, 7, 4, 7])
    return list(patterns[bar_index % len(patterns)])


def _add_moog_bass(
    mix: np.ndarray,
    bars: int,
    progression: list[str],
    bar_samples: int,
    beat_samples: float,
    feel: str,
    sr: int,
) -> None:
    for bar, symbol in enumerate(progression):
        root, intervals = parse_chord(symbol)
        if feel in ("funk", "moog-funk"):
            minor = 3 in intervals and 4 not in intervals
            pattern = (
                {0: 0, 3: 0, 6: 3, 8: 7, 10: 7, 13: 10, 14: 10}
                if minor
                else {0: 0, 3: 0, 6: 4, 8: 7, 11: 10, 14: 10}
            )
            steps = sorted(pattern)
            for index, step in enumerate(steps):
                nxt = steps[index + 1] if index + 1 < len(steps) else 16
                dur = max(0.12, (nxt - step) / 4.0 * 0.86)
                midi = 36 + ((root + pattern[step]) % 12)
                if midi < 38:
                    midi += 12
                sig = _moog_bass_note(midi_to_hz(midi), dur, beat_samples, sr)
                place(mix, sig, _at(bar, step / 4.0, bar_samples, beat_samples), gain=0.62)
            continue
        use_moog = feel.startswith("moog") or feel in ("rock", "pop")
        pattern = _bass_intervals(symbol, bar)
        for beat, interval in enumerate(pattern):
            midi = 34 + ((root + interval) % 12)
            if midi < 36:
                midi += 12
            if use_moog:
                sig = _moog_bass_note(midi_to_hz(midi), 0.95, beat_samples, sr)
                gain = 0.64
            else:
                sig = synth_bass(midi_to_hz(midi), beat_samples / sr * 0.9)
                gain = 0.6
            place(mix, sig, _at(bar, beat, bar_samples, beat_samples), gain=gain)


def _add_moog_layers(
    mix: np.ndarray,
    progression: list[str],
    bar_samples: int,
    beat_samples: float,
    feel: str,
    chorus_start: int,
    sr: int,
) -> None:
    for bar, symbol in enumerate(progression):
        chorus = bar >= chorus_start
        freqs = chord_freqs(symbol)
        n_pad = int(bar_samples * 0.96)
        pad_stereo = _moog_pad_swell(_chord_midis(symbol, 54), n_pad, sr, chorus)
        origin = _at(bar, 0, bar_samples, beat_samples)
        if origin < len(mix):
            n = min(n_pad, len(mix) - origin)
            mix[origin : origin + n, :] += pad_stereo[:n, :] * (0.22 if chorus else 0.16)
        if feel == "moog-swell":
            continue
        arp_on = feel in ("moog-synthwave", "moog-funk", "moog-prog", "pop", "funk") or chorus
        if arp_on:
            sixteenth = feel in ("moog-synthwave", "moog-funk", "funk", "moog-funk")
            for sig, start, pan in _moog_arp(symbol, bar, beat_samples, bar_samples, sr, sixteenth, 0.55):
                place(mix, sig, start, pan=pan, gain=0.12 if sixteenth else 0.1)
        if feel not in ("moog-swell", "moog-classical"):
            if feel == "funk" or feel == "moog-funk":
                for beat in (0.0, 2.0):
                    stab = synth_chord(freqs, 0.14, stab=True)
                    place(mix, stab, _at(bar, beat, bar_samples, beat_samples), pan=0.2, gain=0.3)
            elif feel in ("rock", "pop", "moog-prog", "moog-synthwave"):
                for beat in (0.0, 2.0):
                    stab = synth_chord(freqs, beat_samples / sr * 0.4, stab=True)
                    place(mix, stab, _at(bar, beat, bar_samples, beat_samples), pan=0.12, gain=0.18)


def render_stereo_track(track: dict, rng: np.random.Generator) -> np.ndarray:
    bpm = float(track["bpm"])
    progression = list(track["progression"])
    bars = len(progression)
    feel = str(track.get("feel") or "pop")
    bar_samples = int(round(4.0 * 60.0 / bpm * SR))
    beat_samples = bar_samples / 4.0
    chorus = _chorus_start(track, bars)
    mix = np.zeros((bar_samples * bars, 2), dtype=np.float64)
    _add_styled_drums(mix, rng, bars, bar_samples, beat_samples, feel, chorus, SR, track)
    _add_moog_bass(mix, bars, progression, bar_samples, beat_samples, feel, SR)
    _add_moog_layers(mix, progression, bar_samples, beat_samples, feel, chorus, SR)
    return _finish_stereo(track, mix, SR, bar_samples, beat_samples, rng)


def _render_moog_classical(track: dict, rng: np.random.Generator) -> np.ndarray:
    bpm = float(track["bpm"])
    progression = list(track["progression"])
    bars = len(progression)
    bar_samples = int(round(4.0 * 60.0 / bpm * SR))
    beat_samples = bar_samples / 4.0
    chorus = _chorus_start(track, bars)
    mix = np.zeros((bar_samples * bars, 2), dtype=np.float64)
    _add_styled_drums(mix, rng, bars, bar_samples, beat_samples, "moog-classical", chorus, SR, track)
    for bar, symbol in enumerate(progression):
        freqs = chord_freqs(symbol, 60)
        n = int(bar_samples * 0.98)
        t = np.arange(n) / SR
        piano = np.zeros(n)
        for f in freqs:
            piano += np.sin(2.0 * np.pi * f * t) * 0.55 + 0.2 * np.sin(2.0 * np.pi * f * 2.0 * t)
        piano *= _exp_env(n, SR, 0.012, 0.9)
        place(mix, piano, _at(bar, 0, bar_samples, beat_samples), pan=-0.25, gain=0.28)
        n_pad = int(bar_samples * 0.96)
        pad = _moog_pad_swell(_chord_midis(symbol, 50), n_pad, SR, bar >= chorus)
        origin = _at(bar, 0, bar_samples, beat_samples)
        if origin < len(mix):
            nn = min(n_pad, len(mix) - origin)
            mix[origin : origin + nn, :] += pad[:nn, :] * 0.14
        if bar % 2 == 0:
            for step in range(4):
                midi = _chord_midis(symbol, 72)[step % len(_chord_midis(symbol, 72))]
                arp_n = max(1, int(beat_samples * 0.35))
                arp = _moog_saw_voice(midi_to_hz(midi), arp_n, SR, 2000.0, 800.0, pulse=0.75)
                arp *= np.exp(-np.arange(arp_n) / SR * 10.0)
                place(mix, arp, _at(bar, step, bar_samples, beat_samples), pan=0.45 if step % 2 else -0.45, gain=0.1)
    return _finish_stereo(track, mix, SR, bar_samples, beat_samples, rng)


STEREO_FEELS = {
    "shuffle",
    "rock",
    "pop",
    "funk",
    "moog-synthwave",
    "moog-funk",
    "moog-swell",
    "moog-prog",
    "moog-classical",
}


def synthesize_stereo(track: dict) -> np.ndarray:
    rng = np.random.default_rng(_seed(str(track["id"])))
    feel = str(track.get("feel") or "pop")
    if feel == "moog-classical":
        return _render_moog_classical(track, rng)
    if feel not in STEREO_FEELS:
        raise ValueError(f"{track.get('id')}: unknown stereo feel {feel!r}")
    return render_stereo_track(track, rng)