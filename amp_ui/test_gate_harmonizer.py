#!/usr/bin/env python3
"""Noise gate, scale harmonizer, chorus/phaser, and signature preset catalog.

Run from the repo root: python3 amp_ui/test_gate_harmonizer.py
"""

import json
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from amp_presets import FX_DEFAULTS, IR_DIR, PLAY_KEYS, engine_params, get_preset, list_presets  # noqa: E402
from guitar_amp_engine import OUTPUT_CEILING, FastAmp, validate_params  # noqa: E402

RATE = 48000
BLOCK = 256
A2 = 110.0

SIGNATURE_ORDER = [
    "Midnight Jazz Lead",
    "Velvet Jazz Rhythm",
    "Slow Hand Blues Lead",
    "Juke Joint Blues Rhythm",
    "Arena Rock Lead",
    "Marshall Crunch Rhythm",
    "Razor Metal Lead",
    "Iron Riff Metal Rhythm",
    "Liquid Phaser Chorus",
    "Cathedral Swell",
    "Starlight Clean Echo",
    "80s Arena Rock Solo",
    "Spotlight Solo",
    "Funk Auto-Wah Pocket",
    "Silver Twin Harmony",
    "Neo-Classical Minor",
    "Subway Bass (-1 Oct)",
    "Cathedral Choir (+2 Oct)",
    "Cosmic Bell (+4 Oct)",
    "Turntable Glitch",
    "Ain't Talkin' 'Bout Love",
    "Panama (EVH Brown Sound)",
    "Crazy Train (Randy Rhoads Lead)",
    "Always With Me, Always With You",
    "For the Love of God (Vai Solo)",
    "Tender Surrender (Vai Swells)",
    "Brian May (Brighton Rock)",
    "Joe Perry (Walk This Way)",
    "Heart (Barracuda)",
    "Are You Gonna Be My Girl",
    "Mississippi Queen",
    "Muse Bellamy Rhythm (Touch FX)",
    "Muse Bellamy Lead Solo 1",
    "Muse Bellamy Solo 2 (Kaoss)",
    "Metallica Clean (Nothing Else Matters)",
    "Seek and Destroy (Metallica Heavy)",
    "Message in a Bottle (Chorus Clean)",
    "Johnny B. Goode (Chuck Berry)",
    "Beatles Abbey Road Chime",
    "Barracuda (Heart Gallop)",
    "Crystal Clean Chorus",
    "Glass Sky Ambient Clean",
    "Dream Clean Delay",
    "Phaser Breeze Clean",
    "Funk Snap Clean",
    "Nashville Twang Clean",
    "Midnight Jazz Clean",
    "Twelve-String Clean",
    "Dream On (Aerosmith Arpeggio)",
]

QUICK_PRESETS = [
    "Midnight Jazz Lead",
    "80s Arena Rock Solo",
    "Spotlight Solo",
    "Marshall Crunch Rhythm",
    "Panama (EVH Brown Sound)",
    "Muse Bellamy Lead Solo 1",
]

FLAT_EQ = (0.5, 0.55, 0.5)
SIGNATURE_NOTE_FREQ = 196.0
SIGNATURE_NOTE_AMP = 0.25
SIGNATURE_RENDER_BLOCKS = 192
SIGNATURE_MIN_RMS = 0.055
SIGNATURE_BAND_DB = 8.5


def _amp(**kwargs):
    return FastAmp(RATE, 380.0, 0.0, 0.0, 6.0, 0.35, **kwargs)


def _run_blocks(amp, mono):
    mono = np.asarray(mono, dtype=np.float32)
    return np.concatenate([amp.render(_stereo(mono[i : i + BLOCK]), BLOCK)[:, 0] for i in range(0, mono.size, BLOCK)])


def _stereo(mono):
    return np.column_stack((mono, mono))


def _burst(freq, seconds, amp=0.35, decay=2.5):
    t = np.arange(int(RATE * seconds), dtype=np.float64) / RATE
    return (amp * np.sin(2.0 * np.pi * freq * t) * np.exp(-decay * t)).astype(np.float32)


def _hiss(seconds=1.0, amp=0.012):
    rng = np.random.default_rng(42)
    return (rng.standard_normal(int(RATE * seconds)).astype(np.float32) * amp)


def _dominant(signal, lo=80.0, hi=4000.0):
    samples = np.asarray(signal, dtype=np.float64)
    if samples.size < 512:
        return 0.0
    power = np.abs(np.fft.rfft(samples[-4096:] * np.hanning(min(4096, samples.size))))
    freqs = np.fft.rfftfreq(min(4096, samples.size), 1.0 / RATE)
    mask = (freqs >= lo) & (freqs <= hi)
    if not np.any(mask):
        return 0.0
    return float(freqs[mask][np.argmax(power[mask])])


