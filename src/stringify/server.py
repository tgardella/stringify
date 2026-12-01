"""FastAPI server: project API, background generation/suggestion jobs, static front end."""
from __future__ import annotations

import base64
import dataclasses
import io
import time
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from fastapi import Body, FastAPI, HTTPException, UploadFile, File, Form
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.requests import Request
from starlette.responses import JSONResponse
from urllib.parse import urlsplit
from PIL import Image

from .color import linear_to_srgb
from .config import Crop, Settings, SettingsError, ThreadColor
from .engine import generate
from .imageprep import build_target, circle_mask, clamp_crop, load_image
from .instructions import thread_lengths_m
from .render import hires_cell_mm, render_result
from .separate import prepare_separation, separation_map
from .storage import Store
from .suggest import suggest_palette

STATIC_DIR = Path(__file__).resolve().parent / "static"
MIN_PREVIEW_PX = 600
SEPARATION_PREVIEW_GRID = 320   # cells across for the setup screen's separation map

_INT_FIELDS = {"num_pins", "target_lines", "chunk_size", "min_pin_skip", "lookahead", "sep_colors"}
_FLOAT_FIELDS = {"diameter_mm", "thread_width_mm", "cell_mm", "brightness", "contrast", "gamma", "density",
                 "focus", "focus_x", "focus_y", "focus_r", "detail", "sep_strict"}


_PKG_DIR = Path(__file__).resolve().parent


def code_mtime() -> float:
    """Newest modification time of the app's own code files (Python and front end)."""
    newest = 0.0
    for f in _PKG_DIR.rglob("*"):
        if f.suffix in (".py", ".js", ".css", ".html") and f.is_file():
            newest = max(newest, f.stat().st_mtime)
    return newest


def _bad(msg: str) -> HTTPException:
    return HTTPException(status_code=400, detail=msg)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _parse_settings(d) -> Settings:
    """Build and validate Settings from a JSON dict; any problem -> 400."""
    if not isinstance(d, dict):
        raise _bad("settings must be an object")
    for k in _INT_FIELDS:
        if k in d and not (isinstance(d[k], int) and not isinstance(d[k], bool)):
            raise _bad(f"{k} must be an integer")
    for k in _FLOAT_FIELDS:
        if k in d and not _is_num(d[k]):
            raise _bad(f"{k} must be a number")
    if "method" in d and not isinstance(d["method"], str):
        raise _bad("method must be a string")
    try:
        s = Settings.from_dict(d)
        s.validate()
    except (SettingsError, TypeError, ValueError) as e:
        raise _bad(str(e) or "invalid settings")
    return s


def _parse_palette(items) -> list[ThreadColor]:
    if not isinstance(items, list):
        raise _bad("palette must be a list")
    out = []
    for it in items:
        try:
            out.append(ThreadColor(str(it["name"]), it["hex"]))
        except (KeyError, TypeError, ValueError) as e:
            raise _bad(f"invalid palette entry: {e}")
    return out


def _parse_crop(c) -> Crop:
    try:
        crop = Crop(float(c["cx"]), float(c["cy"]), float(c["r"]))
    except (KeyError, TypeError, ValueError):
        raise _bad("crop must be {cx, cy, r} numbers")
    if not all(np.isfinite([crop.cx, crop.cy, crop.r])) or crop.r <= 0:
        raise _bad("crop must be finite with r > 0")
    return crop


def _png(img: Image.Image) -> Response:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")


