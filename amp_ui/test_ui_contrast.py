"""Static checks for Crowd Fx / Pitch panel helper text contrast rules."""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def test_brand_chess_laser_hint_on_pale_pitch_card():
    css = (REPO / "amp_ui/static/brand-chess.css").read_text(encoding="utf-8")
    assert ".card-pitch .laser-hint" in css
    assert "text-shadow: none" in css
    assert "#0B1F3A" in css.split(".card-pitch .laser-hint")[1].split("}")[0]


def test_crowd_remote_fx_label_contrast_per_surface():
    css = (REPO / "amp_ui/static/crowd/style.css").read_text(encoding="utf-8")
    assert ".crowd .fx-card:nth-child(1) .fx-label p { color: #2A2A2A" in css
    assert ".crowd .fx-card:nth-child(3) .fx-label p { color: #2A2A2A" in css
    assert "color: rgba(247, 247, 247, 0.88)" in css
    assert ".fx-label p" in css and "#2A2A2A" in css