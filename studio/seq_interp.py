"""Whole-clip frame interpolation for Tela WebUI (runs in ComfyUI's python: needs torch + the RIFE 4.26 weights
of the comfyui-frame-interpolation node pack). Our own code, Unlicense.

Turns a 24 fps clip into --fps (48 or 60). Every output frame sits at time n/fps; when that falls on a source frame it
is copied bit-for-bit, otherwise RIFE draws it between the two neighbouring source frames. Frames stream as raw
yuv420p; RGB conversion uses the clip's own colour matrix (BT.709 since tela 0.5.23, BT.601 before), and the output
keeps the source's colour tags. Audio is copied unchanged.

usage: python -I seq_interp.py --ffmpeg ffmpeg --vfi <comfyui-frame-interpolation> --fps 60 [--crf 16] src dst
"""
import argparse
import json
import os
import subprocess
import sys

import numpy as np
import torch

SCALES = [16, 8, 4, 2, 1]

# limited-range YUV <-> RGB, per matrix: (Rv, Gu, Gv, Bu) and (Kr, Kb)
_MAT = {"bt709": ((1.793, 0.213, 0.533, 2.112), (0.2126, 0.0722)),
        "bt601": ((1.596, 0.392, 0.813, 2.017), (0.299, 0.114))}


def yuv_to_rgb(f, w, h, m):
    rv, gu, gv, bu = _MAT[m][0]
    ys, q = w * h, (w * h) // 4
    y = (f[:ys].reshape(h, w).astype(np.float32) - 16) * 1.164
    u = f[ys:ys + q].reshape(h // 2, w // 2).astype(np.float32).repeat(2, 0).repeat(2, 1) - 128
    v = f[ys + q:].reshape(h // 2, w // 2).astype(np.float32).repeat(2, 0).repeat(2, 1) - 128
    return np.clip(np.stack([y + rv * v, y - gu * u - gv * v, y + bu * u], -1), 0, 255) / 255.0


def rgb_to_yuv(rgb, w, h, m):
    kr, kb = _MAT[m][1]
    kg = 1.0 - kr - kb
    c = rgb * 255.0
    r, g, b = c[..., 0], c[..., 1], c[..., 2]
    yy = kr * r + kg * g + kb * b
    y = yy * (219 / 255) + 16
    u = (b - yy) / (2 * (1 - kb)) * (224 / 255) + 128
    v = (r - yy) / (2 * (1 - kr)) * (224 / 255) + 128
    u = u.reshape(h // 2, 2, w // 2, 2).mean((1, 3))
    v = v.reshape(h // 2, 2, w // 2, 2).mean((1, 3))
    return np.clip(np.concatenate([y.ravel(), u.ravel(), v.ravel()]) + 0.5, 0, 255).astype(np.uint8)


def probe(ffprobe, src):
    out = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                          "stream=width,height,nb_read_packets,r_frame_rate,color_space,color_primaries,color_transfer,color_range",
                          "-of", "json", src], capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    num, den = (s.get("r_frame_rate") or "24/1").split("/")
    has_audio = bool(subprocess.run([ffprobe, "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                                     "-of", "csv=p=0", src], capture_output=True, text=True).stdout.strip())
    return s, float(num) / float(den or 1), has_audio


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--vfi", required=True)
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--crf", type=int, default=16)
    ap.add_argument("src")
    ap.add_argument("dst")
    a = ap.parse_args()
    ffprobe = os.path.join(os.path.dirname(a.ffmpeg), "ffprobe" + (".exe" if a.ffmpeg.lower().endswith(".exe") else "")) \
        if os.path.dirname(a.ffmpeg) else "ffprobe"
    s, src_fps, has_audio = probe(ffprobe, a.src)
    w, h, total = int(s["width"]), int(s["height"]), int(s["nb_read_packets"])
    if w % 2 or h % 2:
        sys.exit("插帧需要偶数宽高的视频")
    if a.fps <= src_fps:
        sys.exit(f"目标帧率 {a.fps} 不高于原视频 {src_fps:g} fps")
    mat = "bt709" if "709" in str(s.get("color_space") or "") else "bt601"
    n_out = int((total - 1) * a.fps / src_fps) + 1  # last output frame never goes past the last source frame

    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(a.vfi))))  # ComfyUI root (vfi_utils imports comfy)
    sys.path.insert(0, a.vfi)
    from vfi_models.rife.rife_arch import IFNet
    model = IFNet(arch_ver="4.26")
    state = torch.load(f"{a.vfi}/ckpts/rife/rife426.pth", map_location="cpu", weights_only=False)
    model.load_state_dict({kk: v for kk, v in state.items() if not kk.startswith(("teacher.", "caltime."))})
    model = model.half().eval().cuda()

    size = w * h * 3 // 2
    dec = subprocess.Popen([a.ffmpeg, "-v", "error", "-i", a.src, "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"],
                           stdout=subprocess.PIPE)
    cmd = [a.ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{w}x{h}", "-r", str(a.fps), "-i", "-"]
    if has_audio:
        cmd += ["-i", a.src, "-map", "0:v", "-map", "1:a", "-c:a", "copy"]
    cmd += ["-c:v", "libx264", "-crf", str(a.crf), "-pix_fmt", "yuv420p"]
    for key, flag in (("color_space", "-colorspace"), ("color_primaries", "-color_primaries"),
                      ("color_transfer", "-color_trc"), ("color_range", "-color_range")):
        if s.get(key) and s[key] != "unknown":
            cmd += [flag, s[key]]
    x264 = [f"{n}={s[k]}" for k, n in (("color_primaries", "colorprim"), ("color_transfer", "transfer"), ("color_space", "colormatrix"))
            if s.get(k) and s[k] != "unknown"]
    if x264:  # with a rawvideo input ffmpeg drops primaries/transfer unless x264 writes them itself
        cmd += ["-x264-params", ":".join(x264)]
    cmd += [a.dst]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    ph, pw = (32 - h % 32) % 32, (32 - w % 32) % 32  # RIFE wants sizes divisible by 32 at scale 16
    tens = lambda f: torch.nn.functional.pad(torch.from_numpy(yuv_to_rgb(f, w, h, mat)).permute(2, 0, 1)[None].cuda().half(),
                                             (0, pw, 0, ph), mode="replicate")
    frames = {}  # source index -> raw yuv
    cache = {}   # source index -> padded RGB tensor
    read = 0
    drawn = 0

    def src(i):
        nonlocal read
        while read <= i:
            buf = dec.stdout.read(size)
            if len(buf) < size:
                raise RuntimeError(f"解码在第 {read} 帧中断")
            frames[read] = np.frombuffer(buf, np.uint8).copy()
            read += 1
        return frames[i]

    try:
        with torch.inference_mode():
            for n in range(n_out):
                x = round(n * src_fps / a.fps, 9)  # 1.9999999 would otherwise redraw a frame that exists
                i0 = int(x)
                t = x - i0
                if t < 1e-6 or i0 + 1 >= total:
                    out = src(min(i0, total - 1))
                else:
                    src(i0 + 1)
                    for j in (i0, i0 + 1):
                        if j not in cache:
                            cache[j] = tens(frames[j])
                    tt = torch.full((1, 1, 1, 1), t, dtype=torch.half, device="cuda")
                    o = model(cache[i0], cache[i0 + 1], tt, SCALES, True, False).clamp(0, 1)[0, :, :h, :w]
                    out = rgb_to_yuv(o.permute(1, 2, 0).float().cpu().numpy(), w, h, mat)
                    drawn += 1
                enc.stdin.write(out.tobytes())
                for j in [k for k in frames if k < i0]:
                    frames.pop(j, None)
                    cache.pop(j, None)
    finally:
        enc.stdin.close()
        dec.stdout.close()
        dec.wait()
        enc.wait()
    if enc.returncode != 0:
        sys.exit(f"插帧编码失败：{enc.returncode}")
    print(f"{total} 帧 {src_fps:g}fps → {n_out} 帧 {a.fps}fps（RIFE 画了 {drawn} 帧，色彩 {mat}）")


if __name__ == "__main__":
    main()
