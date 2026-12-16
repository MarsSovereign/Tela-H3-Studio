"""Unit tests for the multi-segment (多段) video mode: studio/segments.py + its app.py hooks."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import types
import unittest
from unittest.mock import patch
import zipfile

from fastapi.testclient import TestClient

from studio import app as studio_app
from studio import segments


class SnapAndInjectTests(unittest.TestCase):
    def test_snap_ctx_rounds_to_nearest_17k_plus_5(self) -> None:
        for raw, want in ((0, 5), (5, 5), (22, 22), (30, 22), (31, 39), (39, 39), ("bad", 22), (None, 22)):
            self.assertEqual(segments.snap_ctx(raw), want, raw)

    def test_inject_cmd_drops_owned_flags_and_puts_continuation_before_output(self) -> None:
        cmd = ["tela", "render", "--window-frames", "121", "--prompt", "@p.txt", "-o", "out.mp4"]
        out = segments.inject_cmd(cmd, {"drop": ["--window-frames"], "canvas": "c.mp4", "mask": "m.mp4",
                                        "audio": "a.wav:0s-917ms", "extra_refs": ["img.png:match"]})
        self.assertNotIn("--window-frames", out)
        self.assertNotIn("121", out)
        self.assertEqual(out[-2:], ["-o", "out.mp4"])
        for flag, val in (("--canvas", "c.mp4"), ("--mask", "m.mp4"), ("--audio", "a.wav:0s-917ms"), ("--ref", "img.png:match")):
            self.assertEqual(out[out.index(flag) + 1], val)


class ProjectPackTests(unittest.TestCase):
    def test_export_then_import_restores_media_and_dedupes_shared_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            img = tmp_p / "hero.png"
            img.write_bytes(b"\x89PNG fake")
            wav = tmp_p / "drive.wav"
            wav.write_bytes(b"RIFF fake")
            ui = {
                "name": "Pack test", "projectId": "p1",
                "pub": {"prompt": "shared", "assets": [{"id": "a1", "kind": "image", "path": str(img), "name": "hero.png"}]},
                "segs": [
                    {"id": "s1", "prompt": "<Picture 1> walks", "assets": [{"id": "a2", "kind": "audio", "path": str(wav), "name": "drive.wav"}],
                     "first": {"path": str(img), "name": "hero.png"}, "out": {"raw_url": "/x"}},
                    {"id": "s2", "prompt": "", "assets": [{"id": "a3", "kind": "image", "path": str(tmp_p / "gone.png"), "name": "gone.png"}]},
                ],
            }
            res = segments.export_pack(ui, tmp_p / "packs")
            self.assertEqual(res["files"], 2)  # hero.png is used twice but stored once
            self.assertEqual(res["missing"], ["gone.png"])
            with zipfile.ZipFile(res["path"]) as zf:
                names = set(zf.namelist())
                project = json.loads(zf.read("project.json"))
            self.assertIn("shared_params/Picture1.png", names)
            self.assertIn("segments/01/Audio1.wav", names)
            self.assertNotIn("out", project["segs"][0])  # rendered results are machine-specific, never packed
            self.assertTrue(all(n.isascii() for n in names))

            stored: dict[str, bytes] = {}

            def store(name: str, data: bytes) -> dict[str, str]:
                stored[name] = data
                return {"path": str(tmp_p / "uploads" / name), "url": f"/outputs/uploads/{name}"}

            back = segments.import_pack(Path(res["path"]), store)
            self.assertEqual(back["files"], 2)
            self.assertIn("gone.png", back["missing"])
            seg1 = back["ui"]["segs"][0]
            self.assertEqual(seg1["first"]["path"], back["ui"]["pub"]["assets"][0]["path"])
            self.assertEqual(stored["hero.png"], b"\x89PNG fake")
            self.assertEqual(stored["drive.wav"], b"RIFF fake")

    def test_import_rejects_unsafe_and_foreign_packs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            evil = tmp_p / "evil.zip"
            with zipfile.ZipFile(evil, "w") as zf:
                zf.writestr("../x.txt", "x")
                zf.writestr("pack.json", "{}")
                zf.writestr("project.json", "{}")
            other = tmp_p / "other.zip"
            with zipfile.ZipFile(other, "w") as zf:
                zf.writestr("pack.json", json.dumps({"format": "something-else"}))
                zf.writestr("project.json", "{}")
            junk = tmp_p / "junk.zip"
            junk.write_bytes(b"not a zip")
            for bad in (evil, other, junk):
                with self.assertRaises(ValueError, msg=bad.name):
                    segments.import_pack(bad, lambda n, d: {"path": "", "url": ""})


class ProgressTests(unittest.TestCase):
    def _run(self, exc: Exception, canceled: bool) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            req = types.SimpleNamespace(seq={"project_id": "t", "segments": [{"id": "a"}, {"id": "b"}]})

            def fake(req, cfg, doc, deps, prog):
                prog.seg("a", "rendered")
                prog.seg("b", "running")
                raise exc

            with patch.object(segments, "_run_sequence", fake):
                with self.assertRaises(type(exc)):
                    segments.run_sequence(req, {}, {}, {"output_dir": Path(tmp), "canceled": lambda: canceled})
            return json.loads((Path(tmp) / segments.SEQ_SUBDIR / "t" / "progress.json").read_text(encoding="utf-8"))

    def test_user_stop_is_reported_as_canceled_not_failed(self) -> None:
        d = self._run(RuntimeError("boom"), canceled=True)
        self.assertFalse(d["running"])
        self.assertEqual(d["error"], "canceled")
        self.assertEqual(d["segs"], {"a": {"state": "rendered"}, "b": {"state": "canceled", **{k: v for k, v in d["segs"]["b"].items() if k != "state"}}})

    def test_failure_keeps_a_short_reason_without_the_tela_command_line(self) -> None:
        d = self._run(RuntimeError("视频生成失败：C:\\x\\tela.exe render --checkpoint a.safetensors --quant dit=int8"), canceled=False)
        self.assertEqual(d["stage"], "error")
        self.assertNotIn("--checkpoint", d["error"])
        self.assertEqual(d["segs"]["b"]["state"], "error")


class RifeDiscoveryTests(unittest.TestCase):
    def test_found_next_to_a_comfyui_models_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "ComfyUI_portable"
            models = base / "ComfyUI" / "models"
            models.mkdir(parents=True)
            ckpt = base / "ComfyUI" / "custom_nodes" / "comfyui-frame-interpolation" / "ckpts" / "rife" / "rife426.pth"
            ckpt.parent.mkdir(parents=True)
            ckpt.write_bytes(b"x")
            exe = base / "python_embeded" / ("python.exe" if os.name == "nt" else "bin/python")
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"x")
            with patch.dict(os.environ, {"TELA_RIFE_PYTHON": "", "TELA_RIFE_VFI_DIR": ""}):
                py, vfi = segments.find_rife([str(models)])
            self.assertEqual(Path(py), exe.resolve())
            self.assertEqual(Path(vfi), ckpt.parents[2].resolve())

    def test_missing_rife_means_bridge_is_skipped_not_failed(self) -> None:
        logs: list[str] = []
        with patch.dict(os.environ, {"TELA_RIFE_PYTHON": "", "TELA_RIFE_VFI_DIR": ""}):
            ok = segments.bridge_seams("ffmpeg", Path("in.mp4"), Path("out.mp4"), [73], log=logs.append, model_roots=[])
        self.assertFalse(ok)
        self.assertTrue(any("RIFE" in m for m in logs))


class VersionTests(unittest.TestCase):
    def test_old_single_result_manifest_becomes_one_version_keyed_by_fingerprint(self) -> None:
        takes, active = segments.seg_takes({"fp": "abc", "raw": "x.mp4", "body": "x_body.mp4", "ctx": 22, "frames": 56})
        self.assertEqual(active, "abc")  # successors keep their fingerprints: they were chained on "abc"
        self.assertEqual([t["key"] for t in takes], ["abc"])

    def test_select_switches_main_line_and_status_lists_every_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / segments.SEQ_SUBDIR / "p1"
            proj.mkdir(parents=True)
            for n in (1, 2):
                (proj / f"s{n}.mp4").write_bytes(b"x")
            takes = [{"key": "fpA", "fp": "fpA", "raw": str(proj / "s1.mp4"), "seed": 1},
                     {"key": "fpA#2", "fp": "fpA", "raw": str(proj / "s2.mp4"), "seed": 2, "reroll": True}]
            (proj / "manifest.json").write_text(json.dumps({"sA": {"fp": "fpA", "raw": takes[1]["raw"], "takes": takes,
                                                                  "active": "fpA#2"}}), encoding="utf-8")
            with patch.object(studio_app, "OUTPUT_DIR", Path(tmp)):
                client = TestClient(studio_app.app)
                st = client.get("/api/seq/status", params={"project_id": "p1"}).json()["segments"][0]
                self.assertEqual(st["active"], "fpA#2")
                self.assertEqual([t["n"] for t in st["takes"]], [1, 2])
                r = client.post("/api/seq/take/select", json={"project_id": "p1", "seg_id": "sA", "key": "fpA"})
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual(client.get("/api/seq/status", params={"project_id": "p1"}).json()["segments"][0]["active"], "fpA")
                bad = client.post("/api/seq/take/select", json={"project_id": "p1", "seg_id": "sA", "key": "nope"})
                self.assertEqual(bad.status_code, 400)
            man = json.loads((proj / "manifest.json").read_text(encoding="utf-8"))["sA"]
            self.assertEqual(man["raw"], takes[0]["raw"])  # the main-line fields follow the chosen version
            self.assertEqual(len(man["takes"]), 2)  # nothing is deleted by switching


class SeamDirectionTests(unittest.TestCase):
    def test_order_puts_each_segment_after_what_it_hangs_on(self) -> None:
        S = lambda **k: k  # noqa: E731
        # 0 ↓ 1, 2 is a Bridge (↓ from 1, ↑ to 3), 4 is a Before of 5 (↑), 5 hard cut from 3
        segs = [S(), S(continue_prev=True), S(continue_prev=True, continue_next=True), S(), S(continue_next=True), S()]
        order = segments.seq_order(segs)
        self.assertEqual(sorted(order), list(range(6)))
        pos = {i: k for k, i in enumerate(order)}
        self.assertLess(pos[0], pos[1])
        self.assertLess(pos[1], pos[2])
        self.assertLess(pos[3], pos[2])
        self.assertLess(pos[5], pos[4])
        # Before of a Before: 0 ↑ 1 ↑ 2
        self.assertEqual(segments.seq_order([S(continue_next=True), S(continue_next=True), S()]), [2, 1, 0])

    def test_a_seam_set_both_ways_is_refused(self) -> None:
        with self.assertRaises(RuntimeError):
            segments.seq_order([{"continue_next": True}, {"continue_prev": True}])

    def test_body_span_drops_locked_ends_and_never_cuts_an_end_a_neighbour_is_locked_onto(self) -> None:
        span = segments.body_span
        self.assertEqual(span(90, 22, 0, 48, False, need_start=False, need_end=False), (22, 70))  # forward: cut the end
        self.assertEqual(span(90, 22, 0, 48, False, need_start=False, need_end=True), (22, 90))   # next continues us
        self.assertEqual(span(90, 0, 22, 48, False, need_start=False, need_end=False), (20, 68))  # Before: cut the start
        self.assertEqual(span(107, 22, 22, 48, False, need_start=False, need_end=False), (22, 85))  # Bridge: no cut
        self.assertEqual(span(90, 0, 22, 48, False, need_start=True, need_end=False), (0, 68))    # both ends fixed
        self.assertEqual(span(90, 22, 0, 48, True, need_start=False, need_end=False), (22, 90))   # keep tail

    def test_children_and_kept_marks_follow_every_source_of_a_bridge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "p"
            proj.mkdir()
            for n in ("a", "c", "b"):
                (proj / f"{n}.mp4").write_bytes(b"x")
            man = {"sA": {"raw": str(proj / "a.mp4"), "active": "A", "takes": [{"key": "A", "raw": str(proj / "a.mp4"), "no": 1}]},
                   "sC": {"raw": str(proj / "c.mp4"), "active": "C", "takes": [{"key": "C", "raw": str(proj / "c.mp4"), "no": 1}]},
                   "sB": {"raw": str(proj / "b.mp4"), "active": "B", "takes": [{"key": "B", "raw": str(proj / "b.mp4"), "no": 1,
                          "prev_key": "A", "srcs": [{"key": "A", "sid": "sA", "no": 1, "dir": "prev"},
                                                    {"key": "C", "sid": "sC", "no": 1, "dir": "next"}]}]}}
            (proj / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
            self.assertEqual([t["key"] for _s, t in segments.take_children(man, {"C"})], ["B"])  # the tail source counts
            segments.delete_take(proj, Path(tmp) / "videos", "sC", "C", cascade=False)
            kept = json.loads((proj / "manifest.json").read_text(encoding="utf-8"))["sB"]["takes"][0]
            self.assertEqual(kept["srcs"][1], {"key": "C", "sid": "sC", "no": 1, "dir": "next"})
            self.assertTrue((proj / "b.mp4").is_file())
            segments.delete_take(proj, Path(tmp) / "videos", "sA", "A", cascade=True)
            self.assertFalse((proj / "b.mp4").is_file())


class DeleteVersionTests(unittest.TestCase):
    """Two segments: sA has #1 and #2; sB #1 continues from sA#1, sB #2 from sA#2. A clip of sB #1 sits in videos/."""

    def _project(self, tmp: str) -> Path:
        proj = Path(tmp) / segments.SEQ_SUBDIR / "p1"
        proj.mkdir(parents=True)
        vids = Path(tmp) / "videos"
        vids.mkdir()
        for n in ("a1", "a2", "b1", "b2"):
            (proj / f"{n}.mp4").write_bytes(b"x")
            (proj / f"{n}_body.mp4").write_bytes(b"x")
        r = lambda n: str(proj / f"{n}.mp4")  # noqa: E731
        man = {
            "sA": {"raw": r("a2"), "active": "A2", "takes": [
                {"key": "A1", "fp": "A1", "raw": r("a1"), "body": str(proj / "a1_body.mp4")},
                {"key": "A2", "fp": "A2", "raw": r("a2"), "body": str(proj / "a2_body.mp4")}]},
            "sB": {"raw": r("b1"), "active": "B1", "takes": [
                {"key": "B1", "fp": "B1", "raw": r("b1"), "prev_key": "A1"},
                {"key": "B2", "fp": "B2", "raw": r("b2"), "prev_key": "A2"}]},
        }
        (proj / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        (vids / "proj_第2段.mp4").write_bytes(b"x")  # old-style clip: found through seq_segments + its name
        (vids / "proj_第2段.meta.json").write_text(json.dumps({"seq_segments": [
            {"id": "sA", "index": 0, "raw": r("a1")}, {"id": "sB", "index": 1, "raw": r("b1")}]}), encoding="utf-8")
        (vids / "proj_第1段.mp4").write_bytes(b"x")  # new-style clip of sA #2: must survive
        (vids / "proj_第1段.meta.json").write_text(json.dumps({"seq_take": {"raw": r("a2")}}), encoding="utf-8")
        return proj

    def test_keep_children_marks_them_as_continuing_from_a_deleted_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = self._project(tmp)
            with patch.object(studio_app, "OUTPUT_DIR", Path(tmp)):
                client = TestClient(studio_app.app)
                st = {s["id"]: s for s in client.get("/api/seq/status", params={"project_id": "p1"}).json()["segments"]}
                self.assertEqual([(t["n"], t["prev_sid"], t["prev_no"], t["prev_gone"]) for t in st["sB"]["takes"]],
                                 [(1, "sA", 1, False), (2, "sA", 2, False)])
                res = client.post("/api/seq/take/delete", json={"project_id": "p1", "seg_id": "sA", "key": "A1"}).json()
                self.assertEqual(res["deleted"], [{"seg_id": "sA", "no": 1}])
                self.assertEqual(res["outputs"], [])  # the clip was of sB #1, which is kept
                st = {s["id"]: s for s in client.get("/api/seq/status", params={"project_id": "p1"}).json()["segments"]}
            self.assertEqual([t["n"] for t in st["sA"]["takes"]], [2])  # numbers stay, #2 is not renumbered
            b1 = st["sB"]["takes"][0]
            self.assertEqual((b1["n"], b1["prev_sid"], b1["prev_no"], b1["prev_gone"]), (1, "sA", 1, True))
            self.assertFalse((proj / "a1.mp4").exists())
            self.assertFalse((proj / "a1_body.mp4").exists())

    def test_cascade_deletes_children_their_clips_and_moves_the_main_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = self._project(tmp)
            res = segments.delete_take(proj, Path(tmp) / "videos", "sA", "A1", cascade=True)
            self.assertEqual(sorted((d["seg_id"], d["no"]) for d in res["deleted"]), [("sA", 1), ("sB", 1)])
            self.assertEqual(res["outputs"], ["proj_第2段.mp4"])
            self.assertEqual(res["main_changed"], ["sB"])  # sB's main was #1
            man = json.loads((proj / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(man["sB"]["active"], "B2")
            self.assertEqual(man["sB"]["raw"], str(proj / "b2.mp4"))
            self.assertTrue((Path(tmp) / "videos" / "proj_第1段.mp4").exists())
            # deleting the last version of a segment removes the segment's entry
            segments.delete_take(proj, Path(tmp) / "videos", "sB", "B2", cascade=False)
            self.assertNotIn("sB", json.loads((proj / "manifest.json").read_text(encoding="utf-8")))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
class BeforeCanvasTests(unittest.TestCase):
    def test_before_canvas_puts_the_next_opening_at_the_end_and_masks_only_the_new_part(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            nxt = tmp_p / "next.mp4"  # 40 frames: frame k has brightness 5*k, plus a tone
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:s=64x64:r=24:d=2",
                            "-f", "lavfi", "-i", "sine=f=440:d=2", "-vf", "geq=lum='5*N':cb=128:cr=128",
                            "-frames:v", "40", "-c:v", "libx264", "-crf", "0", "-pix_fmt", "yuv420p", "-shortest", str(nxt)], check=True)
            canvas, mask = segments.build_canvas_before("ffmpeg", "ffprobe", nxt, 22, 73, tmp_p / "c.mp4")
            self.assertEqual(segments.probe("ffprobe", canvas)["frames"], 73)
            self.assertEqual(segments.probe("ffprobe", mask)["frames"], 73)

            def luma(path: Path, n: int) -> float:
                raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"select=eq(n\\,{n})", "-frames:v", "1",
                                      "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
                return sum(raw) / len(raw)
            self.assertAlmostEqual(luma(canvas, 51), 0, delta=3)       # first locked frame = next frame 0
            self.assertAlmostEqual(luma(canvas, 72), 5 * 21, delta=3)  # last = next frame 21
            self.assertAlmostEqual(luma(canvas, 10), 0, delta=3)       # lead-in = clone of next frame 0
            self.assertGreater(luma(mask, 50), 240)  # generate
            self.assertLess(luma(mask, 51), 15)      # keep
            # Bridge: prev's last 22 frames open, next's first 22 close, 30 new frames between
            canvas, mask = segments.build_canvas_span("ffmpeg", "ffprobe", (nxt, 22), (nxt, 22), 74, tmp_p / "b.mp4")
            self.assertEqual(segments.probe("ffprobe", canvas)["frames"], 74)
            self.assertAlmostEqual(luma(canvas, 0), luma(nxt, 18), delta=3)   # prev frame 18 (= 40 - 22)
            self.assertAlmostEqual(luma(canvas, 21), luma(nxt, 39), delta=3)
            self.assertAlmostEqual(luma(canvas, 52), 0, delta=3)       # next frame 0
            self.assertLess(luma(mask, 21), 15)
            self.assertGreater(luma(mask, 22), 240)
            self.assertGreater(luma(mask, 51), 240)
            self.assertLess(luma(mask, 52), 15)


class OutputTests(unittest.TestCase):
    def test_normal_run_outputs_only_the_segments_that_ran_without_joining(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            out_root = tmp_p / "videos"
            out_root.mkdir()
            bodies = []
            for n in (1, 2):
                b = tmp_p / f"seg{n}_body.mp4"
                b.write_bytes(f"clip{n}".encode())
                bodies.append(b)
            segs = [{"id": "a", "run": False, "prompt": "one"}, {"id": "b", "run": True, "prompt": "two"}]
            results = [{"id": "a", "index": 0, "status": "cached", "body": str(bodies[0])},
                       {"id": "b", "index": 1, "status": "rendered", "body": str(bodies[1])}]
            base = types.SimpleNamespace(checkpoint="ck", lora="none", seed=1)
            req = types.SimpleNamespace(model_dump=lambda: {})
            deps = {"resolve_out_path": lambda root, _n, default, _e: root / default, "write_meta": lambda *a: None,
                    "outputs_url": lambda p: "/outputs/videos/" + p.name}
            with patch.object(segments, "probe", return_value={"frames": 34, "width": 512, "height": 512}):
                res = segments._emit_segments(req, base, segs, results, "proj", out_root, deps, "ffprobe", lambda m: None, "p")
            self.assertEqual(sorted(p.name for p in out_root.iterdir()), ["proj_第2段.mp4"])  # segment 1 did not run
            self.assertEqual((out_root / "proj_第2段.mp4").read_bytes(), b"clip2")
            self.assertEqual(res["name"], "proj_第2段.mp4")
            with self.assertRaises(RuntimeError):
                segments._emit_segments(req, base, [dict(s, run=False) for s in segs], results, "proj", out_root, deps,
                                        "ffprobe", lambda m: None, "p")

    def test_custom_output_name_wins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            out_root = tmp_p / "videos"
            out_root.mkdir()
            results, segs = [], []
            for n in (1, 2):
                b = tmp_p / f"seg{n}_body.mp4"
                b.write_bytes(f"clip{n}".encode())
                segs.append({"id": str(n), "run": True, "prompt": str(n)})
                results.append({"id": str(n), "index": n - 1, "status": "rendered", "body": str(b)})
            req = types.SimpleNamespace(model_dump=lambda: {})
            deps = {"resolve_out_path": lambda root, raw, default, _e: root / ((raw + ".mp4") if raw else default),
                    "write_meta": lambda *a: None, "outputs_url": lambda p: "/outputs/videos/" + p.name}
            with patch.object(segments, "probe", return_value={"frames": 34, "width": 512, "height": 512}):
                one = types.SimpleNamespace(checkpoint="ck", lora="none", seed=1, out_name="ep01.mp4")
                segments._emit_segments(req, one, [segs[0], dict(segs[1], run=False)], results, "proj", out_root, deps,
                                        "ffprobe", lambda m: None, "p")
                two = types.SimpleNamespace(checkpoint="ck", lora="none", seed=1, out_name="ep02")
                segments._emit_segments(req, two, segs, results, "proj", out_root, deps, "ffprobe", lambda m: None, "p")
            self.assertEqual(sorted(p.name for p in out_root.iterdir()), ["ep01.mp4", "ep02_第1段.mp4", "ep02_第2段.mp4"])


class AppHookTests(unittest.TestCase):
    def test_video_request_accepts_a_sequence_and_status_route_exists(self) -> None:
        req = studio_app.VideoGenReq(video_submode="seq", seq={"project_id": "x", "segments": [{"id": "s1"}]})
        self.assertEqual(req.seq["project_id"], "x")
        self.assertIsNone(req.seg_inject)
        with tempfile.TemporaryDirectory() as tmp, patch.object(studio_app, "OUTPUT_DIR", Path(tmp)):
            r = TestClient(studio_app.app).get("/api/seq/status", params={"project_id": "x"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["segments"], [])
        self.assertIsNone(r.json()["progress"])


if __name__ == "__main__":
    unittest.main()
