"""Local: Director-style mixed multi-segment video with tail continuation.

One queue task runs every segment in order. Each segment is an ordinary Studio
video render (``_worker_gen_video``) with per-segment overrides; a continued
segment gets the previous segment's tail as ``--canvas`` + ``--mask`` (frames
locked) and the tail audio locked through ``--audio forced:0s-<ms>`` (tela #233),
then the locked prefix is trimmed and all bodies are concatenated.

Verified on tela 0.5.20 (2026-12-13): locked frames ~45 dB, overlap audio corr 1.00.
Continuation + ``--latent-upscaler`` loses the mask in stage 2 (sfumato-ai/tela#349),
so continued segments render directly at the final size until that is fixed.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import time
import subprocess
from pathlib import Path
from typing import Any, Callable

FPS = 24
CTX_CHOICES = (5, 22, 39, 56)
SEQ_SUBDIR = "seq_projects"  # under outputs/, outside videos/ so the gallery only shows final joins
MAX_TAKES = 20  # kept versions per segment (oldest non-active ones are deleted beyond this)
SEQ_TMP = "_seqtmp"  # transient render location under videos/ (moved out right after each segment)


# ----------------------------------------------------------------------------- helpers

def snap_ctx(n: Any) -> int:
    try:
        v = int(n)
    except (TypeError, ValueError):
        v = 22
    if v <= 5:
        return 5
    k = max(0, round((v - 5) / 17))
    return 17 * k + 5


def safe_id(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "") if ch.isalnum() or ch in "-_")
    return s[:48] or "default"


def _run(cmd: list[str]) -> None:
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        tail = (p.stderr or p.stdout or "").strip().splitlines()[-3:]
        raise RuntimeError("ffmpeg 失败：" + " | ".join(tail))


def probe(ffprobe: str, path: Path) -> dict[str, Any]:
    p = subprocess.run(
        [ffprobe, "-v", "error", "-count_frames", "-show_entries",
         "stream=codec_type,width,height,nb_read_frames:format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    info: dict[str, Any] = {"frames": 0, "width": 0, "height": 0, "has_audio": False, "duration": 0.0}
    try:
        d = json.loads(p.stdout or "{}")
    except json.JSONDecodeError:
        return info
    for st in d.get("streams", []):
        if st.get("codec_type") == "video" and not info["frames"]:
            info["frames"] = int(st.get("nb_read_frames") or 0)
            info["width"] = int(st.get("width") or 0)
            info["height"] = int(st.get("height") or 0)
        elif st.get("codec_type") == "audio":
            info["has_audio"] = True
    try:
        info["duration"] = float((d.get("format") or {}).get("duration") or 0.0)
    except (TypeError, ValueError):
        pass
    return info


def fingerprint(obj: Any) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, ensure_ascii=True, default=str).encode()).hexdigest()


def _file_stamp(p: str) -> str:
    if not str(p or "").strip():
        return ""  # Path("") is the current directory — its mtime changes all the time
    try:
        st = Path(p).stat()
        return f"{st.st_size}:{int(st.st_mtime)}"
    except OSError:
        return "missing"


# ----------------------------------------------------------------------------- media prep

def trim_media(ffmpeg: str, src: str, start: float | None, end: float | None, kind: str, cache_dir: Path) -> str:
    """Cut [start, end) of a video/audio ref into the project cache. Returns the original path when untrimmed."""
    s = float(start or 0.0)
    e = float(end) if end not in (None, "") else None
    if s <= 0.0 and e is None:
        return src
    key = fingerprint([src, _file_stamp(src), round(s, 3), None if e is None else round(e, 3), kind])[:16]
    ext = ".wav" if kind == "audio" else ".mp4"
    out = cache_dir / f"trim_{key}{ext}"
    if out.is_file():
        return str(out)
    cache_dir.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-v", "error", "-y", "-ss", f"{s:.3f}"]
    if e is not None:
        cmd += ["-t", f"{max(0.05, e - s):.3f}"]
    cmd += ["-i", src]
    if kind == "audio":
        cmd += ["-vn", "-ac", "2", "-ar", "32000", str(out)]
    else:
        cmd += ["-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", str(out)]
    _run(cmd)
    return str(out)


def build_canvas(
    ffmpeg: str, ffprobe: str, prev: Path, ctx: int, total: int, out: Path,
    *, redraw: float = 0.0, audio: str = "generate", drive: str = "", drive_start: float = 0.0,
) -> tuple[Path, Path]:
    """Canvas = last ``ctx`` frames of ``prev`` + clone of its last frame up to ``total``.

    Mask: black (keep) for ``ctx`` frames, white after; ``redraw`` > 0 makes the kept part gray
    (partial re-denoise). Canvas audio: prev tail (ctx/24 s), then the drive audio when
    ``audio == 'lock'``, padded with silence to ``total`` frames.
    """
    info = probe(ffprobe, prev)
    pf = int(info["frames"])
    if pf < ctx:
        raise RuntimeError(f"上一段只有 {pf} 帧，不够承接 {ctx} 帧")
    w, h = int(info["width"]), int(info["height"])
    dur = total / FPS
    vf = (f"[0:v]trim=start_frame={pf - ctx},setpts=PTS-STARTPTS,"
          f"tpad=stop_mode=clone:stop={total - ctx},setpts=N/{FPS}/TB[v]")
    t0 = (pf - ctx) / FPS
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-v", "error", "-y", "-i", str(prev)]
    if audio != "mute" and info["has_audio"]:
        if audio == "lock" and drive:
            cmd += ["-ss", f"{max(0.0, float(drive_start)):.3f}", "-i", drive]
            fc = (vf + f";[0:a]atrim=start={t0:.6f},asetpts=PTS-STARTPTS,aresample=32000,aformat=channel_layouts=stereo[t];"
                  f"[1:a]aresample=32000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS[d];"
                  f"[t][d]concat=n=2:v=0:a=1,apad=whole_dur={dur:.6f},atrim=end={dur:.6f}[a]")
        else:
            fc = vf + f";[0:a]atrim=start={t0:.6f},asetpts=PTS-STARTPTS,aresample=32000,apad=whole_dur={dur:.6f},atrim=end={dur:.6f}[a]"
        cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-c:a", "aac", "-b:a", "320k"]
    else:
        cmd += ["-filter_complex", vf, "-map", "[v]"]
    cmd += ["-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv420p", "-frames:v", str(total), str(out)]
    _run(cmd)
    g = max(0, min(242, int(round(float(redraw or 0.0) * 255))))
    keep = f"0x{g:02x}{g:02x}{g:02x}"
    mask = out.with_name(out.stem + "_mask.mp4")
    _run([ffmpeg, "-v", "error", "-y",
          "-f", "lavfi", "-i", f"color={keep}:s={w}x{h}:r={FPS}:d={ctx / FPS + 1:.3f}",
          "-f", "lavfi", "-i", f"color=white:s={w}x{h}:r={FPS}:d={dur + 1:.3f}",
          "-filter_complex", f"[0]trim=end_frame={ctx}[a];[1]trim=end_frame={total - ctx}[b];[a][b]concat=n=2:v=1,setpts=N/{FPS}/TB",
          "-frames:v", str(total), "-c:v", "libx264", "-crf", "0", "-pix_fmt", "yuv420p", str(mask)])
    return out, mask


def build_canvas_before(
    ffmpeg: str, ffprobe: str, nxt: Path, ctx: int, total: int, out: Path,
    *, redraw: float = 0.0, audio: str = "generate", drive: str = "", drive_start: float = 0.0,
) -> tuple[Path, Path]:
    """+Before: the mirror of build_canvas. Canvas = clone of ``nxt``'s first frame, then its first ``ctx`` frames
    at the END; mask white (generate) first, black (keep) for the last ``ctx`` frames. Canvas audio: silence (or
    the drive audio when ``audio == 'lock'``) for the new part, then ``nxt``'s opening sound.
    """
    info = probe(ffprobe, nxt)
    nf = int(info["frames"])
    if nf < ctx:
        raise RuntimeError(f"下一段只有 {nf} 帧，不够倒接 {ctx} 帧")
    w, h = int(info["width"]), int(info["height"])
    new = total - ctx
    dur, new_s = total / FPS, new / FPS
    vf = (f"[0:v]trim=end_frame=1,setpts=PTS-STARTPTS,loop=loop={new - 1}:size=1:start=0,setpts=N/{FPS}/TB[h];"
          f"[0:v]trim=end_frame={ctx},setpts=PTS-STARTPTS[t];[h][t]concat=n=2:v=1,setpts=N/{FPS}/TB[v]")
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-v", "error", "-y", "-i", str(nxt)]
    if audio != "mute" and info["has_audio"]:
        head = f"[0:a]atrim=end={ctx / FPS:.6f},asetpts=PTS-STARTPTS,aresample=32000,aformat=channel_layouts=stereo[t]"
        if audio == "lock" and drive:
            cmd += ["-ss", f"{max(0.0, float(drive_start)):.3f}", "-i", drive]
            lead = (f"[1:a]aresample=32000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS,"
                    f"apad=whole_dur={new_s:.6f},atrim=end={new_s:.6f}[d]")
        else:
            lead = f"anullsrc=r=32000:cl=stereo,atrim=end={new_s:.6f}[d]"
        fc = f"{vf};{head};{lead};[d][t]concat=n=2:v=0:a=1,apad=whole_dur={dur:.6f},atrim=end={dur:.6f}[a]"
        cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-c:a", "aac", "-b:a", "320k"]
    else:
        cmd += ["-filter_complex", vf, "-map", "[v]"]
    cmd += ["-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv420p", "-frames:v", str(total), str(out)]
    _run(cmd)
    g = max(0, min(242, int(round(float(redraw or 0.0) * 255))))
    keep = f"0x{g:02x}{g:02x}{g:02x}"
    mask = out.with_name(out.stem + "_mask.mp4")
    _run([ffmpeg, "-v", "error", "-y",
          "-f", "lavfi", "-i", f"color=white:s={w}x{h}:r={FPS}:d={dur + 1:.3f}",
          "-f", "lavfi", "-i", f"color={keep}:s={w}x{h}:r={FPS}:d={ctx / FPS + 1:.3f}",
          "-filter_complex", f"[0]trim=end_frame={new}[a];[1]trim=end_frame={ctx}[b];[a][b]concat=n=2:v=1,setpts=N/{FPS}/TB",
          "-frames:v", str(total), "-c:v", "libx264", "-crf", "0", "-pix_fmt", "yuv420p", str(mask)])
    return out, mask


def trim_clip(ffmpeg: str, src: Path, out: Path, skip_frames: int, keep_seconds: float | None,
              end_frame: int | None = None) -> Path:
    """Drop the first ``skip_frames`` (video + audio); optionally cap the length, or end before ``end_frame``."""
    cmd = [ffmpeg, "-v", "error", "-y", "-i", str(src)]
    t0 = skip_frames / FPS
    vf = f"trim=start_frame={skip_frames},setpts=PTS-STARTPTS"
    af = f"atrim=start={t0:.6f},asetpts=PTS-STARTPTS"
    if end_frame is not None:
        vf = f"trim=start_frame={skip_frames}:end_frame={end_frame},setpts=PTS-STARTPTS"
        af = f"atrim=start={t0:.6f}:end={end_frame / FPS:.6f},asetpts=PTS-STARTPTS"
    elif keep_seconds:
        vf += f",trim=end={keep_seconds:.6f}"
        af += f",atrim=end={keep_seconds:.6f}"
    info_has_audio = True
    try:
        p = subprocess.run([ffmpeg.replace("ffmpeg", "ffprobe"), "-v", "error", "-select_streams", "a", "-show_entries",
                            "stream=index", "-of", "csv=p=0", str(src)], capture_output=True, text=True)
        info_has_audio = bool((p.stdout or "").strip())
    except OSError:
        pass
    if info_has_audio:
        cmd += ["-filter_complex", f"[0:v]{vf}[v];[0:a]{af}[a]", "-map", "[v]", "-map", "[a]", "-c:a", "aac", "-b:a", "256k"]
    else:
        cmd += ["-vf", vf]
    cmd += ["-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", str(out)]
    _run(cmd)
    return out


# ----------------------------------------------------------------------------- seam colour levelling + bridge
# Ported from a ComfyUI music-video workflow where the same seams were tuned. H3 segments drift brighter/more saturated one after another, so every chain of
# continued segments is levelled to its FIRST segment (smoothed per-frame stats, ~2 s window), and what is left
# at each seam is split over +-24 frames on both sides. Differences from the MV code, both measured 2026-12-13:
#   * done on raw Y/U/V planes: an RGB round trip through ffmpeg's 4:2:0 conversion shifts every channel by
#     ~1.3 levels, as big as the seam itself;
#   * fixed dither instead of +0.5 rounding, or a fading offset drops in visible whole-level stairs.
# Hard cuts (a segment that does not continue) start a new chain and are never levelled or bridged.

def _yuv_stream(ffmpeg: str, path: Path):
    return subprocess.Popen([ffmpeg, "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"],
                            stdout=subprocess.PIPE)


def _yuv_encoder(ffmpeg: str, src: Path, out: Path, w: int, h: int, has_audio: bool):
    cmd = [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{w}x{h}", "-r", str(FPS), "-i", "-"]
    if has_audio:
        cmd += ["-i", str(src), "-map", "0:v", "-map", "1:a", "-c:a", "copy"]
    cmd += ["-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", str(out)]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)


def _gauss(x, sigma: float):
    import numpy as np
    if sigma <= 0 or len(x) < 2:
        return x.copy()
    r = int(3 * sigma)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    pad = np.pad(x, ((r, r), (0, 0)), mode="edge")
    return np.stack([np.convolve(pad[:, c], k, mode="valid") for c in range(x.shape[1])], axis=1)


def level_chains(ffmpeg: str, ffprobe: str, src: Path, out: Path, lengths: list[int], conts: list[bool],
                 ramp: int = 24, window: float = 2.0, strength: float = 1.0,
                 log: Callable[[str], None] | None = None) -> bool:
    """Level every chain of continued segments to its first segment; returns False when nothing to do."""
    try:
        import numpy as np
    except ImportError:  # optional dependency: without numpy the join is simply not colour-levelled
        if log:
            log("[多段] ⚠ 接缝调色跳过：当前 Python 没有 numpy（pip install numpy 后可用）")
        return False
    info = probe(ffprobe, src)
    w, h, n = info["width"], info["height"], info["frames"]
    if not w or w % 2 or h % 2 or n < 2 or not any(conts[1:]):
        return False
    ys, q = w * h, (w * h) // 4
    size = ys + 2 * q
    # pass 1: per-frame Y/U/V mean and Y std (every 4th pixel row/column is plenty)
    stats = []
    dec = _yuv_stream(ffmpeg, src)
    while True:
        buf = dec.stdout.read(size)
        if len(buf) < size:
            break
        f = np.frombuffer(buf, np.uint8)
        y = f[:ys].reshape(h, w)[::4, ::4].astype(np.float64)
        stats.append((y.mean(), f[ys:ys + q].mean(), f[ys + q:].mean(), y.std() + 1e-3))
    dec.stdout.close()
    dec.wait()
    st = np.array(stats)
    n = len(st)
    bounds = np.cumsum([0] + [int(x) for x in lengths]).tolist()
    bounds = [b for b in bounds if b < n] + [n]
    chains, cur = [], [0]
    for i in range(1, len(bounds) - 1):
        if i < len(conts) and conts[i]:
            cur.append(bounds[i])
        else:
            chains.append(cur + [bounds[i]])
            cur = [bounds[i]]
    chains.append(cur + [n])
    scale = np.ones((n, 3))
    offset = np.zeros((n, 3))
    sigma = window * FPS
    for ch in chains:
        a, b = ch[0], ch[-1]
        if len(ch) < 3:          # single segment: no seam, leave it alone
            continue
        mu = st[a:b, :3]
        sd = st[a:b, 3:4]
        ref_mu, ref_sd = st[a:ch[1], :3].mean(0), st[a:ch[1], 3].mean()
        mu_s, sd_s = _gauss(mu, sigma), _gauss(sd, sigma)[:, 0]
        sc = np.ones_like(mu)
        sc[:, 0] = np.clip(1 + strength * (ref_sd / sd_s - 1), 0.85, 1.18)
        off = mu_s - mu_s * sc + strength * (ref_mu - mu_s)
        cmu = mu * sc + off
        for k in ch[1:-1]:
            kk = k - a
            half = (cmu[kk:kk + 2].mean(0) - cmu[max(0, kk - 2):kk].mean(0)) / 2
            for j in range(ramp):
                wgt = 1 - j / ramp
                if kk - 1 - j >= 0:
                    off[kk - 1 - j] += half * wgt
                if kk + j < b - a:
                    off[kk + j] -= half * wgt
        scale[a:b], offset[a:b] = sc, off
        if log:
            seams = [f"{(st[k, 0] - st[k - 1, 0]):+.1f}" for k in ch[1:-1]]
            log(f"[多段] 接缝调色：{len(ch) - 2} 处接缝对齐到本链第一段，原始亮度跳变 {' / '.join(seams)}")
    # pass 2: apply per plane (Y: scale + offset, U/V: offset) with fixed dither
    dither = np.random.default_rng(0).random(size, dtype=np.float32)
    dec = _yuv_stream(ffmpeg, src)
    enc = _yuv_encoder(ffmpeg, src, out, w, h, info["has_audio"])
    try:
        for i in range(n):
            buf = dec.stdout.read(size)
            if len(buf) < size:
                break
            f = np.frombuffer(buf, np.uint8).astype(np.float32)
            if scale[i, 0] != 1.0 or offset[i].any():
                f[:ys] = f[:ys] * np.float32(scale[i, 0]) + np.float32(offset[i, 0])
                f[ys:ys + q] += np.float32(offset[i, 1])
                f[ys + q:] += np.float32(offset[i, 2])
            enc.stdin.write(np.clip(f + dither, 0, 255).astype(np.uint8).tobytes())
    finally:
        enc.stdin.close()
        dec.stdout.close()
        dec.wait()
        err = enc.stderr.read()
        enc.wait()
    if enc.returncode != 0:
        raise RuntimeError("接缝调色失败：" + err.decode("utf-8", "replace")[-300:])
    return True


# RIFE runs in ComfyUI's python (Studio's embedded python has no torch) with the RIFE 4.26 weights of the
# comfyui-frame-interpolation node pack; the bridge script itself lives next to this file (seq_bridge.py).
# Found next to any ComfyUI models folder Studio already knows about, or set TELA_RIFE_PYTHON / TELA_RIFE_VFI_DIR.
_VFI_NAMES = ("comfyui-frame-interpolation", "ComfyUI-Frame-Interpolation")


def find_rife(model_roots: list[Any] | None = None) -> tuple[str, str]:
    """(python.exe, frame-interpolation dir) or ("", "") when RIFE is not installed anywhere we can see."""
    py, vfi = os.environ.get("TELA_RIFE_PYTHON", ""), os.environ.get("TELA_RIFE_VFI_DIR", "")
    if py and vfi:
        return py, vfi
    for root in model_roots or []:
        try:
            comfy = Path(str(root)).resolve().parent  # <ComfyUI>/models -> <ComfyUI>
        except OSError:
            continue
        nodes = comfy / "custom_nodes"
        found_vfi = vfi or next((str(nodes / n) for n in _VFI_NAMES if (nodes / n / "ckpts" / "rife" / "rife426.pth").is_file()), "")
        if not found_vfi:
            continue
        exe = "python.exe" if os.name == "nt" else "bin/python"
        cands = [py] if py else [str(comfy.parent / d / exe) for d in ("python_embeded", "python", "venv", ".venv")] + \
            [str(comfy / d / exe) for d in ("venv", ".venv")]
        found_py = next((c for c in cands if c and Path(c).is_file()), "")
        if found_py:
            return found_py, found_vfi
    return "", ""


def bridge_seams(ffmpeg: str, src: Path, out: Path, seams: list[int], k: int = 2,
                 log: Callable[[str], None] | None = None, model_roots: list[Any] | None = None) -> bool:
    script = Path(__file__).with_name("seq_bridge.py")
    if not seams:
        return False
    rife_py, rife_vfi = find_rife(model_roots)
    if not rife_py:
        if log:
            log("[多段] ⚠ 接缝补帧跳过：没找到 ComfyUI 的 RIFE（需要 comfyui-frame-interpolation 和 rife426.pth；"
                "也可用环境变量 TELA_RIFE_PYTHON / TELA_RIFE_VFI_DIR 指定）")
        return False
    p = subprocess.run([rife_py, "-I", str(script), "--ffmpeg", ffmpeg, "--vfi", rife_vfi, "--k", str(k),
                        "--seams", ",".join(str(x) for x in seams), str(src), str(out)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if p.returncode != 0 or not out.is_file():
        if log:
            log("[多段] ⚠ 接缝补帧失败，用未补帧的版本：" + (p.stderr or p.stdout or "")[-300:])
        return False
    if log:
        log(f"[多段] 接缝补帧：{(p.stdout or '').strip()}")
    return True


def concat_clips(ffmpeg: str, ffprobe: str, clips: list[Path], out: Path) -> Path:
    if not clips:
        raise RuntimeError("没有可拼接的段")
    infos = [probe(ffprobe, c) for c in clips]
    w, h = infos[0]["width"], infos[0]["height"]
    cmd = [ffmpeg, "-v", "error", "-y"]
    for c in clips:
        cmd += ["-i", str(c)]
    parts = []
    for i, inf in enumerate(infos):
        parts.append(f"[{i}:v]scale={w}:{h}:flags=lanczos,setsar=1,fps={FPS}[v{i}]")
        if inf["has_audio"]:
            parts.append(f"[{i}:a]aresample=32000,aformat=channel_layouts=stereo[a{i}]")
        else:
            parts.append(f"anullsrc=r=32000:cl=stereo,atrim=end={max(0.05, inf['frames'] / FPS):.6f}[a{i}]")
    parts.append("".join(f"[v{i}][a{i}]" for i in range(len(clips))) + f"concat=n={len(clips)}:v=1:a=1[v][a]")
    cmd += ["-filter_complex", ";".join(parts), "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", str(out)]
    _run(cmd)
    return out


# ----------------------------------------------------------------------------- command injection

_DROP_PAIRS = {"--audio", "--window-frames", "--window-overlap", "--window-rope", "--window-blend",
               "--latent-upscaler", "--first-frame", "--canvas", "--mask", "--denoise"}


def inject_cmd(cmd: list[str], inj: dict[str, Any]) -> list[str]:
    """Rewrite a compiled tela command for one segment (drop flags we own, append ours)."""
    drop = set(inj.get("drop") or [])
    out: list[str] = []
    i = 0
    while i < len(cmd):
        tok = cmd[i]
        if tok in drop and tok in _DROP_PAIRS and i + 1 < len(cmd):
            i += 2
            continue
        out.append(tok)
        i += 1
    tail: list[str] = []
    for ref in inj.get("extra_refs") or []:
        tail += ["--ref", ref]
    if inj.get("canvas"):
        tail += ["--canvas", inj["canvas"], "--mask", inj["mask"], "--denoise", "1.0"]
    if inj.get("audio"):
        tail += ["--audio", inj["audio"]]
    # keep "-o <path>" and "--prompt" positions irrelevant for tela; append before -o for readability
    if "-o" in out:
        k = out.index("-o")
        return out[:k] + tail + out[k:]
    return out + tail


# ----------------------------------------------------------------------------- sequence runner

def _final_size(req: Any, resolve_video_size: Callable[..., str]) -> str:
    """Size a continued segment renders at when the latent upscaler has to be skipped (#349)."""
    base = resolve_video_size(req.aspect, req.mp, req.size)
    lsize = str(getattr(req, "latent_upscaler_size", "") or "").strip()
    if lsize and "x" in lsize:
        return lsize
    try:
        w, h = (int(x) for x in base.lower().split("x"))
        sc = float(getattr(req, "latent_upscaler_scale", 2.0) or 2.0)
        return f"{int(round(w * sc / 32)) * 32}x{int(round(h * sc / 32)) * 32}"
    except ValueError:
        return base


class _Progress:
    """Live state of a 多段 run for the cards: <project>/progress.json, read by /api/seq/status."""

    def __init__(self, path: Path, segs: list[dict[str, Any]]) -> None:
        import time
        self.path = path
        now = time.time()
        self.d: dict[str, Any] = {"running": True, "stage": "segments", "current": "", "started": now, "updated": now,
                                  "error": "", "final": "",
                                  "segs": {safe_id(x.get("id") or f"s{i + 1}"): {"state": "queued" if x.get("run", True) else "idle"}
                                           for i, x in enumerate(segs)}}
        self.flush()

    def flush(self) -> None:
        import time
        self.d["updated"] = time.time()
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.d, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass

    def seg(self, sid: str, state: str, **kw: Any) -> None:
        import time
        e = self.d["segs"].setdefault(sid, {})
        if state == "running":
            e["t0"] = time.time()
            self.d["current"] = sid
        elif "t0" in e and state in ("rendered", "error"):
            e["secs"] = round(time.time() - e["t0"], 1)
        e["state"] = state
        e.update(kw)
        self.flush()

    def stage(self, stage: str) -> None:
        self.d["stage"] = stage
        self.d["current"] = ""
        self.flush()

    def finish(self, error: str = "", final: str = "") -> None:
        self.d.update(running=False, stage="error" if error else "done", error=error[:300], final=final, current="")
        for e in self.d["segs"].values():
            if e.get("state") in ("queued", "running"):
                e["state"] = ("canceled" if error == "canceled" else "error") if (error and e.get("state") == "running") else "idle"
        self.flush()


def seg_takes(entry: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    """Every kept version of one segment + the key of the one on the main line.

    Old manifests (one result per segment) become a single take whose key is its fingerprint, so the
    fingerprints of the segments after it (they include the previous segment's key) do not change.
    """
    takes = [t for t in (entry.get("takes") or []) if isinstance(t, dict) and t.get("key")]
    if not takes and entry.get("raw"):
        takes = [{"key": entry.get("fp") or "legacy", "fp": entry.get("fp") or "", "raw": entry.get("raw"),
                  "body": entry.get("body") or "", "body_key": entry.get("body_key") or "",
                  "ctx": entry.get("ctx", 0), "frames": entry.get("frames", 0)}]
    # every version keeps the number it was born with (#1, #2, ...), so deleting one never renumbers the others
    top = max((int(t.get("no") or 0) for t in takes), default=0)
    for t in takes:
        if not t.get("no"):
            top += 1
            t["no"] = top
    active = str(entry.get("active") or (takes[-1]["key"] if takes else ""))
    return takes, active


def _drop_take_files(t: dict[str, Any]) -> None:
    for key in ("raw", "body"):
        p = str(t.get(key) or "")
        if p:
            for f in (Path(p), Path(p).with_suffix(".meta.json")):
                try:
                    f.unlink(missing_ok=True)
                except OSError:
                    pass


def select_take(proj_dir: Path, sid: str, key: str) -> dict[str, Any]:
    """Put another kept version of a segment on the main line (the next run re-renders what continues from it)."""
    man_p = proj_dir / "manifest.json"
    manifest = json.loads(man_p.read_text(encoding="utf-8")) if man_p.is_file() else {}
    entry = manifest.get(sid)
    if not isinstance(entry, dict):
        raise ValueError("这一段还没有出过片")
    takes, _ = seg_takes(entry)
    t = next((t for t in takes if t["key"] == key), None)
    if not t or not Path(str(t.get("raw") or "")).is_file():
        raise ValueError("这个版本的文件已经不在了")
    entry.update(takes=takes, active=key, fp=t.get("fp", ""), raw=t["raw"], body=t.get("body", ""),
                 body_key=t.get("body_key", ""), ctx=t.get("ctx", 0), frames=t.get("frames", 0))
    man_p.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return t


def _take_outputs(videos_dir: Path, raws: set[str]) -> list[Path]:
    """Clips 出片 copied into videos/ from these versions (matched by the version's raw file in their .meta.json)."""
    found: list[Path] = []
    if not raws or not videos_dir.is_dir():
        return found
    for meta_p in videos_dir.rglob("*.meta.json"):
        if "段" not in meta_p.name:
            continue
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        clip = meta_p.with_name(meta_p.name[: -len(".meta.json")] + ".mp4")
        tk = meta.get("seq_take") if isinstance(meta, dict) else None
        if isinstance(tk, dict):
            hit = str(tk.get("raw") or "") in raws
        else:  # clips made before seq_take existed: the result list holds every segment; the name says which one
            hit = any(isinstance(r, dict) and str(r.get("raw") or "") in raws and f"第{int(r.get('index', -9)) + 1}段" in clip.stem
                      for r in (meta.get("seq_segments") or []) if isinstance(meta, dict))
        if hit:
            found.append(clip)
    return found


def take_children(manifest: dict[str, Any], keys: set[str]) -> list[tuple[str, dict[str, Any]]]:
    """Every version (in any segment) made by continuing from one of `keys`, and from those, and so on."""
    out: list[tuple[str, dict[str, Any]]] = []
    seen = set(keys)
    frontier = set(keys)
    while frontier:
        nxt: set[str] = set()
        for sid, e in manifest.items():
            if not isinstance(e, dict):
                continue
            for t in seg_takes(e)[0]:
                if t["key"] not in seen and t.get("prev_key") in frontier:
                    seen.add(t["key"])
                    nxt.add(t["key"])
                    out.append((sid, t))
        frontier = nxt
    return out


def delete_take(proj_dir: Path, videos_dir: Path, sid: str, key: str, cascade: bool) -> dict[str, Any]:
    """Delete one version of a segment: its cached files and the clips 出片 made from it.

    cascade=True also deletes every version that continues from it (in the following segments, recursively);
    otherwise those are kept and remember the number of the version they came from, so the UI can say it is gone.
    If a deleted version was on the main line, the newest remaining version of that segment takes its place.
    """
    man_p = proj_dir / "manifest.json"
    manifest = json.loads(man_p.read_text(encoding="utf-8")) if man_p.is_file() else {}
    for e in manifest.values():  # old one-result entries become a takes list, so numbers and marks stick
        if isinstance(e, dict):
            e["takes"] = seg_takes(e)[0]
    entry = manifest.get(sid)
    if not isinstance(entry, dict):
        raise ValueError("这一段还没有出过片")
    target = next((t for t in seg_takes(entry)[0] if t["key"] == key), None)
    if not target:
        raise ValueError("这个版本已经不在了")
    children = take_children(manifest, {key})
    doomed: dict[str, set[str]] = {sid: {key}}
    if cascade:
        for csid, t in children:
            doomed.setdefault(csid, set()).add(t["key"])
    raws: set[str] = set()
    deleted: list[dict[str, Any]] = []
    main_changed: list[str] = []
    for dsid, dkeys in doomed.items():
        e = manifest.get(dsid)
        if not isinstance(e, dict):
            continue
        takes, active = seg_takes(e)
        keep = []
        for t in takes:
            if t["key"] in dkeys:
                raws.add(str(t.get("raw") or ""))
                _drop_take_files(t)
                deleted.append({"seg_id": dsid, "no": t.get("no")})
            else:
                keep.append(t)
        keep = [t for t in keep if Path(str(t.get("raw") or "")).is_file()]
        if not keep:
            manifest.pop(dsid, None)
            main_changed.append(dsid)
            continue
        if active in dkeys or not any(t["key"] == active for t in keep):
            new = keep[-1]
            e.update(active=new["key"], fp=new.get("fp", ""), raw=new["raw"], body=new.get("body", ""),
                     body_key=new.get("body_key", ""), ctx=new.get("ctx", 0), frames=new.get("frames", 0))
            main_changed.append(dsid)
        e["takes"] = keep
    if not cascade:
        # the kept children remember which version they came from (its key is gone from every segment now)
        for csid, t in children:
            if t.get("prev_key") != key:
                continue
            for kt in seg_takes(manifest.get(csid) or {})[0]:
                if kt["key"] == t["key"]:
                    kt["prev_sid"], kt["prev_no"] = sid, target.get("no")
    outs = []
    for clip in _take_outputs(videos_dir, raws - {""}):
        for f in (clip, clip.with_suffix(".meta.json")):
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass
        outs.append(clip.name)
    man_p.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"deleted": deleted, "outputs": outs, "main_changed": main_changed}


def run_sequence(req: Any, cfg: dict[str, Any], doc: dict[str, Any], deps: dict[str, Any]) -> dict[str, Any]:
    seq = dict(req.seq or {})
    proj_dir = deps["output_dir"] / SEQ_SUBDIR / safe_id(seq.get("project_id"))
    proj_dir.mkdir(parents=True, exist_ok=True)
    prog = _Progress(proj_dir / "progress.json", [s for s in (seq.get("segments") or []) if isinstance(s, dict)])
    try:
        res = _run_sequence(req, cfg, doc, deps, prog)
    except BaseException as exc:
        canceled = deps.get("canceled")
        if callable(canceled) and canceled():
            prog.finish(error="canceled")
        else:
            msg = str(exc) or exc.__class__.__name__
            # worker failures carry the whole tela command line; keep only the reason after it
            tail = [ln.strip() for ln in msg.splitlines() if ln.strip()]
            short = tail[-1] if len(tail) > 1 else msg
            if ".exe " in short or " --" in short:
                short = short.split("：")[0] + "（详情见日志）"
            prog.finish(error=short[:300])
        raise
    prog.finish(final=str(res.get("name") or ""))
    return res


def _run_sequence(req: Any, cfg: dict[str, Any], doc: dict[str, Any], deps: dict[str, Any], prog: _Progress) -> dict[str, Any]:
    seq: dict[str, Any] = dict(req.seq or {})
    log: Callable[[str], None] = deps["log"]
    worker: Callable[..., dict[str, Any]] = deps["worker"]
    ffmpeg: str = deps["ffmpeg"]
    ffprobe: str = deps["ffprobe"]
    out_root: Path = deps["output_dir"] / "videos"
    to_frames: Callable[[float], int] = deps["seconds_to_frames"]
    pid = safe_id(seq.get("project_id"))
    proj_dir = deps["output_dir"] / SEQ_SUBDIR / pid
    media_dir = proj_dir / "media"
    proj_dir.mkdir(parents=True, exist_ok=True)
    man_p = proj_dir / "manifest.json"
    try:
        manifest = json.loads(man_p.read_text(encoding="utf-8")) if man_p.is_file() else {}
    except (OSError, json.JSONDecodeError):
        manifest = {}
    segs: list[dict[str, Any]] = [s for s in (seq.get("segments") or []) if isinstance(s, dict)]
    if not segs:
        raise RuntimeError("多段：至少需要 1 段")
    keep_tail = bool(seq.get("keep_tail", True))
    base = req.model_copy(update={"seq": None, "seg_inject": None, "batch_count": 1})
    base_fp = {k: v for k, v in base.model_dump().items() if k not in ("prompt", "out_name", "seed", "batch_count",
                                                                        "batch_seed_mode", "shots", "ref_items",
                                                                        "first_frame", "last_frame", "refmods")}
    latent_on = str(getattr(base, "latent_upscaler", "off") or "off").lower() not in ("", "off", "none")

    results: list[dict[str, Any]] = []
    total_n = len(segs)
    # +Before: a segment with continue_next ends on the opening of the segment after it, so it is made after that
    # one. Forward segments go first (in order), then the Before ones from the back (a Before of a Before works).
    back = [bool(s.get("continue_next")) and i + 1 < total_n for i, s in enumerate(segs)]
    for i in range(total_n - 1):
        if back[i] and segs[i + 1].get("continue_prev"):
            raise RuntimeError(f"第 {i + 1} 段设了倒接第 {i + 2} 段，第 {i + 2} 段又承接第 {i + 1} 段，互相等对方，没法出片")
    order = [i for i in range(total_n) if not back[i]] + [i for i in reversed(range(total_n)) if back[i]]
    done: dict[int, tuple[Path, str, str, int]] = {}  # index -> (raw, version key, segment id, version number)
    body_of: dict[int, Path] = {}
    fwd_cont: dict[int, bool] = {}
    for idx in order:
        seg = segs[idx]
        no = idx + 1
        sid = safe_id(seg.get("id") or f"s{no}")
        stype = str(seg.get("type") or "t2v").lower()
        seconds = max(0.5, float(seg.get("seconds") or 5.0))
        bwd = back[idx]
        want_cont = (bool(seg.get("continue_prev")) and idx > 0) or bwd
        ctx = snap_ctx((seg.get("ctx_next") if bwd else seg.get("ctx")) or 22) if want_cont else 0
        src = done.get(idx + 1 if bwd else idx - 1) if want_cont else None
        if want_cont and src is None:
            if bwd:
                raise RuntimeError(f"第 {no} 段要倒接第 {no + 1} 段，但第 {no + 1} 段没有成片。请先跑第 {no + 1} 段，或关掉倒接。")
            raise RuntimeError(f"第 {no} 段要承接上一段，但上一段没有成片（没跑也没有缓存）。请先跑上一段，或关掉本段的「承接上段」。")
        cont = want_cont and src is not None
        # the version this one continues from (the previous segment's, or the next one's for a Before)
        prev_raw, prev_fp, prev_take = (src[0], src[1], (src[2], src[3])) if src else (None, "", ("", 0))
        audio = dict(seg.get("audio") or {})
        amode = str(audio.get("mode") or "generate").lower()
        apath = str(audio.get("path") or "").strip()
        a_start = float(audio.get("start") or 0.0)
        if amode == "lock" and not (apath and Path(apath).is_file()):
            raise RuntimeError(f"第 {no} 段选了锁定音频驱动，但音频文件不存在：{apath or '未选择'}")

        # resolved refs (ordered: images / videos / audios keep their own numbering)
        ref_items: list[str] = []
        ref_fp: list[Any] = []
        for r in seg.get("refs") or []:
            kind = str(r.get("kind") or "image")
            path = str(r.get("path") or "").strip()
            if not path:
                continue
            if not Path(path).is_file():
                raise RuntimeError(f"第 {no} 段素材不存在：{path}")
            if kind == "image":
                size = str(r.get("size") or "match").strip() or "match"
                ref_items.append(f"{path}:{size}")
            else:
                ref_items.append(trim_media(ffmpeg, path, r.get("start"), r.get("end"), kind, media_dir))
            ref_fp.append([kind, path, _file_stamp(path), r.get("start"), r.get("end"), r.get("size")])

        new_frames = to_frames(seconds)
        # continued: smallest 17k+5 grid size that holds ctx locked + all requested new frames
        total = 17 * -(-(ctx + new_frames - 5) // 17) + 5 if cont else new_frames
        ov = dict(seg.get("overrides") or {})
        fp = fingerprint({
            "base": base_fp, "seg": {k: v for k, v in seg.items() if k not in ("run", "force", "reroll", "ui_snap", "name", "refs")},
            "refs": ref_fp, "audio_file": _file_stamp(apath) if apath else "", "prev": prev_fp if cont else "",
            "frames": [ctx, total], "ff": [_file_stamp(str(seg.get("first_frame") or "")), _file_stamp(str(seg.get("last_frame") or ""))],
        })
        takes, active_key = seg_takes(manifest.get(sid) or {})
        takes = [t for t in takes if Path(str(t.get("raw") or "")).is_file()]
        active_t = next((t for t in takes if t["key"] == active_key), takes[-1] if takes else None)
        reroll = bool(seg.get("reroll"))
        if active_t and active_t.get("fp") != fp and not reroll:
            # params changed back to an earlier version's: reuse that version instead of rendering it again
            same = [t for t in takes if t.get("fp") == fp]
            if same:
                active_t = same[-1]
        cached = active_t or {}
        raw_p = Path(cached.get("raw") or "")
        hit = cached.get("fp") == fp and raw_p.is_file() and not reroll
        run_it = bool(seg.get("run", True))
        if not run_it and not raw_p.is_file():  # noqa: E501 (no version at all)
            log(f"[多段] 第 {no}/{total_n} 段未勾选运行，也没有缓存，跳过（不进成片）")
            prog.seg(sid, "skipped")
            results.append({"id": sid, "index": idx, "status": "skipped"})
            continue
        if (hit and not seg.get("force")) or not run_it:
            if not hit:
                log(f"[多段] 第 {no}/{total_n} 段未勾选运行，沿用旧缓存（参数已改，未重跑）")
            else:
                log(f"[多段] 第 {no}/{total_n} 段参数没变，直接用缓存")
            out_raw = raw_p
            status = "cached" if hit else "stale"
            prog.seg(sid, status)
        else:
            # ---- build per-segment request
            prog.seg(sid, "running", frames=total, ctx=ctx)
            upd: dict[str, Any] = {
                "prompt": str(seg.get("prompt") or ""),
                "prompt_neg": str(seg.get("prompt_neg") or base.prompt_neg or ""),
                "seconds": round(total / FPS, 6),
                "window_mode": "off",
                "shots": [],
                "ref_items": [],
                "ref_image": "",
                "first_frame": "",
                "last_frame": "",
                "out_name": f"{SEQ_TMP}/{pid}/seg{no:02d}_{fp[:8]}_{int(time.time()) % 100000:05d}",
                "keep_raw_prompt": True,
                "seq": None,
            }
            if "refmods" in seg:
                upd["refmods"] = list(seg.get("refmods") or [])
            for k in ("lora", "lora_strength", "lora_mode", "extra_loras", "sampler", "steps", "cfg", "knots", "shift", "seed"):
                if k in ov and ov[k] not in (None, ""):
                    upd[k] = ov[k]
            if reroll and ov.get("seed") in (None, ""):
                upd["seed"] = random.randint(1, 2**31 - 1)  # 再抽一次: same params, new seed
            first = str(seg.get("first_frame") or "").strip()
            last = str(seg.get("last_frame") or "").strip()
            inj: dict[str, Any] = {"drop": ["--window-frames", "--window-overlap", "--window-rope", "--window-blend"]}
            if stype == "r2v":
                upd["video_submode"] = "multiref"
                upd["ref_items"] = ref_items
            else:
                if stype in ("i2v", "fl2v") and not cont and first:
                    upd["video_submode"] = "fl2va"
                    upd["first_frame"] = first
                if stype == "fl2v" and last and not bwd:  # a Before ends on the next segment, not on a picture
                    upd["video_submode"] = "fl2va"
                    upd["last_frame"] = last
                if "video_submode" not in upd:
                    upd["video_submode"] = "standard"
                if ref_items:
                    inj["extra_refs"] = ref_items
            if str(seg.get("upscale") or "inherit") == "off":
                upd["upscaler"] = "off"
                upd["latent_upscaler"] = "off"
            if cont:
                if latent_on and str(seg.get("upscale") or "inherit") != "off":
                    upd["latent_upscaler"] = "off"
                    upd["aspect"] = "custom"
                    upd["size"] = _final_size(base, deps["resolve_video_size"])
                    log(f"[多段] 第 {no} 段承接上段：tela 的潜空间二采暂不保留承接遮罩（tela#349），本段直接用 {upd['size']} 出片")
                canvas = proj_dir / "work" / f"canvas_{no:02d}_{fp[:8]}.mp4"
                (build_canvas_before if bwd else build_canvas)(
                    ffmpeg, ffprobe, prev_raw, ctx, total, canvas,
                    redraw=float((seg.get("redraw_next") if bwd else seg.get("redraw")) or 0.0),
                    audio="lock" if amode == "lock" else ("mute" if amode == "mute" else "generate"),
                    drive=apath, drive_start=a_start)
                inj["canvas"] = str(canvas)
                inj["mask"] = str(canvas.with_name(canvas.stem + "_mask.mp4"))
                inj["drop"] += ["--audio", "--first-frame", "--last-frame", "--canvas", "--mask", "--denoise"]
                # name the canvas as the audio source: with a --ref video tela would otherwise lock that video's sound
                csrc = str(canvas).replace("\\", "/")
                if amode == "mute":
                    inj["audio"] = "none"
                elif amode == "lock":
                    inj["audio"] = f"{csrc}:0s-{int(round(total / FPS * 1000))}ms"
                elif bwd:  # lock the next segment's opening sound at the end
                    inj["audio"] = f"{csrc}:{int(round((total - ctx) / FPS * 1000))}ms-{int(round(total / FPS * 1000))}ms"
                else:
                    inj["audio"] = f"{csrc}:0s-{int(round(ctx / FPS * 1000))}ms"
                upd["audio_mode"] = "generate"
            else:
                if amode == "mute":
                    upd["audio_mode"] = "none"
                elif amode == "lock":
                    upd["audio_mode"] = "custom_file"
                    upd["audio_file"] = trim_media(ffmpeg, apath, a_start, a_start + total / FPS, "audio", media_dir)
                    upd["audio_lock_start"] = None
                    upd["audio_lock_end"] = None
                else:
                    upd["audio_mode"] = "generate"
            fields = type(base).model_fields
            seg_req = base.model_copy(update={k: v for k, v in {**upd, "seg_inject": inj}.items() if k in fields})
            tag = (f"倒接第 {no + 1} 段开头 {ctx} 帧" if bwd else f"承接上段 {ctx} 帧") if cont else "不承接"
            log(f"[多段] ▶ 第 {no}/{total_n} 段 · {stype} · {seconds:g} 秒 → {total} 帧 · {tag} · 声音={amode}")
            res = worker(seg_req, cfg, doc)
            tmp_raw = Path(res["path"])
            out_raw = proj_dir / tmp_raw.name
            shutil.move(str(tmp_raw), str(out_raw))
            tmp_meta = tmp_raw.with_suffix(".meta.json")
            if tmp_meta.is_file():
                shutil.move(str(tmp_meta), str(out_raw.with_suffix(".meta.json")))
            try:
                tmp_raw.parent.rmdir()
                tmp_raw.parent.parent.rmdir()
            except OSError:
                pass
            status = "rendered"
            prog.seg(sid, "rendered")
            # every render is kept as its own version; the new one goes on the main line
            keys = {t["key"] for t in takes}
            new_key = fp if fp not in keys else f"{fp}#{len(takes) + 1}"
            while new_key in keys:
                new_key += "+"
            cached = {"key": new_key, "fp": fp, "raw": str(out_raw), "at": int(time.time()),
                      "no": max((int(t.get("no") or 0) for t in takes), default=0) + 1,
                      "prev_sid": prev_take[0] if cont else "", "prev_no": prev_take[1] if cont else 0,
                      "seed": upd.get("seed", getattr(base, "seed", None)), "reroll": reroll, "prev_key": prev_fp if cont else "",
                      "ui_snap": seg.get("ui_snap")}
            takes.append(cached)
            while len(takes) > MAX_TAKES:
                _drop_take_files(takes.pop(0))
        # ---- body = drop the continuation prefix (+ optional exact length)
        body_p = out_raw.with_name(out_raw.stem + "_body.mp4")
        # a segment the next one continues from must keep its whole tail (the next one starts from it)
        nxt = segs[idx + 1] if idx + 1 < len(segs) else None
        next_cont = bool(nxt and nxt.get("continue_prev"))
        cut_to = None if (keep_tail or next_cont) else seconds
        if bwd and cont:
            # a Before drops the next segment's opening at its END; an exact length is cut from its start
            end_f = int(cached.get("frames") or total) - ctx
            start_f = 0 if keep_tail else max(0, end_f - int(round(seconds * FPS)))
            body_key = f"b{ctx}:{start_f}:{end_f}:{prev_fp}"
        else:
            body_key = f"{ctx}:{cut_to}:{prev_fp if cont else ''}"
        if status != "rendered" and Path(cached.get("body") or "").is_file() and cached.get("body_key") == body_key:
            body_p = Path(cached["body"])
        elif bwd and cont:
            trim_clip(ffmpeg, out_raw, body_p, start_f, None, end_frame=end_f)
        else:
            trim_clip(ffmpeg, out_raw, body_p, ctx if cont else 0, cut_to)
        cached.update(body=str(body_p), body_key=body_key, ctx=ctx, frames=cached.get("frames") or total)
        if status == "rendered":
            cached["frames"] = total
        manifest[sid] = {"fp": cached.get("fp", ""), "raw": str(out_raw), "body": str(body_p), "ctx": ctx,
                         "frames": cached["frames"], "body_key": body_key, "takes": takes, "active": cached["key"]}
        man_p.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        body_of[idx] = body_p
        fwd_cont[idx] = bool(cont and not bwd)
        # the segments continuing from this one name this exact version in their fingerprint, so switching versions
        # re-renders what continues from it
        done[idx] = (out_raw, cached["key"], sid, int(cached.get("no") or 0))
        results.append({"id": sid, "index": idx, "status": status, "raw": str(out_raw), "body": str(body_p),
                        "raw_url": deps["outputs_url"](out_raw), "body_url": deps["outputs_url"](body_p)})

    results.sort(key=lambda r: r["index"])
    film = sorted(body_of)
    bodies = [body_of[i] for i in film]
    # a seam is continuous when the later segment continued the earlier one, or the earlier one is its Before
    body_conts = [k > 0 and (fwd_cont.get(i, False) or (back[i - 1] and (i - 1) in done)) for k, i in enumerate(film)]
    if not bodies:
        raise RuntimeError("多段：没有任何一段有成片")
    name = safe_id(seq.get("project_name") or pid)
    if not seq.get("export_film"):
        # a normal run hands back only the segments that ran; the whole film is joined by 工程 ▾ → 导出整片
        return _emit_segments(req, base, segs, results, name, out_root, deps, ffprobe, log, pid)
    final = deps["resolve_out_path"](out_root, str(base.out_name or ""), f"{name}_{len(bodies)}段.mp4", ".mp4")
    work_dir = proj_dir / "work"
    work_dir.mkdir(parents=True, exist_ok=True)
    joined = work_dir / "joined.mp4"
    concat_clips(ffmpeg, ffprobe, bodies, joined)
    lengths = [probe(ffprobe, b)["frames"] for b in bodies]
    cur = joined
    prog.stage("join")
    if seq.get("seam_color", True) and any(body_conts[1:]):
        prog.stage("level")
        lev = work_dir / "joined_level.mp4"
        if level_chains(ffmpeg, ffprobe, cur, lev, lengths, body_conts, log=log):
            cur = lev
    seams = [sum(lengths[:i]) for i in range(1, len(lengths)) if body_conts[i]]
    if seq.get("seam_bridge", True) and seams:
        prog.stage("bridge")
        br = work_dir / "joined_bridge.mp4"
        if bridge_seams(ffmpeg, cur, br, seams, log=log, model_roots=deps.get("model_roots")):
            cur = br
    shutil.copyfile(cur, final)
    info = probe(ffprobe, final)
    log(f"[多段] ✅ 拼接完成：{len(bodies)} 段 → {final.name}（{info['frames']} 帧 · {info['frames'] / FPS:.2f} 秒）")
    rel = final.resolve().relative_to(out_root.resolve()).as_posix()
    import datetime as _dt
    try:
        deps["write_meta"](final, {
            "kind": "video", "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
            "checkpoint": str(base.checkpoint), "lora": str(base.lora), "size": f"{info['width']}x{info['height']}",
            "seconds": round(info["frames"] / FPS, 2), "frames": info["frames"], "seed": base.seed,
            "prompt": " / ".join(str(s.get("prompt") or "") for s in segs), "params": req.model_dump(),
            "seq_segments": results,
        })
        deps["record_last_run"]("video", checkpoint=str(base.checkpoint), lora=str(base.lora),
                                size=f"{info['width']}x{info['height']}", frames=info["frames"],
                                duration=round(info["frames"] / FPS, 2), quant="", shots=len(bodies), name=final.stem)
    except Exception as exc:  # noqa: BLE001 — metadata is best effort
        log(f"[多段] 写入成片信息失败（不影响成片）：{exc}")
    return {
        "kind": "video",
        "path": str(final),
        "url": deps["outputs_url"](final) or f"/outputs/videos/{rel}",
        "name": final.name,
        "rel": rel,
        "output_rel": rel,
        "size": f"{info['width']}x{info['height']}",
        "seconds": round(info["frames"] / FPS, 2),
        "seq": {"project_id": pid, "segments": results},
    }


def _emit_segments(req: Any, base: Any, segs: list[dict[str, Any]], results: list[dict[str, Any]], name: str,
                   out_root: Path, deps: dict[str, Any], ffprobe: str, log: Callable[[str], None], pid: str) -> dict[str, Any]:
    """Copy each segment that was ticked to run this time into videos/ as its own clip (continuation lead-in removed)."""
    import datetime as _dt
    ran = [r for r in results if r.get("body") and segs[r["index"]].get("run", True)]
    if not ran:
        raise RuntimeError("这一轮没有勾选「运行」的段。想把已有的段拼成整片，请用「工程 ▾ → 导出整片」。")
    outs: list[dict[str, Any]] = []
    for r in ran:
        no = r["index"] + 1
        dst = deps["resolve_out_path"](out_root, "", f"{name}_第{no}段.mp4", ".mp4")
        shutil.copyfile(r["body"], dst)
        info = probe(ffprobe, dst)
        seg = segs[r["index"]]
        try:
            deps["write_meta"](dst, {
                "kind": "video", "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
                "checkpoint": str(base.checkpoint), "lora": str(base.lora), "size": f"{info['width']}x{info['height']}",
                "seconds": round(info["frames"] / FPS, 2), "frames": info["frames"], "seed": base.seed,
                "prompt": str(seg.get("prompt") or ""), "params": req.model_dump(), "seq_segments": results,
                "seq_take": {"project_id": pid, "seg_id": r["id"], "raw": r.get("raw", "")},
            })
        except Exception as exc:  # noqa: BLE001 — metadata is best effort
            log(f"[多段] 写入成片信息失败（不影响成片）：{exc}")
        log(f"[多段] ✅ 第 {no} 段 → {dst.name}（{info['frames']} 帧 · {info['frames'] / FPS:.2f} 秒）")
        outs.append({"path": dst, "info": info})
    last = outs[-1]
    final, info = last["path"], last["info"]
    rel = final.resolve().relative_to(out_root.resolve()).as_posix()
    log(f"[多段] 本轮出了 {len(outs)} 段（单独的片段，没有拼接）。要整片请用「工程 ▾ → 导出整片」。")
    return {
        "kind": "video", "path": str(final), "url": deps["outputs_url"](final) or f"/outputs/videos/{rel}",
        "name": final.name, "rel": rel, "output_rel": rel, "size": f"{info['width']}x{info['height']}",
        "seconds": round(info["frames"] / FPS, 2), "seq": {"project_id": pid, "segments": results},
    }


# ----------------------------------------------------------------------------- project pack (plan D12)
# Same idea and layout as ComfyUI_MiniMaxH3_Director's .mmxpack.zip (ASCII paths, public assets in shared_params/,
# one folder per segment), but holding the Studio 多段 project as is: project.json is the UI state with every media
# path rewritten to its place in the zip. Rendered segments are not packed: the cache fingerprint holds absolute
# paths + mtimes, so they could not be reused on another machine anyway (re-importing on the same machine maps the
# assets back to the same deduplicated uploads, so the cache still hits there).

PACK_FORMAT = "tela-studio-seq-pack"
PACK_VERSION = 1
PACK_SUBDIR = "seq_packs"
_PACK_KIND = {"image": "Picture", "video": "Video", "audio": "Audio"}
_PACK_MAX_BYTES = 16 * 1024 ** 3


def _media_ext(path: str) -> str:
    import re
    ext = Path(path).suffix.lower()
    return ext if re.fullmatch(r"\.[a-z0-9]{1,8}", ext) else ".bin"


def export_pack(ui: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    import copy
    import datetime
    import zipfile
    data = copy.deepcopy(ui)
    files: dict[str, str] = {}      # zip path -> source file
    by_src: dict[str, str] = {}     # resolved source -> zip path (same file used twice is stored once)
    missing: list[str] = []

    def put(item: dict | None, folder: str, stem: str) -> None:
        if not isinstance(item, dict) or not str(item.get("path") or "").strip():
            return
        src = Path(str(item["path"]))
        if not src.is_file():
            missing.append(str(item.get("name") or src.name))
            item["path"], item["url"] = "", ""
            return
        key = str(src.resolve()).lower()
        rel = by_src.get(key)
        if not rel:
            rel = f"{folder}/{stem}{_media_ext(str(src))}"
            files[rel] = str(src)
            by_src[key] = rel
        item["path"], item["url"] = rel, ""

    def put_list(items: list | None, folder: str) -> None:
        count = {"image": 0, "video": 0, "audio": 0}
        for a in items or []:
            kind = a.get("kind") if isinstance(a, dict) else None
            if kind in count:
                count[kind] += 1
                put(a, folder, f"{_PACK_KIND[kind]}{count[kind]}")

    pub = data.get("pub") if isinstance(data.get("pub"), dict) else {}
    put_list(pub.get("assets"), "shared_params")
    texts: dict[str, str] = {}
    if str(pub.get("prompt") or "").strip():
        texts["shared_params/prompt.txt"] = str(pub["prompt"])
    segs = [s for s in (data.get("segs") or []) if isinstance(s, dict)]
    for i, s in enumerate(segs):
        folder = f"segments/{i + 1:02d}"
        put_list(s.get("assets"), folder)
        put(s.get("first"), folder, "first_frame")
        put(s.get("last"), folder, "last_frame")
        for k in ("out", "lastSig", "aiPrev", "_runSaved"):
            s.pop(k, None)
        if str(s.get("prompt") or "").strip():
            texts[f"{folder}/prompt.txt"] = str(s["prompt"])
    name = safe_id(data.get("name") or data.get("projectId") or "seq")
    meta = {"format": PACK_FORMAT, "formatVersion": PACK_VERSION, "app": "Tela Studio 多段",
            "created": datetime.datetime.now().isoformat(timespec="seconds"), "name": data.get("name") or "",
            "segments": len(segs), "files": len(files), "missing": missing}
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    zip_p = out_dir / f"{name}_{stamp}.telaseq.zip"
    with zipfile.ZipFile(zip_p, "w") as zf:
        zf.writestr("pack.json", json.dumps(meta, ensure_ascii=False, indent=1), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("project.json", json.dumps(data, ensure_ascii=False, indent=1), compress_type=zipfile.ZIP_DEFLATED)
        for rel, txt in texts.items():
            zf.writestr(rel, txt, compress_type=zipfile.ZIP_DEFLATED)
        for rel, src in files.items():
            zf.write(src, rel, compress_type=zipfile.ZIP_STORED)   # media is already compressed
    return {"path": str(zip_p), "name": zip_p.name, "bytes": zip_p.stat().st_size, "files": len(files),
            "segments": len(segs), "missing": missing}


def import_pack(zip_path: Path, store: Callable[[str, bytes], dict[str, Any]]) -> dict[str, Any]:
    """Read a pack; every packed media file goes through ``store(filename, bytes)`` (Studio's deduplicating
    upload store) and gets that path/url back. Returns {"ui": project, "files": n, "missing": [...]}."""
    import zipfile
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as exc:
        raise ValueError("不是有效的 zip 工程包") from exc
    with zf:
        names = set()
        total = 0
        for info in zf.infolist():
            n = info.filename
            if n.startswith(("/", "\\")) or ".." in n.replace("\\", "/").split("/") or ":" in n:
                raise ValueError(f"工程包里有不安全的路径：{n}")
            total += info.file_size
            names.add(n)
        if total > _PACK_MAX_BYTES:
            raise ValueError("工程包解开后超过 16 GB，拒绝导入")
        if "pack.json" not in names or "project.json" not in names:
            raise ValueError("这不是 Studio 多段工程包（缺 pack.json / project.json）")
        meta = json.loads(zf.read("pack.json").decode("utf-8"))
        if meta.get("format") != PACK_FORMAT:
            raise ValueError(f"不认识的工程包格式：{meta.get('format')}")
        if int(meta.get("formatVersion") or 0) > PACK_VERSION:
            raise ValueError("工程包版本比这个 Studio 新，请先更新 Studio")
        ui = json.loads(zf.read("project.json").decode("utf-8"))
        stored: dict[str, dict[str, Any]] = {}
        missing: list[str] = []

        def take(item: Any) -> None:
            if not isinstance(item, dict):
                return
            rel = str(item.get("path") or "")
            if not rel.startswith(("shared_params/", "segments/")):
                return
            if rel not in names:
                missing.append(rel)
                item["path"], item["url"] = "", ""
                return
            if rel not in stored:
                orig = str(item.get("name") or Path(rel).name)
                fname = Path(orig).stem + Path(rel).suffix
                stored[rel] = store(fname, zf.read(rel))
            item["path"], item["url"] = stored[rel]["path"], stored[rel]["url"]

        pub = ui.get("pub") if isinstance(ui.get("pub"), dict) else {}
        for a in pub.get("assets") or []:
            take(a)
        for s in ui.get("segs") or []:
            if not isinstance(s, dict):
                continue
            for a in s.get("assets") or []:
                take(a)
            take(s.get("first"))
            take(s.get("last"))
    return {"ui": ui, "files": len(stored), "missing": missing + list(meta.get("missing") or [])}
