"""Local: Director-style mixed multi-segment video with tail continuation.

One queue task runs every segment in order. Each segment is an ordinary Studio
video render (``_worker_gen_video``) with per-segment overrides; a continued
segment gets the previous segment's tail as ``--canvas`` + ``--mask`` (frames
locked) and the tail audio locked through ``--audio forced:0s-<ms>`` (tela #233),
then the locked prefix is trimmed and all bodies are concatenated.

Verified on tela 0.5.20 (2026-12-13): locked frames ~45 dB, overlap audio corr 1.00.
Continuation + ``--latent-upscaler``: tela 0.5.24 keeps the video lock through stage 2 (sfumato-ai/tela#349, PR #446;
verified 45.96 dB on the locked frames), but still refuses the overlap audio lock (``--audio <canvas>:0s-<ms>``)
together with the latent upscaler, so continued segments still skip the latent stage and render directly at the
final size until tela accepts that audio window (sfumato-ai/tela#460).
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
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

_TAG_FLAGS = (("color_space", "-colorspace"), ("color_primaries", "-color_primaries"),
              ("color_transfer", "-color_trc"), ("color_range", "-color_range"))


def _color_tags(ffmpeg: str, src: Any) -> list[str]:
    """ffmpeg flags that keep src's colour tags on a re-encode (tela 0.5.23 tags its clips BT.709). Without them the
    output is untagged and players / tela's own canvas reader may assume BT.601, shifting colours at every seam."""
    if not src or not Path(str(src)).is_file():
        return []
    exe = Path(ffmpeg)
    ffprobe = str(exe.with_name("ffprobe" + exe.suffix)) if exe.name.lower().startswith("ffmpeg") else "ffprobe"
    try:
        p = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=" + ",".join(k for k, _ in _TAG_FLAGS), "-of", "json", str(src)],
                           capture_output=True, text=True, timeout=30)
        s = (json.loads(p.stdout or "{}").get("streams") or [{}])[0]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    out: list[str] = []
    for key, flag in _TAG_FLAGS:
        v = str(s.get(key) or "")
        if v and v != "unknown":
            out += [flag, v]
    # with a rawvideo input ffmpeg drops primaries/transfer unless x264 writes them itself
    x264 = [f"{n}={s[k]}" for k, n in (("color_primaries", "colorprim"), ("color_transfer", "transfer"), ("color_space", "colormatrix"))
            if str(s.get(k) or "") not in ("", "unknown")]
    return out + (["-x264-params", ":".join(x264)] if x264 else [])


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
        cmd += ["-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", *_color_tags(ffmpeg, src), "-c:a", "aac", "-b:a", "256k", str(out)]
    _run(cmd)
    return str(out)


