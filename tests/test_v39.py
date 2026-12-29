"""3.9: watch and control a stall from far away over its internet link; Locations."""
import pytest
from fastapi.testclient import TestClient

from stallsync import remote
from stallsync.server import create_app
from test_phase2 import make_hub
from test_stallsync import jpeg_bytes, wait_for


@pytest.fixture
def hub(tmp_path):
    h = make_hub(tmp_path, mode="approve", batch_timer=False, auto_print_full=False)
    h.internet.apply = lambda *a, **k: None  # no real Cloudflare link in tests
    yield h
    h.stop()


def switch_on(local: TestClient) -> str:
    r = local.post("/api/remote", json={"enabled": True, "name": "Stall 2"}).json()
    assert r["enabled"] and len(remote.clean_code(r["code"])) == 12
    return r["code"]


def test_codes_and_invites():
    c = remote.new_code()
    assert len(c) == 12 and not set(c) & set("01OIL")
    assert remote.clean_code(" k7qm-2xra pz4n ") == "K7QM2XRAPZ4N"
    assert remote.show_code("K7QM2XRAPZ4N") == "K7QM-2XRA-PZ4N"
    assert remote.parse_invite("Open https://ab-cd.trycloudflare.com/remote#K7QM-2XRA-PZ4N thanks") == \
        ("https://ab-cd.trycloudflare.com", "K7QM2XRAPZ4N")
    assert remote.parse_invite("https://x.trycloudflare.com/c") == ("https://x.trycloudflare.com", "")
    assert remote.parse_invite("not a link") == ("", "")


def test_internet_link_shows_only_customers_until_switched_on(hub):
    pub = TestClient(create_app(hub, public_only=True), base_url="https://testserver")
    assert pub.get("/", follow_redirects=False).headers["location"] == "/c"
    assert pub.get("/api/state").status_code == 404
    assert pub.get("/remote").status_code == 404  # off: nothing to log in to
    assert pub.post("/api/remote/ticket", headers={remote.HEADER: "ANYTHING123"}).status_code == 404
    with pytest.raises(Exception):  # no live updates over the internet without the code
        with pub.websocket_connect("/ws") as ws:
            ws.receive_text()


def test_far_away_login_gives_the_whole_dashboard(hub):
    local = TestClient(create_app(hub))
    code = switch_on(local)
    pub = TestClient(create_app(hub, public_only=True), base_url="https://testserver")
    # wrong code: refused, and the dashboard stays shut
    r = pub.post("/remote", data={"code": "WRONGWRONG12"}, follow_redirects=False)
    assert r.status_code == 401 and "Wrong access code" in r.text
    assert pub.get("/api/state").status_code == 404
    # right code (dashes and case do not matter): the stall's own dashboard
    r = pub.post("/remote", data={"code": code.lower()}, follow_redirects=False)
    assert r.status_code == 303 and remote.REMOTE_COOKIE in r.cookies
    page = pub.get("/")
    assert page.status_code == 200 and 'name="remote-stall" content="Stall 2"' in page.text
    st = pub.get("/api/state").json()
    assert "products" in st
    cookie = f"{remote.REMOTE_COOKIE}={pub.cookies.get(remote.REMOTE_COOKIE)}"
    with pub.websocket_connect("/ws", headers={"cookie": cookie}) as ws:  # live updates work
        assert ws.receive_text()
    # photos arrive and can be printed on the stall's printer from far away
    r = pub.post("/api/upload", files=[("files", ("a.jpg", jpeg_bytes(900, 700), "image/jpeg"))])
    pid = r.json()["results"][0]["id"]
    wait_for(lambda: hub.db.photo(pid)["status"] == "ready")
    assert pub.post(f"/api/photos/{pid}/print", json={"copies": 1}).status_code == 200
    key = hub.queue.state()["buckets"][0]["product"]
    pub.post("/api/queue/flush", json={"product": key})
    wait_for(lambda: hub.db.jobs() and hub.db.jobs()[0]["status"] == "done")
    # but never the stall's own link, code, PIN or updates
    assert pub.get("/api/remote").status_code == 403
    assert pub.post("/api/remote", json={"enabled": False}).status_code == 403
    assert pub.post("/api/internet", json={"enabled": False}).status_code == 403
    assert pub.post("/api/update/install").status_code == 403
    assert pub.get("/api/locations").status_code == 403
    pub.post("/api/settings", json={"server": {"dashboard_pin": "1111"}, "remote": {"enabled": False}})
    assert hub.cfg.get("server.dashboard_pin") in ("", None) and hub.cfg.get("remote.enabled")
    # settings never carry codes or the tunnel token
    conf = pub.get("/api/settings").json()["config"]
    assert "remote" not in conf and "locations" not in conf and "token" not in conf["customer"].get("internet", {})
    # a new code logs everyone out
    local.post("/api/remote", json={"new_code": True})
    assert pub.get("/api/state").status_code == 404


