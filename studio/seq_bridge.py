"""Seam bridge for Studio 多段 (runs in ComfyUI's python: needs torch + comfyui-frame-interpolation's RIFE 4.26).

Seam bridge ported from a ComfyUI music-video workflow: for a seam at frame s, frames s-k .. s+k-1
are redrawn as RIFE in-betweens of the anchors s-k-1 and s+k, so the one-frame snap at a seam becomes a short
smooth move. Unlike the MV version this streams raw yuv420p and only converts the redrawn frames (with matching
BT.601 numpy conversions both ways); every other frame passes through bit-for-bit, so no ffmpeg RGB colour shift.

usage: python -I seq_bridge.py --ffmpeg ffmpeg --vfi <comfyui-frame-interpolation> --k 2 --seams 73,158 src dst
"""
import argparse
import subprocess
import sys

import numpy as np
import torch

SCALES = [16, 8, 4, 2, 1]
FPS = 24


import os as _os
sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))  # python -I leaves the script dir off sys.path
from seq_interp import rgb_to_yuv as _rgb_to_yuv, yuv_to_rgb as _yuv_to_rgb  # matrix-aware (BT.709 since tela 0.5.23)

MATRIX = "bt601"  # set from the source's color_space in main()


def yuv_to_rgb(f, w, h):
    return _yuv_to_rgb(f, w, h, MATRIX)


def rgb_to_yuv(rgb, w, h):
    return _rgb_to_yuv(rgb, w, h, MATRIX)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--vfi", required=True)
    ap.add_argument("--k", type=int, default=2)
    ap.add_argument("--seams", required=True)
    ap.add_argument("src")
    ap.add_argument("dst")
    a = ap.parse_args()
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                            "stream=width,height,nb_read_packets", "-of", "csv=p=0", a.src],
                           capture_output=True, text=True, check=True).stdout.strip().split(",")
    w, h, total = int(probe[0]), int(probe[1]), int(probe[2])
    global MATRIX
    cs = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_space",
                         "-of", "csv=p=0", a.src], capture_output=True, text=True).stdout.strip()
    MATRIX = "bt709" if "709" in cs else "bt601"
    has_audio = bool(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                                     "-of", "csv=p=0", a.src], capture_output=True, text=True).stdout.strip())
    k = a.k
    seams = [int(s) for s in a.seams.split(",") if s.strip()]
    todo = [(s - k, s + k - 1, s - k - 1, s + k) for s in seams if s - k - 1 >= 0 and s + k < total]
    by_end = {i1: (first, last, i0) for first, last, i0, i1 in todo}

    import os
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
    cmd = [a.ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{w}x{h}", "-r", str(FPS), "-i", "-"]
    if has_audio:
        cmd += ["-i", a.src, "-map", "0:v", "-map", "1:a", "-c:a", "copy"]
    cmd += ["-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p"]
    if MATRIX == "bt709":  # keep tela 0.5.23's colour tags
        cmd += ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
                "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709"]  # raw input drops prim/trc otherwise
    cmd += [a.dst]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    window, i = {}, 0
    # RIFE wants sizes divisible by 32 at scale 16: pad, then crop back
    ph, pw = (32 - h % 32) % 32, (32 - w % 32) % 32
    tens = lambda f: torch.nn.functional.pad(torch.from_numpy(yuv_to_rgb(f, w, h)).permute(2, 0, 1)[None].cuda().half(),
                                             (0, pw, 0, ph), mode="replicate")
    try:
        with torch.inference_mode():
            while True:
                buf = dec.stdout.read(size)
                if len(buf) < size:
                    break
                window[i] = np.frombuffer(buf, np.uint8).copy()
                if i in by_end:
                    first, last, i0 = by_end[i]
                    f0, f1 = tens(window[i0]), tens(window[i])
                    for j in range(first, last + 1):
                        t = torch.full((1, 1, 1, 1), (j - i0) / (i - i0), dtype=torch.half, device="cuda")
                        o = model(f0, f1, t, SCALES, True, False).clamp(0, 1)[0, :, :h, :w]
                        window[j] = rgb_to_yuv(o.permute(1, 2, 0).float().cpu().numpy(), w, h)
                old = i - (2 * k + 1)
                if old in window:
                    enc.stdin.write(window.pop(old).tobytes())
                i += 1
            for j in sorted(window):
                enc.stdin.write(window.pop(j).tobytes())
    finally:
        enc.stdin.close()
        dec.stdout.close()
        dec.wait()
        enc.wait()
    if enc.returncode != 0 or i != total:
        sys.exit(f"bridge failed: encoder {enc.returncode}, frames {i}/{total}")
    print(f"{len(todo)} 处接缝，每处重画 {2 * k} 帧")


if __name__ == "__main__":
    main()
