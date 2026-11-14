"""Static checks for Famous Riffs UI on the Practice tab."""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def test_index_has_famous_riffs_section():
    html = (REPO / "amp_ui/static/index.html").read_text(encoding="utf-8")
    assert 'id="famous-riffs"' in html
    assert 'id="famous-riffs-list"' in html
    assert "Famous Riffs" in html


def test_practice_js_loads_riff_tabs_and_uses_api_preset():
    js = (REPO / "amp_ui/static/practice.js").read_text(encoding="utf-8")
    assert "initFamousRiffs" in js
    assert "practice/riff_tabs.json" in js
    assert "loadPreset" in js
    assert "Switch to this FX" in js


def test_famous_riff_tab_rendered_verbatim_no_reorder():
    """Tab text must be shown as stored (high e on top); no split/reverse in JS."""
    js = (REPO / "amp_ui/static/practice.js").read_text(encoding="utf-8")
    assert "pre.textContent = entry.tab" in js
    idx = js.find("initFamousRiffs")
    assert idx >= 0
    block = js[idx : idx + 6000]
    assert "entry.tab" in block
    assert "split" not in block or "riff_tabs.json" in block
    # Must not reverse string lines when rendering the ASCII tab
    assert ".reverse(" not in block


def test_practice_css_famous_riff_tab_contrast():
    css = (REPO / "amp_ui/static/practice.css").read_text(encoding="utf-8")
    assert ".famous-riff-tab-wrap" in css
    assert ".famous-riff-tab" in css
    assert "color: #F7F7F7" in css
    assert "background: #0B1F3A" in css