# -*- coding: utf-8 -*-
"""Mars's local routes: Plato Keys (UI hidden) and 多段 (mixed multi-segment) status / versions / project packs."""

from __future__ import annotations

import datetime
import hashlib
import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from studio import local_ext as _lx
from studio.core.config_store import load_config
from studio.core.context import DEFAULT_CONTEXT, app_attr
from studio.task_queue import outputs_url

router = APIRouter()


def _out_dir() -> Path:
    return app_attr("OUTPUT_DIR", DEFAULT_CONTEXT.OUTPUT_DIR)


def _tasks() -> Any:
    return app_attr("TASKS")


@router.get("/api/ideogram")
def api_ideogram() -> dict[str, Any]:
    # Ideogram 4.6 files in every model root (Studio's own scan keeps H3 only).
    return _lx.ideogram_scan(app_attr("load_config", load_config)())


class IdeogramMagicReq(BaseModel):
    prompt: str
    images: list[str] = []
    aspect: str = "9:16"
    mp: str = "2mp"
    size: str = ""


@router.post("/api/ideogram/magic-prompt")
def api_ideogram_magic_prompt(req: IdeogramMagicReq) -> dict[str, Any]:
    # Ideogram's magic prompt run on the Studio LLM; returns the JSON caption to use as the prompt.
    from studio.compilers.media_grid import resolve_image_size
    if not req.prompt.strip():
        raise HTTPException(status_code=400, detail="请先写几个词再扩写")
    size = resolve_image_size(req.aspect, req.mp, req.size)
    return {"ok": True, "prompt": _lx.ideogram_magic_prompt(req.prompt.strip(), req.images[:9], size), "size": size}


@router.get("/api/plato-keys")
def api_plato_keys() -> dict[str, Any]:
    # Plato Keys (tela's plato_keys/ plus ComfyUI's clip_projections/ and platos_key/) and the small
    # Qwen3-VL encoders they pair with, each marked with whether tela can load it. Nothing is hidden or blocked.
    cfg = app_attr("load_config", load_config)()
    keys = []
    for f in _lx._local_plato_key_files(cfg):
        keys.append({"name": f.name, "path": str(f), "folder": f.parent.name,
                     "size_mb": round(f.stat().st_size / 1024**2, 1), **_lx._local_inspect_plato_key(f)})
    return {"keys": keys, "encoders": _lx._local_small_text_encoders(cfg)}


@router.get("/api/seq/status")  # 多段 — cached result per segment
def api_seq_status(project_id: str = "") -> dict[str, Any]:
    from studio import segments as _segs
    out_dir = _out_dir()
    man = out_dir / _segs.SEQ_SUBDIR / _segs.safe_id(project_id) / "manifest.json"
    try:
        data = json.loads(man.read_text(encoding="utf-8")) if man.is_file() else {}
    except (OSError, json.JSONDecodeError):
        data = {}
    out = []
    # key -> (segment, number) of every version still on disk, to say which version each one continues from
    alive: dict[str, tuple[str, int]] = {}
    for sid, e in data.items():
        if isinstance(e, dict):
            for t in _segs.seg_takes(e)[0]:
                if Path(str(t.get("raw") or "")).is_file():
                    alive[t["key"]] = (sid, int(t.get("no") or 0))
    for sid, e in data.items():
        if not isinstance(e, dict):
            continue
        raw, body = Path(e.get("raw") or ""), Path(e.get("body") or "")
        if not raw.is_file():
            continue
        takes, active = _segs.seg_takes(e)
        tl = []
        for n, t in enumerate(takes, 1):
            tr, tb = Path(str(t.get("raw") or "")), Path(str(t.get("body") or ""))
            if not tr.is_file():
                continue
            pk = str(t.get("prev_key") or "")
            src = alive.get(pk)
            srcs = []
            for s in _segs.take_srcs(t):
                a = alive.get(str(s["key"]))
                srcs.append({"key": s["key"], "dir": s.get("dir", ""), "sid": a[0] if a else (s.get("sid") or ""),
                             "no": a[1] if a else (s.get("no") or 0), "gone": a is None, "out": s.get("out")})
            tl.append({"srcs": srcs,"key": t["key"], "n": t.get("no") or n, "at": t.get("at") or int(tr.stat().st_mtime), "seed": t.get("seed"),
                       "reroll": bool(t.get("reroll")), "ctx": t.get("ctx", 0), "ui_snap": t.get("ui_snap"),
                       "prev_key": t.get("prev_key"),
                       "prev_sid": src[0] if src else (t.get("prev_sid") or ""), "prev_no": src[1] if src else (t.get("prev_no") or 0),
                       "prev_gone": bool(pk) and src is None, "raw_url": outputs_url(tr, out_dir),
                       "frames": t.get("frames", 0), "span0": t.get("span0"), "span": t.get("span"),  # 出入点
                       "in_f": t.get("in_f"), "out_f": t.get("out_f"), "locks": t.get("locks"),
                       "body_url": outputs_url(tb, out_dir) if tb.is_file() else ""})
        out.append({
            "id": sid, "ctx": e.get("ctx", 0), "frames": e.get("frames", 0), "mtime": int(raw.stat().st_mtime),
            "raw_url": outputs_url(raw, out_dir), "body_url": outputs_url(body, out_dir) if body.is_file() else "",
            "active": active, "takes": tl,
        })
    prog_p = man.parent / "progress.json"
    try:
        progress = json.loads(prog_p.read_text(encoding="utf-8")) if prog_p.is_file() else None
    except (OSError, json.JSONDecodeError):
        progress = None
    tasks = _tasks()
    if progress and progress.get("running"):
        progress["hud"] = tasks.progress_text if tasks.running else ""
        if not tasks.running:  # process died mid-run (restart / crash): the file never got its finish()
            progress.update(running=False, stage="error", error=progress.get("error") or "interrupted")
    return {"ok": True, "segments": out, "progress": progress, "now": time.time()}


