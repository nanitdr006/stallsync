"""3.7: placement on the sheet, cutting lines, white space per side, ready-made sizes,
mixed sizes on one sheet, deleting printed sheets, opening the hot folder."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from stallsync import imaging, sizelib
from stallsync.config import normalize_product
from stallsync.layout import align_placed, compute_layout, pack_mixed, place_cells
from stallsync.printqueue import MIX
from stallsync.server import create_app
from test_phase2 import make_hub
from test_stallsync import jpeg_bytes, wait_for


@pytest.fixture
def hub(tmp_path):
    h = make_hub(tmp_path)
    yield h
    h.stop()


@pytest.fixture
def ahub(tmp_path):
    """Photos wait for Print (approve mode, no timer), like a busy stall."""
    h = make_hub(tmp_path, mode="approve", batch_timer=False, auto_print_full=False)
    yield h
    h.stop()


def overlap(a, b):
    return a[0] < b[0] + b[2] - 1e-6 and b[0] < a[0] + a[2] - 1e-6 and a[1] < b[1] + b[3] - 1e-6 and b[1] < a[1] + a[3] - 1e-6


# ---- where pieces go ------------------------------------------------------------
def test_part_full_sheet_can_sit_in_the_middle_or_at_the_bottom():
    lay = compute_layout(normalize_product({"size_in": [2, 2], "sheet": {"preset": "A4"}}))
    assert (lay["cols"], lay["rows"]) == (3, 5)
    top = place_cells(lay, 4, "top")
    mid = place_cells(lay, 4, "middle")
    bot = place_cells(lay, 4, "bottom")
    assert top == [list(c) for c in lay["cells"][:4]]  # as before
    H = lay["sheet_in"][1]
    # the middle block (2 rows) has the same white space above and below
    above = mid[0][1]
    below = H - (mid[-1][1] + 2)
    assert abs(above - below) < 1e-6
    assert abs(mid[3][0] + 1 - lay["sheet_in"][0] / 2) < 1e-6  # the single piece of the short row is centred
    assert abs(bot[-1][1] - lay["cells"][-1][1]) < 1e-6  # bottom row of the grid
    assert place_cells(lay, 15, "middle") == [list(c) for c in lay["cells"]]  # a full sheet does not change


def test_cut_line_styles_draw_round_each_piece(tmp_path):
    piece = tmp_path / "p.jpg"
    Image.new("RGB", (600, 600), (20, 120, 200)).save(piece)
    for style in ("edge", "corners", "outline", "dashed"):
        prod = normalize_product({"size_in": [2, 2], "dpi": 100,
                                  "sheet": {"preset": "A6", "margin_in": 0.2, "gap_in": 0.2, "cut_style": style}})
        sheet = imaging.compose_sheet([piece, piece], prod)
        lay = compute_layout(prod)
        x, y = (int(round(v * 100)) for v in lay["cells"][0])
        grey = lambda px: px[0] == px[1] == px[2] and 120 <= px[0] <= 200  # noqa: E731
        if style == "corners":  # a mark just left of the first piece's top-left corner
            assert any(grey(sheet.getpixel((x - d, y))) for d in range(2, 8))
        elif style in ("outline", "dashed"):  # a line just outside the piece's left edge
            assert sum(grey(sheet.getpixel((x - 1, y + d))) for d in range(5, 150)) > 20
        else:
            assert grey(sheet.getpixel((x, 2))) or grey(sheet.getpixel((x, y - 4)))
    prod = normalize_product({"size_in": [2, 2], "dpi": 100, "sheet": {"preset": "A6", "cut_marks": False}})
    assert imaging.cut_style(prod["sheet"]) == ""


# ---- white space per side (polaroid style) ---------------------------------------
def test_polaroid_white_space_is_wider_below_the_photo(tmp_path):
    src = tmp_path / "s.jpg"
    Image.new("RGB", (1200, 1200), (200, 30, 30)).save(src)
    prod = normalize_product(sizelib.product_from("inst-classic"))
    assert prod["frame_in"] == [0.2, 0.2, 0.9, 0.2]
    out = imaging.process_photo(src, {**prod, "dpi": 100}, {"preset": "none"}, {"name": "E"}, tmp_path)
    assert out.size == (350, 420)
    red = lambda px: px[0] > 150 and px[1] < 90  # noqa: E731
    col = [red(out.getpixel((175, y))) for y in range(420)]
    top, bottom = col.index(True), 419 - col[::-1].index(True)
    assert 18 <= top <= 22 and 418 - bottom >= 88  # 0.2 in above, 0.9 in below
    assert abs(imaging.photo_aspect(prod) - 1.0) < 0.01  # 3.1 x 3.1 in photo
    bad = normalize_product({"size_in": [2, 2], "frame_in": [1, 0, 1.2, 0]})
    from stallsync.config import product_problems
    assert any("no room" in p for p in product_problems(bad))


def test_size_library_gives_ready_products():
    lib = sizelib.library()
    names = " ".join(s["name"] for s in lib["sizes"]).lower()
    for want in ("polaroid", "visiting card", "passport", "instant", "bookmark"):
        assert want in names
    from stallsync.config import product_problems
    for e in lib["sizes"]:
        p = normalize_product(sizelib.product_from(e["id"]))
        assert product_problems(p) == [], (e["id"], product_problems(p))
        assert compute_layout(p)["count"] >= 1
    card = compute_layout(normalize_product(sizelib.product_from("card-visiting")))
    assert card["count"] == 10  # ten visiting cards on A4


# ---- mixed sheets ----------------------------------------------------------------
def test_mixed_packing_never_overlaps_and_keeps_placed_pieces():
    spec = {"preset": "A4", "margin_in": 0.2, "gap_in": 0.1}
    sizes = [(3.5, 4.2), (2, 2), (2, 2), (3.5, 2), (2.5, 3.5), (2, 2), (3.5, 4.2), (2, 3)] * 2
    sheets = pack_mixed(spec, sizes)
    assert sum(len(s) for s in sheets) == len(sizes)
    for s in sheets:
        boxes = [p["box"] for p in s]
        for i, a in enumerate(boxes):
            assert a[0] >= 0.2 - 1e-6 and a[1] >= 0.2 - 1e-6 and a[0] + a[2] <= 8.27 - 0.2 + 1e-6 and a[1] + a[3] <= 11.69 - 0.2 + 1e-6
            for b in boxes[i + 1:]:
                assert not overlap([a[0], a[1], a[2] + 0.1 - 1e-3, a[3] + 0.1 - 1e-3], b)  # the gap is kept
    # adding a photo never moves the pieces already on the sheet
    more = pack_mixed(spec, sizes + [(2, 2)])
    assert [p["box"] for p in more[0]][:len(sheets[0])] == [p["box"] for p in sheets[0]]
    mid = align_placed(spec, sheets[-1][:1], "middle")[0]["box"]
    assert abs(mid[1] + mid[3] / 2 - 11.69 / 2) < 1e-6


def test_mixed_sheet_prints_different_sizes_together(ahub):
    hub = ahub
    with TestClient(create_app(hub)) as c:
        prods = c.get("/api/settings").json()["config"]["products"]
        a, b = "magnet_2x2_a4", "magnet_2_5x3_5_a4"
        for k in (a, b):
            r = c.put(f"/api/products/{k}", json={**prods[k], "mix": True})
            assert r.status_code == 200, r.text
        info = c.get("/api/state").json()["products"]
        assert info[MIX]["mixed"] and set(info[MIX]["sizes"]) == {a, b}
        ids = []
        for n, k in enumerate((a, b, a)):
            r = c.post("/api/upload", files={"files": (f"m{n}.jpg", jpeg_bytes(900, 700, color=(40 * n, 90, 160)), "image/jpeg")},
                       data={"device": "t", "product": k})
            ids.append(r.json()["results"][0]["id"])
        assert wait_for(lambda: all(hub.db.photo(i)["status"] == "ready" for i in ids), 30)
        for i in ids:
            assert c.post(f"/api/photos/{i}/print", json={"copies": 1}).status_code == 200
        q = c.get("/api/state").json()["queue"]
        mix = next(bk for bk in q["buckets"] if bk["product"] == MIX)
        assert mix["pending"] == 3 and len(mix["plan"]) == 1 and len(mix["plan"][0]["boxes"]) == 3
        sizes = sorted(tuple(bx[2:]) for bx in mix["plan"][0]["boxes"])
        assert sizes[0] == (2, 2) and (2.5, 3.5) in sizes or (3.5, 2.5) in sizes
        assert c.get(f"/api/sheet/preview.jpg?product={MIX}&sheet=0").status_code == 200
        assert c.get(f"/api/sheet/pdf?product={MIX}&sheet=0").content[:4] == b"%PDF"
        # take the big one off, then print the sheet
        big = next(n for n, bx in enumerate(mix["plan"][0]["boxes"]) if bx[2] * bx[3] > 5)
        c.post("/api/sheet/remove", json={"product": MIX, "index": mix["plan"][0]["idx"][big]})
        c.post("/api/queue/flush", json={"product": MIX, "sheet": 0})
        assert wait_for(lambda: any(j["status"] == "done" and j["product"] == MIX for j in hub.db.jobs()), 30)
        job = next(j for j in hub.db.jobs() if j["product"] == MIX)
        assert len(job["photo_ids"]) == 2 and Path(job["sheet_path"]).exists()
        rep = c.get("/api/report").json()
        assert {r["product"] for r in rep["products"]} == {a}  # pieces count for their own size
        # switching a size back moves its waiting pieces to its own sheets
        c.post(f"/api/photos/{ids[1]}/print", json={"copies": 1})
        c.put(f"/api/products/{b}", json={**prods[b], "mix": False})
        q = c.get("/api/state").json()["queue"]
        assert any(bk["product"] == b and bk["pending"] == 1 for bk in q["buckets"])


def test_mixed_sheet_rejects_sizes_that_do_not_fit(hub):
    with TestClient(create_app(hub)) as c:
        prods = c.get("/api/settings").json()["config"]["products"]
        big = {**prods["photo_4x6"], "mix": True}
        assert c.post("/api/settings", json={"mixed_sheet": {"preset": "A6"}}).status_code == 200
        r = c.put("/api/products/photo_4x6", json=big)
        assert r.status_code == 400 and "mixed sheet" in r.json()["detail"]
        pv = c.post("/api/mixed/preview", json={"sizes": ["magnet_2x2_a4", "photo_4x6"], "sheet": {"preset": "A4"}}).json()
        assert pv["pieces"] and pv["too_big"] == []


# ---- recent sheets and the hot folder ---------------------------------------------
def test_printed_sheets_can_be_deleted_but_sales_stay(ahub):
    hub = ahub
    with TestClient(create_app(hub)) as c:
        r = c.post("/api/upload", files={"files": ("d.jpg", jpeg_bytes(800, 800), "image/jpeg")}, data={"device": "t"})
        assert r.status_code == 200
        assert wait_for(lambda: hub.db.photos() and hub.db.photos()[0]["status"] == "ready", 30)
        pid = hub.db.photos()[0]["id"]
        c.post(f"/api/photos/{pid}/print", json={"copies": 2})
        c.post("/api/queue/flush", json={})
        assert wait_for(lambda: any(j["status"] == "done" for j in hub.db.jobs()), 30)
        job = hub.db.jobs()[0]
        jpg = Path(job["sheet_path"])
        assert wait_for(lambda: jpg.with_suffix(".pdf").exists(), 10)
        before = c.get("/api/report").json()["pieces"]
        assert c.post(f"/api/jobs/{job['id']}/delete", json={}).status_code == 200
        assert not jpg.exists() and not jpg.with_suffix(".pdf").exists()
        assert all(j["id"] != job["id"] for j in c.get("/api/state").json()["jobs"])
        assert c.get("/api/report").json()["pieces"] == before == 2
        assert c.post(f"/api/jobs/{job['id']}/delete", json={}).status_code == 409  # already gone
        assert c.post("/api/jobs/delete_all", json={}).json()["count"] == 0


def test_open_hot_folder_answers(hub, monkeypatch):
    from stallsync import server
    opened = []
    monkeypatch.setattr(server, "open_in_explorer", lambda p: opened.append(p) or True)
    with TestClient(create_app(hub)) as c:
        r = c.post("/api/open_folder", json={"which": "hotfolder"}).json()
        assert r["ok"] and opened and Path(r["path"]).is_dir()


# ---- crop zoom and move --------------------------------------------------------
def test_unsaved_crop_can_be_previewed(ahub):
    with TestClient(create_app(ahub)) as c:
        import io
        im = Image.linear_gradient("L").resize((1200, 800)).convert("RGB")
        buf = io.BytesIO(); im.save(buf, "JPEG")
        r = c.post("/api/upload", files={"files": ("c.jpg", buf.getvalue(), "image/jpeg")}, data={"device": "t"})
        pid = r.json()["results"][0]["id"]
        assert wait_for(lambda: ahub.db.photo(pid)["status"] == "ready", 30)
        whole = c.get(f"/api/photos/{pid}/look.jpg?size=300")
        zoomed = c.get(f"/api/photos/{pid}/look.jpg?size=300&crop=[0.6,0.1,0.3,0.4]")
        auto = c.get(f"/api/photos/{pid}/look.jpg?size=300&crop=auto")
        assert whole.status_code == zoomed.status_code == auto.status_code == 200
        assert zoomed.content != whole.content
        assert c.get(f"/api/photos/{pid}/look.jpg?crop=[2,0,1,1]").status_code == 400
        assert c.get(f"/api/photos/{pid}/look.jpg?crop=nonsense").status_code == 400


# ---- drag and drop design editor ------------------------------------------------
def test_design_editor_draws_one_element_alone_and_finds_every_element(hub):
    from stallsync import designs
    with TestClient(create_app(hub)) as c:
        d = designs.clean_design({"name": "t", "photo": {"box": [0.1, 0.1, 0.8, 0.6]},
                                  "texts": [{"content": "Hello", "box": [0.1, 0.75, 0.8, 0.15], "size": 0.1}],
                                  "decor": [{"type": "shape", "kind": "star", "x": 0.8, "y": 0.2, "w": 0.2, "h": 0.2, "color": "#ff0000"},
                                            {"type": "doodle", "kind": "key", "x": 0.2, "y": 0.85, "size": 0.15, "under": True},
                                            {"type": "shape", "kind": "nonsense"}]})
        assert d["decor"][2]["kind"] == "circle" and d["decor"][1]["under"] is True
        body = {"design": d, "product": "", "max_px": 300}
        r = c.post("/api/designs/boxes", json=body)
        assert r.status_code == 200
        boxes, order = r.json()["boxes"], r.json()["order"]
        assert order == ["d:1", "photo", "d:0", "d:2", "t:0"]  # the doodle sits behind the photo
        star = boxes["d:0"]
        assert abs(star[0] + star[2] / 2 - 0.8) < 0.03 and abs(star[1] + star[3] / 2 - 0.2) < 0.03
        assert boxes["t:0"][1] > 0.7
        part = c.post("/api/designs/part.png", json={**body, "key": "d:0"})
        assert part.status_code == 200 and part.headers["content-type"] == "image/png"
        im = Image.open(__import__("io").BytesIO(part.content))
        assert im.mode == "RGBA" and im.getchannel("A").getbbox() is not None
        assert im.getpixel((5, im.height - 5))[3] == 0  # everything else is see-through
        assert c.post("/api/designs/part.png", json={**body, "key": "d:9"}).status_code == 404
        full = c.post("/api/designs/preview.jpg", json=body).content
        without = c.post("/api/designs/preview.jpg", json={**body, "skip": "d:0"}).content
        assert full != without
        assert c.get("/api/designs/doodle/heart.png").status_code == 200
        assert c.get("/api/designs/doodle/nope.png").status_code == 404


def test_every_shape_draws(tmp_path):
    from stallsync import designs
    for kind in designs.SHAPE_KINDS:
        for outline in (False, True):
            d = designs.clean_design({"decor": [{"type": "shape", "kind": kind, "x": 0.5, "y": 0.5, "w": 0.5, "h": 0.4,
                                                 "color": "#000000", "outline": outline, "rotate": 30}]})
            im = designs.render(d, None, (200, 240), {}, only="d:0")
            assert im.getchannel("A").getbbox(), (kind, outline)


def test_editor_script_does_not_clash_with_the_dashboard_script():
    """Both scripts share one page: a name defined twice stops the second script from loading."""
    import re
    web = Path(__file__).resolve().parent.parent / "web"
    top = re.compile(r"^(?:const|let|var|function|async function|class) (\w+)", re.M)
    dash = set(top.findall((web / "dashboard.js").read_text(encoding="utf-8")) + top.findall((web / "motion.js").read_text(encoding="utf-8")))
    studio = set(top.findall((web / "studio.js").read_text(encoding="utf-8")))
    assert studio and not (dash & studio), dash & studio
    html = (web / "dashboard.html").read_text(encoding="utf-8")
    assert html.index("/static/dashboard.js") < html.index("/static/studio.js")
