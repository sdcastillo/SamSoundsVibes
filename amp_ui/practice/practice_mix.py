"""Shared lush layers, ambience, and gentle bus mastering for practice backing tracks."""

from __future__ import annotations

import math

import numpy as np
from numpy.fft import irfft, rfft

from generate_backing_tracks import (
    _at,
    _chord_midis,
    _root_midi,
    midi_to_hz,
    place,
    place_mono,
)


def _section_rows(track: dict) -> list[dict]:
    rows: list[dict] = []
    for sec in track.get("sections") or []:
        start = sec.get("startBar", sec.get("start", 0))
        bars = sec.get("bars")
        if bars is None:
            end = sec.get("end", start)
            bars = max(0, int(end) - int(start))
        rows.append({**sec, "startBar": int(start), "bars": int(bars)})
    return rows


def section_at_bar(track: dict, bar: int) -> dict | None:
    for sec in _section_rows(track):
        if sec["startBar"] <= bar < sec["startBar"] + sec["bars"]:
            return sec
    return None


def texture_at_bar(track: dict, bar: int) -> str:
    sec = section_at_bar(track, bar)
    if not sec:
        return "full"
    return str(sec.get("texture") or "full")


def bar_gain_linear(track: dict, bar: int) -> float:
    sec = section_at_bar(track, bar)
    if not sec:
        return 10 ** (-1.0 / 20.0)
    db = float(sec.get("gainDb", 0.0))
    name = str(sec.get("name", ""))
    if "Development" in name or "crescendo" in str(sec.get("dynamic", "")).lower():
        span = max(1, sec["bars"] - 1)
        frac = (bar - sec["startBar"]) / span
        db += frac * 2.5
    return 10 ** (db / 20.0)


def chorus_start_bar(track: dict, bars: int) -> int:
    rows = _section_rows(track)
    for sec in rows:
        name = str(sec.get("name", "")).lower()
        if "chorus" in name or "forte" in str(sec.get("dynamic", "")).lower():
            return sec["startBar"]
        if float(sec.get("gainDb", -99)) >= 2.0:
            return sec["startBar"]
    for sec in rows:
        if str(sec.get("name", "")).lower() == "chorus":
            return int(sec.get("start", 8))
    return min(8, bars)


def is_loud_bar(track: dict, bar: int) -> bool:
    sec = section_at_bar(track, bar)
    if not sec:
        return bar >= chorus_start_bar(track, len(track.get("progression") or []))
    return float(sec.get("gainDb", 0)) >= 1.5 or str(sec.get("texture")) == "full"


def pink_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    """Approximate 1/f pink noise via cumulative white-noise shaping."""
    if n <= 0:
        return np.zeros(0)
    white = rng.standard_normal(n)
    # Leaky integration + highpass to remove DC
    pink = np.cumsum(white)
    pink -= np.mean(pink)
    # Gentle differentiation restores treble
    out = np.diff(pink, prepend=pink[0])
    peak = float(np.max(np.abs(out))) or 1.0
    return out / peak


def synth_hat_pink(rng: np.random.Generator, sr: int, open_hat: bool = False) -> np.ndarray:
    dur = 0.11 if open_hat else 0.04
    n = int(dur * sr)
    t = np.arange(n) / sr
    high = pink_noise(n, rng)
    metal = np.sin(2.0 * np.pi * 4800.0 * t) * 0.08 + np.sin(2.0 * np.pi * 7200.0 * t) * 0.05
    decay = 18.0 if open_hat else 72.0
    return (high * 0.7 + metal) * np.exp(-t * decay)


def _one_pole_lowpass(x: np.ndarray, sr: int, cutoff_hz: float) -> np.ndarray:
    if x.size == 0:
        return x
    rc = 1.0 / (2.0 * math.pi * max(cutoff_hz, 20.0))
    dt = 1.0 / sr
    alpha = dt / (rc + dt)
    y = np.empty_like(x)
    state = 0.0
    for i in range(len(x)):
        state += alpha * (x[i] - state)
        y[i] = state
    return y


