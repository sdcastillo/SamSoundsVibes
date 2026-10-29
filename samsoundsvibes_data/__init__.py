"""Cabinet impulse responses and factory presets shipped with the amp.

In a git checkout, ``presets/`` and ``irs/`` live at the repository root and
``amp_presets`` reads them from there. A wheel build copies the same folders
into this package so ``pip install .`` still finds them.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent
