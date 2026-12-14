"""Drop-in DSP fixes for guitar_amp_engine.FastAmp (see PR description).

Every helper keeps its state in explicit attributes so FastAmp can own it.
numba is optional: without it the kernels run as plain Python.
"""
import numpy as np
from scipy import fft, signal

try:
    from numba import njit

    def jit(func):
        return njit(cache=True)(func)

except ImportError:  # pragma: no cover

    def jit(func):
        return func


MAX_DELAY_S = 2.0


def delay_ring_size(rate):
    """Ring big enough for 3 taps at the maximum delay (fixes late delay_ms growth)."""
    return int(rate * MAX_DELAY_S) * 3 + 8192


def clamp_delay_ms(delay_ms):
    return float(np.clip(delay_ms, 1.0, MAX_DELAY_S * 1000.0))


class StatefulSOS:
    """Float64 second-order-section cascade that keeps state across blocks."""

    def __init__(self, sos):
        self.set_sos(sos)

    def set_sos(self, sos):
        sos = np.asarray(sos, dtype=np.float64)
        old = getattr(self, "zi", None)
        self.sos = sos
        if old is None or old.shape[0] != sos.shape[0]:
            self.zi = np.zeros((sos.shape[0], 2))

    def process(self, block):
        out, self.zi = signal.sosfilt(self.sos, block, zi=self.zi)
        return out.astype(np.float32)


def make_rumble_filter(rate, cutoff_hz=30.0):
    """Replaces the 64-tap boxcar subtraction (a ~330 Hz high-pass with block-edge errors)."""
    return StatefulSOS(signal.butter(2, cutoff_hz, "highpass", fs=rate, output="sos"))


def make_dc_blocker(rate, cutoff_hz=15.0):
    return StatefulSOS(signal.butter(1, cutoff_hz, "highpass", fs=rate, output="sos"))


_IDENT = (1.0, 0.0, 0.0, 0.0, 0.0)


class ToneStack:
    """Four fixed stages; a disabled stage is an identity section so state never shifts."""

    def __init__(self):
        self._filter = StatefulSOS([[1, 0, 0, 1, 0, 0]] * 4)
        self.active = False

    def update(self, specs):
        """specs: 4 tuples (b0, b1, b2, a1, a2) or None, in a fixed order."""
        if len(specs) != 4:
            raise ValueError("ToneStack needs exactly 4 stage specs")
        rows = [(b0, b1, b2, 1.0, a1, a2) for (b0, b1, b2, a1, a2) in (s or _IDENT for s in specs)]
        self._filter.set_sos(rows)
        self.active = any(s is not None for s in specs)

    def process(self, block):
        return self._filter.process(block) if self.active else block


@jit
def _gate_kernel(x, out, env, g, is_open, hold_left, open_thr, close_thr,
                 env_decay, hold_n, g_att, g_rel):
    for i in range(x.shape[0]):
        a = abs(x[i])
        env = a if a > env else env * env_decay
        if env > open_thr:
            is_open = True
            hold_left = hold_n
        elif env < close_thr:
            if hold_left > 0:
                hold_left -= 1
            else:
                is_open = False
        target = 1.0 if is_open else 0.0
        g += (target - g) * (g_att if target > g else g_rel)
        out[i] = x[i] * g
    return env, g, is_open, hold_left


class NoiseGate:
    """Gate with hysteresis, hold and smoothed gain (no per-cycle chatter)."""

    def __init__(self, rate):
        self.rate = float(rate)
        self.env = 0.0
        self.gain = 0.0
        self.is_open = False
        self.hold_left = 0
        self.env_decay = float(np.exp(-1.0 / (0.020 * rate)))
        self.hold_n = int(0.05 * rate)
        self.g_att = float(1.0 - np.exp(-1.0 / (0.001 * rate)))
        self.g_rel = float(1.0 - np.exp(-1.0 / (0.060 * rate)))

    def process(self, block, thresh):
        x = np.ascontiguousarray(block, dtype=np.float32)
        out = np.empty_like(x)
        self.env, self.gain, self.is_open, self.hold_left = _gate_kernel(
            x, out, self.env, self.gain, self.is_open, self.hold_left,
            float(thresh) * 1.2, float(thresh) * 0.85,
            self.env_decay, self.hold_n, self.g_att, self.g_rel,
        )
        return out


def crowd_period(samples, rate):
    """FFT autocorrelation pitch period (same lags as the original O(N^2) version)."""
    window = np.asarray(samples, dtype=np.float32)
    if window.size < 256:
        return 0
    window = window[-2048:]
    n = window.size
    c = window - window.mean()
    if float(np.dot(c, c)) < 1e-5:
        return 0
    mn = max(8, int(rate / 1000.0))
    mx = min(n - 2, int(rate / 70.0))
    if mx <= mn:
        return 0
    nfft = fft.next_fast_len(2 * n)
    spec = fft.rfft(c, nfft)
    corr = fft.irfft(spec * np.conj(spec), nfft)[: mx + 1] / np.arange(n, n - mx - 1, -1, dtype=np.float64)
    mid = corr[mn + 1 : mx - 1]
    lags = np.flatnonzero((mid >= corr[mn : mx - 2]) & (mid > corr[mn + 2 : mx])) + mn + 1
    if lags.size == 0:
        return 0
    vals = corr[lags]
    if vals.max() < 0.35 * corr[0]:
        return 0
    return int(lags[np.argmax(vals >= 0.9 * vals.max())])


def ramp(prev, new, frames):
    """Per-block linear ramp to avoid zipper noise on volume / mix / drive."""
    if prev == new:
        return np.float32(new)
    return np.linspace(prev, new, frames, endpoint=False, dtype=np.float32) + np.float32((new - prev) / frames)