def build_canvas_span(
    ffmpeg: str, ffprobe: str, head: tuple[Path, int] | None, tail: tuple[Path, int] | None, total: int, out: Path,
    *, redraw_head: float = 0.0, redraw_tail: float = 0.0, audio: str = "generate", drive: str = "",
    drive_start: float = 0.0,
) -> tuple[Path, Path]:
    """Canvas for a segment locked at one or both ends.

    ``head`` = (previous segment, ctx): its last ``ctx`` frames open the canvas (forward continuation).
    ``tail`` = (next segment, ctx): its first ``ctx`` frames close the canvas (+Before). Both = a Bridge.
    The new part in between is a clone of the nearest locked frame (it is fully regenerated). Mask: black (keep)
    over the locked parts (gray with ``redraw_*`` > 0 = partial re-denoise), white over the new part. Canvas audio:
    the locked parts' own sound, with the drive audio (``audio == 'lock'``) or silence in between.
    """
    if not head and not tail:
        raise ValueError("canvas needs a head or a tail")
    ch = int(head[1]) if head else 0
    ct = int(tail[1]) if tail else 0
    new = total - ch - ct
    if new < 1:
        raise RuntimeError(f"这一段太短：总共 {total} 帧，两头锁住 {ch + ct} 帧，没有新内容了")
    hi = probe(ffprobe, head[0]) if head else None
    ti = probe(ffprobe, tail[0]) if tail else None
    if hi and int(hi["frames"]) < ch:
        raise RuntimeError(f"上一段只有 {hi['frames']} 帧，不够承接 {ch} 帧")
    if ti and int(ti["frames"]) < ct:
        raise RuntimeError(f"下一段只有 {ti['frames']} 帧，不够倒接 {ct} 帧")
    ref = hi or ti
    w, h = int(ref["width"]), int(ref["height"])
    dur = total / FPS
    inputs: list[str] = []

    def inp(path: Any, *pre: str) -> int:
        inputs.extend([*pre, "-i", str(path)])
        return sum(1 for x in inputs if x == "-i") - 1

    vparts, aparts, filt = [], [], []
    want_audio = audio != "mute" and bool((hi and hi["has_audio"]) or (ti and ti["has_audio"]) or (audio == "lock" and drive))

    def silence(label: str, secs: float) -> None:
        filt.append(f"anullsrc=r=32000:cl=stereo,atrim=end={secs:.6f}[{label}]")

    if head:
        pf = int(hi["frames"])
        k = inp(head[0])
        filt.append(f"[{k}:v]trim=start_frame={pf - ch},setpts=PTS-STARTPTS[vh]")
        vparts.append("[vh]")
        if want_audio:
            if hi["has_audio"]:
                filt.append(f"[{k}:a]atrim=start={(pf - ch) / FPS:.6f},asetpts=PTS-STARTPTS,aresample=32000,"
                            f"aformat=channel_layouts=stereo,apad=whole_dur={ch / FPS:.6f},atrim=end={ch / FPS:.6f}[ah]")
            else:
                silence("ah", ch / FPS)
            aparts.append("[ah]")
    # the new part: clone of the last head frame (or the first tail frame)
    if head:
        k = inp(head[0])
        filt.append(f"[{k}:v]trim=start_frame={int(hi['frames']) - 1},setpts=PTS-STARTPTS,"
                    f"loop=loop={new - 1}:size=1:start=0,setpts=N/{FPS}/TB[vm]")
    else:
        k = inp(tail[0])
        filt.append(f"[{k}:v]trim=end_frame=1,setpts=PTS-STARTPTS,loop=loop={new - 1}:size=1:start=0,setpts=N/{FPS}/TB[vm]")
    vparts.append("[vm]")
    if want_audio:
        if audio == "lock" and drive:
            k = inp(drive, "-ss", f"{max(0.0, float(drive_start)):.3f}")
            filt.append(f"[{k}:a]aresample=32000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS,"
                        f"apad=whole_dur={new / FPS:.6f},atrim=end={new / FPS:.6f}[am]")
        else:
            silence("am", new / FPS)
        aparts.append("[am]")
    if tail:
        k = inp(tail[0])
        filt.append(f"[{k}:v]trim=end_frame={ct},setpts=PTS-STARTPTS[vt]")
        vparts.append("[vt]")
        if want_audio:
            if ti["has_audio"]:
                filt.append(f"[{k}:a]atrim=end={ct / FPS:.6f},asetpts=PTS-STARTPTS,aresample=32000,"
                            f"aformat=channel_layouts=stereo,apad=whole_dur={ct / FPS:.6f},atrim=end={ct / FPS:.6f}[at]")
            else:
                silence("at", ct / FPS)
            aparts.append("[at]")
    filt.append(f"{''.join(vparts)}concat=n={len(vparts)}:v=1,setpts=N/{FPS}/TB[v]")
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-v", "error", "-y", *inputs]
    if want_audio:
        filt.append(f"{''.join(aparts)}concat=n={len(aparts)}:v=0:a=1,apad=whole_dur={dur:.6f},atrim=end={dur:.6f}[a]")
        cmd += ["-filter_complex", ";".join(filt), "-map", "[v]", "-map", "[a]", "-c:a", "aac", "-b:a", "320k"]
    else:
        cmd += ["-filter_complex", ";".join(filt), "-map", "[v]"]
    cmd += ["-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv420p", *_color_tags(ffmpeg, (head or tail or (None,))[0]),
            "-frames:v", str(total), str(out)]
    _run(cmd)

    def gray(r: float) -> str:
        g = max(0, min(242, int(round(float(r or 0.0) * 255))))
        return f"0x{g:02x}{g:02x}{g:02x}"
    spans = [(gray(redraw_head), ch), ("white", new), (gray(redraw_tail), ct)]
    spans = [x for x in spans if x[1] > 0]
    mask = out.with_name(out.stem + "_mask.mp4")
    mcmd = [ffmpeg, "-v", "error", "-y"]
    for color, n in spans:
        mcmd += ["-f", "lavfi", "-i", f"color={color}:s={w}x{h}:r={FPS}:d={n / FPS + 1:.3f}"]
    mf = ";".join(f"[{i}]trim=end_frame={n}[m{i}]" for i, (_c, n) in enumerate(spans))
    mf += ";" + "".join(f"[m{i}]" for i in range(len(spans))) + f"concat=n={len(spans)}:v=1,setpts=N/{FPS}/TB"
    _run(mcmd + ["-filter_complex", mf, "-frames:v", str(total), "-c:v", "libx264", "-crf", "0", "-pix_fmt", "yuv420p", str(mask)])
    return out, mask