class SeqTakeSelectReq(BaseModel):  # 多段 — pick which version of a segment is on the main line
    project_id: str
    seg_id: str
    key: str


@router.post("/api/seq/take/select")
def api_seq_take_select(body: SeqTakeSelectReq) -> dict[str, Any]:
    from studio import segments as _segs
    if _tasks().running:
        raise HTTPException(status_code=409, detail="正在出片，等这次跑完再切换版本")
    proj = _out_dir() / _segs.SEQ_SUBDIR / _segs.safe_id(body.project_id)
    try:
        t = _segs.select_take(proj, _segs.safe_id(body.seg_id), body.key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "key": t["key"]}


class SeqTakeTrimReq(BaseModel):  # 多段 — a version's in/out point (raw-clip frames; None clears)
    project_id: str
    seg_id: str
    key: str
    in_f: int | None = None
    out_f: int | None = None


@router.post("/api/seq/take/trim")
def api_seq_take_trim(body: SeqTakeTrimReq) -> dict[str, Any]:
    from studio import segments as _segs
    from studio.core.hardware_doctor import find_tool
    if _tasks().running:
        raise HTTPException(status_code=409, detail="正在出片，等这次跑完再改出入点")
    proj = _out_dir() / _segs.SEQ_SUBDIR / _segs.safe_id(body.project_id)
    try:
        res = _segs.set_take_trim(proj, find_tool("ffmpeg"), _segs.safe_id(body.seg_id), body.key, body.in_f, body.out_f)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, **res}


class SeqTakeDeleteReq(BaseModel):  # 多段 — delete one version (+ optionally what continues from it)
    project_id: str
    seg_id: str
    key: str
    cascade: bool = False


@router.post("/api/seq/take/delete")
def api_seq_take_delete(body: SeqTakeDeleteReq) -> dict[str, Any]:
    from studio import segments as _segs
    if _tasks().running:
        raise HTTPException(status_code=409, detail="正在出片，等这次跑完再删版本")
    out_dir = _out_dir()
    proj = out_dir / _segs.SEQ_SUBDIR / _segs.safe_id(body.project_id)
    try:
        res = _segs.delete_take(proj, out_dir / "videos", _segs.safe_id(body.seg_id), body.key, body.cascade)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, **res}


class SeqPackExportReq(BaseModel):  # 多段 project pack
    ui: dict[str, Any]


def _seq_store_upload(filename: str, content: bytes) -> dict[str, Any]:
    """Same deduplicating store as /api/upload, for media unpacked from a project pack."""
    from studio.services.media_gallery import (
        _UPLOAD_INDEX_LOCK, _find_or_register_upload_by_hash, _load_upload_hash_index, _save_upload_hash_index,
    )
    ext = re.sub(r"[^a-z0-9.]", "", Path(filename or "media.bin").suffix.lower())
    if not ext.startswith("."):
        ext = ".bin"
    digest = hashlib.sha256(content).hexdigest()
    uploads_dir = _out_dir() / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    with _UPLOAD_INDEX_LOCK:
        existing = _find_or_register_upload_by_hash(uploads_dir, digest, ext, len(content))
        if existing is not None:
            dst = existing
        else:
            stem = re.sub(r"[^a-zA-Z0-9_-]", "_", Path(filename or "media").stem).strip("_")[:40] or "media"
            dst = uploads_dir / f"{datetime.datetime.now().strftime('%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}_{stem}{ext}"
            dst.write_bytes(content)
            idx = _load_upload_hash_index(uploads_dir)
            idx[digest] = dst.name
            _save_upload_hash_index(uploads_dir, idx)
    return {"path": str(dst), "url": f"/outputs/uploads/{dst.name}"}


