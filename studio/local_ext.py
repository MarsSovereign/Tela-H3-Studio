# -*- coding: utf-8 -*-
"""Mars's local Studio additions, kept in one module so upstream merges only touch a few hook lines.

Every upstream file that uses something here imports it as ``from studio import local_ext as _lx`` and the
call site is marked ``# Local:``. See memory note studio-local-changes for what must survive merges.
"""

from __future__ import annotations

import json
import os
import re
import struct
from pathlib import Path
from typing import Any

from studio.core.context import DEFAULT_CONTEXT, app_attr


def _root_dir() -> Path:
    return app_attr("ROOT_DIR", DEFAULT_CONTEXT.ROOT_DIR)


# ------------------------------------------------------------------ model folders (ours primary + extras)
def _pin_model_roots(cfg: dict[str, Any]) -> None:
    """Keep every model folder usable at once: tela's own models/ stays primary, and whichever control
    sets models_dir to another folder adds that folder to extra_models_dirs (upstream's list since v0.4.12)
    instead of hiding our own. Our pre-v0.4.12 key `extra_model_dirs` is migrated into it."""
    own = _root_dir() / "models"
    extras = [str(d).strip() for d in cfg.get("extra_models_dirs") or []]
    extras += [str(d).strip() for d in cfg.pop("extra_model_dirs", None) or []]
    extras.append(str(cfg.pop("comfyui_models_dir", "") or "").strip())  # pre-list setting
    chosen = str(cfg.get("models_dir") or "").strip()
    if own.is_dir() and chosen:
        extras.append(chosen)
        cfg["models_dir"] = str(own)
    seen = {os.path.normcase(str(Path(cfg["models_dir"]).resolve()))} if cfg.get("models_dir") else set()
    cfg["extra_models_dirs"] = []
    for d in extras:
        key = os.path.normcase(str(Path(d).resolve())) if d else ""
        if key and key not in seen:
            seen.add(key)
            cfg["extra_models_dirs"].append(d)
    cfg["comfyui_fallback"] = True


def _comfy_models_dir(cfg: dict[str, Any]) -> str:
    """The one extra folder tela itself searches by bare name ($COMFYUI_MODELS); it loads the VAEs that way,
    so prefer a folder that has them. Files in every extra folder are passed to tela by absolute path."""
    dirs = _extra_model_dirs(cfg)
    vae = "vae/minimax_h3_video_vae_int8_convrot.safetensors"
    return str(next((d for d in dirs if (d / vae).is_file()), dirs[0])) if dirs else ""


def _extra_model_dirs(cfg: dict[str, Any]) -> list[Path]:
    return [Path(d) for d in cfg.get("extra_models_dirs") or [] if Path(d).is_dir()]


def _models_cli_flags(cfg: dict[str, Any], models_dir: str) -> list[str]:
    """tela treats --models as strict single-root isolation, which disables $COMFYUI_MODELS.
    With a fallback root configured, the primary root goes through $TELA_MODELS instead."""
    return [] if _comfy_models_dir(cfg) else ["--models", models_dir]


# ------------------------------------------------------------------ doctor text fallback
def _doctor_from_text(out: str) -> dict[str, Any] | None:
    """Minimal `doctor --json` equivalent read from the human-readable `tela doctor` report."""
    title = re.search(r"tela doctor\s+v(\S+) \(abi v(\d+)\)", out)
    if not title:
        return None
    data: dict[str, Any] = {"version": title[1], "abi_version": int(title[2])}
    build = re.search(r"build\s+CUDA (\S+) \| l2_hints=(on|off)", out)
    if build:
        data["build"] = {"cuda_toolkit": build[1], "l2_hints": build[2] == "on"}
    gpu = re.search(r"gpu\s+.+? \(sm_(\d+)\) \| [\d.]+ GB / [\d.]+ GB free \| (\w+)", out)
    if gpu:
        data["gpu"] = {"cc": int(gpu[1]), "support": gpu[2]}
    return data


# ------------------------------------------------------------------ Plato Key (UI hidden) + dialogue audio lock
def _local_model_roots(cfg: dict[str, Any]) -> list[Path]:
    roots: list[Path] = []
    seen: set[str] = set()
    for raw in [cfg.get("models_dir") or "", str(_root_dir() / "models"), *(cfg.get("extra_models_dirs") or [])]:
        if raw and Path(raw).is_dir():
            key = os.path.normcase(str(Path(raw).resolve()))
            if key not in seen:
                seen.add(key)
                roots.append(Path(raw))
    return roots


# tela reads keys from plato_keys/; ComfyUI's H3 text-encoder nodes keep theirs in clip_projections/ or platos_key/.
_PLATO_KEY_DIRS = ("plato_keys", "clip_projections", "platos_key")
_QWEN3VL_SIZE_BY_HIDDEN = {2048: "2B", 2560: "4B", 4096: "8B", 5120: "32B"}


def _local_plato_key_files(cfg: dict[str, Any]) -> list[Path]:
    seen: set[str] = set()
    out: list[Path] = []
    for root in _local_model_roots(cfg):
        for sub in _PLATO_KEY_DIRS:
            folder = root / sub
            if not folder.is_dir():
                continue
            for f in sorted(folder.rglob("*.safetensors")):
                key = os.path.normcase(str(f.resolve()))
                if key not in seen:
                    seen.add(key)
                    out.append(f)
    return out