def _rms(signal):
    samples = np.asarray(signal, dtype=np.float64)
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(samples * samples)))


def _pick_test_signal(seconds=1.65):
    n = int(RATE * seconds)
    out = np.zeros(n, dtype=np.float32)
    for pt in np.arange(0.08, seconds - 0.1, 0.2):
        i0 = int(pt * RATE)
        seg = min(int(0.28 * RATE), n - i0)
        tt = np.arange(seg, dtype=np.float64) / RATE
        pluck = 0.62 * np.sin(2.0 * np.pi * A2 * tt) * np.exp(-4.5 * tt)
        out[i0 : i0 + seg] += pluck.astype(np.float32)
    return out


_PICK_TEST_SIGNAL = _pick_test_signal()


def _render_preset_play(play: dict) -> float:
    params = engine_params({"play": _play_complete(play), "name": play.get("preset", "")})
    params.pop("preset", None)
    # Level check uses a pick burst; swell/auto-wah/octave-down can silence steady tones.
    params["volume_swell"] = 0.0
    params["autowah"] = 0.0
    params["octave_down"] = 0.0
    amp = FastAmp(
        RATE,
        float(params["delay_ms"]),
        float(params["feedback"]),
        float(params["mix"]),
        float(params["drive"]),
        float(params["volume"]),
        bass=float(params["bass"]),
        mid=float(params["mid"]),
        treble=float(params["treble"]),
        presence=float(params["presence"]),
        wah_freq=float(params["wah_freq"]),
        wah_q=float(params["wah_q"]),
        wah_mix=float(params["wah_mix"]),
        ir=str(params.get("ir") or ""),
        ir_mix=float(params["ir_mix"]),
        low_cut=float(params["low_cut"]),
        high_cut=float(params["high_cut"]),
        aw_sens=float(params["aw_sens"]),
        aw_range=float(params["aw_range"]),
        aw_q=float(params["aw_q"]),
        aw_mix=float(params["aw_mix"]),
        crowd_scratch=float(params["crowd_scratch"]),
        crowd_octave=int(params["crowd_octave"]),
        crowd_sustain=int(params["crowd_sustain"]),
        noise_gate=float(params["noise_gate"]),
        harmonize_scale=str(params["harmonize_scale"]),
        harmonize_root=int(params["harmonize_root"]),
        harmonize_mix=float(params["harmonize_mix"]),
        chorus_mix=float(params["chorus_mix"]),
        phaser_mix=float(params["phaser_mix"]),
    )
    amp.signaled = True
    y = _run_blocks(amp, _PICK_TEST_SIGNAL)
    tail_start = int(len(y) * 0.25)
    tail_end = int(len(y) * 0.95)
    return _rms(y[tail_start:tail_end])


def test_noise_gate_clamps_hiss():
    os.environ.pop("AMP_GATE_OFF", None)
    amp = _amp(noise_gate=0.55)
    y = _run_blocks(amp, _hiss(1.5))
    assert float(np.max(np.abs(y))) < 0.02


def test_noise_gate_passes_note():
    os.environ.pop("AMP_GATE_OFF", None)
    amp = _amp(noise_gate=0.55)
    y = _run_blocks(amp, _burst(A2, 0.8, amp=0.4))
    assert float(np.max(np.abs(y))) > 0.05


