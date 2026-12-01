import io
import io
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from stringify.server import create_app
from stringify.storage import Store

SMALL = {"diameter_mm": 120, "cell_mm": 2, "num_pins": 60, "target_lines": 150, "chunk_size": 20}


def png_bytes():
    rng = np.random.default_rng(0)
    arr = (rng.random((120, 120, 3)) * 255).astype("uint8")
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path)


@pytest.fixture
def client(store):
    return TestClient(create_app(store), base_url="http://localhost")


@pytest.fixture
def pid(client):
    r = client.post("/api/projects", files={"file": ("a.png", png_bytes(), "image/png")},
                    data={"name": "Test"})
    assert r.status_code == 200
    pid = r.json()["id"]
    r = client.put(f"/api/projects/{pid}", json={"settings": SMALL})
    assert r.status_code == 200
    return pid


def wait(client, job_id, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"/api/jobs/{job_id}").json()
        if j["state"] not in ("running", "queued"):
            return j
        time.sleep(0.05)
    raise AssertionError("job timeout")


def run_generate(client, pid, confirm=False):
    r = client.post(f"/api/projects/{pid}/generate?confirm={'true' if confirm else 'false'}")
    assert r.status_code == 200, r.text
    return wait(client, r.json()["job_id"])


def test_static_index(client):
    r = client.get("/")
    assert r.status_code == 200 and 'id="app"' in r.text


def test_static_index_served(client):
    r = client.get("/")
    assert r.status_code == 200 and 'id="app"' in r.text
    assert 'type="module"' in r.text and "/static/app.js" in r.text
    for path in ("/static/app.js", "/static/setup.js", "/static/style.css"):
        assert client.get(path).status_code == 200, path


def test_inventory_roundtrip(client):
    inv = client.get("/api/inventory").json()
    assert inv[0]["name"] == "Black"
    r = client.put("/api/inventory", json=[{"name": "X", "hex": "#112233"}])
    assert r.status_code == 200
    assert client.get("/api/inventory").json() == [{"name": "X", "hex": "#112233"}]
    assert client.put("/api/inventory", json=[{"name": "X", "hex": "nope"}]).status_code == 400


def test_project_crud_duplicate_image(client, pid):
    assert client.get("/api/projects").json()[0]["id"] == pid
    assert client.get("/api/projects/nope").status_code == 404
    r = client.post(f"/api/projects/{pid}/duplicate")
    assert r.status_code == 200 and r.json()["id"] != pid
    r = client.get(f"/api/projects/{pid}/image")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(r.content)).size == (120, 120)
    assert client.get("/api/projects/nope/image").status_code == 404


def test_put_clamps_crop_and_validates(client, pid):
    r = client.put(f"/api/projects/{pid}", json={"crop": {"cx": 500, "cy": -5, "r": 900}})
    assert r.status_code == 200
    c = r.json()["crop"]
    assert c["r"] == 60 and c["cx"] == 60 and c["cy"] == 60


def test_invalid_settings_400(client, pid):
    before = client.get(f"/api/projects/{pid}").json()["settings"]
    assert client.put(f"/api/projects/{pid}", json={"settings": {"num_pins": 2}}).status_code == 400
    r = client.put(f"/api/projects/{pid}", json={"settings": {"num_pins": "abc"}})
    assert r.status_code == 400 and r.json()["detail"]
    assert client.put(f"/api/projects/{pid}", json={"palette": [{"name": "a", "hex": "zz"}]}).status_code == 400
    assert client.put(f"/api/projects/{pid}", json={"bogus": 1}).status_code == 400
    assert client.get(f"/api/projects/{pid}").json()["settings"] == before


def test_generate_flow_and_outputs(client, pid):
    assert client.get(f"/api/projects/{pid}/result").status_code == 404
    assert client.get(f"/api/projects/{pid}/preview.png").status_code == 404
    assert client.post(f"/api/projects/{pid}/approve").status_code == 400
    t = client.get(f"/api/projects/{pid}/target.png")
    assert t.status_code == 200 and Image.open(io.BytesIO(t.content)).size[0] >= 600
    j = run_generate(client, pid)
    assert j["state"] == "done", j
    assert j["done"] == j["total"] or j["done"] > 0
    res = client.get(f"/api/projects/{pid}/result").json()
    assert res["chunks"] and res["total_lines"] > 0 and res["num_chunks"] == len(res["chunks"])
    assert len(res["thread_lengths_m"]) == len(res["palette"]) == len(res["lines_per_color"])
    assert client.get(f"/api/projects/{pid}/preview.png").headers["content-type"] == "image/png"
    assert client.get(f"/api/projects/{pid}/preview.png?hires=1").status_code == 200
    assert client.post(f"/api/projects/{pid}/approve").status_code == 200
    assert client.get(f"/api/projects/{pid}").json()["approved"] is True
    txt = client.get(f"/api/projects/{pid}/instructions.txt")
    assert txt.status_code == 200 and "Chunk 1" in txt.text


