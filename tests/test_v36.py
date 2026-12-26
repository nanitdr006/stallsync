"""3.6: Apple-style look: accent colour, automatic light/dark, bundled font."""
from pathlib import Path

from fastapi.testclient import TestClient

from stallsync.config import Config
from stallsync.server import create_app
from test_phase2 import make_hub

WEB = Path(__file__).resolve().parent.parent / "web"


def test_accent_colour_and_automatic_appearance_are_saved(tmp_path):
    hub = make_hub(tmp_path)
    try:
        assert Config(tmp_path / "x.yaml").get("ui.accent") == "coral"  # Dear Moments coral by default
        with TestClient(create_app(hub)) as c:
            r = c.post("/api/settings", json={"ui": {"accent": "blue", "theme": "auto"}})
            assert r.status_code == 200
            ui = c.get("/api/settings").json()["config"]["ui"]
            assert ui["accent"] == "blue" and ui["theme"] == "auto"
            f = c.get("/static/brand/inter.woff2?v=1")
            assert f.status_code == 200 and f.content[:4] == b"wOF2" and "immutable" in f.headers["cache-control"]
    finally:
        hub.stop()


def test_dashboard_has_the_apple_style_pieces():
    html = (WEB / "dashboard.html").read_text(encoding="utf-8")
    assert 'id="s_accent"' in html and html.count("data-accent=") == 8
    assert 'value="auto"' in html
    css = (WEB / "style.css").read_text(encoding="utf-8")
    for piece in (".topbar.scrolled", ".lights i.r", "--accent-base", "Inter DM", "backdrop-filter: saturate(180%)"):
        assert piece in css, piece
    assert (WEB / "brand" / "inter-OFL.txt").exists()  # the font's free licence travels with it
