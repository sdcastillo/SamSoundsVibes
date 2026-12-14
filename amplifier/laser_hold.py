"""Fixed LASER hold core and helpers (drop-in for guitar_amp_engine.py).

Changes vs. the original:
- One shared core, njit-compiled when numba is available, plain Python otherwise.
- 2-D buffers + length arrays instead of lists of arrays (numba cannot take those).
- Fade lengths clamped to >= 1 (no ZeroDivisionError in the audio callback).
- Denormal flushing in the comb / all-pass feedback paths.
- read_exact(): safe frame reads from pw-cat (no dropped partial reads).
"""
import os

import numpy as np

_LASER_NUMBA_DISABLED = os.environ.get("SAMS_NO_NUMBA") == "1"
_LASER_HOLD_FAST = None  # None = not built, False = failed, callable = compiled


def _laser_hold_core(
    source, out, loop, length, pos, lp_state, lp_a,
    comb_bufs, comb_len, comb_idx, comb_lp, comb_fb, comb_damp,
    ap_x, ap_y, ap_len, ap_idx, ap_g,
    wet_gain, gain, infade_left, infade_total,
    release_left, release_total, release,
):
    infade_total = max(infade_total, 1)
    release_total = max(release_total, 1)
    n_comb = comb_bufs.shape[0]
    n_ap = ap_x.shape[0]
    for i in range(source.shape[0]):
        held = loop[pos]
        pos += 1
        if pos >= length:
            pos = 0
        lp_state = lp_state + lp_a * (held - lp_state)
        held = lp_state

        comb_sum = 0.0
        for c in range(n_comb):
            ci = comb_idx[c]
            delayed = comb_bufs[c, ci]
            lp = comb_lp[c] + comb_damp * (delayed - comb_lp[c])
            if abs(lp) < 1e-20:
                lp = 0.0
            comb_lp[c] = lp
            comb_bufs[c, ci] = held + comb_fb * lp
            ci += 1
            if ci >= comb_len[c]:
                ci = 0
            comb_idx[c] = ci
            comb_sum += delayed
        wet = comb_sum / n_comb

        for a in range(n_ap):
            ai = ap_idx[a]
            wet_out = -ap_g * wet + ap_x[a, ai] + ap_g * ap_y[a, ai]
            if abs(wet_out) < 1e-20:
                wet_out = 0.0
            ap_x[a, ai] = wet
            ap_y[a, ai] = wet_out
            ai += 1
            if ai >= ap_len[a]:
                ai = 0
            ap_idx[a] = ai
            wet = wet_out

        sample = held + wet_gain * wet
        if release:
            if release_left > 0:
                done = 1.0 - release_left / release_total
                gain = 0.5 * (1.0 + np.cos(np.pi * done))
                release_left -= 1
            else:
                gain = 0.0
            out[i] = (1.0 - gain) * source[i] + gain * sample
        elif infade_left > 0:
            done = 1.0 - infade_left / infade_total
            w = done * done * (3.0 - 2.0 * done)
            infade_left -= 1
            out[i] = (1.0 - w) * source[i] + w * sample * gain
        else:
            if gain < 1.0:
                gain = min(1.0, gain + 1.0 / infade_total)
            out[i] = sample * gain
    return pos, lp_state, gain, infade_left, release_left


def make_laser_state(comb_lengths, ap_lengths):
    cmax, amax = max(comb_lengths), max(ap_lengths)
    return dict(
        comb_bufs=np.zeros((len(comb_lengths), cmax), np.float32),
        comb_len=np.asarray(comb_lengths, np.int64),
        comb_idx=np.zeros(len(comb_lengths), np.int64),
        comb_lp=np.zeros(len(comb_lengths), np.float32),
        ap_x=np.zeros((len(ap_lengths), amax), np.float32),
        ap_y=np.zeros((len(ap_lengths), amax), np.float32),
        ap_len=np.asarray(ap_lengths, np.int64),
        ap_idx=np.zeros(len(ap_lengths), np.int64),
    )


def _set_laser_fast(value):
    global _LASER_HOLD_FAST
    _LASER_HOLD_FAST = value


def _laser_hold_core_fast():
    """Compiled core, or None when disabled or unavailable."""
    if _LASER_NUMBA_DISABLED or _LASER_HOLD_FAST is False:
        return None
    if callable(_LASER_HOLD_FAST):
        return _LASER_HOLD_FAST
    try:
        from numba import njit

        _set_laser_fast(njit(cache=True)(_laser_hold_core))
    except Exception as error:
        print(f"LASER numba unavailable ({type(error).__name__}: {error})", flush=True)
        _set_laser_fast(False)
        return None
    return _LASER_HOLD_FAST


def laser_hold_core():
    """Always returns a usable callable (numba if possible, else pure Python)."""
    return _laser_hold_core_fast() or _laser_hold_core


def laser_numba_active():
    return _laser_hold_core_fast() is not None


def laser_render_backend_label():
    if _LASER_NUMBA_DISABLED:
        return "python (SAMS_NO_NUMBA=1)"
    return "numba" if laser_numba_active() else "python (numba not installed)"


def warmup_laser_numba(blocksize=256, rate=48000):
    """JIT-compile the LASER hold path before the audio callback runs."""
    core = _laser_hold_core_fast()
    if core is None:
        return
    try:
        n = max(64, int(blocksize))
        st = make_laser_state([64, 61, 59, 53], [32, 29])
        core(
            np.zeros(n, np.float32), np.zeros(n, np.float32),
            np.full(512, 0.02, np.float32), 512, 0, 0.0, 0.05,
            st["comb_bufs"], st["comb_len"], st["comb_idx"], st["comb_lp"], 0.84, 0.28,
            st["ap_x"], st["ap_y"], st["ap_len"], st["ap_idx"], 0.5,
            0.55, 1.0, 0, 32, 0, 32, False,
        )
    except Exception as error:
        _set_laser_fast(False)
        print(
            f"LASER numba warmup failed ({type(error).__name__}: {error}); using Python hold.",
            flush=True,
        )


def read_exact(stream, buf):
    """Fill bytearray buf from an unbuffered stream; False on EOF."""
    view, got = memoryview(buf), 0
    while got < len(buf):
        n = stream.readinto(view[got:])
        if not n:
            return False
        got += n
    return True
