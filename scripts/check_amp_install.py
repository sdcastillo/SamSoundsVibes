#!/usr/bin/env python3
"""Import the amp, presets, and browser UI, then exit. Does not open a port."""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    try:
        import amp_presets
        import amp_ui.server
        import guitar_amp_engine  # noqa: F401
        import numpy  # noqa: F401
        import sounddevice  # noqa: F401
    except Exception as error:  # pragma: no cover - install-time failure
        print(f"Import check failed: {error}", file=sys.stderr)
        return 1

    from amp_presets import ir_names, load_factory

    names = ir_names()
    catalog = load_factory()
    presets = catalog.get("presets") or []
    index = Path(amp_ui.server.STATIC) / "index.html"
    song = Path(amp_ui.server.STATIC) / "song-studio.js"
    lessons = Path(amp_ui.server.STATIC) / "practice" / "tracks.json"
    missing = [path for path in (index, song, lessons) if not path.is_file()]
    if not names or not presets or missing:
        print(
            "Import check failed: "
            f"{len(presets)} presets, {len(names)} cabinets, missing {missing}",
            file=sys.stderr,
        )
        return 1
    print(
        "import ok: "
        f"{len(presets)} presets, {len(names)} cabinets, "
        f"UI {index}"
    )
    print(f"data root: {amp_presets.REPO}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
