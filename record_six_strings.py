#!/usr/bin/env python3
"""
Record 30 seconds of all six strings through ProcessedGuitar,
then analyze levels and dominant frequencies.
"""

import os
import subprocess
import numpy as np

DURATION_SEC = 30
SAMPLE_RATE = 48000
SAMPLES = DURATION_SEC * SAMPLE_RATE
RAW_FILE = "six_strings.raw"
# ProcessedGuitar monitor is stereo; record 2ch and analyze left (guitar mono).
CHANNELS = 2
BYTES_NEEDED = SAMPLES * CHANNELS * 4

print(f"=== Recording {DURATION_SEC} seconds from ProcessedGuitar ===")
print("Play all six open strings (or a slow chromatic across the neck).")
print("Start playing now...\n")

cmd = [
    "pw-cat", "--record",
    "--target", "processed_guitar.monitor",
    "--rate", str(SAMPLE_RATE),
    "--channels", str(CHANNELS),
    "--format", "f32",
    "-n", str(SAMPLES),
    RAW_FILE,
]
# pw-cat often exits 1 even after a full capture on this PipeWire build.
result = subprocess.run(cmd)
size = os.path.getsize(RAW_FILE) if os.path.exists(RAW_FILE) else 0
if size < BYTES_NEEDED * 0.9:
    raise SystemExit(
        f"Recording failed (pw-cat exit {result.returncode}, "
        f"got {size} bytes, need ~{BYTES_NEEDED}). "
        "Is ProcessedGuitar running?"
    )
if result.returncode != 0:
    print(f"(pw-cat exited {result.returncode}; capture looks complete, continuing)\n")

raw = np.fromfile(RAW_FILE, dtype=np.float32)
if CHANNELS == 2:
    audio = raw.reshape(-1, 2)[:, 0]
else:
    audio = raw

if len(audio) == 0:
    print("No audio captured.")
    raise SystemExit(1)

rms = np.sqrt(np.mean(audio**2))
peak = np.max(np.abs(audio))
db_rms = 20 * np.log10(rms + 1e-12)
db_peak = 20 * np.log10(peak + 1e-12)

window = np.hanning(len(audio))
spectrum = np.abs(np.fft.rfft(audio * window))
freqs = np.fft.rfftfreq(len(audio), 1 / SAMPLE_RATE)

expected = {
    "Low E": 82.4,
    "A": 110.0,
    "D": 146.8,
    "G": 196.0,
    "B": 246.9,
    "High E": 329.6,
}

print("\n--- Overall ---")
print(f"RMS:  {db_rms:.1f} dBFS")
print(f"Peak: {db_peak:.1f} dBFS")

print("\n--- Strongest peaks near each open string ---")
for name, target in expected.items():
    mask = (freqs >= target - 15) & (freqs <= target + 15)
    if np.any(mask):
        idx = np.argmax(spectrum[mask])
        found = freqs[mask][idx]
        print(f"{name:7}  expected {target:6.1f} Hz   strongest {found:6.1f} Hz")
    else:
        print(f"{name:7}  expected {target:6.1f} Hz   (no peak in range)")

mask_all = freqs <= 1000
top_idx = np.argsort(spectrum[mask_all])[-8:][::-1]
print("\n--- Top peaks under 1000 Hz ---")
for i in top_idx:
    print(f"  {freqs[mask_all][i]:7.1f} Hz")

print("\nDone. File saved as six_strings.raw")
