"""Static checks for Video Takes on the Crowd page."""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def test_crowd_html_has_video_take_section():
    html = (REPO / "amp_ui/static/crowd/index.html").read_text(encoding="utf-8")
    assert "Video Take" in html
    assert 'id="vt-record"' in html
    assert 'id="vt-stop"' in html
    assert 'id="vt-nudge-plus"' in html
    assert 'id="vt-external"' in html
    assert 'id="vt-share"' in html


def test_crowd_video_take_js_wires_api():
    js = (REPO / "amp_ui/static/crowd/video_take.js").read_text(encoding="utf-8")
    assert "/api/video/start" in js
    assert "/api/video/sync" in js
    assert "/api/video/" in js and "/upload" in js
    assert "client_video_start_ms" in js
    assert "nudge" in js