def _warm_pad_voice(freq: float, n: int, sr: int) -> np.ndarray:
    t = np.arange(n) / sr
    detune = (0.997, 1.0, 1.004)
    voice = np.zeros(n)
    for ratio in detune:
        f = freq * ratio
        v = np.sin(2.0 * np.pi * f * t) + 0.22 * np.sin(2.0 * np.pi * f * 2.0 * t)
        voice += v
    voice /= len(detune)
    attack = min(n, max(1, int(0.35 * sr)))
    release = min(n // 2, max(1, int(0.45 * sr)))
    env = np.ones(n)
    if attack:
        env[:attack] *= np.linspace(0.0, 1.0, attack)
    if release:
        env[-release:] *= np.linspace(1.0, 0.0, release)
    return _one_pole_lowpass(voice * env, sr, 2400.0)


def _symphonic_halo(freq: float, n: int, sr: int) -> np.ndarray:
    t = np.arange(n) / sr
    vibrato = freq * (1.0 + 0.004 * np.sin(2.0 * np.pi * 5.0 * t))
    phase = 2.0 * np.pi * np.cumsum(vibrato) / sr
    sig = np.sin(phase) + 0.28 * np.sin(2.0 * phase) + 0.1 * np.sin(3.0 * phase)
    env = (1.0 - np.exp(-t / 0.4)) * (1.0 - np.exp(-t * 0.35))
    return _one_pole_lowpass(sig * env, sr, 5200.0)


def _arp_note(freq: float, n: int, sr: int) -> np.ndarray:
    t = np.arange(n) / sr
    sig = np.sin(2.0 * np.pi * freq * t) + 0.12 * np.sin(2.0 * np.pi * freq * 2.0 * t)
    return sig * np.exp(-t * 11.0)


def _counter_melody_note(freq: float, n: int, sr: int) -> np.ndarray:
    t = np.arange(n) / sr
    sig = np.sin(2.0 * np.pi * freq * t) * (1.0 - np.exp(-t / 0.08))
    return sig * np.exp(-t * 2.2)


def _place_stereo_or_mono(
    mix: np.ndarray,
    sig: np.ndarray,
    start: int,
    gain: float,
    pan: float,
    stereo: bool,
) -> None:
    if stereo:
        place(mix, sig, start, pan=pan, gain=gain)
    else:
        place_mono(mix, sig, start, gain=gain)


def add_texture_layers(
    mix: np.ndarray,
    track: dict,
    sr: int,
    bar_samples: int,
    beat_samples: float,
    stereo: bool,
    rng: np.random.Generator,
) -> tuple[np.ndarray, np.ndarray]:
    """Pads, symphonic halo, BPM arps, sparse counter-melody. Returns (dry, delay_send)."""
    progression = list(track["progression"])
    bars = len(progression)
    delay_send = np.zeros_like(mix)
    bpm = float(track["bpm"])
    feel = str(track.get("feel") or "pop")
    sixteenth_feels = {"funk", "moog-funk", "moog-synthwave", "house"}
    use_sixteenth = feel in sixteenth_feels

    for bar, symbol in enumerate(progression):
        texture = texture_at_bar(track, bar)
        is_chorus = is_loud_bar(track, bar)
        if texture == "sparse":
            is_chorus = False
        midis_low = _chord_midis(symbol, 52)
        pad_n = int(bar_samples * 0.97)
        if pad_n > 0:
            pad = np.zeros(pad_n)
            for midi in midis_low:
                pad += _warm_pad_voice(midi_to_hz(midi), pad_n, sr)
            pad /= max(1, len(midis_low))
            pad *= 0.55 + 0.45 * (0.5 - 0.5 * np.cos(np.pi * np.minimum(1.0, np.arange(pad_n) / max(pad_n - 1, 1))))
            g_pad = 0.14 if is_chorus else 0.11
            if feel in ("ambient", "strings", "moog-swell"):
                g_pad *= 1.15
            _place_stereo_or_mono(mix, pad, _at(bar, 0, bar_samples, beat_samples), g_pad, -0.12, stereo)
            if feel not in ("hard-rock",):
                halo = np.zeros(pad_n)
                for midi in midis_low:
                    halo += _symphonic_halo(midi_to_hz(midi + 12), pad_n, sr)
                halo /= max(1, len(midis_low))
                _place_stereo_or_mono(mix, halo, _at(bar, 0, bar_samples, beat_samples), 0.045, 0.08, stereo)

        if feel in ("hard-rock", "bluegrass"):
            continue
        if texture == "sparse":
            continue
        steps = 16 if use_sixteenth else 8
        if texture == "medium":
            steps = max(4, steps // 2)
        arp_midis = _chord_midis(symbol, 64 if use_sixteenth else 60)
        if len(arp_midis) < 2:
            arp_midis = _chord_midis(symbol, 55)
        order = list(arp_midis) + [arp_midis[0] + 12]
        step_len = beat_samples / (4.0 if use_sixteenth else 2.0)
        note_n = max(1, int(step_len * 0.78))
        for step in range(steps):
            midi = order[step % len(order)]
            arp = _arp_note(midi_to_hz(midi), note_n, sr)
            t0 = _at(bar, step / (4.0 if use_sixteenth else 2.0), bar_samples, beat_samples)
            g_arp = 0.07 if use_sixteenth else 0.085
            pan = 0.42 if step % 2 == 0 else -0.35
            if stereo:
                place(mix, arp, t0, pan=pan, gain=g_arp * (1.08 if is_chorus else 1.0))
                place(delay_send, arp, t0, pan=pan, gain=g_arp * 0.85)
            else:
                place_mono(mix, arp, t0, g_arp * (1.08 if is_chorus else 1.0))
                place_mono(delay_send, arp, t0, g_arp * 0.85)

        if texture == "sparse":
            continue
        if bar % 4 == 2 and feel not in ("house", "moog-classical"):
            root = _root_midi(symbol, 60)
            tones = _chord_midis(symbol, 67)
            pick = tones[(bar // 4) % len(tones)]
            cm_n = max(1, int(beat_samples * 2.8))
            note = _counter_melody_note(midi_to_hz(pick), cm_n, sr)
            t_cm = _at(bar, 0.5, bar_samples, beat_samples)
            pan_cm = -0.55 if bar % 8 < 4 else 0.55
            if stereo:
                place(mix, note, t_cm, pan=pan_cm, gain=0.09)
                place(delay_send, note, t_cm, pan=pan_cm, gain=0.07)
            else:
                place_mono(mix, note, t_cm, 0.08)

    return mix, delay_send


def _fft_convolve(sig: np.ndarray, ir: np.ndarray) -> np.ndarray:
    n = len(sig) + len(ir) - 1
    nfft = 1 << (n - 1).bit_length()
    out = irfft(rfft(sig, nfft) * rfft(ir, nfft), nfft)
    return out[: len(sig)]


def _schroeder_reverb(x: np.ndarray, sr: int, stereo: bool, pre_ms: float, decay_s: float) -> np.ndarray:
    if x.size == 0:
        return x
    pre = max(0, int(pre_ms * 0.001 * sr))
    ir_len = min(int(decay_s * sr * 1.6) + pre + 512, 12000)
    t = np.arange(ir_len) / sr
    rng = np.random.default_rng(17)
    tail = np.exp(-t * (3.5 / max(decay_s, 0.2)))
    ir = rng.standard_normal(ir_len) * tail
    if pre < ir_len:
        ir[pre] += 1.0
    ir = _one_pole_lowpass(ir, sr, 7500.0 if stereo else 6500.0)
    ir /= np.max(np.abs(ir)) + 1e-9

    def conv1d(sig: np.ndarray) -> np.ndarray:
        wet = _fft_convolve(sig, ir)
        return _one_pole_lowpass(wet, sr, 11000.0 if stereo else 9000.0)

    if not stereo:
        mono = x if x.ndim == 1 else (x[:, 0] + x[:, 1]) * 0.5
        return conv1d(mono)
    return np.stack([conv1d(x[:, 0]), conv1d(x[:, 1])], axis=1)


def _dotted_eighth_delay(send: np.ndarray, bpm: float, sr: int, feedback: float) -> np.ndarray:
    if send.size == 0:
        return send
    delay_samp = max(1, int(round((60.0 / bpm) * 0.75 * sr)))
    fb = min(0.35, max(0.0, feedback))
    taps = 5
    ir = np.zeros(delay_samp * taps + 1)
    for k in range(taps):
        ir[delay_samp * (k + 1)] = fb**k
    if send.ndim == 1:
        return _fft_convolve(send, ir)
    return np.stack([_fft_convolve(send[:, ch], ir) for ch in range(send.shape[1])], axis=1)


def _section_trim(mix: np.ndarray, sr: int, bar_samples: int, track: dict, bars: int) -> None:
    fade_in_n = min(bar_samples, int(0.4 * sr))
    if fade_in_n > 0:
        ramp = np.linspace(0.72, 1.0, fade_in_n)
        if mix.ndim == 1:
            mix[:fade_in_n] *= ramp
        else:
            mix[:fade_in_n, :] *= ramp[:, None]
    for bar in range(bars):
        g = bar_gain_linear(track, bar)
        s0 = bar * bar_samples
        s1 = min(len(mix), s0 + bar_samples)
        if mix.ndim == 1:
            mix[s0:s1] *= g
        else:
            mix[s0:s1, :] *= g


def _bus_compressor(mix: np.ndarray, sr: int, threshold: float = 0.125, ratio: float = 4.0) -> np.ndarray:
    """threshold ~ -18 dBFS; block-smoothed gain reduction (fast, gentle glue)."""
    if mix.size == 0:
        return mix
    block = max(64, int(0.008 * sr))
    if mix.ndim == 1:
        levels = np.abs(mix)
    else:
        levels = np.max(np.abs(mix), axis=1)
    env = float(np.max(levels)) if levels.size else 0.0
    gains = np.ones(len(levels))
    for start in range(0, len(levels), block):
        end = min(len(levels), start + block)
        peak = float(np.max(levels[start:end]))
        env = env * 0.55 + peak * 0.45
        if env > threshold:
            over = env / threshold
            g = (threshold * (over ** (1.0 - 1.0 / ratio))) / max(env, 1e-9)
        else:
            g = 1.0
        gains[start:end] = g
    if mix.ndim == 1:
        return mix * gains
    return mix * gains[:, None]


def _hf_shelf(mix: np.ndarray, sr: int, cutoff: float = 13000.0) -> np.ndarray:
    if mix.ndim == 1:
        low = _one_pole_lowpass(mix, sr, cutoff)
        return low + (mix - low) * 0.55
    out = mix.copy()
    for ch in range(mix.shape[1]):
        low = _one_pole_lowpass(mix[:, ch], sr, cutoff)
        out[:, ch] = low + (mix[:, ch] - low) * 0.55
    return out


def master_practice_mix(
    mix: np.ndarray,
    track: dict,
    sr: int,
    delay_send: np.ndarray | None = None,
) -> np.ndarray:
    """Reverb, delay on send, dynamics, compression, gentle ceiling."""
    stereo = mix.ndim == 2
    bpm = float(track["bpm"])
    bars = len(track["progression"])
    bar_samples = int(round(4.0 * 60.0 / bpm * sr))
    _section_trim(mix, sr, bar_samples, track, bars)

    rev_wet_db = -20.0 if stereo else -24.0
    rev_wet = 10 ** (rev_wet_db / 20.0)
    pre_ms = 28.0 if stereo else 12.0
    decay = 2.2 if stereo else 0.85
    wet = _schroeder_reverb(mix, sr, stereo, pre_ms, decay)
    if stereo:
        mix = mix + wet * rev_wet
    else:
        mix = mix + wet * rev_wet

    if delay_send is not None and np.any(delay_send):
        dly = _dotted_eighth_delay(delay_send, bpm, sr, 0.32)
        dly_gain = 10 ** (-20.0 / 20.0)
        mix = mix + dly * dly_gain

    mix = np.tanh(mix * 1.18)
    mix = _bus_compressor(mix, sr)
    mix = _hf_shelf(mix, sr)

    peak = float(np.max(np.abs(mix))) if mix.size else 1.0
    if peak > 1e-8:
        mix = mix * (0.89 / peak)

    fade = int(0.012 * sr)
    if len(mix) > fade:
        ramp = np.linspace(1.0, 0.0, fade)
        if stereo:
            mix[-fade:, :] *= ramp[:, None]
        else:
            mix[-fade:] *= ramp

    rms = float(np.sqrt(np.mean(mix**2))) if mix.size else 0.0
    if rms < 0.02 and mix.size:
        mix = mix * (0.028 / max(rms, 1e-9))
        peak = float(np.max(np.abs(mix)))
        if peak > 0.89:
            mix *= 0.89 / peak
    return mix