def build_canvas(
    ffmpeg: str, ffprobe: str, prev: Path, ctx: int, total: int, out: Path,
    *, redraw: float = 0.0, audio: str = "generate", drive: str = "", drive_start: float = 0.0,
) -> tuple[Path, Path]:
    """Forward continuation: ``prev``'s last ``ctx`` frames open the canvas."""
    return build_canvas_span(ffmpeg, ffprobe, (prev, ctx), None, total, out, redraw_head=redraw,
                             audio=audio, drive=drive, drive_start=drive_start)


def build_canvas_before(
    ffmpeg: str, ffprobe: str, nxt: Path, ctx: int, total: int, out: Path,
    *, redraw: float = 0.0, audio: str = "generate", drive: str = "", drive_start: float = 0.0,
) -> tuple[Path, Path]:
    """+Before: ``nxt``'s first ``ctx`` frames close the canvas."""
    return build_canvas_span(ffmpeg, ffprobe, None, (nxt, ctx), total, out, redraw_tail=redraw,
                             audio=audio, drive=drive, drive_start=drive_start)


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
    cmd += ["-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", *_color_tags(ffmpeg, src), str(out)]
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
    cmd += ["-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", *_color_tags(ffmpeg, src), str(out)]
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
            "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", *_color_tags(ffmpeg, clips[0]), "-c:a", "aac", "-b:a", "256k", str(out)]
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
    return base  # SelfLift style: the canvas already is the output size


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
                if t["key"] not in seen and any(s["key"] in frontier for s in take_srcs(t)):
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
            for kt in seg_takes(manifest.get(csid) or {})[0]:
                if kt["key"] != t["key"]:
                    continue
                if kt.get("prev_key") == key:
                    kt["prev_sid"], kt["prev_no"] = sid, target.get("no")
                for s in kt.get("srcs") or []:
                    if isinstance(s, dict) and s.get("key") == key:
                        s["sid"], s["no"] = sid, target.get("no")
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


def seq_order(segs: list[dict[str, Any]]) -> list[int]:
    """Render order: a segment comes after every neighbour it continues from (↓ head and/or ↑ tail), else in film
    order. Raises on a seam set both ways (the two segments would wait for each other)."""
    n = len(segs)
    heads = [bool(s.get("continue_prev")) and i > 0 for i, s in enumerate(segs)]
    tails = [bool(s.get("continue_next")) and i + 1 < n for i, s in enumerate(segs)]
    for i in range(n - 1):
        if tails[i] and heads[i + 1]:
            raise RuntimeError(f"第 {i + 1} 段设了倒接第 {i + 2} 段，第 {i + 2} 段又承接第 {i + 1} 段，互相等对方，没法出片")
    order: list[int] = []
    left = list(range(n))
    while left:
        placed = set(order)
        ready = [i for i in left if (not heads[i] or i - 1 in placed) and (not tails[i] or i + 1 in placed)]
        order += ready
        left = [i for i in left if i not in ready]
    return order


