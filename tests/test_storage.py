import io

import pytest
from PIL import Image

from stringify.config import ThreadColor
from stringify.engine import Chunk, Result
from stringify.config import Settings
from stringify.storage import Store


def _png(w=120, h=80):
    b = io.BytesIO()
    Image.new("RGB", (w, h), (200, 100, 50)).save(b, "PNG")
    return b.getvalue()


def _result():
    s = Settings(diameter_mm=100, num_pins=32, cell_mm=1.75)
    pal = [ThreadColor("Black", "#000000")]
    return Result([Chunk(0, [0, 10, 20, 5])], pal, s, False, 0.0)


def test_inventory_seed_and_roundtrip(tmp_path):
    st = Store(tmp_path)
    inv = st.load_inventory()
    assert [c.name for c in inv][:2] == ["Black", "White"] and len(inv) == 8
    assert inv[2].hex == "#D7262E"
    st.save_inventory([ThreadColor("Pink", "#ff00ff")])
    assert Store(tmp_path).load_inventory() == [ThreadColor("Pink", "#FF00FF")]


def test_env_home(tmp_path, monkeypatch):
    monkeypatch.setenv("STRINGIFY_HOME", str(tmp_path / "h"))
    assert Store().home == tmp_path / "h"


def test_create_and_get(tmp_path):
    st = Store(tmp_path)
    pid = st.create_project("My Cat!", _png(), "Cat.JPG")
    assert pid.startswith("my-cat-") and len(pid) == len("my-cat-") + 6
    p = st.get_project(pid)
    assert p["crop"] == {"cx": 60, "cy": 40, "r": 40}
    assert p["palette"] == [{"name": "Black", "hex": "#000000"}]
    assert p["approved"] is False and p["settings"]["board"] == "white"
    assert st.source_path(pid).name == "source.jpg" and st.source_path(pid).exists()


def test_bad_ids(tmp_path):
    st = Store(tmp_path)
    for bad in ("../x", "nope", "A/b", ""):
        with pytest.raises(KeyError):
            st.get_project(bad)


def test_update_persists_and_merges(tmp_path):
    st = Store(tmp_path)
    pid = st.create_project("a", _png(), "a.png")
    st.update_project(pid, {"name": "b", "settings": {"num_pins": 100}})
    p = Store(tmp_path).get_project(pid)
    assert p["name"] == "b" and p["settings"]["num_pins"] == 100
    assert p["settings"]["board"] == "white"
    with pytest.raises(ValueError):
        st.update_project(pid, {"id": "x"})


def test_list_sorted(tmp_path):
    st = Store(tmp_path)
    a = st.create_project("a", _png(), "a.png")
    b = st.create_project("b", _png(), "b.png")
    st.update_project(a, {"name": "a2"})
    assert [p["id"] for p in st.list_projects()] == [a, b]


def test_progress(tmp_path):
    st = Store(tmp_path)
    pid = st.create_project("a", _png(), "a.png")
    assert st.load_progress(pid) == {"chunk": 0, "step": 0}
    assert not st.has_progress(pid)
    st.save_progress(pid, {"chunk": 2, "step": 5})
    st2 = Store(tmp_path)
    assert st2.load_progress(pid) == {"chunk": 2, "step": 5} and st2.has_progress(pid)
    st2.reset_progress(pid)
    assert not st2.has_progress(pid)


def test_result_resets_approved_and_duplicate(tmp_path):
    st = Store(tmp_path)
    pid = st.create_project("a", _png(), "a.png")
    st.save_result(pid, _result())
    st.export_outputs(pid)
    d = st.get_project(pid)
    assert d["approved"] is True
    for f in ("instructions.txt", "preview.png", "preview_hires.png"):
        assert (tmp_path / "projects" / pid / f).exists()
    st.save_progress(pid, {"chunk": 0, "step": 3})
    st.save_result(pid, _result())
    assert st.get_project(pid)["approved"] is False
    for f in ("instructions.txt", "preview.png", "preview_hires.png"):
        assert not (tmp_path / "projects" / pid / f).exists(), f
    st.update_project(pid, {"approved": True})
    nid = st.duplicate_project(pid)
    assert st.get_project(nid)["name"] == "a (copy)"
    assert st.get_project(nid)["approved"] is False
    assert st.load_result(nid) is not None
    assert not st.has_progress(nid)
    assert not (tmp_path / "projects" / nid / "preview.png").exists()


def test_export_requires_result(tmp_path):
    st = Store(tmp_path)
    pid = st.create_project("a", _png(), "a.png")
    assert st.load_result(pid) is None
    with pytest.raises(ValueError):
        st.export_outputs(pid)


def test_result_crop_snapshot(tmp_path):
    from stringify.config import Crop
    st = Store(tmp_path)
    pid = st.create_project("a", _png(), "a.png")
    assert st.load_result_crop(pid) is None and not st.has_result(pid)
    st.save_result(pid, _result(), Crop(10, 20, 5))
    assert st.has_result(pid)
    assert st.load_result_crop(pid) == Crop(10.0, 20.0, 5.0)
    assert st.load_result(pid) is not None
    st.save_result(pid, _result())          # no crop given (older callers)
    assert st.load_result_crop(pid) is None