def test_tickets_are_one_time_and_need_the_code(hub):
    local = TestClient(create_app(hub))
    code = switch_on(local)
    pub = TestClient(create_app(hub, public_only=True), base_url="https://testserver")
    assert pub.post("/api/remote/ticket", headers={remote.HEADER: "WRONGWRONG12"}).status_code == 401
    t = pub.post("/api/remote/ticket", headers={remote.HEADER: code}).json()["ticket"]
    r = pub.get(f"/remote/enter?t={t}", follow_redirects=False)
    assert r.headers["location"] == "/" and remote.REMOTE_COOKIE in r.cookies
    other = TestClient(create_app(hub, public_only=True), base_url="https://testserver")
    r = other.get(f"/remote/enter?t={t}", follow_redirects=False)  # used already
    assert r.headers["location"] == "/remote" and remote.REMOTE_COOKIE not in r.cookies


def test_too_many_wrong_codes_are_blocked(hub):
    local = TestClient(create_app(hub))
    code = switch_on(local)
    pub = TestClient(create_app(hub, public_only=True), base_url="https://testserver")
    hub.remote_gate.fails["testclient"] = [__import__("time").time()] * 8
    assert pub.post("/api/remote/ticket", headers={remote.HEADER: code}).status_code == 429
    r = pub.post("/remote", data={"code": code})
    assert r.status_code == 401 and "Too many" in r.text


def test_summary_and_thumbs(hub):
    local = TestClient(create_app(hub))
    code = switch_on(local)
    r = local.post("/api/upload", files=[("files", ("a.jpg", jpeg_bytes(900, 700), "image/jpeg"))])
    pid = r.json()["results"][0]["id"]
    wait_for(lambda: hub.db.photo(pid)["status"] == "ready")
    pub = TestClient(create_app(hub, public_only=True), base_url="https://testserver")
    h = {remote.HEADER: code}
    s = pub.get("/api/remote/summary", headers=h).json()
    assert s["name"] == "Stall 2" and s["stats"]["received"] == 1 and s["recent"][0]["id"] == pid
    assert pub.get("/api/remote/summary").status_code == 401
    assert pub.get(f"/api/remote/thumb/{pid}", headers=h).headers["content-type"] == "image/jpeg"
    assert pub.get(f"/api/remote/thumb/{pid}").status_code == 401


def test_locations_list_talks_to_a_stall(hub, monkeypatch):
    """Your laptop's side: add a stall from its invite, see its numbers, open it with a ticket."""
    local = TestClient(create_app(hub))
    stall_code = switch_on(local)
    pub = TestClient(create_app(hub, public_only=True), base_url="https://testserver")

    def fake_call(url, code, path, method="GET", timeout=8.0, raw=False):
        r = pub.request(method, path, headers={remote.HEADER: code})
        if r.status_code == 401:
            raise remote.StallError("Wrong access code")
        return (r.content, r.headers["content-type"]) if raw else r.json()

    monkeypatch.setattr(remote, "_call", fake_call)
    r = local.post("/api/locations", json={"name": "Wedding hall", "invite": f"https://s2.trycloudflare.com/remote#{stall_code}"})
    loc = r.json()["locations"][0]
    assert loc["url"] == "https://s2.trycloudflare.com" and loc["has_code"] and "code" not in loc
    s = local.get(f"/api/locations/{loc['id']}/status").json()
    assert s["ok"] and s["name"] == "Stall 2"
    u = local.post(f"/api/locations/{loc['id']}/open").json()["url"]
    assert u.startswith("https://s2.trycloudflare.com/remote/enter?t=")
    # a new address for the same stall: the code stays
    local.post("/api/locations", json={"id": loc["id"], "invite": "https://s3.trycloudflare.com/remote"})
    assert local.get("/api/locations").json()["locations"][0]["url"] == "https://s3.trycloudflare.com"
    # a wrong code shows as a problem, not a crash
    local.post("/api/locations", json={"id": loc["id"], "code": "WRONGWRONG12"})
    s = local.get(f"/api/locations/{loc['id']}/status").json()
    assert not s["ok"] and "code" in s["error"]
    assert local.post("/api/locations", json={"name": "x", "invite": "nothing"}).status_code == 400
    local.post("/api/locations/delete", json={"id": loc["id"]})
    assert local.get("/api/locations").json()["locations"] == []
