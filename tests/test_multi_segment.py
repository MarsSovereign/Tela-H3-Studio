"""Unit tests for the multi-segment (多段) video mode: studio/segments.py + its app.py hooks."""
from __future__ import annotations

import json
import os
from pathlib import Path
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