def test_job_preview_and_missing_job(client, pid):
    j = run_generate(client, pid)
    r = client.get(f"/api/jobs/{j['id']}/preview.png")
    assert r.status_code == 200 and Image.open(io.BytesIO(r.content)).size[0] >= 600
    assert client.get("/api/jobs/zzz").status_code == 404
    assert client.post("/api/jobs/zzz/cancel").status_code == 404


def test_progress_conflict_and_confirm(client, pid):
    assert client.get(f"/api/projects/{pid}/progress").json() == {"chunk": 0, "step": 0}
    assert client.put(f"/api/projects/{pid}/progress", json={"chunk": 2, "step": 3}).status_code == 200
    r = client.post(f"/api/projects/{pid}/generate?confirm=false")
    assert r.status_code == 409 and r.json()["detail"] == "progress_exists"
    r = client.post(f"/api/projects/{pid}/generate?confirm=true")
    assert r.status_code == 200
    wait(client, r.json()["job_id"])
    assert client.get(f"/api/projects/{pid}/progress").json() == {"chunk": 0, "step": 0}


def test_confirmed_regenerate_cancel_keeps_progress_and_result(client, pid):
    assert run_generate(client, pid)["state"] == "done"
    client.put(f"/api/projects/{pid}/progress", json={"chunk": 2, "step": 3})
    client.put(f"/api/projects/{pid}", json={"settings": {"target_lines": 100000, "chunk_size": 100}})
    jid = client.post(f"/api/projects/{pid}/generate?confirm=true").json()["job_id"]
    client.post(f"/api/jobs/{jid}/cancel")
    assert wait(client, jid)["state"] == "cancelled"
    assert client.get(f"/api/projects/{pid}/progress").json() == {"chunk": 2, "step": 3}
    assert client.get(f"/api/projects/{pid}/result").status_code == 200


