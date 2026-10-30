#!/usr/bin/env python3
"""Smart pickup gesture latch. No hardware and no amp server.

Run from the repo root: python3 amp_ui/test_smart_pickup.py
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from guitar_amp_engine import (  # noqa: E402
    SMART_PICKUP_CLEAN_DRIVE,
    SMART_PICKUP_CENTS,
    SMART_PICKUP_GAIN_DRIVE,
    SMART_PICKUP_HIGH_CENTS,
    SMART_PICKUP_HIGH_HOLD_S,
    SMART_PICKUP_HIGH_MIDI,
    SMART_PICKUP_HOLD_S,
    FastAmp,
    estimate_pitch,
    is_pick_scrape,
    is_scream,
    smart_pickup_decision,
    smart_pickup_state,
    smart_pickup_voicing,
)

RATE = 48000


def _midi_hz(midi):
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def _sine(freq, seconds, amp=0.3):
    count = int(RATE * seconds)
    t = np.arange(count, dtype=np.float64) / RATE
    return (amp * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)


def _harmonics(freq, seconds=512 / RATE, amp=0.3, roll=1.0):
    """Plain fretted or open-string note: decaying harmonics, not a squeal."""
    count = max(128, int(RATE * seconds))
    t = np.arange(count, dtype=np.float64) / RATE
    tone = np.zeros(count, dtype=np.float64)
    for k in range(1, 40):
        partial = freq * k
        if partial >= RATE * 0.45:
            break
        tone += np.sin(2.0 * np.pi * partial * t) / (k ** roll)
    peak = float(np.max(np.abs(tone))) or 1.0
    return (amp * tone / peak).astype(np.float32)


def _pinch(seconds=512 / RATE):
    """Low fundamental plus a loud partial above 2 kHz. The tuner hears the low note."""
    count = max(128, int(RATE * seconds))
    t = np.arange(count, dtype=np.float64) / RATE
    tone = 0.08 * np.sin(2.0 * np.pi * 329.63 * t) + 0.28 * np.sin(2.0 * np.pi * 3200.0 * t)
    return tone.astype(np.float32)


def _decide(state, **kwargs):
    return smart_pickup_decision(state, **kwargs)


def test_scrape_latches_high_gain_once():
    action, state = _decide(smart_pickup_state(), scrape=True)
    assert action == "gain"
    drive, solo = smart_pickup_voicing(action)
    assert drive == SMART_PICKUP_GAIN_DRIVE and drive >= 24.0
    assert solo == 1.0
    again, held = _decide(state, scrape=True)
    assert again is None
    assert held["mode"] == "gain"


def test_e6_and_d6_latch_high_gain():
    # C6 and above, wide enough for vibrato, shorter than the open-E hold.
    for midi in (88, 86, SMART_PICKUP_HIGH_MIDI):
        state = smart_pickup_state()
        action, state = _decide(state, midi=midi, cents=0.0, dt=SMART_PICKUP_HIGH_HOLD_S - 0.02)
        assert action is None and state["mode"] is None
        action, state = _decide(state, midi=midi, cents=45.0, dt=0.03)
        assert action == "gain", midi
        assert smart_pickup_voicing(action) == (SMART_PICKUP_GAIN_DRIVE, 1.0)


def test_open_low_e_latches_clean():
    _, state = _decide(smart_pickup_state(), scrape=True)
    action, state = _decide(state, midi=40, cents=-20.0, dt=SMART_PICKUP_HOLD_S)
    assert action == "clean"
    drive, solo = smart_pickup_voicing(action)
    assert drive == SMART_PICKUP_CLEAN_DRIVE and drive <= 4.0
    assert solo == 0.0
    assert state["mode"] == "clean"


def test_ordinary_notes_and_short_holds_do_not_change():
    _, state = _decide(smart_pickup_state(), scrape=True)
    # 12th-fret high E is MIDI 76. B5 (MIDI 83) is still below the high-fret latch.
    for midi in (45, 64, 69, 76, 81, 83):
        action, state = _decide(state, midi=midi, cents=0.0, dt=1.0)
        assert action is None, midi
        assert state["mode"] == "gain"
    # Outside the cent window is not a cue to retune.
    state = smart_pickup_state()
    action, state = _decide(state, midi=88, cents=SMART_PICKUP_HIGH_CENTS + 1.0, dt=1.0)
    assert action is None and state["mode"] is None
    action, state = _decide(state, midi=40, cents=SMART_PICKUP_CENTS + 1.0, dt=1.0)
    assert action is None and state["mode"] is None
    # Two short high-fret chirps with a mid note between them do not add up.
    state = smart_pickup_state()
    _, state = _decide(state, midi=88, cents=20.0, dt=0.04)
    _, state = _decide(state, midi=64, cents=0.0, dt=0.3)
    action, state = _decide(state, midi=88, cents=-20.0, dt=0.04)
    assert action is None and state["mode"] is None
    # Vibrato may cross neighboring high notes inside ±50 cents and still latch.
    state = smart_pickup_state()
    action = None
    for midi, cents in ((86, 40.0), (87, -20.0), (88, 48.0), (89, -45.0)):
        action, state = _decide(state, midi=midi, cents=cents, dt=0.025)
    assert action == "gain"
    # The high-fret window is inclusive at ±50 cents.
    action, _state = _decide(
        smart_pickup_state(),
        midi=88,
        cents=SMART_PICKUP_HIGH_CENTS,
        dt=SMART_PICKUP_HIGH_HOLD_S,
    )
    assert action == "gain"


def test_scream_latches_gain_and_a_mid_note_does_not():
    action, state = _decide(smart_pickup_state(), scream=True)
    assert action == "gain"
    drive, solo = smart_pickup_voicing(action)
    assert drive == SMART_PICKUP_GAIN_DRIVE and solo == 1.0
    again, held = _decide(state, scream=True)
    assert again is None and held["mode"] == "gain"
    # One dry block is enough. No 200 ms hold.
    assert is_scream(_sine(3200.0, 512 / RATE, amp=0.25), RATE)
    assert is_scream(_pinch(), RATE)
    mid = _decide(smart_pickup_state(), midi=69, cents=5.0, dt=1.0)
    assert mid[0] is None and mid[1]["mode"] is None
    twelfth = _decide(smart_pickup_state(), midi=76, cents=0.0, dt=1.0)
    assert twelfth[0] is None and twelfth[1]["mode"] is None
    # Open strings and a normal mid-neck note are not squeals.
    for freq in (82.41, 110.0, 146.83, 196.0, 246.94, 329.63, 440.0, 659.25):
        assert not is_scream(_harmonics(freq), RATE), freq
    assert not is_scream(_sine(440.0, 512 / RATE), RATE)
    assert not is_scream(_sine(3200.0, 512 / RATE, amp=0.01), RATE)


def test_scrape_is_broadband_and_a_note_is_not():
    rng = np.random.default_rng(0)
    assert is_pick_scrape(0.3 * rng.standard_normal(512))
    assert not is_pick_scrape(_sine(329.63, 512 / RATE))
    assert not is_pick_scrape(0.01 * rng.standard_normal(512))


def test_tuner_hears_the_gesture_notes():
    for midi in (40, 64, 86, 88):
        found = estimate_pitch(_sine(_midi_hz(midi), 0.5), RATE)
        assert found is not None, midi
        assert found["midi"] == midi, (midi, found)
        assert abs(found["cents"]) <= SMART_PICKUP_CENTS, found


def _feed(amp, mono):
    for start in range(0, mono.size - 511, 512):
        frame = mono[start : start + 512]
        block = np.zeros((frame.size, 2), dtype=np.float32)
        block[:, 1] = frame
        amp.render(block, frame.size)


def _amp(drive=8.0, smart_pickup=1.0):
    return FastAmp(RATE, 380.0, 0.0, 0.0, drive, 0.35, smart_pickup=smart_pickup, solo=0.0)


def test_engine_scrape_latches_and_ordinary_notes_hold():
    amp = _amp()
    rng = np.random.default_rng(1)
    _feed(amp, (0.35 * rng.standard_normal(512)).astype(np.float32))
    assert amp.drive == SMART_PICKUP_GAIN_DRIVE
    assert amp.solo == 1.0
    assert amp.meters["pickup"] == 2.0
    _feed(amp, _sine(_midi_hz(64), 1.5))
    assert amp.drive == SMART_PICKUP_GAIN_DRIVE
    assert amp.solo == 1.0
    assert amp.meters["pickup"] == 2.0


def test_engine_open_low_e_latches_clean_and_high_e_latches_gain():
    clean = _amp(drive=18.0)
    _feed(clean, _sine(_midi_hz(40), 1.5))
    assert clean.drive == SMART_PICKUP_CLEAN_DRIVE, clean.drive
    assert clean.solo == 0.0
    assert clean.meters["pickup"] == 1.0

    gain = _amp(drive=4.0)
    _feed(gain, _sine(_midi_hz(88), 1.5))
    assert gain.drive == SMART_PICKUP_GAIN_DRIVE, gain.drive
    assert gain.solo == 1.0
    assert gain.meters["pickup"] == 2.0

    bridge = _amp(drive=4.0)
    _feed(bridge, _sine(_midi_hz(86), 1.5))
    assert bridge.drive == SMART_PICKUP_GAIN_DRIVE
    assert bridge.solo == 1.0


def test_engine_scream_latches_and_mid_note_holds():
    # The pitch tracker hears the low fundamental of a pinch, not the squeal.
    heard = estimate_pitch(_pinch(0.5), RATE)
    assert heard is not None and heard["midi"] < SMART_PICKUP_HIGH_MIDI, heard
    amp = _amp(drive=8.0)
    _feed(amp, _pinch(0.15))
    assert amp.drive == SMART_PICKUP_GAIN_DRIVE
    assert amp.solo == 1.0
    assert amp.meters["pickup"] == 2.0

    mid = _amp(drive=8.0)
    _feed(mid, _harmonics(440.0, 1.2))
    _feed(mid, _harmonics(329.63, 1.2))
    assert mid.drive == 8.0, mid.drive
    assert mid.solo == 0.0
    assert mid.meters["pickup"] == 0.0


def test_engine_ignores_gestures_when_the_toggle_is_off():
    amp = _amp(drive=8.0, smart_pickup=0.0)
    rng = np.random.default_rng(2)
    _feed(amp, (0.35 * rng.standard_normal(2048)).astype(np.float32))
    _feed(amp, _sine(_midi_hz(88), 1.5))
    assert amp.drive == 8.0
    assert amp.solo == 0.0
    assert amp.meters["pickup"] == 0.0


def main():
    tests = [
        test_scrape_latches_high_gain_once,
        test_e6_and_d6_latch_high_gain,
        test_open_low_e_latches_clean,
        test_ordinary_notes_and_short_holds_do_not_change,
        test_scream_latches_gain_and_a_mid_note_does_not,
        test_scrape_is_broadband_and_a_note_is_not,
        test_tuner_hears_the_gesture_notes,
        test_engine_scrape_latches_and_ordinary_notes_hold,
        test_engine_open_low_e_latches_clean_and_high_e_latches_gain,
        test_engine_scream_latches_and_mid_note_holds,
        test_engine_ignores_gestures_when_the_toggle_is_off,
    ]
    for test in tests:
        test()
        print(f"ok {test.__name__}")
    print(f"{len(tests)} tests passed")


if __name__ == "__main__":
    main()