@router.post("/api/seq/pack/export")  # 多段 — project + all media as one zip
def api_seq_pack_export(req: SeqPackExportReq) -> dict[str, Any]:
    from studio import segments as _segs
    try:
        res = _segs.export_pack(req.ui, _out_dir() / _segs.PACK_SUBDIR)
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    res["url"] = outputs_url(Path(res["path"]), _out_dir())
    return {"ok": True, **res}


@router.post("/api/seq/pack/import")  # 多段
async def api_seq_pack_import(file: UploadFile = File(...)) -> dict[str, Any]:
    from studio import segments as _segs
    tmp_dir = _out_dir() / _segs.PACK_SUBDIR / "_import"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / f"{uuid.uuid4().hex}.zip"
    try:
        with tmp.open("wb") as fh:
            while True:
                chunk = await file.read(8 * 1024 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
        res = _segs.import_pack(tmp, _seq_store_upload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        tmp.unlink(missing_ok=True)
    return {"ok": True, **res}


# ------------------------------------------------------------------ compare export (idea from tela-workspace)
class CompareExportReq(BaseModel):
    before_url: str  # /outputs/... of the source
    after_url: str  # /outputs/... of the result
    layout: str = "side"  # side (left / right) | stack (top / bottom)


def _outputs_path(url: str) -> Path:
    from urllib.parse import unquote, urlsplit
    p = unquote(urlsplit(str(url or "")).path)
    if not p.startswith("/outputs/"):
        raise HTTPException(status_code=400, detail="只能导出 outputs 里的文件")
    root = _out_dir().resolve()
    f = (root / p[len("/outputs/"):]).resolve()
    if root not in f.parents or not f.is_file():
        raise HTTPException(status_code=404, detail="找不到要对比的文件")
    return f


@router.post("/api/compare/export")
def api_compare_export(req: CompareExportReq) -> dict[str, Any]:
    """Local: before / after as one MP4 (or PNG for pictures), the before side scaled to the result's size."""
    import subprocess
    from studio.compilers.media_grid import probe_media_file
    from studio.core.hardware_doctor import find_tool
    a, b = _outputs_path(req.before_url), _outputs_path(req.after_url)
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise HTTPException(status_code=400, detail="导出对比需要 FFmpeg")
    mb = probe_media_file(b)
    w, h = int(mb.get("width") or 0), int(mb.get("height") or 0)
    if w <= 0 or h <= 0:
        raise HTTPException(status_code=400, detail="读不出结果的画面尺寸")
    is_img = b.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
    stack = "vstack" if req.layout == "stack" else "hstack"
    w2, h2 = w - w % 2, h - h % 2
    fit = f"scale={w2}:{h2}:force_original_aspect_ratio=decrease:flags=bicubic,pad={w2}:{h2}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    fps = "" if is_img else f",fps={float(mb.get('fps') or 24):g}"
    graph = f"[0:v]{fit}{fps}[a];[1:v]{fit}{fps}[b];[a][b]{stack}=inputs=2:shortest=1[v]"
    out_dir = _out_dir() / "compare"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"cmp_{b.stem[:60]}_{req.layout if req.layout == 'stack' else 'side'}{'.png' if is_img else '.mp4'}"
    cmd = [ffmpeg, "-y", "-v", "error", "-i", str(a), "-i", str(b), "-filter_complex", graph, "-map", "[v]"]
    if is_img:
        cmd += ["-frames:v", "1"]
    else:
        if mb.get("has_audio"):  # the result's sound first, else the source's
            cmd += ["-map", "1:a:0", "-c:a", "aac", "-b:a", "192k"]
        elif probe_media_file(a).get("has_audio"):
            cmd += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k"]
        cmd += ["-shortest", "-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart"]
    proc = subprocess.run([*cmd, str(out)], capture_output=True, timeout=1800,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode != 0 or not out.is_file():
        tail = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:]
        raise HTTPException(status_code=500, detail="导出对比失败" + (f"：{tail[0][:200]}" if tail else ""))
    return {"ok": True, "url": outputs_url(out, _out_dir()), "name": out.name}