def test_cross_origin_and_host_protection(client, pid):
    url = f"/api/projects/{pid}/progress"
    body = {"chunk": 1, "step": 1}
    assert client.put(url, json=body, headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.put(url, json=body, headers={"Origin": "http://localhost"}).status_code == 200
    assert client.get("/api/inventory", headers={"Host": "evil.example"}).status_code == 400


def test_progress_validation_and_persistence(client, store, pid):
    assert client.put(f"/api/projects/{pid}/progress", json={"chunk": -1, "step": 0}).status_code == 400
    assert client.put(f"/api/projects/{pid}/progress", json={"chunk": "a", "step": 0}).status_code == 400
    assert client.put(f"/api/projects/{pid}/progress", json={"chunk": 1}).status_code == 400
    client.put(f"/api/projects/{pid}/progress", json={"chunk": 4, "step": 7})
    c2 = TestClient(create_app(store), base_url="http://localhost")
    assert c2.get(f"/api/projects/{pid}/progress").json() == {"chunk": 4, "step": 7}


def test_cancel_does_not_save(client, pid):
    client.put(f"/api/projects/{pid}", json={"settings": {"target_lines": 100000, "chunk_size": 100}})
    r = client.post(f"/api/projects/{pid}/generate")
    jid = r.json()["job_id"]
    assert client.post(f"/api/projects/{pid}/generate").status_code == 409
    assert client.post(f"/api/jobs/{jid}/cancel").status_code == 200
    j = wait(client, jid)
    assert j["state"] == "cancelled"
    assert client.get(f"/api/projects/{pid}/result").status_code == 404


def test_generate_error_state(client, pid):
    # palette emptied via direct store-incompatible route: empty palette => job error
    client.put(f"/api/projects/{pid}", json={"palette": []})
    r = client.post(f"/api/projects/{pid}/generate")
    j = wait(client, r.json()["job_id"])
    assert j["state"] == "error" and j["message"]


def test_suggest_job(client, pid):
    r = client.post(f"/api/projects/{pid}/suggest", json={"k": 2})
    assert r.status_code == 200
    j = wait(client, r.json()["job_id"])
    assert j["state"] == "done", j
    assert 1 <= len(j["palette"]) <= 2 and {"name", "hex"} <= set(j["palette"][0])
    assert j["total"] > 0


def test_list_projects_has_progress(client, pid):
    item = next(p for p in client.get("/api/projects").json() if p["id"] == pid)
    assert item["has_progress"] is False
    client.put(f"/api/projects/{pid}/progress", json={"chunk": 1, "step": 2})
    item = next(p for p in client.get("/api/projects").json() if p["id"] == pid)
    assert item["has_progress"] is True


def _item(client, pid):
    return next(p for p in client.get("/api/projects").json() if p["id"] == pid)


def test_list_projects_result_job_and_build_done(client, pid):
    item = _item(client, pid)
    assert item["has_result"] is False and item["active_job_id"] is None
    assert item["build_done"] is False
    p = client.get(f"/api/projects/{pid}").json()
    assert p["has_result"] is False and p["active_job_id"] is None

    # active job is reported while it runs
    client.put(f"/api/projects/{pid}", json={"settings": {"target_lines": 100000, "chunk_size": 100}})
    jid = client.post(f"/api/projects/{pid}/generate").json()["job_id"]
    assert _item(client, pid)["active_job_id"] == jid
    assert client.get(f"/api/projects/{pid}").json()["active_job_id"] == jid
    client.post(f"/api/jobs/{jid}/cancel")
    wait(client, jid)
    assert _item(client, pid)["active_job_id"] is None

    client.put(f"/api/projects/{pid}", json={"settings": SMALL, "palette": [
        {"name": "Red", "hex": "#FF0000"}, {"name": "Green", "hex": "#00FF00"},
        {"name": "Blue", "hex": "#0000FF"}]})
    assert run_generate(client, pid)["state"] == "done"
    item = _item(client, pid)
    assert item["has_result"] is True and item["has_progress"] is False and item["build_done"] is False
    assert client.get(f"/api/projects/{pid}").json()["has_result"] is True

    res = client.get(f"/api/projects/{pid}/result").json()
    chunks = [c for c in res["chunks"] if len(c["pins"]) >= 2]
    last = len(chunks) - 1
    assert last >= 1
    client.put(f"/api/projects/{pid}/progress", json={"chunk": last, "step": 0})
    item = _item(client, pid)
    assert item["has_progress"] is True and item["build_done"] is False
    client.put(f"/api/projects/{pid}/progress",
               json={"chunk": last, "step": len(chunks[last]["pins"]) - 1})
    assert _item(client, pid)["build_done"] is True
    client.put(f"/api/projects/{pid}/progress", json={"chunk": last + 1, "step": 0})
    assert _item(client, pid)["build_done"] is True


def test_regenerate_clears_exports_and_approval(client, store, pid):
    assert run_generate(client, pid)["state"] == "done"
    assert client.post(f"/api/projects/{pid}/approve").status_code == 200
    assert client.get(f"/api/projects/{pid}/instructions.txt").status_code == 200
    client.put(f"/api/projects/{pid}/progress", json={"chunk": 1, "step": 1})
    assert run_generate(client, pid, confirm=True)["state"] == "done"
    d = store.home / "projects" / pid
    for f in ("instructions.txt", "preview.png", "preview_hires.png"):
        assert not (d / f).exists(), f
    assert client.get(f"/api/projects/{pid}").json()["approved"] is False
    assert client.get(f"/api/projects/{pid}/instructions.txt").status_code == 404


def test_instructions_404_when_not_approved(client, store, pid):
    assert run_generate(client, pid)["state"] == "done"
    client.post(f"/api/projects/{pid}/approve")
    store.update_project(pid, {"approved": False})   # stale file left behind must not be served
    assert client.get(f"/api/projects/{pid}/instructions.txt").status_code == 404


def test_put_rejects_approved(client, pid):
    r = client.put(f"/api/projects/{pid}", json={"approved": True})
    assert r.status_code == 400
    assert client.get(f"/api/projects/{pid}").json()["approved"] is False


def test_target_png_uses_result_snapshot(client, store, pid):
    assert run_generate(client, pid)["state"] == "done"
    before = client.get(f"/api/projects/{pid}/target.png").content
    # change crop and settings after generating: the review target must still match the result
    client.put(f"/api/projects/{pid}", json={"crop": {"cx": 40, "cy": 40, "r": 30},
                                             "settings": {"brightness": 0.5, "cell_mm": 3}})
    assert client.get(f"/api/projects/{pid}/target.png").content == before
    assert store.load_result_crop(pid) is not None


def test_target_png_old_result_without_crop(client, store, pid):
    assert run_generate(client, pid)["state"] == "done"
    import json
    f = store.home / "projects" / pid / "result.json"
    d = json.loads(f.read_text())
    d.pop("crop")
    f.write_text(json.dumps(d))
    assert store.load_result_crop(pid) is None
    assert client.get(f"/api/projects/{pid}/result").status_code == 200
    assert client.get(f"/api/projects/{pid}/target.png").status_code == 200


def test_delete_project(client, pid, tmp_path):
    other = client.post(f"/api/projects/{pid}/duplicate").json()["id"]
    r = client.delete(f"/api/projects/{other}")
    assert r.status_code == 200
    ids = [p["id"] for p in client.get("/api/projects").json()]
    assert other not in ids and pid in ids
    assert client.get(f"/api/projects/{other}").status_code == 404
    assert client.delete(f"/api/projects/{other}").status_code == 404
    assert client.delete("/api/projects/..%2F..").status_code in (404, 405)


def test_delete_blocked_while_generating(client, pid):
    client.put(f"/api/projects/{pid}", json={"settings": SMALL})
    job = client.post(f"/api/projects/{pid}/generate").json()["job_id"]
    r = client.delete(f"/api/projects/{pid}")
    if client.get(f"/api/jobs/{job}").json()["state"] in ("running", "queued"):
        assert r.status_code == 409
    client.post(f"/api/jobs/{job}/cancel")


def test_status_reports_start_and_busy(client):
    j = client.get("/api/status").json()
    assert j["started"] > 0 and j["busy"] is False


def test_separation_endpoint_and_method_settings(client, pid):
    p = client.get(f"/api/projects/{pid}").json()
    s = dict(p["settings"], method="separate", sep_colors=3, sep_strict=0.5, focus=0.5, detail=0.2)
    r = client.put(f"/api/projects/{pid}", json={"settings": s})
    assert r.status_code == 200
    m = client.get(f"/api/projects/{pid}/separation").json()
    assert len(m["colors"]) == len(m["assign"]) == len(m["share"]) <= 3
    assert m["image"].startswith("data:image/png;base64,")
    s["sep_assign"] = [-1] * len(m["colors"])
    assert client.put(f"/api/projects/{pid}", json={"settings": s}).status_code == 200
    assert client.get(f"/api/projects/{pid}/separation").json()["assign"] == s["sep_assign"]
    bad = dict(s, method="nope")
    assert client.put(f"/api/projects/{pid}", json={"settings": bad}).status_code == 400
    bad = dict(s, sep_assign="x")
    assert client.put(f"/api/projects/{pid}", json={"settings": bad}).status_code == 400


def test_status_reports_stale_code(client, monkeypatch):
    import stringify.server as srv
    assert client.get("/api/status").json()["stale"] is False
    real = srv.code_mtime()
    monkeypatch.setattr(srv, "code_mtime", lambda: real + 100)
    assert client.get("/api/status").json()["stale"] is True


def test_extend_compare_and_swap(client, store):
    # a flat light-grey photo on a white board stops early: few lines improve it
    buf = io.BytesIO()
    Image.new("RGB", (120, 120), (200, 200, 200)).save(buf, "PNG")
    pid = client.post("/api/projects", files={"file": ("g.png", buf.getvalue(), "image/png")},
                      data={"name": "Grey"}).json()["id"]
    s = dict(SMALL, target_lines=400, board="white")
    client.put(f"/api/projects/{pid}", json={"settings": s,
                                             "palette": [{"name": "Black", "hex": "#000000"}]})
    j = run_generate(client, pid)
    assert j["state"] == "done"
    auto = client.get(f"/api/projects/{pid}/result").json()
    assert auto["has_other"] is False
    assert auto["total_lines"] < 400 and auto["stopped_early"]
    client.post(f"/api/projects/{pid}/approve")
    r = client.post(f"/api/projects/{pid}/extend")
    assert r.status_code == 200
    j = wait(client, r.json()["job_id"])
    assert j["state"] == "done", j
    full = client.get(f"/api/projects/{pid}/result").json()
    assert full["total_lines"] == 400 and full["extended_from"] == auto["total_lines"]
    assert full["has_other"] is True
    assert client.get(f"/api/projects/{pid}").json()["approved"] is False
    other = client.get(f"/api/projects/{pid}/other").json()
    assert other["total_lines"] == auto["total_lines"]
    assert client.get(f"/api/projects/{pid}/other/preview.png").status_code == 200
    # already full -> refuse
    assert client.post(f"/api/projects/{pid}/extend").status_code == 400
    # switch back to the auto-stopped plan, then forward again
    assert client.post(f"/api/projects/{pid}/swap").status_code == 200
    assert client.get(f"/api/projects/{pid}/result").json()["total_lines"] == auto["total_lines"]
    store.save_progress(pid, {"chunk": 1, "step": 2})
    assert client.post(f"/api/projects/{pid}/swap").status_code == 409
    assert client.post(f"/api/projects/{pid}/swap?confirm=true").status_code == 200
    assert client.get(f"/api/projects/{pid}/result").json()["total_lines"] == 400
    assert not store.has_progress(pid)
    # a fresh generate discards the other version
    run_generate(client, pid, confirm=True)
    assert client.get(f"/api/projects/{pid}/result").json()["has_other"] is False
    assert client.get(f"/api/projects/{pid}/other").status_code == 404