def body_span(frames: int, ch: int, ct: int, want: int, keep_tail: bool, *, need_start: bool, need_end: bool) -> tuple[int, int]:
    """Frames [start, end) of a segment that go into the film.

    The locked head (``ch``) and tail (``ct``) belong to the neighbours, so they are always dropped. The rest is cut
    to ``want`` frames unless ``keep_tail``, but an end that joins a neighbour seamlessly is never cut: the start
    after a locked head / when the previous segment is our Before (``need_start``), the end before a locked tail /
    when the next segment continues from our last frames (``need_end``). Both ends fixed (a Bridge) = no cut.
    """
    start, end = ch, frames - ct
    fixed_start = need_start or ch > 0
    fixed_end = need_end or ct > 0
    if keep_tail or (fixed_start and fixed_end) or end - start <= want:
        return start, end
    if fixed_end:
        return end - want, end
    return start, start + want


def trim_span(span0: tuple[int, int], t: dict[str, Any], *, lock_start: bool, lock_end: bool) -> tuple[int, int]:
    """A version's in/out points (frames of its raw clip) cut its film span further. An end that is locked to a
    neighbour's frames (a Before's start / a locked tail) keeps its place, or the seam would no longer match."""
    s, e = int(span0[0]), int(span0[1])
    i, o = t.get("in_f"), t.get("out_f")
    if i is not None and not lock_start:
        s = max(s, min(int(i), e - 1))
    if o is not None and not lock_end:
        e = min(e, max(int(o), s + 1))
    return s, e


def _span0_of(t: dict[str, Any]) -> tuple[int, int] | None:
    if isinstance(t.get("span0"), list) and len(t["span0"]) == 2:
        return int(t["span0"][0]), int(t["span0"][1])
    try:  # versions made before in/out points: their body is exactly the untrimmed span
        a, b = str(t.get("body_key") or "").split(":")[:2]
        return int(a), int(b)
    except ValueError:
        return None


def set_take_trim(proj_dir: Path, ffmpeg: str, sid: str, key: str, in_f: int | None, out_f: int | None) -> dict[str, Any]:
    """Set (None = clear) one version's in/out point and re-cut its film part now. The raw clip is never touched,
    so clearing the points brings the whole version back; what continues from it re-renders on the next run."""
    man_p = proj_dir / "manifest.json"
    manifest = json.loads(man_p.read_text(encoding="utf-8")) if man_p.is_file() else {}
    entry = manifest.get(sid)
    if not isinstance(entry, dict):
        raise ValueError("这一段还没有出过片")
    takes, active = seg_takes(entry)
    t = next((x for x in takes if x["key"] == key), None)
    raw = Path(str((t or {}).get("raw") or ""))
    if not t or not raw.is_file():
        raise ValueError("这个版本的文件已经不在了")
    span0 = _span0_of(t)
    if span0 is None:
        raise ValueError("这个版本缺少片段范围记录，请先重新运行一次（参数不变会直接用缓存）")
    for k, v in (("in_f", in_f), ("out_f", out_f)):
        if v is None:
            t.pop(k, None)
        else:
            t[k] = max(0, int(v))
    locks = t.get("locks") or [False, False]
    s, e = trim_span(span0, t, lock_start=bool(locks[0]), lock_end=bool(locks[1]))
    body = Path(str(t.get("body") or "")) if t.get("body") else raw.with_name(raw.stem + "_body.mp4")
    trim_clip(ffmpeg, raw, body, s, None, end_frame=e)
    tail = ":".join(str(t.get("body_key") or "::").split(":")[2:])
    t.update(body=str(body), body_key=f"{s}:{e}:{tail}", span=[s, e])
    entry["takes"] = takes
    if active == key:
        entry.update(body=str(body), body_key=t["body_key"])
    man_p.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"span": [s, e], "span0": list(span0), "in_f": t.get("in_f"), "out_f": t.get("out_f")}