def _upscale(img: Image.Image) -> Image.Image:
    m = min(img.size)
    if m >= MIN_PREVIEW_PX:
        return img
    f = -(-MIN_PREVIEW_PX // m)
    return img.resize((img.width * f, img.height * f), Image.NEAREST)


def create_app(store: Store, allowed_hosts=("localhost", "127.0.0.1")) -> FastAPI:
    app = FastAPI(title="Stringify")

    @app.middleware("http")
    async def same_origin_only(request: Request, call_next):
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            origin = request.headers.get("origin")
            if origin is not None and urlsplit(origin).netloc != request.headers.get("host", ""):
                return JSONResponse({"detail": "cross-origin request rejected"}, status_code=403)
        return await call_next(request)

    # added last so it runs first (outermost)
    app.add_middleware(TrustedHostMiddleware,
                       allowed_hosts=list(allowed_hosts))
    pool = ThreadPoolExecutor(max_workers=1)
    jobs: dict[str, dict] = {}
    lock = threading.Lock()
    sizes: dict[str, tuple[int, int]] = {}

    def project(pid: str) -> dict:
        try:
            return store.get_project(pid)
        except KeyError:
            raise HTTPException(404, "not found")

    def image_size(pid: str) -> tuple[int, int]:
        if pid not in sizes:
            try:
                sizes[pid] = load_image(store.source_path(pid)).size
            except KeyError:
                raise HTTPException(404, "not found")
        return sizes[pid]

    # ---- jobs -------------------------------------------------------------
    def public(job: dict) -> dict:
        return {k: v for k, v in job.items() if not k.startswith("_")}

    def start_job(pid: str, kind: str, fn, before=None) -> str:
        """Register and submit a job; 409 if the project already has an active one."""
        with lock:
            for j in jobs.values():
                if j["project_id"] == pid and j["state"] in ("running", "queued"):
                    raise HTTPException(409, "job_running")
            if before:
                before()
            busy = any(j["state"] in ("running", "queued") for j in jobs.values())
            job = {"id": secrets.token_hex(6), "kind": kind, "project_id": pid,
                   "state": "queued" if busy else "running", "done": 0, "total": 0,
                   "message": "", "_cancel": False, "_frame": None}
            jobs[job["id"]] = job

        def run():
            with lock:
                if job["_cancel"]:
                    job["state"] = "cancelled"
                    return
                job["state"] = "running"
            try:
                fn(job)
            except Exception as e:  # noqa: BLE001
                with lock:
                    job["state"] = "error"
                    job["message"] = str(e) or type(e).__name__

        pool.submit(run)
        return job["id"]

    def active_job_id(pid: str) -> str | None:
        """Id of the project's queued/running generate job, if any."""
        with lock:
            for j in jobs.values():
                if (j["project_id"] == pid and j["kind"] == "generate"
                        and j["state"] in ("running", "queued")):
                    return j["id"]
        return None

    def status_fields(pid: str) -> dict:
        """has_result / has_progress / build_done / active_job_id, used by the UI to offer
        Review and Build links. Unreadable files degrade to False rather than failing."""
        out = {}
        try:
            out["has_progress"] = store.has_progress(pid)
        except (KeyError, ValueError, OSError):
            out["has_progress"] = False
        try:
            out["has_result"] = store.has_result(pid)
        except (KeyError, OSError):
            out["has_result"] = False
        try:
            out["build_done"] = out["has_progress"] and store.build_done(pid)
        except (KeyError, ValueError, TypeError, OSError):
            out["build_done"] = False
        out["active_job_id"] = active_job_id(pid)
        return out

    def job_inputs(pid: str):
        p = store.get_project(pid)
        img = load_image(store.source_path(pid))
        crop = Crop(**{k: p["crop"][k] for k in ("cx", "cy", "r")})
        settings = Settings.from_dict(p["settings"])
        settings.validate()
        palette = [ThreadColor(c["name"], c["hex"]) for c in p["palette"]]
        return img, crop, settings, palette

    def generate_fn(pid: str):
        def fn(job):
            img, crop, settings, palette = job_inputs(pid)
            job["total"] = settings.target_lines
            target = build_target(img, crop, settings)

            def progress(done, frame):
                with lock:
                    job["done"] = done
                    job["_frame"] = frame

            result = generate(target, settings, palette, progress=progress,
                              cancel=lambda: job["_cancel"])
            with lock:
                cancelled = job["_cancel"]
            if cancelled:
                with lock:
                    job["state"] = "cancelled"
                return
            store.save_result(pid, result, crop)
            store.reset_progress(pid)
            with lock:
                job["done"] = result.total_lines()
                job["lines_per_color"] = result.lines_per_color()
                job["state"] = "done"
        return fn

    def suggest_fn(pid: str, k: int):
        def fn(job):
            img, crop, settings, _ = job_inputs(pid)

            def progress(done, total):
                with lock:
                    job["done"], job["total"] = done, total

            colors = suggest_palette(img, crop, settings, store.load_inventory(), k,
                                     progress=progress)
            with lock:
                if job["_cancel"]:
                    job["state"] = "cancelled"
                    return
                job["palette"] = [{"name": c.name, "hex": c.hex} for c in colors]
                job["state"] = "done"
        return fn

    # ---- inventory --------------------------------------------------------
    started = time.time()
    code_at_start = code_mtime()

    @app.get("/api/status")
    def status():
        """Lets the launcher and the page tell whether this server predates the code on disk."""
        with lock:
            busy = any(j["state"] in ("running", "queued") for j in jobs.values())
        return {"started": started, "busy": busy, "stale": code_mtime() > code_at_start + 1}

    @app.get("/api/inventory")
    def get_inventory():
        return [{"name": c.name, "hex": c.hex} for c in store.load_inventory()]

    @app.put("/api/inventory")
    def put_inventory(items: list = Body(...)):
        colors = _parse_palette(items)
        store.save_inventory(colors)
        return [{"name": c.name, "hex": c.hex} for c in colors]

    # ---- projects ---------------------------------------------------------
    @app.get("/api/projects")
    def list_projects():
        out = store.list_projects()
        for item in out:
            item.update(status_fields(item["id"]))
        return out

    @app.post("/api/projects")
    async def create_project(file: UploadFile = File(...), name: str = Form("Untitled")):
        data = await file.read()
        try:
            load_image(data)
        except Exception:  # noqa: BLE001
            raise _bad("could not read image")
        return {"id": store.create_project(name or "Untitled", data, file.filename or "")}

    @app.get("/api/projects/{pid}")
    def get_project(pid: str):
        p = project(pid)
        p.update(status_fields(pid))
        return p

    @app.put("/api/projects/{pid}")
    def put_project(pid: str, patch: dict = Body(...)):
        p = project(pid)
        # "approved" is not accepted here: approval only happens via POST /approve
        unknown = set(patch) - {"name", "crop", "settings", "palette"}
        if unknown:
            raise _bad(f"unknown keys: {sorted(unknown)}")
        patch = dict(patch)
        if "settings" in patch:
            if not isinstance(patch["settings"], dict):
                raise _bad("settings must be an object")
            _parse_settings({**p["settings"], **patch["settings"]})
        if "palette" in patch:
            patch["palette"] = [{"name": c.name, "hex": c.hex}
                                for c in _parse_palette(patch["palette"])]
        if "crop" in patch:
            w, h = image_size(pid)
            c = clamp_crop(_parse_crop(patch["crop"]), w, h)
            patch["crop"] = {"cx": c.cx, "cy": c.cy, "r": c.r}
        if "name" in patch and not isinstance(patch["name"], str):
            raise _bad("name must be a string")
        try:
            return store.update_project(pid, patch)
        except KeyError:
            raise HTTPException(404, "not found")
        except ValueError as e:
            raise _bad(str(e))

    @app.delete("/api/projects/{pid}")
    def delete_project(pid: str):
        try:
            store.get_project(pid)
        except KeyError:
            raise HTTPException(404, "not found")
        if active_job_id(pid):
            raise HTTPException(409, "job_running")
        store.delete_project(pid)
        sizes.pop(pid, None)
        return {"ok": True}

    @app.post("/api/projects/{pid}/duplicate")
    def duplicate(pid: str):
        try:
            return {"id": store.duplicate_project(pid)}
        except KeyError:
            raise HTTPException(404, "not found")

    @app.get("/api/projects/{pid}/image")
    def get_image(pid: str):
        try:
            img = load_image(store.source_path(pid))
        except KeyError:
            raise HTTPException(404, "not found")
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=90)
        return Response(buf.getvalue(), media_type="image/jpeg")

    # ---- jobs routes ------------------------------------------------------
    @app.post("/api/projects/{pid}/generate")
    def start_generate(pid: str, confirm: bool = False):
        project(pid)

        def before():
            if store.has_progress(pid):
                if not confirm:
                    raise HTTPException(409, "progress_exists")

        return {"job_id": start_job(pid, "generate", generate_fn(pid), before)}

    def extend_fn(pid: str):
        def fn(job):
            res = store.load_result(pid)
            if res is None:
                raise ValueError("no plan to continue")
            img = load_image(store.source_path(pid))
            crop = store.load_result_crop(pid) or Crop(**{k: store.get_project(pid)["crop"][k]
                                                          for k in ("cx", "cy", "r")})
            settings = res.settings
            job["total"] = settings.target_lines
            target = build_target(img, crop, settings)

            def progress(done, frame):
                with lock:
                    job["done"] = done
                    job["_frame"] = frame

            result = generate(target, settings, res.palette, progress=progress,
                              cancel=lambda: job["_cancel"], resume=res, force=True)
            with lock:
                cancelled = job["_cancel"]
            if cancelled:
                with lock:
                    job["state"] = "cancelled"
                return
            store.save_result(pid, result, crop, keep_previous=True)
            store.reset_progress(pid)
            with lock:
                job["done"] = result.total_lines()
                job["lines_per_color"] = result.lines_per_color()
                job["state"] = "done"
        return fn

    def progress_guard(pid: str, confirm: bool):
        def before():
            if store.has_progress(pid) and not confirm:
                raise HTTPException(409, "progress_exists")
        return before

    @app.post("/api/projects/{pid}/extend")
    def start_extend(pid: str, confirm: bool = False):
        """Continue the current plan past its auto-stop up to Total lines, keeping the
        auto-stopped version so the two can be compared."""
        project(pid)
        res = result_or_404(pid)
        if res.total_lines() >= res.settings.target_lines:
            raise _bad("this plan already uses all its lines")
        return {"job_id": start_job(pid, "generate", extend_fn(pid), progress_guard(pid, confirm))}

    @app.get("/api/projects/{pid}/other")
    def get_other(pid: str):
        project(pid)
        res = store.load_other_result(pid)
        if res is None:
            raise HTTPException(404, "no other version")
        return result_summary(res)

    @app.get("/api/projects/{pid}/other/preview.png")
    def other_preview(pid: str):
        project(pid)
        res = store.load_other_result(pid)
        if res is None:
            raise HTTPException(404, "no other version")
        return _png(render_result(res))

    @app.post("/api/projects/{pid}/swap")
    def swap(pid: str, confirm: bool = False):
        project(pid)
        with lock:
            if any(j["project_id"] == pid and j["state"] in ("running", "queued") for j in jobs.values()):
                raise HTTPException(409, "job_running")
        if store.has_progress(pid) and not confirm:
            raise HTTPException(409, "progress_exists")
        try:
            store.swap_results(pid)
        except ValueError as e:
            raise _bad(str(e))
        store.reset_progress(pid)
        return {"ok": True}

    @app.post("/api/projects/{pid}/suggest")
    def start_suggest(pid: str, body: dict = Body(...)):
        project(pid)
        k = body.get("k")
        if not isinstance(k, int) or isinstance(k, bool) or k < 1:
            raise _bad("k must be a positive integer")
        return {"job_id": start_job(pid, "suggest", suggest_fn(pid, k))}

    def get_job(job_id: str) -> dict:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "not found")
        return job

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: str):
        job = get_job(job_id)
        with lock:
            return public(job)

    @app.post("/api/jobs/{job_id}/cancel")
    def job_cancel(job_id: str):
        job = get_job(job_id)
        with lock:
            job["_cancel"] = True
            return public(job)

    @app.get("/api/jobs/{job_id}/preview.png")
    def job_preview(job_id: str):
        job = get_job(job_id)
        with lock:
            frame = job["_frame"]
        if frame is None:
            raise HTTPException(404, "no preview yet")
        return _png(_upscale(Image.fromarray(frame)))

    # ---- results ----------------------------------------------------------
    def result_or_404(pid: str):
        try:
            res = store.load_result(pid)
        except KeyError:
            raise HTTPException(404, "not found")
        if res is None:
            raise HTTPException(404, "no result")
        return res

    def result_summary(res):
        d = res.to_dict()
        d["lines_per_color"] = res.lines_per_color()
        d["thread_lengths_m"] = thread_lengths_m(res)
        d["total_lines"] = res.total_lines()
        d["num_chunks"] = sum(1 for c in res.chunks if c.num_lines() > 0)
        return d

    @app.get("/api/projects/{pid}/result")
    def get_result(pid: str):
        res = result_or_404(pid)
        d = res.to_dict()
        d["has_other"] = store.load_other_result(pid) is not None
        d["lines_per_color"] = res.lines_per_color()
        d["thread_lengths_m"] = thread_lengths_m(res)
        d["total_lines"] = res.total_lines()
        d["num_chunks"] = sum(1 for c in res.chunks if c.num_lines() > 0)
        return d

    @app.get("/api/projects/{pid}/preview.png")
    def result_preview(pid: str, hires: int = 0):
        res = result_or_404(pid)
        return _png(render_result(res, cell_mm=hires_cell_mm(res.settings) if hires else None))

    @app.get("/api/projects/{pid}/target.png")
    def target_png(pid: str):
        """The target as the optimizer saw it: the current result's settings and crop if there
        is a result, otherwise the project's current ones."""
        project(pid)
        try:
            img, crop, settings, palette = job_inputs(pid)
            res = store.load_result(pid)
            if res is not None:
                settings = res.settings
                crop = store.load_result_crop(pid) or crop
        except (SettingsError, TypeError, ValueError) as e:
            raise _bad(str(e))
        t = build_target(img, crop, settings)
        if settings.method == "separate":
            palette = res.palette if res is not None else palette
            t, _ = prepare_separation(t, settings, palette)
        g = t.grid_size
        rgb = (np.clip(linear_to_srgb(t.lin), 0, 1) * 255 + 0.5).astype(np.uint8)
        rgb = rgb.reshape(g, g, 3).copy()
        rgb[circle_mask(g).reshape(g, g) == 0] = 128
        return _png(_upscale(Image.fromarray(rgb)))

    @app.get("/api/projects/{pid}/separation")
    def separation(pid: str):
        """Photo colors, their thread assignment and the separated image, from the project's
        current (saved) settings. Computed at a capped resolution so it is quick."""
        project(pid)
        try:
            img, crop, settings, palette = job_inputs(pid)
        except (SettingsError, TypeError, ValueError) as e:
            raise _bad(str(e))
        if not palette:
            raise _bad("add at least one thread color first")
        cell = max(settings.cell_mm, settings.diameter_mm / SEPARATION_PREVIEW_GRID)
        settings = dataclasses.replace(settings, cell_mm=cell)
        m = separation_map(build_target(img, crop, settings), settings, palette)
        buf = io.BytesIO()
        m.pop("image").save(buf, "PNG")
        m["image"] = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        return m

    @app.post("/api/projects/{pid}/approve")
    def approve(pid: str):
        project(pid)
        try:
            store.export_outputs(pid)
        except ValueError as e:
            raise _bad(str(e))
        return store.get_project(pid)

    @app.get("/api/projects/{pid}/instructions.txt")
    def instructions(pid: str):
        p = project(pid)
        f = store.home / "projects" / pid / "instructions.txt"
        if not p.get("approved") or not f.exists():
            raise HTTPException(404, "not approved yet")
        return PlainTextResponse(
            f.read_text(encoding="utf-8"),
            headers={"Content-Disposition": f'attachment; filename="{pid}-instructions.txt"'})

    @app.get("/api/projects/{pid}/progress")
    def get_progress(pid: str):
        try:
            return store.load_progress(pid)
        except KeyError:
            raise HTTPException(404, "not found")

    @app.put("/api/projects/{pid}/progress")
    def put_progress(pid: str, body: dict = Body(...)):
        project(pid)
        vals = {}
        for k in ("chunk", "step"):
            v = body.get(k)
            if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                raise _bad(f"{k} must be an integer >= 0")
            vals[k] = v
        store.save_progress(pid, vals)
        return vals

    # ---- front end --------------------------------------------------------
    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
