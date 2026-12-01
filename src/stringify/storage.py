"""Local storage for the thread inventory, projects and build progress."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from .config import Crop, Settings, ThreadColor
from .engine import Result
from .imageprep import load_image
from .instructions import format_text
from .render import hires_cell_mm, render_result

_SEED = [
    ("Black", "#000000"), ("White", "#FFFFFF"), ("Red", "#D7262E"),
    ("Yellow", "#F5D000"), ("Blue", "#1F4FB4"), ("Green", "#1E8C3A"),
    ("Orange", "#F07F1A"), ("Purple", "#6A3A9A"),
]
_ID_RE = re.compile(r"^[a-z0-9-]+$")
_PATCH_KEYS = {"name", "crop", "settings", "palette", "approved"}
_EXPORTS = ("instructions.txt", "preview.png", "preview_hires.png")


def _now() -> str:
    return datetime.now().isoformat(timespec="microseconds")


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
    return s or "project"


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _read_json(path: Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Store:
    def __init__(self, home: Path | None = None):
        if home is None:
            home = Path(os.environ.get("STRINGIFY_HOME", "~/Stringify")).expanduser()
        self.home = Path(home)

    # inventory
    def _inv_path(self) -> Path:
        return self.home / "inventory.json"

    def load_inventory(self) -> list[ThreadColor]:
        p = self._inv_path()
        if not p.exists():
            return [ThreadColor(n, h) for n, h in _SEED]
        return [ThreadColor(d["name"], d["hex"]) for d in _read_json(p)]

    def save_inventory(self, colors: list[ThreadColor]) -> None:
        _write_json(self._inv_path(), [{"name": c.name, "hex": c.hex} for c in colors])

    # projects
    def _dir(self, pid: str) -> Path:
        if not isinstance(pid, str) or not _ID_RE.match(pid):
            raise KeyError(pid)
        d = self.home / "projects" / pid
        if not (d / "project.json").exists():
            raise KeyError(pid)
        return d

    def create_project(self, name: str, image_bytes: bytes, filename: str) -> str:
        pid = f"{_slug(name)}-{secrets.token_hex(3)}"
        d = self.home / "projects" / pid
        d.mkdir(parents=True, exist_ok=True)
        ext = Path(filename or "").suffix.lower()
        if not re.fullmatch(r"\.[a-z0-9]{1,8}", ext):
            ext = ".img"
        (d / f"source{ext}").write_bytes(image_bytes)
        img = load_image(image_bytes)
        w, h = img.size
        settings = Settings()
        black = settings.board == "black"
        now = _now()
        _write_json(d / "project.json", {
            "id": pid, "name": name, "created": now, "updated": now,
            "crop": {"cx": w / 2, "cy": h / 2, "r": min(w, h) / 2},
            "settings": settings.to_dict(),
            "palette": [{"name": "White", "hex": "#FFFFFF"} if black
                        else {"name": "Black", "hex": "#000000"}],
            "approved": False,
        })
        return pid

    def list_projects(self) -> list[dict]:
        root = self.home / "projects"
        out = []
        if root.is_dir():
            for d in root.iterdir():
                try:
                    p = self.get_project(d.name)
                except (KeyError, ValueError, OSError):
                    continue
                out.append({k: p[k] for k in ("id", "name", "approved", "updated")})
        return sorted(out, key=lambda p: p["updated"], reverse=True)

    def get_project(self, pid: str) -> dict:
        return _read_json(self._dir(pid) / "project.json")

    def update_project(self, pid: str, patch: dict) -> dict:
        unknown = set(patch) - _PATCH_KEYS
        if unknown:
            raise ValueError(f"unknown keys: {sorted(unknown)}")
        d = self._dir(pid)
        p = _read_json(d / "project.json")
        for k, v in patch.items():
            if k == "settings":
                p["settings"] = {**p["settings"], **v}
            else:
                p[k] = v
        p["updated"] = _now()
        _write_json(d / "project.json", p)
        return p

    def delete_project(self, pid: str) -> None:
        """Permanently remove a project's folder (photo, plan, progress, exports)."""
        shutil.rmtree(self._dir(pid))

    def duplicate_project(self, pid: str) -> str:
        src = self._dir(pid)
        p = _read_json(src / "project.json")
        nid = f"{_slug(p['name'])}-{secrets.token_hex(3)}"
        dst = self.home / "projects" / nid
        dst.mkdir(parents=True)
        for f in src.glob("source.*"):
            shutil.copy2(f, dst / f.name)
        if (src / "result.json").exists():
            shutil.copy2(src / "result.json", dst / "result.json")
        now = _now()
        p.update(id=nid, name=f"{p['name']} (copy)", created=now, updated=now, approved=False)
        _write_json(dst / "project.json", p)
        return nid

    def source_path(self, pid: str) -> Path:
        for f in sorted(self._dir(pid).glob("source.*")):
            return f
        raise KeyError(pid)

    # result
    def save_result(self, pid: str, result: Result, crop: Crop | None = None,
                    keep_previous: bool = False) -> None:
        """Store a new result (with the crop it was made from) and drop the old plan's exports.

        keep_previous=True keeps the current plan as the alternative version (used when a plan
        is continued past its auto-stop, so both can be compared); otherwise any alternative
        version is discarded."""
        d = self._dir(pid)
        data = result.to_dict()
        if crop is not None:
            data["crop"] = {"cx": crop.cx, "cy": crop.cy, "r": crop.r}
        other = d / "result_other.json"
        if keep_previous and (d / "result.json").exists():
            (d / "result.json").replace(other)
        else:
            other.unlink(missing_ok=True)
        _write_json(d / "result.json", data)
        for name in _EXPORTS:
            (d / name).unlink(missing_ok=True)
        self.update_project(pid, {"approved": False})

    def load_other_result(self, pid: str) -> Result | None:
        """The alternative version of the plan (auto-stopped vs continued), if any."""
        f = self._dir(pid) / "result_other.json"
        return Result.from_dict(_read_json(f)) if f.exists() else None

    def swap_results(self, pid: str) -> None:
        """Make the alternative version the current plan (and the current one the alternative)."""
        d = self._dir(pid)
        cur, other, tmp = d / "result.json", d / "result_other.json", d / "result_swap.tmp"
        if not (cur.exists() and other.exists()):
            raise ValueError("there is no other version to switch to")
        cur.replace(tmp)
        other.replace(cur)
        tmp.replace(other)
        for name in _EXPORTS:
            (d / name).unlink(missing_ok=True)
        self.update_project(pid, {"approved": False})

    def has_result(self, pid: str) -> bool:
        return (self._dir(pid) / "result.json").exists()

    def load_result(self, pid: str) -> Result | None:
        f = self._dir(pid) / "result.json"
        return Result.from_dict(_read_json(f)) if f.exists() else None

    def load_result_crop(self, pid: str) -> Crop | None:
        """The crop the current result was generated from (None if no result or an older file)."""
        f = self._dir(pid) / "result.json"
        if not f.exists():
            return None
        c = _read_json(f).get("crop")
        try:
            return Crop(float(c["cx"]), float(c["cy"]), float(c["r"]))
        except (KeyError, TypeError, ValueError):
            return None

    def build_done(self, pid: str) -> bool:
        """True when saved build progress is at (or past) the end of the plan."""
        result = self.load_result(pid)
        if result is None:
            return False
        counts = [ch.num_lines() for ch in result.chunks if ch.num_lines() > 0]
        if not counts:
            return False
        p = self.load_progress(pid)
        last = len(counts) - 1
        return p["chunk"] > last or (p["chunk"] == last and p["step"] >= counts[last])

    # progress
    def load_progress(self, pid: str) -> dict:
        f = self._dir(pid) / "progress.json"
        if not f.exists():
            return {"chunk": 0, "step": 0}
        d = _read_json(f)
        return {"chunk": int(d.get("chunk", 0)), "step": int(d.get("step", 0))}

    def save_progress(self, pid: str, progress: dict) -> None:
        _write_json(self._dir(pid) / "progress.json",
                    {"chunk": int(progress["chunk"]), "step": int(progress["step"])})

    def has_progress(self, pid: str) -> bool:
        p = self.load_progress(pid)
        return p["chunk"] != 0 or p["step"] != 0

    def reset_progress(self, pid: str) -> None:
        self.save_progress(pid, {"chunk": 0, "step": 0})

    # export
    def export_outputs(self, pid: str) -> None:
        d = self._dir(pid)
        result = self.load_result(pid)
        if result is None:
            raise ValueError("project has no result to export")
        name = self.get_project(pid)["name"]
        (d / "instructions.txt").write_text(format_text(result, name), encoding="utf-8")
        render_result(result).save(d / "preview.png")
        render_result(result, cell_mm=hires_cell_mm(result.settings)).save(d / "preview_hires.png")
        self.update_project(pid, {"approved": True})
