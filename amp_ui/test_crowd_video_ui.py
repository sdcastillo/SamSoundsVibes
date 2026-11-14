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
    assert 'id="vt-retry-mux"' in html


def test_crowd_video_take_js_wires_api():
    js = (REPO / "amp_ui/static/crowd/video_take.js").read_text(encoding="utf-8")
    assert "/api/video/start" in js
    assert "/api/video/sync" in js
    assert "/api/video/" in js and "/upload" in js
    assert "client_video_start_ms" in js
    assert "nudge" in js
    assert "/remux" in js


def test_crowd_video_take_js_prefers_mp4_mime_before_webm():
    js = (REPO / "amp_ui/static/crowd/video_take.js").read_text(encoding="utf-8")
    assert "RECORDER_MIME_PRIORITY" in js
    mp4_pos = js.find('"video/mp4"')
    vp8_pos = js.find('"video/webm;codecs=vp8,opus"')
    assert mp4_pos > 0 and vp8_pos > mp4_pos
    assert "pickRecorderMimeType" in js
    assert "MediaRecorder.isTypeSupported" in js


def test_crowd_top_record_video_button_and_anchor():
    html = (REPO / "amp_ui/static/crowd/index.html").read_text(encoding="utf-8")
    assert 'id="vt-record-top"' in html
    assert "Record Video" in html
    assert 'id="video-take"' in html
    assert "chess9" in html
    assert "video_take.js?v=9" in html
    assert "Add to Home Screen" in html


def test_crowd_top_button_wires_to_card_record():
    js = (REPO / "amp_ui/static/crowd/video_take.js").read_text(encoding="utf-8")
    assert "vt-record-top" in js
    assert "vtRecord.click()" in js
    assert "video-take" in js
    assert "scrollToVideoTake" in js or "scrollIntoView" in js


def test_crowd_html_cache_bust_and_server_no_cache():
    html = (REPO / "amp_ui/static/crowd/index.html").read_text(encoding="utf-8")
    assert "?v=chess9" in html or "chess9" in html
    server = (REPO / "amp_ui/server.py").read_text(encoding="utf-8")
    crowd_block = server.split("def crowd_fx")[1].split("def ", 1)[0]
    assert "no-cache" in crowd_block
    assert "must-revalidate" in crowd_block