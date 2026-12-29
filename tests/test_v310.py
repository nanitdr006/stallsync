"""3.10: background blur, skin brighten, eye check, auto fix strength, custom tint."""
import colorsys
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFilter, ImageStat

from stallsync import imaging, portrait
from stallsync.server import create_app
from test_phase2 import make_hub
from test_stallsync import jpeg_bytes, wait_for

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def hub(tmp_path):
    h = make_hub(tmp_path, mode="approve", batch_timer=False, auto_print_full=False)
    h.internet.apply = lambda *a, **k: None
    yield h
    h.stop()


def busy(seed=0) -> Image.Image:
    """A picture with lots of fine detail, so blur shows."""
    im = Image.new("RGB", (400, 300), "white")
    d = ImageDraw.Draw(im)
    for x in range(0, 400, 6):
        d.line([(x, 0), (x, 300)], fill=(0, 0, 0) if (x // 6 + seed) % 2 else (230, 40, 40), width=3)
    return im


def detail(im: Image.Image) -> float:
    return ImageStat.Stat(im.convert("L").filter(ImageFilter.FIND_EDGES)).mean[0]


def test_clean_adjust_new_keys():
    a = imaging.clean_adjust({"auto": True, "blur": 250, "skin": -4, "tint": "#D4708F", "preset": "tint"})
    assert a["auto"] == 1 and a["blur"] == 100 and a["skin"] == 0 and a["tint"] == "#d4708f" and a["preset"] == "tint"
    b = imaging.clean_adjust({"auto": 0.4, "blur": "35", "tint": "javascript:"})
    assert b["auto"] == 0.4 and b["blur"] == 35 and b["tint"] == imaging.DEFAULT_TINT
    assert imaging.clean_adjust({"auto": False})["auto"] == 0
    assert set(imaging.ADJUST_KEYS) == set(imaging.clean_adjust({}))


def test_custom_tint_takes_the_colour():
    im = Image.new("RGB", (60, 60), (128, 128, 128))
    out = imaging.adjust(im, imaging.clean_adjust({"preset": "tint", "tint": "#3060d0"}))
    r, g, b = out.getpixel((30, 30))
    assert b > r + 40 and b > g  # blue
    out = imaging.adjust(im, imaging.clean_adjust({"preset": "tint", "tint": "#d06030"}))
    r, g, b = out.getpixel((30, 30))
    assert r > b + 40  # orange


def test_auto_fix_strength():
    dull = Image.new("RGB", (100, 100))
    dull.putdata([(90 + (i % 100) // 5, 90 + (i % 100) // 5, 80 + (i % 100) // 5) for i in range(10000)])
    spread = lambda im: (lambda e: e[1] - e[0])(im.convert("L").getextrema())  # noqa: E731
    none = imaging.adjust(dull, imaging.clean_adjust({"auto": 0}))
    half = imaging.adjust(dull, imaging.clean_adjust({"auto": 0.5}))
    full = imaging.adjust(dull, imaging.clean_adjust({"auto": 1}))
    assert spread(none) < spread(half) < spread(full)
    assert imaging.adjust(dull, {"auto": True}).tobytes() == full.tobytes()  # old saved looks: on = full


def test_skin_brighten_lifts_skin_more_than_the_rest():
    im = Image.new("RGB", (200, 100), (182, 128, 100))  # a skin colour
    im.paste((40, 70, 150), (100, 0, 200, 100))  # blue background
    out = portrait.brighten_skin(im, 80)
    l0 = lambda p: sum(p) / 3  # noqa: E731
    skin_gain = l0(out.getpixel((40, 50))) - l0(im.getpixel((40, 50)))
    blue_gain = l0(out.getpixel((160, 50))) - l0(im.getpixel((160, 50)))
    assert skin_gain > 12 and skin_gain > 2 * blue_gain
    assert portrait.brighten_skin(im, 0) is im


def test_background_blur_keeps_people_sharp(monkeypatch):
    im = busy()
    half = Image.new("L", im.size, 0)
    half.paste(255, (0, 0, 200, 300))  # "the person" is the left half
    monkeypatch.setattr(portrait, "person_mask", lambda img, key=None: half)
    out = portrait.blur_background(im, 80)
    left, right = (0, 0, 180, 300), (220, 0, 400, 300)
    assert detail(out.crop(left)) > 0.9 * detail(im.crop(left))
    assert detail(out.crop(right)) < 0.4 * detail(im.crop(right))
    assert portrait.blur_background(im, 0) is im


def test_built_in_model_runs_and_is_cached(tmp_path, monkeypatch):
    if not portrait.HAVE_CV2:
        pytest.skip("no OpenCV")
    portrait.setup(tmp_path)
    assert portrait.info()["available"] and portrait.info()["quality"] == "standard"
    assert portrait.model_file().name == portrait.SMALL and portrait.model_file().stat().st_size > 4_000_000
    calls = []
    net = portrait._load()
    real = net.forward
    monkeypatch.setattr(portrait, "_load", lambda: type("N", (), {"setInput": net.setInput, "getUnconnectedOutLayersNames": net.getUnconnectedOutLayersNames,
                                                                   "forward": lambda self, *a: calls.append(1) or real(*a)})())
    im = busy(1)
    m1 = portrait.person_mask(im, key="k1")
    m2 = portrait.person_mask(im.resize((200, 150)), key="k1")  # same photo at a smaller size
    assert m1.size == im.size and m1.mode == "L" and m2.size == (200, 150)
    assert len(calls) == 1


def test_better_model_download_checks_the_file(tmp_path, monkeypatch):
    portrait.setup(tmp_path)

    class Fake(io.BytesIO):
        headers = {"Content-Length": "5"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(portrait.urllib.request, "urlopen", lambda *a, **k: Fake(b"wrong"))
    portrait.start_download()
    wait_for(lambda: portrait.download["state"] != "downloading")
    assert portrait.download["state"] == "error" and "damaged" in portrait.download["error"]
    assert not (tmp_path / "models" / portrait.BEST).exists() and portrait.info()["quality"] == "standard"
    # a good file copied in by hand is used
    (tmp_path / "models").mkdir(exist_ok=True)
    (tmp_path / "models" / portrait.BEST).write_bytes(b"x" * 2_000_000)
    assert portrait.info()["quality"] == "best"
    portrait.remove_best()
    assert portrait.info()["quality"] == "standard"


def test_model_is_packaged():
    spec = (ROOT / "packaging" / "stallsync.spec").read_text(encoding="utf-8")
    assert '"models"' in spec and "stallsync.portrait" in spec
    assert (ROOT / "models" / portrait.SMALL).is_file()


def test_eye_check_and_blur_on_a_real_print(hub):
    c = TestClient(create_app(hub))
    portrait.setup(hub.cfg.path.parent)
    r = c.post("/api/upload", files={"files": ("a.jpg", jpeg_bytes(1600, 1200, orientation=6), "image/jpeg")}).json()
    pid = r["results"][0]["id"]
    wait_for(lambda: hub.db.photo(pid).get("processed_path"))
    full = c.get(f"/api/photos/{pid}/full.jpg")
    assert full.status_code == 200 and full.headers["content-type"] == "image/jpeg"
    assert c.get(f"/api/photos/{pid}/faces").json() == {"faces": []}  # a plain colour has no faces
    assert c.get("/api/photos/99999/faces").status_code == 404
    look = {"blur": 60, "skin": 30, "auto": 0.5, "preset": "tint", "tint": "#d4708f"}
    img = c.get(f"/api/photos/{pid}/look.jpg", params={"size": 300, "adj": __import__("json").dumps(look)})
    assert img.status_code == 200 and Image.open(io.BytesIO(img.content)).size[0] > 50
    assert c.get("/api/ai").json()["quality"] in ("standard", "best")


def test_far_away_cannot_download_the_model(hub):
    local = TestClient(create_app(hub))
    code = local.post("/api/remote", json={"enabled": True}).json()["code"]
    pub = TestClient(create_app(hub, public_only=True), base_url="https://testserver")
    pub.post("/remote", data={"code": code})
    assert pub.get("/api/ai").status_code == 200
    assert pub.post("/api/ai/download", json={}).status_code == 403


def test_dashboard_has_the_new_controls():
    html = (ROOT / "web" / "dashboard.html").read_text(encoding="utf-8")
    js = (ROOT / "web" / "dashboard.js").read_text(encoding="utf-8")
    for i in ("l_skin", "l_blur", "l_tint", "eyeCheck", "eyeStage", "aiPanel", "edEyes"):
        assert f'id="{i}"' in html
    assert 'type="range" id="l_auto"' in html
    assert 'data-act="eyes"' in js and "openEyeCheck" in js and "tint:" in js
    h, s, v = colorsys.rgb_to_hsv(*(int(imaging.DEFAULT_TINT[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    assert s > 0.2  # the default tint is a real colour