def _local_st_header(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    with open(path, "rb") as fh:
        n = struct.unpack("<Q", fh.read(8))[0]
        if n <= 0 or n > 64 * 1024 * 1024:
            raise ValueError("not a safetensors file")
        header = json.loads(fh.read(n))
    meta = header.pop("__metadata__", {}) or {}
    return header, meta


def _local_inspect_plato_key(path: Path) -> dict[str, Any]:
    """Reads a key's schema the way tela's --plato-key does (docs/cli.md, v0.5.19) and says whether tela can load it."""
    info: dict[str, Any] = {"donor": "", "d_source": 0, "ok": False, "reason": ""}
    try:
        h, meta = _local_st_header(path)
    except Exception as e:
        info["reason"] = f"读不了文件头：{e}"
        return info
    d_src = d_tgt = 0
    if "weight" in h and "mu_x" in h and "mu_y" in h:
        d_tgt, d_src = (h["weight"].get("shape") or [0, 0])[:2]
    elif "R" in h and "donor_mean" in h and "target_mean" in h:
        d_src, d_tgt = (h["R"].get("shape") or [0, 0])[:2]
    else:
        info["reason"] = "不是 Plato Key（没有 weight/mu_x/mu_y 或 R/donor_mean/target_mean）"
        return info
    info["d_source"] = int(d_src)
    info["donor"] = _QWEN3VL_SIZE_BY_HIDDEN.get(int(d_src), "")
    if any(k.startswith("te_lora.") for k in h) or str(meta.get("donor_layers") or "").count(",") > 0:
        info["reason"] = "ComfyUI H3-Text-Encoders 的 PK-LoRA 多层 key（多层拼接 + 编码器 LoRA），tela 只支持单层投影"
    elif int(d_tgt) != 5120:
        info["reason"] = f"输出维度 {d_tgt}，不是 H3 的 5120"
    elif not info["donor"] or info["donor"] == "32B":
        info["reason"] = f"输入维度 {d_src} 对不上任何 Qwen3-VL 2B/4B/8B 编码器"
    else:
        info["ok"] = True
    return info


def _local_inspect_small_encoder(path: Path) -> dict[str, Any] | None:
    """Qwen3-VL 2B/4B/8B encoders (file or Hugging Face folder) for use with a Plato Key; None if not one."""
    info: dict[str, Any] = {"size": "", "hidden": 0, "ok": True, "reason": ""}
    try:
        if path.is_dir():
            cfg_json = json.loads((path / "config.json").read_text(encoding="utf-8"))
            text_cfg = cfg_json.get("text_config") or cfg_json
            if "qwen3" not in str(cfg_json.get("model_type") or "").lower():
                return None
            info["hidden"] = int(text_cfg.get("hidden_size") or 0)
        else:
            h, _ = _local_st_header(path)
            emb = h.get("model.embed_tokens.weight") or h.get("model.language_model.embed_tokens.weight")
            if not emb:
                return None
            info["hidden"] = int((emb.get("shape") or [0, 0])[1])
            if any(".linear_attn." in k for k in h):
                # Qwen3.5 (hybrid linear attention) shares the 8B width but is not a Qwen3-VL model.
                return {"size": "", "family": "Qwen3.5", "hidden": info["hidden"], "ok": False,
                        "reason": "Qwen3.5 不是 Qwen3-VL，tela 不支持"}
            dtypes = {str(v.get("dtype")) for v in h.values() if isinstance(v, dict)}
            cq = h.get("model.embed_tokens.comfy_quant") or h.get("model.language_model.embed_tokens.comfy_quant")
            if cq:
                off = cq.get("data_offsets") or [0, 0]
                with open(path, "rb") as fh:
                    n = struct.unpack("<Q", fh.read(8))[0]
                    fh.seek(8 + n + off[0])
                    if b'"convrot": true' in fh.read(off[1] - off[0]):
                        info["ok"] = False
                        info["reason"] = "ComfyUI convrot 旋转量化，tela 读到会直接报错"
            if info["ok"] and any(d.startswith("F8") for d in dtypes):
                info["ok"] = False
                info["reason"] = "FP8 权重，tela 文档只列了 BF16/INT8/INT4/NVFP4，大概率读不了"
    except Exception:
        return None
    size = _QWEN3VL_SIZE_BY_HIDDEN.get(info["hidden"], "")
    if not size or size == "32B":
        return None
    info["size"] = size
    info["family"] = "Qwen3-VL"
    return info


def _local_small_text_encoders(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for root in _local_model_roots(cfg):
        folder = root / "text_encoders"
        if not folder.is_dir():
            continue
        cands = [p for p in folder.rglob("*.safetensors") if "qwen" in p.name.lower() and p.stat().st_size > 500 * 1024**2]
        cands += [p for p in folder.iterdir() if p.is_dir() and (p / "config.json").is_file()]
        for p in sorted(cands):
            key = os.path.normcase(str(p.resolve()))
            if key in seen:
                continue
            seen.add(key)
            info = _local_inspect_small_encoder(p)
            if not info:
                continue
            size_b = sum(f.stat().st_size for f in p.glob("*.safetensors")) if p.is_dir() else p.stat().st_size
            out.append({"name": p.name, "path": str(p), "size_gb": round(size_b / 1024**3, 2), **info})
    return out


def _local_extra_flags(req: Any, cfg: dict[str, Any], available_loras: list[dict[str, Any]], checkpoint: str) -> list[str]:
    flags: list[str] = []
    # Extra LoRAs are compiled by upstream's _normalize_extra_loras (v0.4.11); only the Plato Key is ours.
    pk = str(getattr(req, "plato_key", "") or "").strip()
    if pk and pk.lower() != "none":
        hit = Path(pk) if Path(pk).is_absolute() else next((f for f in _local_plato_key_files(cfg) if f.name == pk), None)
        flags += ["--plato-key", str(hit) if hit else pk]
    return flags


def _local_audio_window(audio_arg: str, req: Any) -> str:
    """Appends tela's partial dialogue lock window (`<path|forced>:<start>s-<end>s`) when set."""
    a = getattr(req, "audio_lock_start", None)
    b = getattr(req, "audio_lock_end", None)
    if a is None or b is None or not audio_arg or audio_arg in ("generate", "none", "auto"):
        return audio_arg
    try:
        a, b = float(a), float(b)
    except (TypeError, ValueError):
        return audio_arg
    if a < 0 or b <= a:
        return audio_arg
    return f"{audio_arg}:{a:g}s-{b:g}s"


def basename_low(name: str) -> str:
    """Model names may carry a sub-folder (MinimaxH3/x.safetensors); classify by the file name only."""
    return re.split(r"[\\/]", name or "")[-1].lower()


# ------------------------------------------------------------------ 多段 (mixed multi-segment) hooks
def seq_dispatch(req: Any, cfg: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any] | None:
    """Runs a 多段 sequence when the request is one; None means "not ours, carry on"."""
    if not (getattr(req, "seq", None) and (getattr(req, "video_submode", "") or "").strip().lower() == "seq"):
        return None
    from studio import segments as _segs
    from studio.compilers.media_grid import resolve_video_size, seconds_to_h3_frames
    from studio.core.hardware_doctor import find_tool
    from studio.services.generation_runner import _worker_gen_video
    from studio.services.media_gallery import _record_last_run, _write_output_meta
    from studio.task_queue import outputs_url, resolve_out_path

    tasks = app_attr("TASKS")
    out_dir = app_attr("OUTPUT_DIR", DEFAULT_CONTEXT.OUTPUT_DIR)
    return _segs.run_sequence(req, cfg, doc, {
        "log": tasks.log, "worker": app_attr("_worker_gen_video", _worker_gen_video),
        "ffmpeg": find_tool("ffmpeg"), "ffprobe": find_tool("ffprobe"),
        "output_dir": out_dir, "seconds_to_frames": seconds_to_h3_frames, "resolve_video_size": resolve_video_size,
        "resolve_out_path": resolve_out_path, "outputs_url": lambda p: outputs_url(p, out_dir),
        "write_meta": _write_output_meta, "record_last_run": _record_last_run,
        "canceled": lambda: tasks.cancel_flag,
        "model_roots": [d for d in [cfg.get("models_dir"), *(cfg.get("extra_models_dirs") or [])] if d],
    })


def seq_inject(plan: dict[str, Any], req: Any) -> None:
    """Per-segment rewrite of the compiled tela command (continuation canvas/mask/audio)."""
    inject = getattr(req, "seg_inject", None)
    if not inject:
        return
    from studio import segments as _segs
    plan["cmd"] = _segs.inject_cmd(list(plan["cmd"]), inject)
    app_attr("TASKS").log("[seq] tela: " + " ".join(str(x) for x in plan["cmd"]))


# ------------------------------------------------------------------ Ideogram 4.6 (tela 0.5.21+)
# Studio's scanner keeps H3 files only, so Ideogram has its own scan and its own command: tela picks the
# ideogram4 family from the checkpoint and finds qwen3vl_8b_*.safetensors + flux2-vae.safetensors by itself
# in the model roots ($TELA_MODELS / $COMFYUI_MODELS). CFG-free, euler only, 12 steps, no --prompt-neg.
def is_ideogram_ckpt(ckpt: str) -> bool:
    return "ideogram" in re.split(r"[\\/]", ckpt or "")[-1].lower()


def _ideo_files(root: Path, sub: str, want) -> list[Path]:
    base = root / sub
    if not base.is_dir():
        return []
    try:
        return [p for p in base.rglob("*.safetensors") if want(p)]
    except OSError:
        return []


def ideogram_scan(cfg: dict[str, Any]) -> dict[str, Any]:
    dits: list[dict[str, Any]] = []
    loras: list[dict[str, Any]] = []
    tes: list[dict[str, Any]] = []
    has_vae = False
    for root in _local_model_roots(cfg):
        for p in _ideo_files(root, "diffusion_models", lambda p: "ideogram" in p.name.lower()):
            dits.append({"filename": p.name, "path": str(p), "size_gb": round(p.stat().st_size / 1024**3, 1)})
        # DiT LoRAs only: the "magic prompt" LoRA is for the Qwen3-VL text model, not for rendering.
        for p in _ideo_files(root, "loras", lambda p: "ideogram" in str(p).lower() and "qwen3vl" not in p.name.lower()):
            loras.append({"filename": p.name, "path": str(p), "size_gb": round(p.stat().st_size / 1024**3, 2)})
        # Ideogram reads Qwen3-VL-8B (Studio's encoder list holds the H3 32B ones only)
        for p in _ideo_files(root, "text_encoders", lambda p: p.name.lower().startswith("qwen3vl_8b")):
            if not any(t["filename"] == p.name for t in tes):
                kind = "BF16" if "bf16" in p.name.lower() else ("INT8" if "int8" in p.name.lower() else "")
                tes.append({"filename": p.name, "path": str(p), "size_gb": round(p.stat().st_size / 1024**3, 1),
                            "label": f"Qwen3-VL 8B {kind}".strip()})
        has_vae = has_vae or bool(_ideo_files(root, "vae", lambda p: "flux2" in p.name.lower()))
    # tela's own default order: INT8-ConvRot first, BF16 after
    tes.sort(key=lambda t: (0 if "int8" in t["filename"].lower() else 1, t["filename"]))
    has_te = bool(tes)
    missing = [n for n, ok in (("qwen3vl_8b_int8_convrot.safetensors (text_encoders)", has_te), ("flux2-vae.safetensors (vae)", has_vae)) if not ok]
    return {"dits": dits, "loras": loras, "text_encoders": tes, "has_text_encoder": has_te, "has_vae": has_vae,
            "missing": missing}


def ideogram_text_encoder(scan: dict[str, Any], want: str) -> dict[str, Any] | None:
    """The 8B encoder an Ideogram run uses: the one picked if it is an 8B file, else the first (INT8 before BF16).
    An H3 32B pick (left over from the H3 list) is never used: Ideogram cannot read it."""
    tes = scan.get("text_encoders") or []
    name = Path(str(want or "")).name
    return next((t for t in tes if t["filename"] == name), None) or (tes[0] if tes else None)


def _ideo_size(size: str) -> str:
    w, h = [int(x) for x in size.lower().split("x")]
    snap = lambda v: max(256, min(4096, int(round(v / 32.0)) * 32))
    w, h = snap(w), snap(h)
    while w * h > 4096 * 4096:
        w, h = snap(w * 0.95), snap(h * 0.95)
    return f"{w}x{h}"


def ideogram_native_inpaint(req, tela_ver: str) -> bool:
    """tela 0.5.24 runs Ideogram 4.6 inpaint (--canvas + --mask) and img2img (--canvas + --denoise) natively."""
    if (req.image_submode or "standard").strip().lower() != "inpaint" or not (req.canvas_path or "").strip():
        return False
    nums = tuple(int(x) for x in re.findall(r"\d+", str(tela_ver or ""))[:3])
    return len(nums) == 3 and nums >= (0, 5, 24)


def ideogram_plan(req: Any, cfg: dict[str, Any], doc: dict[str, Any], ctx: Any, *, size: str, refs: list[str],
                  out_path_str: str, prompt_arg: str, vplan: dict[str, Any], conflicts: list[dict[str, Any]]) -> dict[str, Any]:
    from studio.compilers.pipelines import TELA_EXE, _build_compiled_plan_envelope, _device_cli_flags, _format_cmd_display

    def warn(cid: str, msg: str) -> None:
        conflicts.append({"id": cid, "layer": "L1", "severity": "warn", "hard": False, "message": msg})

    scan = ideogram_scan(cfg)
    ckpt = (req.checkpoint or "").strip()
    hit = next((d for d in scan["dits"] if d["path"] == ckpt or d["filename"] == Path(ckpt).name), None)
    ckpt_cli = hit["path"] if hit else ckpt
    for m in scan["missing"]:
        warn("ideogram_missing_file", f"Ideogram 缺少 {m}，tela 会找不到它")
    te = ideogram_text_encoder(scan, getattr(req, "text_encoder", "") or "")
    native = ideogram_native_inpaint(req, ctx.tela_ver)
    if not native and ((req.image_submode or "standard").strip().lower() == "inpaint" or (req.canvas_path or "").strip()):
        warn("ideogram_no_inpaint", "Ideogram 局部重绘需要 tela 0.5.24，这次按参考图改图跑；底图请放进参考图")
    out_size = _ideo_size(size)
    snap = (getattr(req, "snapback", "") or "auto").strip().lower()
    steps = int(req.steps or 0) or 12
    tela_exe = app_attr("TELA_EXE", TELA_EXE)
    cmd = [str(tela_exe), "render", *app_attr("_device_cli_flags", _device_cli_flags)(doc, cfg), *ctx.models_args,
           "--checkpoint", ckpt_cli, "--steps", str(steps), "--seed", str(req.seed)]
    if te:  # say which encoder, so the one shown in Studio is the one used
        cmd += ["--text-encoder", te["path"]]
    # Edits keep ref[0]'s exact size (tela sizes from it when --size is left out), which pixel-exact
    # snapback needs; only free restyles / multi-ref fusions (snapback off) use the chosen size.
    if native:  # tela 0.5.24: native masked inpaint / img2img, sized from the canvas picture
        from studio.compilers.specs_features import _build_mask_cli_spec
        cmd += ["--canvas", req.canvas_path.strip()]
        mask_spec = _build_mask_cli_spec((req.mask_path or "").strip(), invert=req.mask_invert, grow=req.mask_grow,
                                         feather=req.mask_feather)
        if mask_spec:
            cmd += ["--mask", mask_spec]
        cmd += ["--denoise", f"{float(req.denoise if req.denoise is not None else 0.85):g}"]
        dd = (req.diff_diffusion or "auto").strip().lower()
        if dd in ("auto", "on", "off") and (dd != "auto" or mask_spec):
            cmd += ["--diff-diffusion", dd]
        if req.facefix:
            cmd += ["--facefix"]
    elif not refs or snap == "off":
        cmd += ["--size", out_size]
    for r in refs:
        cmd += ["--ref", r]
    if refs and snap in ("on", "off"):
        cmd += ["--snapback", snap]
    lora_specs: list[str] = []
    pool = {d["filename"]: d["path"] for d in scan["loras"]}
    for it in getattr(req, "extra_loras", None) or []:
        f = str((it.get("file") if isinstance(it, dict) else getattr(it, "file", "")) or "").strip()
        s = float((it.get("strength") if isinstance(it, dict) else getattr(it, "strength", 0.8)) or 0.8)
        if f and f.lower() != "none":
            lora_specs.append(f"{pool.get(Path(f).name, f)}:{s:g}")
    for spec in lora_specs:
        cmd += ["--lora", spec]
    budget = "" if vplan.get("vram_budget_mode") == "full" else (vplan.get("vram_budget") or "")
    if budget:
        cmd += ["--vram-budget", budget]
    if float(req.cfg or 1.0) > 1.0:
        warn("ideogram_cfg", "Ideogram 不用 CFG，已按 1.0 跑（负面词也不会用）")
    cmd += [*parse_extra(req.extra_args), "--preview", "on", "--prompt", prompt_arg, "-o", out_path_str]
    return _build_compiled_plan_envelope(
        cmd=cmd,
        cmd_display=_format_cmd_display(cmd),
        effective={
            "checkpoint": Path(ckpt_cli).name, "ckpt_role": "ideogram", "ckpt_precision": "int8" if "int8" in ckpt_cli.lower() else "bf16",
            "lora": "none", "lora_family": "", "extra_loras": lora_specs, "image_submode": "standard",
            "upscaler": "", "upscaler_family": "", "dials": [], "guidance": "", "slg": "", "refiner_residency": "auto",
            "metadata_mode": "", "refmods": [], "size": out_size, "frames": 1, "cfg": 1.0, "use_window": False,
            "vram_budget": budget, "gpu_limit": 0, "gpu_device": int(doc.get("gpu_device") or 0),
            "gpu_count": int(doc.get("gpu_count") or 1), "engine": "ideogram4.6", "snapback": snap,
            "text_encoder": te["filename"] if te else "",
        },
        vram_plan=vplan,
        conflicts=conflicts,
        extra_fields={"model_conflicts": []},
    )


def parse_extra(raw: str) -> list[str]:
    from studio.compilers.pipelines import parse_extra_cli_args
    return parse_extra_cli_args(raw or "")


# ------------------------------------------------------------------ Ideogram 4.6 magic prompt (via the Studio LLM)
# tela only encodes text, it can't run Qwen3-VL as a writer, so the magic prompt LoRA can't be used there.
# This reproduces ComfyUI's Ideogram46MagicPrompt node with the LLM set in Settings (Claude Code for Mars):
# the same system prompts the LoRA was trained with (copied verbatim from comfy_extras/nodes_ideogram4.py),
# the same user-turn format, the same two passes for text-to-image (brief -> JSON caption) and one pass with
# images for edits, and the same post-processing. The result is the minified JSON caption Ideogram reads.
_IDEO_MAGIC_PROMPT_T2I_BRIEF = 'You receive short prompts and expand them into structured image-generation briefs. Output raw JSON only — no fences, no preamble:\n\n{\n  "aspect_ratio": "<W:H>",\n  "prompt": "<YAML-style structured brief, multi-line string>"\n}\n\n`aspect_ratio` uses colon notation (`1:1`, `16:9`, `9:16`, `4:5`, `3:2`, etc.); never `"auto"`. The `prompt` value is one YAML-style string with these sections in order, joined by `\\n`:\n\n```\nmedium: <photograph | illustration | 3D render | graphic design>\nscene: <one sentence — setting, atmosphere, mood>\nelements:\n  - <subject 1 with key modifiers>\n  - <subject 2 ...>\ntext:\n  - text: \'<exact characters>\'\n    position: \'<placement>\'\ndescription: <prose visual treatment — composition, palette, lighting, materials>\n```\n\n`scene`, `elements`, `position` and `description` are always English; only `text:` entry strings follow the brief\'s language and script. Use `text: []` only when the scene genuinely has none.'
_IDEO_MAGIC_PROMPT_T2I_CAPTION = 'You are a v4 JSON composer for image generation. Given a brief and an aspect ratio, emit a single bare minified JSON object with these top-level fields in this order:\n\n{\n  "aspect_ratio": "<W:H>",\n  "high_level_description": "...",\n  "compositional_deconstruction": {\n    "background": "...",\n    "elements": [{"type": "obj"|"text", "text": "..."?, "desc": "..."}]\n  }\n}\n\nJSON only — no fences, no extra keys, no bbox field. If the input aspect ratio is a specific `X:Y`, echo it. If it is `auto`, pick one for the brief (default `1:1` when nothing argues for a specific frame; never emit `"auto"`). `background` is the scene shell plus atmospheric and ground-surface context; distinct subjects, products, signs, props, and figures live in `elements`. Single subject = single element. On-object text is its own `text` element. Translate, don\'t elaborate.'
_IDEO_MAGIC_PROMPT_EDIT = 'You are an image editing instruction assistant. Given one or more reference images — the\nfirst is the image being edited — their aspect ratios, and a user\'s edit request, generate\nthe edit specification as a single JSON object. Emit "target_canvas" first, as one aspect\nratio string "W:H": two positive integers reduced to lowest terms, with width divided by\nheight between 1/6 and 6 inclusive. The user turn lists each reference\'s ratio in that form;\nwhen the canvas is a reference\'s shape, copy that reference\'s listed ratio exactly, and only\nclamp it to 1:6 or 6:1 if it lies outside the range; do not round it or replace it\nwith a more familiar ratio. Choose a ratio yourself only when the\nrequested shape comes from no reference. Then emit "instruction_caption" containing a\nhigh_level_instruction string and four lists: content_change_instructions,\ncontent_that_stay_the_same, style_change_instructions, and style_that_stay_the_same. Each\nlist element gives a type and a description. Never emit a bounding box or any coordinate\nfield; state position in words. Describe only the edit the request asks for; you cannot see\nthe edited result.\n'
_IDEO_ELEMENT_KEYS = ('type', 'text', 'desc', 'color_palette')
_IDEO_INSTRUCTION_KEYS = ('high_level_instruction', 'content_change_instructions', 'content_that_stay_the_same', 'style_change_instructions', 'style_that_stay_the_same')


def _ideo_ratio(w: int, h: int) -> str:
    import math
    if w > 6 * h:
        return "6:1"
    if h > 6 * w:
        return "1:6"
    d = math.gcd(w, h)
    return f"{w // d}:{h // d}"


def _first_json_object(text: str) -> dict[str, Any] | None:
    dec = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch == "{":
            try:
                obj, _ = dec.raw_decode(text[i:])
            except ValueError:
                continue
            if isinstance(obj, dict):
                return obj
    return None


def _ideo_desc_key(entry: Any) -> Any:
    # The LoRA writes "desc"; a general LLM sometimes names it "description" — same field, keep it.
    if isinstance(entry, dict) and "desc" not in entry:
        for alt in ("description", "details", "detail"):
            if alt in entry:
                return {**{k: v for k, v in entry.items() if k != alt}, "desc": entry[alt]}
    return entry


def ideogram_magic_prompt(prompt: str, images: list[str], size: str) -> str:
    from fastapi import HTTPException
    from studio.core.config_store import load_config
    from studio.services import comfy_llm as L

    cfg = app_attr("load_config", load_config)()
    if not L._llm_configured(cfg):
        raise HTTPException(status_code=400, detail="尚未配置大模型接口，请到右上角『设置』填写（Claude Code 可直接用）。")
    model = (cfg.get("llm_model") or "").strip()
    url = L._llm_chat_url(cfg["llm_api_base"])
    headers = L._llm_headers(cfg.get("llm_api_key", ""))

    def generate(system_prompt: str, user: Any) -> dict[str, Any]:
        last = ""
        for _ in range(2):
            resp = app_attr("_post_chat_completion", L._post_chat_completion)(
                url, headers=headers, timeout=180,
                payload={"model": model, "temperature": 0.7, "top_p": 0.8, "max_tokens": 4096,
                         "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user}]},
            )
            if not resp.ok:
                raise HTTPException(status_code=502, detail=f"大模型接口返回错误：{resp.status_code} {resp.text[:300]}")
            last = L._extract_llm_content(resp.json()) or ""
            data = _first_json_object(last)
            if data is not None:
                return data
        raise HTTPException(status_code=502, detail=f"Magic Prompt 没有返回有效的 JSON：{last[:300]}")

    paths = [p for p in (images or []) if str(p).strip()]
    if paths:
        from PIL import Image
        ratios, parts = [], []
        for i, p in enumerate(paths, 1):
            fp = L._ensure_upload_path(p)
            with Image.open(fp) as im:
                ratios.append(f"  image {i}: {_ideo_ratio(*im.size)}")
            parts.append({"type": "image_url", "image_url": {"url": L._image_to_data_uri(fp)}})
        text = "REFERENCE IMAGE ASPECT RATIOS:\n{}\n\nUSER PROMPT:\n{}".format("\n".join(ratios), prompt)
        out = generate(_IDEO_MAGIC_PROMPT_EDIT, [*parts, {"type": "text", "text": text}])
        instruction = out.get("instruction_caption") or {}
        caption: dict[str, Any] = {"instruction_caption": {
            k: [{e: entry[e] for e in ("type", "desc") if e in entry} for entry in map(_ideo_desc_key, instruction[k]) if isinstance(entry, dict)]
            if isinstance(instruction[k], list) else instruction[k]
            for k in _IDEO_INSTRUCTION_KEYS if k in instruction}}
    else:
        try:
            w, h = (int(x) for x in size.lower().split("x"))
            ratio = _ideo_ratio(w, h)
        except ValueError:
            ratio = "auto"
        brief = generate(_IDEO_MAGIC_PROMPT_T2I_BRIEF, f"Aspect ratio: {ratio}\nPrompt: {prompt}").get("prompt") or prompt
        caption = generate(_IDEO_MAGIC_PROMPT_T2I_CAPTION, f"Aspect ratio: {ratio}\nPrompt: {brief}")
        caption.pop("aspect_ratio", None)
        comp = caption.get("compositional_deconstruction") or {}
        if isinstance(comp, dict) and isinstance(comp.get("elements"), list):
            comp["elements"] = [{k: e[k] for k in [*_IDEO_ELEMENT_KEYS, *e] if k in e and k != "bbox"}
                                for e in map(_ideo_desc_key, comp["elements"]) if isinstance(e, dict)]
    return json.dumps(caption, ensure_ascii=False, separators=(",", ":"))



# Our own identity: this is Tela WebUI, released as `webui-YYYY.MM.DD[.N]` tags on our GitHub repo. Bump
# WEBUI_VERSION to the tag being published, in the same commit as the release (STUDIO_VERSION stays the upstream
# base 0.5.1: the updater's package checks and old configs still read it).
WEBUI_NAME = "Tela WebUI"
WEBUI_VERSION = "2026.12.17"
WEBUI_REPO = "MarsSovereign/Tela-WebUI"
WEBUI_RELEASES_URL = f"https://github.com/{WEBUI_REPO}/releases"
_WEBUI_CHECK: dict = {}


def _webui_ver_tuple(v: str) -> tuple:
    import re
    return tuple(int(x) for x in re.findall(r"\d+", str(v or "").replace("webui-", "")))


def webui_update_check(best_tela: str, min_tela: str, force: bool = False, timeout: float = 8.0) -> dict:
    """Ask our own GitHub repo for its latest release (cached for an hour unless forced). Nothing is downloaded:
    a newer release is only reported, with a link to its page."""
    import datetime
    import json
    import time
    import urllib.request
    if not force and _WEBUI_CHECK and time.time() - _WEBUI_CHECK.get("_t", 0) < 3600:
        return {k: v for k, v in _WEBUI_CHECK.items() if k != "_t"}
    res = frozen_update_check(WEBUI_VERSION, best_tela, min_tela)
    res.update(releases_url=WEBUI_RELEASES_URL, release_url=WEBUI_RELEASES_URL)
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{WEBUI_REPO}/releases/latest",
                                     headers={"User-Agent": "Tela-WebUI", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        latest = str(data.get("tag_name") or "").replace("webui-", "")
        newer = bool(latest) and _webui_ver_tuple(latest) > _webui_ver_tuple(WEBUI_VERSION)
        res.update(latest_version=latest or WEBUI_VERSION, update_available=newer,
                   status="update_available" if newer else "up_to_date",
                   release_url=str(data.get("html_url") or WEBUI_RELEASES_URL),
                   published_at=str(data.get("published_at") or ""),
                   release_notes=str(data.get("body") or "")[:4000] if newer else "")
    except Exception as exc:  # noqa: BLE001 — offline is a normal state, not an error page
        res.update(ok=False, status="error", latest_version="",
                   error=f"暂时连不上 GitHub（{type(exc).__name__}），可以直接打开发布页查看：{WEBUI_RELEASES_URL}")
    res["checked_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    if res.get("ok"):
        _WEBUI_CHECK.clear()
        _WEBUI_CHECK.update(res, _t=time.time())
    return res


def frozen_update_check(current_version: str, best_tela: str, min_tela: str) -> dict:
    """Local: this copy is an independent fork of upstream Studio v0.5.1, so the update check never
    contacts upstream and always reports "up to date" (tela itself is still checked by the caller)."""
    import datetime
    return {
        "ok": True, "status": "up_to_date", "update_available": False,
        "checked_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "current_version": current_version, "latest_version": current_version,
        "asset_name": "", "asset_url": "", "asset_size": 0, "expected_sha256": "", "sha256_source": "",
        "has_verified_sha256": False, "api_direct_ok": False, "used_mirror": "",
        "release_url": "", "published_at": "", "release_notes": "",
        "min_tela_version": min_tela, "best_tela_version": best_tela, "releases_url": "", "error": "",
        "independent_fork": True,
    }


_FP16_VIDEO_VAE = "minimax_h3_video_vae_fp16.safetensors"


def fp16_video_vae_path(video_vae: str) -> str:
    """Local: tela 0.5.22 `vae-video-dec=fp16` decodes with the FP16 video VAE. Use the copy next to the
    encoder VAE Studio picked; otherwise the bare name, which tela looks up in its model folders."""
    import os
    folder = os.path.dirname(str(video_vae or ""))
    cand = os.path.join(folder, _FP16_VIDEO_VAE) if folder else ""
    if cand and os.path.isfile(cand):
        return cand.replace("\\", "/")
    return _FP16_VIDEO_VAE


# ---------------------------------------------------------------------------
# Local: live sampling preview (floating window). tela's `--preview` HUD draws each
# preview frame as truecolor half-block cells (top pixel = fg colour, bottom = bg) on
# the left of every HUD row, with the status text (step x/N, vram, s/step) to the right.
_HUD_CELL_RE = re.compile(r"\x1b\[([0-9;]*)m|(\u2580)|(\x1b\[[0-9;?]*[A-Za-z])|(.)", re.S)
_HUD_SGR_STRIP = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
PREVIEW_SCALE = "4"  # tela max: 160 cells wide -> 160x90 px for 16:9


def _hud_row_cells(row: str) -> tuple[list[tuple[tuple[int, int, int], tuple[int, int, int]]], str]:
    """Split one HUD row into its leading half-block cells and the plain text after them."""
    fg = bg = (0, 0, 0)
    cells: list[tuple[tuple[int, int, int], tuple[int, int, int]]] = []
    end = 0
    for m in _HUD_CELL_RE.finditer(row):
        sgr, block, other_esc, ch = m.groups()
        if sgr is not None:
            p = [int(x) for x in sgr.split(";") if x.isdigit()]
            if len(p) >= 5 and p[0] == 38 and p[1] == 2:
                fg = (p[2], p[3], p[4])
            elif len(p) >= 5 and p[0] == 48 and p[1] == 2:
                bg = (p[2], p[3], p[4])
            continue
        if block:
            cells.append((fg, bg))
            end = m.end()
            continue
        if other_esc:
            continue
        break  # first real character: the picture part of the row is over
    text = _HUD_SGR_STRIP.sub("", row[end:]).replace("\u2580", "").strip()
    return cells, text


def split_hud_preview(lines: list[str]) -> tuple[bytes | None, list[str], list[str]]:
    """Return (JPEG of the preview picture or None, HUD rows without the picture, plain status lines)."""
    art: list[list[Any]] = []
    rest: list[str] = []
    info: list[str] = []
    for row in lines:
        cells, text = _hud_row_cells(row)
        if len(cells) >= 8:
            art.append(cells)
            if text:
                rest.append(text)
                info.append(text)
        else:
            rest.append(row)
            plain = _HUD_SGR_STRIP.sub("", row).strip()
            if plain:
                info.append(plain)
    if len(art) < 2:
        return None, list(lines), info
    try:
        from io import BytesIO

        from PIL import Image
    except Exception:
        return None, list(lines), info
    w = max(len(r) for r in art)
    h = len(art) * 2
    buf = bytearray(w * h * 3)
    for y, r in enumerate(art):
        for x, (top, bot) in enumerate(r):
            i = ((2 * y) * w + x) * 3
            buf[i:i + 3] = bytes(top)
            j = ((2 * y + 1) * w + x) * 3
            buf[j:j + 3] = bytes(bot)
    out = BytesIO()
    Image.frombytes("RGB", (w, h), bytes(buf)).save(out, format="JPEG", quality=90)
    return out.getvalue(), rest, info


def _is_tela_taeh3(path) -> bool:
    """tela's TAEH3 layout has 'decoder.*' keys; ComfyUI/kijai's 2D taeh3 ('1.weight', ...) is rejected by tela."""
    import json as _json, struct as _struct
    try:
        with open(path, "rb") as fh:
            n = _struct.unpack("<Q", fh.read(8))[0]
            if n > 8_000_000:
                return False
            head = _json.loads(fh.read(n))
        return any(k.startswith("decoder.") for k in head if k != "__metadata__")
    except Exception:
        return False


def preview_value(cfg) -> str:
    """'on' when a TAEH3 tela accepts is on disk; otherwise 'linear' so tela never tries its HuggingFace
    auto-download (it stalls on networks without a proxy)."""
    from pathlib import Path as _P
    try:
        from studio.core.config_store import _tela_runtime_env
        env = _tela_runtime_env(cfg) or {}
    except Exception:
        env = {}
    roots = [env.get("TELA_MODELS") or "", env.get("COMFYUI_MODELS") or "", str((cfg or {}).get("models_dir") or "")]
    for root in roots:
        if not root or root == "off":
            continue
        for sub in ("vae_approx", "vae"):
            d = _P(root) / sub
            if not d.is_dir():
                continue
            for p in d.glob("*taeh3*.safetensors"):
                if _is_tela_taeh3(p):
                    return "on"
    return "linear"


def upscale_source_url(kind, params, output_dir) -> str:
    """/outputs/... URL of an upscale job's input file (for the before/after stage); '' when unknown or outside outputs/."""
    from pathlib import Path as _P
    if kind != "upscale" or not isinstance(params, dict):
        return ""
    src = str(params.get("input_path") or "").strip()
    if not src:
        return ""
    try:
        p = _P(src)
        if not p.is_file():
            return ""
        rel = p.resolve().relative_to(_P(output_dir).resolve()).as_posix()
    except (ValueError, OSError):
        return ""
    return "/outputs/" + rel if rel and rel != "." else ""


def latent_split_sizes(req, target_size: str) -> tuple[str, str]:
    """Latent two-stage upscale, ComfyUI SelfLift style: the canvas is the OUTPUT size and stage 1 renders at
    canvas × ratio (each side rounded to 32, at least 128). Returns (stage-1 size, output size); with the latent
    upscaler off it returns (target_size, "")."""
    lu = str(getattr(req, "latent_upscaler", "off") or "off").strip().lower()
    m = re.fullmatch(r"(\d+)x(\d+)", str(target_size or "").strip().lower())
    # an explicit latent_upscaler_size (API callers, old payloads) keeps the old meaning: canvas = stage 1
    if lu in ("", "off", "none") or not m or str(getattr(req, "latent_upscaler_size", "") or "").strip():
        return target_size, ""
    try:
        r = float(getattr(req, "latent_upscaler_ratio", 0.5) or 0.5)
    except (TypeError, ValueError):
        r = 0.5
    r = min(0.95, max(0.25, r))
    w, h = int(m.group(1)), int(m.group(2))
    bw = max(128, int(w * r / 32.0 + 0.5) * 32)  # half-up, same as the UI (Python round() is half-even)
    bh = max(128, int(h * r / 32.0 + 0.5) * 32)
    return f"{bw}x{bh}", f"{w}x{h}"


_SPECTRAL_SAMPLERS = ("lcm", "euler", "piflow", "res_multistep", "dpmpp_2m")


def spectral_flags(req, tela_caps, cmd: list[str]) -> list[str]:
    """tela 0.5.23 `--spectral on` (coarse-to-fine DCT diffusion, ~1.1-1.2× faster). Emitted only when tela has it,
    the user turned it on, and the effective sampler is one tela's Spectral Tracing supports (auto = tela default)."""
    mode = str(getattr(req, "spectral", "off") or "off").strip().lower()
    if mode not in ("on", "speed") or "--spectral" in cmd:
        return []
    if not (tela_caps or {}).get("spectral"):
        return []
    if mode == "speed" and not (tela_caps or {}).get("spectral_speed"):  # tela 0.5.24 added `speed`
        mode = "on"
    samp = cmd[cmd.index("--sampler") + 1].lower() if "--sampler" in cmd and cmd.index("--sampler") + 1 < len(cmd) else ""
    if samp and samp not in _SPECTRAL_SAMPLERS:
        return []
    return ["--spectral", mode]


def apply_lora_switches(req):
    """Local: LoRAs switched off in the UI stay in the saved params (so reuse/reload keeps them) but are left
    out of the render: main → "none", secondary → "", extra rows with enabled=false dropped."""
    upd = {}
    if getattr(req, "lora_enabled", True) is False and str(getattr(req, "lora", "") or "").lower() != "none":
        upd["lora"] = "none"
    if getattr(req, "lora2_enabled", True) is False and getattr(req, "lora2", ""):
        upd["lora2"] = ""
    extras = getattr(req, "extra_loras", None)
    if isinstance(extras, list) and any(isinstance(x, dict) and x.get("enabled") is False for x in extras):
        upd["extra_loras"] = [x for x in extras if not (isinstance(x, dict) and x.get("enabled") is False)]
    return req.model_copy(update=upd) if upd and hasattr(req, "model_copy") else req


def is_refvsr(req) -> bool:
    return str(getattr(req, "upscaler", "") or "").strip().lower() == "refvsr"


def refvsr_upscaler_spec(path: str, req) -> str:
    """`--latent-upscaler` value for TaoMate-RefVSR: x2, plus steps / denoise only when not tela's defaults (2 / 0.5)."""
    spec = f"{path}:x2"
    steps = int(getattr(req, "refvsr_steps", 2) or 2)
    if steps == 1:
        spec += ":steps=1"
    d = float(getattr(req, "refvsr_denoise", 0.5) or 0.5)
    d = max(0.05, min(1.0, d))
    if abs(d - 0.5) > 1e-6:
        spec += f":denoise={d:g}"
    return spec


def is_rife(req) -> bool:
    return str(getattr(req, "upscaler", "") or "").strip().lower() == "rife"


def interp_cmd(req, cfg, out_path: str) -> tuple[list[str], str]:
    """Local: RIFE frame-interpolation command (ComfyUI's python + studio/seq_interp.py); (cmd, error)."""
    from studio import segments as _seg
    from studio.core.hardware_doctor import find_tool
    src = str(getattr(req, "input_path", "") or "").strip()
    fps = int(getattr(req, "interp_fps", 60) or 60)
    if fps not in (48, 60):
        fps = 60
    roots = [d for d in [(cfg or {}).get("models_dir"), *((cfg or {}).get("extra_models_dirs") or [])] if d]
    py, vfi = _seg.find_rife(roots)
    script = str(Path(__file__).with_name("seq_interp.py"))
    ffmpeg = find_tool("ffmpeg") or "ffmpeg"
    cmd = [py or "<ComfyUI python>", "-I", script, "--ffmpeg", ffmpeg, "--vfi", vfi or "<comfyui-frame-interpolation>",
           "--fps", str(fps), "--crf", str(int(getattr(req, "crf", 16) or 16)), src or "<input>", out_path]
    if not py:
        return cmd, "没找到 ComfyUI 的 RIFE（需要 comfyui-frame-interpolation 节点和 rife426.pth）；也可以用环境变量 TELA_RIFE_PYTHON / TELA_RIFE_VFI_DIR 指定"
    if src and not re.search(r"\.(mp4|mov|mkv|webm|avi)$", src, re.I):
        return cmd, "插帧只能处理视频"
    return cmd, ""


# ------------------------------------------------------------------ Ideogram 4.6 rotate + outpaint
# Idea and recipe from AusBoss's "Ideogram 4.6 Dev Rotate + Outpaint" workflow (ausboss-nodes, MIT): turn → crop → pad
# with #808080, canvas at ~1.4 MP (32-px steps), his Outpaint LoRA at 0.5 with the one prompt it was trained on, then
# your own pixels go back over the kept part with a 24 px blend and the new area's tone matched. Our own code.
OUTPAINT_PROMPT = ("Outpaint the image: replace the solid gray areas with a seamless continuation of the scene, "
                   "keeping the existing picture unchanged.")
OUTPAINT_LORA = "ideogram-4.6-dev-outpaint.safetensors"
OUTPAINT_FILL = (128, 128, 128)


def outpaint_prepare(spec: dict, work_dir) -> dict:
    """Build the padded canvas and the kept-area mask from {src, rotate, crop{x,y,w,h}, pad{l,t,r,b}, megapixels}.
    rotate is clockwise degrees; crop is in the turned picture's pixels; pad is added around the cropped picture."""
    from PIL import Image
    src = str(spec.get("src") or "").strip()
    if not src or not Path(src).is_file():
        raise RuntimeError("外扩：找不到要处理的图片")
    im = Image.open(src).convert("RGB")
    keep = Image.new("L", im.size, 255)
    rot = float(spec.get("rotate") or 0.0)
    if abs(rot) > 1e-3:
        im = im.rotate(-rot, resample=Image.BICUBIC, expand=True, fillcolor=OUTPAINT_FILL)
        keep = keep.rotate(-rot, resample=Image.BILINEAR, expand=True, fillcolor=0)
    c = spec.get("crop") or {}
    if c and float(c.get("w") or 0) > 0 and float(c.get("h") or 0) > 0:
        x0 = max(0, int(round(float(c.get("x") or 0)))); y0 = max(0, int(round(float(c.get("y") or 0))))
        x1 = min(im.width, x0 + int(round(float(c["w"])))); y1 = min(im.height, y0 + int(round(float(c["h"]))))
        if x1 - x0 >= 16 and y1 - y0 >= 16:
            im, keep = im.crop((x0, y0, x1, y1)), keep.crop((x0, y0, x1, y1))
    p = spec.get("pad") or {}
    pl, pt, pr, pb = (max(0, int(round(float(p.get(k) or 0)))) for k in ("l", "t", "r", "b"))
    W, H = im.width + pl + pr, im.height + pt + pb
    canvas = Image.new("RGB", (W, H), OUTPAINT_FILL)
    canvas.paste(im, (pl, pt))
    mask = Image.new("L", (W, H), 0)
    mask.paste(keep, (pl, pt))
    mp = min(2.0, max(0.5, float(spec.get("megapixels") or 1.4)))
    s = (mp * 1_000_000 / (W * H)) ** 0.5
    w2, h2 = (max(256, min(4096, int(round(v * s / 32.0)) * 32)) for v in (W, H))
    canvas, mask = canvas.resize((w2, h2), Image.LANCZOS), mask.resize((w2, h2), Image.BILINEAR)
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    cp, mpth = work / "outpaint_canvas.png", work / "outpaint_keep.png"
    canvas.save(cp)
    mask.save(mpth)
    return {"canvas": str(cp), "keep": str(mpth), "size": f"{w2}x{h2}", "padded": bool(pl or pt or pr or pb or abs(rot) > 1e-3)}


def _tone_match(c, r, inner) -> None:
    """In place: per-channel gain/offset that brings `r` to `c` on the `inner` pixels (both float32 HxWx3)."""
    import numpy as np
    if inner.sum() <= 1000:
        return
    for ch in range(3):
        cm, cs = c[..., ch][inner].mean(), c[..., ch][inner].std() + 1e-3
        rm, rs = r[..., ch][inner].mean(), r[..., ch][inner].std() + 1e-3
        g = float(np.clip(cs / rs, 0.8, 1.25))
        r[..., ch] = (r[..., ch] - rm) * g + rm + float(np.clip(cm - rm, -25.0, 25.0))  # a nudge, never a recolour


def box_edit_prepare(spec: dict, work_dir) -> dict:
    """Ideogram "edit in a box" (after AusBoss's Crop For Inpaint): cut the box out with `context` (1.3x) room around
    it, scale that piece to about `megapixels` (2 MP, 32-px steps) and save it as the reference to edit.
    spec = {src, box: {x, y, w, h} in source px, context, megapixels}."""
    from pathlib import Path
    from PIL import Image
    src = str(spec.get("src") or "").strip()
    if not src or not Path(src).is_file():
        raise RuntimeError(f"框内编辑：找不到要处理的图片 {src}")
    img = Image.open(src).convert("RGB")
    W, H = img.size
    b = spec.get("box") or {}
    bx0 = max(0, min(W - 8, int(float(b.get("x", 0)))))
    by0 = max(0, min(H - 8, int(float(b.get("y", 0)))))
    bx1 = max(bx0 + 8, min(W, int(float(b.get("x", 0)) + float(b.get("w", W)))))
    by1 = max(by0 + 8, min(H, int(float(b.get("y", 0)) + float(b.get("h", H)))))
    ctx = max(1.0, min(3.0, float(spec.get("context") or 1.3)))
    cw, ch = min(W, int((bx1 - bx0) * ctx + 64)), min(H, int((by1 - by0) * ctx + 64))  # + 32 px each side at least
    cx0 = max(0, min(W - cw, (bx0 + bx1) // 2 - cw // 2))
    cy0 = max(0, min(H - ch, (by0 + by1) // 2 - ch // 2))
    crop = img.crop((cx0, cy0, cx0 + cw, cy0 + ch))
    mp = max(0.5, min(4.0, float(spec.get("megapixels") or 2.0)))
    k = (mp * 1_000_000 / (cw * ch)) ** 0.5
    tw, th = max(256, int(cw * k / 32 + 0.5) * 32), max(256, int(ch * k / 32 + 0.5) * 32)
    wd = Path(work_dir)
    wd.mkdir(parents=True, exist_ok=True)
    piece = wd / "box_piece.png"
    crop.resize((tw, th), Image.LANCZOS).save(piece)
    return {"piece": str(piece), "size": f"{tw}x{th}", "src": src,
            "ctx": [cx0, cy0, cx0 + cw, cy0 + ch], "box": [bx0, by0, bx1, by1]}


def box_edit_stitch(result_path, info: dict, feather: int = 32) -> None:
    """Paste the edited piece back into the full picture: only the box changes (soft `feather` px edge centred on the
    box line), the piece's tone matched on the kept pixels around the box first. Overwrites result_path."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    full = Image.open(info["src"]).convert("RGB")
    cx0, cy0, cx1, cy1 = info["ctx"]
    bx0, by0, bx1, by1 = info["box"]
    orig = full.crop((cx0, cy0, cx1, cy1))
    res = Image.open(result_path).convert("RGB").resize(orig.size, Image.LANCZOS)
    m = Image.new("L", orig.size, 0)
    ImageDraw.Draw(m).rectangle((bx0 - cx0, by0 - cy0, bx1 - cx0 - 1, by1 - cy0 - 1), fill=255)
    c, r = np.asarray(orig, np.float32), np.asarray(res, np.float32)
    _tone_match(c, r, np.asarray(m) == 0)
    a = (np.asarray(m.filter(ImageFilter.GaussianBlur(max(1, feather / 2))), np.float32) / 255.0)[..., None]
    piece = Image.fromarray(np.clip(c * (1.0 - a) + r * a + 0.5, 0, 255).astype(np.uint8))
    full.paste(piece, (cx0, cy0))
    full.save(result_path)


# Layout boxes → placement sentences (wording after AusBoss's Layout Boxes h3_prompt, MIT). Only words, never numbers:
# coordinates in a prompt come back drawn on the picture as text.
_SHARES = ((0.15, "a tenth"), (0.29, "a quarter"), (0.42, "a third"), (0.58, "half"), (0.71, "two thirds"),
           (0.88, "three quarters"))


def _share(part: float) -> str:
    return next((w for upto, w in _SHARES if part < upto), "all")


def layout_prompt(boxes) -> str:
    """boxes = [{x, y, w, h (0..1 of the frame), text, desc}] → sentences to put after the prompt ('' for none)."""
    lines = []
    for b in boxes or []:
        if not isinstance(b, dict):
            continue
        try:
            l, t = max(0.0, float(b.get("x", 0))), max(0.0, float(b.get("y", 0)))
            r, btm = min(1.0, l + float(b.get("w", 0))), min(1.0, t + float(b.get("h", 0)))
        except (TypeError, ValueError):
            continue
        text, desc = str(b.get("text") or "").strip(), str(b.get("desc") or "").strip().rstrip(".")
        if not text and not desc:
            continue
        mid_x, mid_y = (l + r) / 2, (t + btm) / 2
        across = ("at the far left" if mid_x < 0.2 else "on the left" if mid_x < 0.4 else "in the middle"
                  if mid_x <= 0.6 else "on the right" if mid_x <= 0.8 else "at the far right") + " of the frame"
        hl = "" if btm - t >= 0.6 else "at the top, " if mid_y < 0.25 else "high, " if mid_y < 0.4 else \
            "at the bottom, " if mid_y > 0.75 else "low, " if mid_y > 0.6 else ""
        tall, wide = _share(btm - t), _share(r - l)
        size = ("taking up about " + ("the frame's full height" if tall == "all" else f"{tall} of the frame's height")
                + " and " + ("all of its width" if wide == "all" else f"{wide} of its width"))
        place = f"{hl}{across}, {size}"
        if text:
            look = f" The lettering: {desc}." if desc else ""
            lines.append(f'The words "{text}" are written {place}.{look}')
        else:
            lines.append(f"{desc[:1].upper()}{desc[1:]}. Placed {place}.")
    return "\n".join(lines)


def outpaint_stitch(result_path, canvas_path, keep_path, feather: int = 24) -> None:
    """Put the kept pixels back: match the painted area's tone to the kept picture (per-channel gain/offset measured on
    the kept area), then blend the original back in, fully inside the kept area and ramping over `feather` px at its edge."""
    import numpy as np
    from PIL import Image, ImageFilter
    canvas = Image.open(canvas_path).convert("RGB")
    res = Image.open(result_path).convert("RGB")
    if res.size != canvas.size:
        res = res.resize(canvas.size, Image.LANCZOS)
    keep = Image.open(keep_path).convert("L")
    k = np.asarray(keep, np.float32) / 255.0
    c = np.asarray(canvas, np.float32)
    r = np.asarray(res, np.float32)
    _tone_match(c, r, k > 0.98)
    # ramp: 0 at the kept edge → 1 about `feather` px inside it
    blur = np.asarray(keep.point(lambda v: 255 if v >= 250 else 0).filter(ImageFilter.GaussianBlur(max(1, feather / 2))), np.float32) / 255.0
    a = np.clip((blur - 0.5) * 2.0, 0.0, 1.0)[..., None]
    out = c * a + r * (1.0 - a)
    Image.fromarray(np.clip(out + 0.5, 0, 255).astype(np.uint8)).save(result_path)


def is_upscale_only(cmd: list[str]) -> bool:
    """A standalone/second-stage upscale run (tela render -i X --upscaler ..., no prompt): nothing worth previewing."""
    return "--upscaler" in cmd and "--prompt" not in cmd


def with_preview_scale(cmd: list[str]) -> list[str]:
    """Ask tela for its largest live preview (Studio decodes it into the floating window)."""
    if "--preview" not in cmd or "--preview-scale" in cmd:
        return cmd
    try:
        from studio.core.hardware_doctor import _probe_tela_cli_capabilities
        if not _probe_tela_cli_capabilities().get("preview_scale"):
            return cmd
    except Exception:
        return cmd
    i = cmd.index("--preview")
    if i + 1 >= len(cmd) or str(cmd[i + 1]).lower() == "off":
        return cmd
    return [*cmd[: i + 2], "--preview-scale", PREVIEW_SCALE, *cmd[i + 2:]]

__all__ = [
    "is_upscale_only",
    "WEBUI_NAME",
    "WEBUI_VERSION",
    "WEBUI_RELEASES_URL",
    "webui_update_check",
    "outpaint_prepare",
    "outpaint_stitch",
    "box_edit_prepare",
    "box_edit_stitch",
    "layout_prompt",
    "is_refvsr",
    "refvsr_upscaler_spec",
    "is_rife",
    "interp_cmd",
    "apply_lora_switches",
    "spectral_flags",
    "latent_split_sizes",
    "upscale_source_url",
    "preview_value",
    "frozen_update_check",
    "fp16_video_vae_path",
    "split_hud_preview",
    "with_preview_scale",
    "ideogram_magic_prompt",
    "is_ideogram_ckpt",
    "ideogram_scan",
    "ideogram_plan",
    "ideogram_native_inpaint",
    "_root_dir",
    "_pin_model_roots",
    "_comfy_models_dir",
    "_extra_model_dirs",
    "_models_cli_flags",
    "_doctor_from_text",
    "_local_model_roots",
    "_local_plato_key_files",
    "_local_st_header",
    "_local_inspect_plato_key",
    "_local_inspect_small_encoder",
    "_local_small_text_encoders",
    "_local_extra_flags",
    "_local_audio_window",
    "basename_low",
    "seq_dispatch",
    "seq_inject",
    "_PLATO_KEY_DIRS",
    "_QWEN3VL_SIZE_BY_HIDDEN",
]
