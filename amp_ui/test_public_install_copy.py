"""The public install pages must match the scripts that actually exist."""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def test_download_page_documents_windows_mvp():
    html = (REPO / "site" / "download.html").read_text(encoding="utf-8")
    assert "scripts\\install-windows.ps1" in html or "scripts/install-windows.ps1" in html
    assert "scripts\\start-amp-ui.bat" in html or "start-amp-ui.bat" in html
    assert "WASAPI" in html
    windows = html.split("<h3>Windows", 1)[1].split("</article>", 1)[0]
    assert "Not supported yet" not in windows
    assert "is-off" not in windows
    macos = html.split("<h3>macOS", 1)[1]
    assert "Not supported yet" in macos
    assert (REPO / "scripts" / "install-windows.ps1").is_file()
    assert (REPO / "scripts" / "start-amp-ui.bat").is_file()


def test_music_landing_does_not_say_windows_is_unsupported():
    html = (REPO / "site" / "index.html").read_text(encoding="utf-8")
    assert "Windows MVP" in html or "Windows" in html and "WASAPI" in html
    assert "Windows and macOS are not supported yet" not in html
    assert "macOS is not supported yet" in html


def test_fan_page_names_moog_practice_loops():
    html = (REPO / "index.html").read_text(encoding="utf-8")
    for title in (
        "Moog Synthwave",
        "Moog Funk Odyssey",
        "Cathedral Moog Swells",
        "Moog Prog Rock",
    ):
        assert title in html
