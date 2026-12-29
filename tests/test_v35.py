"""3.5: smooth animated dashboard, fast loading, clear layout."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stallsync.server import create_app
from test_phase2 import make_hub
from test_stallsync import jpeg_bytes, wait_for

WEB = Path(__file__).resolve().parent.parent / "web"


@pytest.fixture
def hub(tmp_path):
    h = make_hub(tmp_path)
    yield h
    h.stop()


def test_scripts_and_styles_are_zipped_and_kept_by_the_browser(hub):
    with TestClient(create_app(hub)) as c:
        page = c.get("/", headers={"Accept-Encoding": "gzip"})
        assert page.headers.get("content-encoding") == "gzip"
        assert page.headers["cache-control"] == "no-store"  # the page itself is always fresh
        links = re.findall(r'(?:src|href)="(/static/[^"]+\?v=[^"]+)"', page.text)
        for name in ("style.css", "motion.js", "dashboard.js", "logo-compact.webp"):
            assert any(name in u for u in links), name
        for u in links:
            r = c.get(u, headers={"Accept-Encoding": "gzip"})
            assert r.status_code == 200
            assert "immutable" in r.headers["cache-control"], u  # versioned: never asked for again
            if u.split("?")[0].endswith((".js", ".css")):
                assert r.headers.get("content-encoding") == "gzip", u
        # without a version the browser still checks (cheap 304)
        assert c.get("/static/style.css").headers["cache-control"] == "no-cache"
        assert c.get("/static/nope.css?v=1").headers.get("cache-control") != "public, max-age=31536000, immutable"


def test_photos_are_never_zipped(hub):
    with TestClient(create_app(hub)) as c:
        r = c.post("/api/upload", files={"files": ("a.jpg", jpeg_bytes(1200, 900), "image/jpeg")}, data={"device": "t"})
        pid = r.json()["saved"][0]["id"] if "saved" in r.json() else hub.db.photos(limit=1)[0]["id"]
        assert wait_for(lambda: hub.db.photo(pid)["thumb_path"], 20)
        t = c.get(f"/media/thumb/{pid}", headers={"Accept-Encoding": "gzip"})
        assert t.status_code == 200 and "content-encoding" not in t.headers
        s = c.get("/api/state", headers={"Accept-Encoding": "gzip"})
        assert s.headers.get("content-encoding") == "gzip"


def test_light_logos_are_used_on_every_page():
    for name in ("logo-compact.webp", "logo.webp", "mark.webp"):
        f = WEB / "brand" / name
        assert f.exists() and f.stat().st_size < 70_000, name
    assert "logo.webp" in (WEB / "customer.html").read_text(encoding="utf-8")  # customers on mobile data load ~5x less
    assert "logo-compact.webp" in (WEB / "upload.html").read_text(encoding="utf-8")


def test_menu_is_grouped_and_every_page_is_clear():
    html = (WEB / "dashboard.html").read_text(encoding="utf-8")
    nav = re.search(r'<nav id="nav">(.*?)</nav>', html, re.S).group(1)
    assert re.findall(r'class="nav-label">([^<]+)<', nav) == ["Studio", "Set up", "Manage"]
    pages = re.findall(r'data-page="(\w+)"', nav)
    assert pages == ["live", "queue", "sales", "products", "designs", "print", "devices", "customers", "events", "locations", "settings"]
    for p in pages:
        assert f'id="page-{p}"' in html, p
    # the stall Wi-Fi is set in one place only
    assert html.count('id="w_ssid"') == 1
    for old in ("s_wifi_ssid", "s_wifi_pw", "cu_ssid", "cu_pass"):
        assert old not in html
    # customers have their own page, with the internet link inside it
    cust = html[html.index('id="page-customers"'):html.index('id="page-devices"')]
    assert 'id="custPanel"' in cust and 'id="inetBox"' in cust


def test_animations_respect_reduced_motion_and_use_the_gpu():
    css = (WEB / "style.css").read_text(encoding="utf-8")
    assert "prefers-reduced-motion: reduce" in css
    js = (WEB / "motion.js").read_text(encoding="utf-8")
    assert "prefers-reduced-motion" in js
    # the motion layer never animates layout properties
    for kf in re.findall(r"@keyframes dm-[\w-]+ \{(.*?)\}\s*\}?", css, re.S):
        assert not re.search(r"\b(width|height|top|left|margin)\s*:", kf), kf
    # every element id the scripts look up exists in the page
    html = (WEB / "dashboard.html").read_text(encoding="utf-8")
    dash = (WEB / "dashboard.js").read_text(encoding="utf-8") + (WEB / "studio.js").read_text(encoding="utf-8")
    ids = set(re.findall(r'\$\("#([\w-]+)"\)', dash))
    made = set(re.findall(r'\.id = "([\w-]+)"', dash)) | set(re.findall(r'id="([\w-]+)"', dash))  # created by the script
    missing = {i for i in ids if f'id="{i}"' not in html and i not in made}
    assert not missing, missing