def test_harmonizer_scales_raise_octave():
    source = _burst(A2, 1.2, amp=0.32)
    for scale in ("major_pentatonic", "minor_pentatonic", "major", "minor"):
        amp = _amp(harmonize_scale=scale, harmonize_mix=0.65, harmonize_root=9)
        y = _run_blocks(amp, source)
        late = y[RATE // 2 :]
        dom = _dominant(late, lo=180.0, hi=3500.0)
        assert dom > A2 * 1.55, (scale, dom)


def test_chorus_changes_signal():
    source = _burst(A2, 1.0, amp=0.3)
    dry = _run_blocks(_amp(chorus_mix=0.0), source)
    wet = _run_blocks(_amp(chorus_mix=0.65), source)
    diff = float(np.mean(np.abs(wet - dry)))
    assert diff > 0.002


def test_phaser_changes_signal():
    source = _burst(A2, 1.0, amp=0.3)
    dry = _run_blocks(_amp(phaser_mix=0.0), source)
    wet = _run_blocks(_amp(phaser_mix=0.55), source)
    diff = float(np.mean(np.abs(wet - dry)))
    assert diff > 0.002


def test_list_presets_signature_first():
    data = list_presets()
    rows = data["presets"]
    assert len(rows) == 177
    assert rows[0]["category"] == "Signature"
    assert rows[48]["category"] == "Signature"
    assert rows[49].get("category") is None


def test_signature_preset_order_and_slots():
    path = Path(__file__).resolve().parents[1] / "presets" / "signature.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    presets = data["presets"]
    assert len(presets) == 49
    for index, row in enumerate(presets):
        assert row["slot"] == 200 + index
        assert row["name"] == SIGNATURE_ORDER[index]


def _play_complete(play: dict) -> dict:
    out = dict(play)
    required = set(PLAY_KEYS)
    for key, default in FX_DEFAULTS.items():
        if key not in out:
            out[key] = default
    return out


def test_signature_presets_sculpted_and_valid():
    path = Path(__file__).resolve().parents[1] / "presets" / "signature.json"
    irs = {p.name for p in IR_DIR.glob("*.wav")}
    data = json.loads(path.read_text(encoding="utf-8"))
    for row in data["presets"]:
        play = _play_complete(row["play"])
        for key in PLAY_KEYS:
            if key == "preset":
                continue
            assert key in play, (row["name"], key)
        assert play["ir"] in irs, row["name"]
        eq = (play["bass"], play["treble"], play["presence"])
        assert eq != FLAT_EQ, row["name"]
        params = engine_params(row)
        validate_params(
            params["feedback"],
            params["mix"],
            params["volume"],
            noise_gate=params.get("noise_gate"),
            chorus_mix=params.get("chorus_mix"),
            phaser_mix=params.get("phaser_mix"),
        )


def _signature_specialty_voice(play: dict) -> bool:
    return (
        float(play["drive"]) < 5.0
        or float(play.get("octave_down", 0.0)) > 0.5
        or int(play.get("crowd_octave", 0) or 0) >= 2
    )


def test_signature_presets_audible_and_balanced():
    os.environ["AMP_GATE_OFF"] = "1"
    path = Path(__file__).resolve().parents[1] / "presets" / "signature.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    rms_vals = []
    standard_vals = []
    for row in data["presets"]:
        play = _play_complete(row["play"])
        level = _render_preset_play(play)
        rms_vals.append((row, level))
        if _signature_specialty_voice(play):
            assert level >= 0.002, (row["name"], level)
        else:
            assert level >= 0.055, (row["name"], level)
            standard_vals.append(level)
    median = float(np.median(standard_vals))
    for row, level in rms_vals:
        play = _play_complete(row["play"])
        if _signature_specialty_voice(play):
            continue
        ratio = level / max(median, 1e-6)
        assert 0.5 <= ratio <= 2.0, (row["name"], level, median, ratio)


def test_aint_talkin_bout_love_phaser_no_chorus():
    preset = get_preset(name="Ain't Talkin' 'Bout Love")
    play = preset["play"]
    assert float(play["phaser_mix"]) > 0.4
    assert float(play["chorus_mix"]) == 0.0


def test_panama_evh_and_pv_panama_heavy():
    for name in ("Panama (EVH Brown Sound)", "PV Panama"):
        preset = get_preset(name=name)
        play = preset["play"]
        assert float(play["treble"]) >= 0.70, name
        assert float(play["drive"]) >= 26.0, name
        assert float(play.get("phaser_mix", 0.0)) > 0.0, name


def test_midnight_jazz_lead_no_wah():
    preset = get_preset(name="Midnight Jazz Lead")
    play = preset["play"]
    assert float(play["wah_mix"]) == 0.0
    assert float(play.get("autowah", 0)) == 0.0


def test_for_the_love_of_god_cleaner_laser_off():
    preset = get_preset(name="For the Love of God (Vai Solo)")
    play = preset["play"]
    assert int(play.get("crowd_sustain", 0) or 0) == 0
    assert float(play["drive"]) <= 21.0


def test_metallica_clean_nothing_else_matters():
    preset = get_preset(name="Metallica Clean (Nothing Else Matters)")
    play = preset["play"]
    assert float(play["chorus_mix"]) >= 0.4
    assert float(play["drive"]) <= 5.0


def test_message_in_a_bottle_chorus_clean():
    preset = get_preset(name="Message in a Bottle (Chorus Clean)")
    play = preset["play"]
    assert float(play["chorus_mix"]) >= 0.6


def test_new_heavy_and_vintage_signature_presets_load():
    names = (
        "Seek and Destroy (Metallica Heavy)",
        "Johnny B. Goode (Chuck Berry)",
        "Beatles Abbey Road Chime",
        "Barracuda (Heart Gallop)",
    )
    for name in names:
        preset = get_preset(name=name)
        params = engine_params(preset)
        validate_params(
            params["feedback"],
            params["mix"],
            params["volume"],
            noise_gate=params.get("noise_gate"),
            chorus_mix=params.get("chorus_mix"),
            phaser_mix=params.get("phaser_mix"),
        )
        assert params["preset"] == name


def test_signature_quick_presets_load():
    for name in QUICK_PRESETS:
        preset = get_preset(name=name)
        params = engine_params(preset)
        validate_params(
            params["feedback"],
            params["mix"],
            params["volume"],
            noise_gate=params.get("noise_gate"),
            chorus_mix=params.get("chorus_mix"),
            phaser_mix=params.get("phaser_mix"),
        )
        assert params["preset"] == name


def _signature_picked_note(block_index: int) -> np.ndarray:
    t = (np.arange(BLOCK) + block_index * BLOCK) / float(RATE)
    freq = SIGNATURE_NOTE_FREQ
    amp = SIGNATURE_NOTE_AMP
    return (
        amp * np.sin(2.0 * np.pi * freq * t)
        + 0.12 * amp * np.sin(2.0 * np.pi * freq * 2.0 * t)
        + 0.06 * amp * np.sin(2.0 * np.pi * freq * 3.0 * t)
    ).astype(np.float32)


def _signature_steady_rms(preset: dict) -> tuple[float, float]:
    """Steady-state RMS of a picked note at G (196 Hz) through a Signature preset."""
    params = engine_params(preset)
    params.pop("preset", None)
    play = preset["play"]
    delayed = float(play.get("volume_swell", 0.0) or 0.0) > 0.05 or int(play.get("crowd_sustain", 0) or 0) >= 1
    amp = FastAmp(
        RATE,
        float(params.pop("delay_ms")),
        float(params.pop("feedback")),
        float(params.pop("mix")),
        float(params.pop("drive")),
        float(params.pop("volume")),
        **{key: value for key, value in params.items() if key != "volume"},
    )
    amp.signaled = True
    amp.ring.fill(0)
    amp.write = 0
    amp._cab_tail = None
    chunks: list[np.ndarray] = []
    peak = 0.0
    for index in range(SIGNATURE_RENDER_BLOCKS):
        mono = _signature_picked_note(index)
        ears = amp.render(_stereo(mono), BLOCK)
        peak = max(peak, float(np.max(np.abs(ears))))
        chunks.append(ears[:, 0].copy())
    audio = np.concatenate(chunks)
    if delayed:
        segment = audio[int(0.65 * RATE) : int(0.95 * RATE)]
        rms = float(np.sqrt(np.mean(segment.astype(np.float64) ** 2)))
    else:
        candidates: list[float] = []
        for start_s in (0.20, 0.28, 0.36):
            start = int(start_s * RATE)
            end = start + int(0.16 * RATE)
            seg = audio[start:end]
            if seg.size:
                candidates.append(float(np.sqrt(np.mean(seg.astype(np.float64) ** 2))))
        tail = audio[-int(0.2 * RATE) :]
        if tail.size:
            candidates.append(float(np.sqrt(np.mean(tail.astype(np.float64) ** 2))))
        rms = max(candidates) if candidates else 0.0
    return rms, peak


def test_signature_presets_audible_and_balanced():
    os.environ["AMP_GATE_OFF"] = "1"
    path = Path(__file__).resolve().parents[1] / "presets" / "signature.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    rows: list[tuple[str, float, float]] = []
    for preset in data["presets"]:
        rms, peak = _signature_steady_rms(preset)
        assert np.isfinite(rms) and np.isfinite(peak)
        assert peak <= float(OUTPUT_CEILING) + 1e-3, (preset["name"], peak)
        rows.append((preset["name"], rms, peak))
    median = float(np.median([row[1] for row in rows]))
    band = 10.0 ** (SIGNATURE_BAND_DB / 20.0)
    lo = median / band
    hi = median * band
    for name, rms, peak in rows:
        assert rms >= SIGNATURE_MIN_RMS, (name, rms)
        assert lo <= rms <= hi, (name, rms, lo, hi, median)


def main():
    os.environ["AMP_GATE_OFF"] = "1"
    tests = [
        test_noise_gate_clamps_hiss,
        test_noise_gate_passes_note,
        test_harmonizer_scales_raise_octave,
        test_chorus_changes_signal,
        test_phaser_changes_signal,
        test_list_presets_signature_first,
        test_signature_preset_order_and_slots,
        test_signature_presets_sculpted_and_valid,
        test_signature_presets_audible_and_balanced,
        test_aint_talkin_bout_love_phaser_no_chorus,
        test_panama_evh_and_pv_panama_heavy,
        test_midnight_jazz_lead_no_wah,
        test_signature_quick_presets_load,
        test_signature_presets_audible_and_balanced,
        test_for_the_love_of_god_cleaner_laser_off,
        test_metallica_clean_nothing_else_matters,
        test_message_in_a_bottle_chorus_clean,
        test_new_heavy_and_vintage_signature_presets_load,
    ]
    for test in tests:
        test()
        print(f"ok {test.__name__}")
    print(f"{len(tests)} tests passed")


if __name__ == "__main__":
    main()