def take_srcs(t: dict[str, Any]) -> list[dict[str, Any]]:
    """The versions one version was made from: [{key, sid, no, dir}] (older versions recorded only one, as prev_*)."""
    if isinstance(t.get("srcs"), list):
        return [s for s in t["srcs"] if isinstance(s, dict) and s.get("key")]
    if t.get("prev_key"):
        return [{"key": t["prev_key"], "sid": t.get("prev_sid", ""), "no": t.get("prev_no", 0), "dir": ""}]
    return []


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
    cl_raw = seq.get("cont_lora") if isinstance(seq.get("cont_lora"), dict) else {}
    cont_lora = ({"file": str(cl_raw.get("file") or "").strip(), "strength": float(cl_raw.get("strength") or 0.5), "mode": "auto"}
                 if str(cl_raw.get("file") or "").strip() else None)  # extra LoRA for continued segments only
    base = req.model_copy(update={"seq": None, "seg_inject": None, "batch_count": 1})
    base_fp = {k: v for k, v in base.model_dump().items() if k not in ("prompt", "out_name", "seed", "batch_count",
                                                                        "batch_seed_mode", "shots", "ref_items",
                                                                        "first_frame", "last_frame", "refmods")}
    latent_on = str(getattr(base, "latent_upscaler", "off") or "off").lower() not in ("", "off", "none")

    results: list[dict[str, Any]] = []
    total_n = len(segs)
    # Every seam has one direction. The seam between i and i+1 is ↓ (i+1 continues i: segs[i+1].continue_prev) or
    # ↑ (i is a Before of i+1: segs[i].continue_next) or a hard cut. A segment with both seams pointing at it is a
    # Bridge (opens on i-1's ending, ends on i+1's opening). A segment is made once every segment it hangs on is.
    heads = [bool(s.get("continue_prev")) and i > 0 for i, s in enumerate(segs)]
    tails = [bool(s.get("continue_next")) and i + 1 < total_n for i, s in enumerate(segs)]
    order = seq_order(segs)
    done: dict[int, tuple[Path, str, str, int]] = {}  # index -> (raw, version key, segment id, version number)
    body_of: dict[int, Path] = {}
    for idx in order:
        seg = segs[idx]
        no = idx + 1
        sid = safe_id(seg.get("id") or f"s{no}")
        stype = str(seg.get("type") or "t2v").lower()
        seconds = max(0.5, float(seg.get("seconds") or 5.0))
        hsrc = done.get(idx - 1) if heads[idx] else None
        tsrc = done.get(idx + 1) if tails[idx] else None
        if heads[idx] and hsrc is None:
            raise RuntimeError(f"第 {no} 段要承接上一段，但上一段没有成片（没跑也没有缓存）。请先跑上一段，或关掉本段的「承接上段」。")
        if tails[idx] and tsrc is None:
            raise RuntimeError(f"第 {no} 段要倒接第 {no + 1} 段，但第 {no + 1} 段没有成片。请先跑第 {no + 1} 段，或关掉倒接。")
        ch = snap_ctx(seg.get("ctx") or 22) if hsrc else 0
        ct = snap_ctx(seg.get("ctx_next") or 22) if tsrc else 0
        cont = bool(hsrc or tsrc)
        bwd = bool(tsrc) and not hsrc  # a plain Before (no head)
        bridge = bool(hsrc and tsrc)
        ctx = ch or ct  # the single locked span of a one-sided continuation (kept for old fingerprints)
        # the versions this one continues from: the previous segment's (head) and/or the next one's (tail)
        srcs = ([{"key": hsrc[1], "sid": hsrc[2], "no": hsrc[3], "dir": "prev", **({"out": hsrc[4]} if hsrc[4] is not None else {})}] if hsrc else []) + \
               ([{"key": tsrc[1], "sid": tsrc[2], "no": tsrc[3], "dir": "next"}] if tsrc else [])
        # a version continued from a cut-short previous version names that out point too (unset = old fingerprints)
        _fpk = [x["key"] + (f"@{x['out']}" if x.get("out") is not None else "") for x in srcs]
        prev_fp = _fpk[0] if len(_fpk) == 1 else _fpk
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
        # continued: smallest 17k+5 grid size that holds the locked frames + all requested new frames
        total = 17 * -(-(ch + ct + new_frames - 5) // 17) + 5 if cont else new_frames
        ov = dict(seg.get("overrides") or {})
        fp_src = {
            "base": base_fp, "seg": {k: v for k, v in seg.items() if k not in ("run", "force", "reroll", "ui_snap", "name", "refs")},
            "refs": ref_fp, "audio_file": _file_stamp(apath) if apath else "", "prev": prev_fp if cont else "",
            "frames": [ch, ct, total] if bridge else [ctx, total], "ff": [_file_stamp(str(seg.get("first_frame") or "")), _file_stamp(str(seg.get("last_frame") or ""))],
        }
        if cont and cont_lora:  # only then, so earlier takes keep their fingerprint
            fp_src["cont_lora"] = cont_lora
        fp = fingerprint(fp_src)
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
            if cont and cont_lora:
                upd["extra_loras"] = [*(upd.get("extra_loras") if "extra_loras" in upd else (base.extra_loras or [])), cont_lora]
            if reroll and ov.get("seed") in (None, ""):
                upd["seed"] = random.randint(1, 2**31 - 1)  # 再抽一次: same params, new seed
            first = str(seg.get("first_frame") or "").strip()
            last = str(seg.get("last_frame") or "").strip()
            inj: dict[str, Any] = {"drop": ["--window-frames", "--window-overlap", "--window-rope", "--window-blend"]}
            if stype == "r2v":
                upd["video_submode"] = "multiref"
                upd["ref_items"] = ref_items
            else:
                if stype in ("i2v", "fl2v") and not hsrc and not tsrc and first:
                    upd["video_submode"] = "fl2va"
                    upd["first_frame"] = first
                if stype == "fl2v" and last and not tsrc:  # a Before / Bridge ends on the next segment, not a picture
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
                    log(f"[多段] 第 {no} 段承接：tela 还不允许潜空间二采和承接段的声音锁定同时用，本段直接用 {upd['size']} 出片（tela#460）")
                canvas = proj_dir / "work" / f"canvas_{no:02d}_{fp[:8]}.mp4"
                build_canvas_span(
                    ffmpeg, ffprobe, (hsrc[0], ch) if hsrc else None, (tsrc[0], ct) if tsrc else None, total, canvas,
                    redraw_head=float(seg.get("redraw") or 0.0), redraw_tail=float(seg.get("redraw_next") or 0.0),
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
                    inj["audio"] = f"{csrc}:{int(round((total - ct) / FPS * 1000))}ms-{int(round(total / FPS * 1000))}ms"
                else:  # tela locks one span: the opening (a Bridge's ending is cut off in the film anyway)
                    inj["audio"] = f"{csrc}:0s-{int(round(ch / FPS * 1000))}ms"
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
            tag = "不承接"
            if bridge:
                tag = f"过渡段：开头接第 {no - 1} 段 {ch} 帧，结尾接第 {no + 1} 段 {ct} 帧"
            elif cont:
                tag = f"倒接第 {no + 1} 段开头 {ct} 帧" if bwd else f"承接上段 {ch} 帧"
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
                      "srcs": srcs, "prev_sid": srcs[0]["sid"] if srcs else "", "prev_no": srcs[0]["no"] if srcs else 0,
                      "seed": upd.get("seed", getattr(base, "seed", None)), "reroll": reroll,
                      "prev_key": srcs[0]["key"] if srcs else "", "ui_snap": seg.get("ui_snap")}
            takes.append(cached)
            while len(takes) > MAX_TAKES:
                _drop_take_files(takes.pop(0))
        # ---- body = drop the locked frames at either end (+ optional exact length)
        body_p = out_raw.with_name(out_raw.stem + "_body.mp4")
        need_start = idx > 0 and tails[idx - 1]
        span0 = body_span(int(cached.get("frames") or total), ch, ct, int(round(seconds * FPS)), keep_tail,
                          need_start=need_start, need_end=idx + 1 < total_n and heads[idx + 1])
        locks = [bool(ch > 0 or need_start), bool(ct > 0)]  # ends pinned to a neighbour's frames: no in/out point there
        start_f, end_f = trim_span(span0, cached, lock_start=locks[0], lock_end=locks[1])
        body_key = f"{start_f}:{end_f}:{json.dumps(prev_fp) if cont else ''}"
        if status != "rendered" and Path(cached.get("body") or "").is_file() and cached.get("body_key") == body_key:
            body_p = Path(cached["body"])
        else:
            trim_clip(ffmpeg, out_raw, body_p, start_f, None, end_frame=end_f)
        cached.update(body=str(body_p), body_key=body_key, ctx=ctx, frames=cached.get("frames") or total,
                      span0=list(span0), span=[start_f, end_f], locks=locks)
        if status == "rendered":
            cached["frames"] = total
        manifest[sid] = {"fp": cached.get("fp", ""), "raw": str(out_raw), "body": str(body_p), "ctx": ctx,
                         "frames": cached["frames"], "body_key": body_key, "takes": takes, "active": cached["key"]}
        man_p.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        body_of[idx] = body_p
        # the segments continuing from this one name this exact version in their fingerprint, so switching versions
        # re-renders what continues from it
        # an out point: the next segment continues from the frames just before it (the raw clip stays whole)
        cut_out = end_f if cached.get("out_f") is not None and not locks[1] and end_f < span0[1] else None
        src_clip = out_raw
        if cut_out is not None:
            src_clip = proj_dir / "work" / f"cut_{fingerprint(cached['key'])[:10]}_{cut_out}.mp4"
            if not src_clip.is_file():
                src_clip.parent.mkdir(parents=True, exist_ok=True)
                trim_clip(ffmpeg, out_raw, src_clip, 0, None, end_frame=cut_out)
        done[idx] = (src_clip, cached["key"], sid, int(cached.get("no") or 0), cut_out)
        results.append({"id": sid, "index": idx, "status": status, "raw": str(out_raw), "body": str(body_p),
                        "raw_url": deps["outputs_url"](out_raw), "body_url": deps["outputs_url"](body_p)})

    results.sort(key=lambda r: r["index"])
    film = sorted(body_of)
    rng = seq.get("export_range")  # 导出指定范围: [from, to] segment numbers (1-based), both kept
    if isinstance(rng, (list, tuple)) and len(rng) == 2 and seq.get("export_film"):
        a, b = sorted(max(1, int(x)) for x in rng)
        film = [i for i in film if a - 1 <= i <= b - 1]
        if not film:
            raise RuntimeError(f"多段：第 {a}–{b} 段里没有任何一段有成片")
    bodies = [body_of[i] for i in film]
    # a seam is continuous when the two neighbours are joined either way (↓ or ↑)
    body_conts = [k > 0 and film[k - 1] == i - 1 and (heads[i] or tails[i - 1]) for k, i in enumerate(film)]
    if not bodies:
        raise RuntimeError("多段：没有任何一段有成片")
    name = safe_id(seq.get("project_name") or pid)
    if not seq.get("export_film"):
        # a normal run hands back only the segments that ran; the whole film is joined by 工程 ▾ → 导出整片
        return _emit_segments(req, base, segs, results, name, out_root, deps, ffprobe, log, pid)
    part = f"_第{film[0] + 1}-{film[-1] + 1}段" if isinstance(rng, (list, tuple)) and len(rng) == 2 else f"_{len(bodies)}段"
    final = deps["resolve_out_path"](out_root, str(base.out_name or ""), f"{name}{part}.mp4", ".mp4")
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
    # the custom output name wins: one clip takes it as is, several get "_第N段" appended
    custom = re.sub(r"\.mp4$", "", str(getattr(base, "out_name", "") or "").strip(), flags=re.I)
    for r in ran:
        no = r["index"] + 1
        raw = (custom if len(ran) == 1 else f"{custom}_第{no}段") if custom else ""
        dst = deps["resolve_out_path"](out_root, raw, f"{name}_第{no}段.mp4", ".mp4")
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
    meta = {"format": PACK_FORMAT, "formatVersion": PACK_VERSION, "app": "Tela WebUI 多段",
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
