"""Latency profiles for SamSoundsVibes: SHRED (lowest latency) vs SPACE (cleaner, deeper effects).

Drop next to the engine files. Wire-up points are listed at the bottom.
"""

PROFILES = {
    "shred": {
        "blocksize": 128,
        "jitter_blocks": "min",
        "stereo_width": 0.0,
        "noise_gate_scale": 0.5,
        "heavy_fx_allowed": False,
    },
    "space": {
        "blocksize": 512,
        "jitter_blocks": "default",
        "stereo_width": 1.0,
        "noise_gate_scale": 1.0,
        "heavy_fx_allowed": True,
    },
}

SPACE_HINTS = ("cathedral", "hall", "reverb", "ambient", "shimmer", "swell", "echo")


def pick_profile(config):
    """Explicit config['profile'] wins; otherwise infer from the preset."""
    explicit = str(config.get("profile") or "").lower()
    if explicit in PROFILES:
        return explicit
    name = str(config.get("preset") or "").lower()
    if any(h in name for h in SPACE_HINTS):
        return "space"
    if float(config.get("mix", 0.0)) >= 0.35 and float(config.get("feedback", 0.0)) >= 0.3:
        return "space"
    if float(config.get("harmonize_mix", 0.0)) > 0 or float(config.get("chorus_mix", 0.0)) > 0.4:
        return "space"
    return "shred"


def haas_gains(width):
    """Return (l_dry, l_delayed, r_dry, r_delayed). width 0 = centered dry, 1 = current sound."""
    w = max(0.0, min(1.0, float(width)))
    l_dry = 1.25 - 0.45 * w
    l_del = 0.45 * w
    r_dry = 1.25 - 0.80 * w
    r_del = 0.80 * w
    return l_dry, l_del, r_dry, r_del
