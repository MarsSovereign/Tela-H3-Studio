"""Local: latent two-stage upscale, ComfyUI SelfLift style — canvas = output, stage 1 = canvas × ratio."""
import tempfile
import unittest
from pathlib import Path

from studio import app as studio_app
from studio import local_ext
from tests.test_v0520_adaptation import _cfg, _doc, _write_base_models, _write_latent_upscaler_stub


class LatentSelfLiftSizingTests(unittest.TestCase):
    def test_split_sizes(self):
        class R:
            latent_upscaler = "auto"
            latent_upscaler_ratio = 0.5
            latent_upscaler_size = ""
        self.assertEqual(local_ext.latent_split_sizes(R, "1312x736"), ("672x384", "1312x736"))
        R.latent_upscaler = "off"
        self.assertEqual(local_ext.latent_split_sizes(R, "1312x736"), ("1312x736", ""))
        R.latent_upscaler, R.latent_upscaler_size = "auto", "1920x1088"  # explicit size keeps the old meaning
        self.assertEqual(local_ext.latent_split_sizes(R, "1312x736"), ("1312x736", ""))

    def _plan(self, kind, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_base_models(mdir)
            _write_latent_upscaler_stub(mdir / "latent_upscale_models" / "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors")
            cfg, doc = _cfg(mdir), _doc("0.5.20")
            if kind == "video":
                req = studio_app.VideoGenReq(prompt="Snowy courtyard", aspect="16:9", mp="0.98", lora="none", **kw)
                return studio_app.compile_video_plan(req, cfg, doc, is_preview=True)
            req = studio_app.SwapGenReq(swap_engine="ref2va", guide_video="<guide_video>", role_image="<role>",
                                        aspect="16:9", mp="0.98", lora="none", **kw)
            return studio_app.compile_swap_plan(req, cfg, doc, is_preview=True)

    def test_video_split_canvas_is_output(self):
        plan = self._plan("video", latent_upscaler="auto", latent_upscaler_mode="split", steps=10,
                          latent_upscaler_s2=3, latent_upscaler_ratio=0.5)
        cmd = plan["cmd"]
        canvas = studio_app.resolve_video_size("16:9", "0.98", "")
        small, out = local_ext.latent_split_sizes(
            type("R", (), {"latent_upscaler": "auto", "latent_upscaler_ratio": 0.5, "latent_upscaler_size": ""}), canvas)
        self.assertEqual(out, canvas)
        self.assertEqual(cmd[cmd.index("--size") + 1], small)
        spec = cmd[cmd.index("--latent-upscaler") + 1]
        self.assertIn(":7+3", spec)
        self.assertIn(f":size={canvas}", spec)
        self.assertEqual(plan["effective"]["stage2_size"], canvas)

    def test_refine_also_uses_canvas_as_output(self):
        plan = self._plan("video", latent_upscaler="auto", latent_upscaler_mode="refine", latent_upscaler_ratio=0.75)
        canvas = studio_app.resolve_video_size("16:9", "0.98", "")
        spec = plan["cmd"][plan["cmd"].index("--latent-upscaler") + 1]
        self.assertIn(f":size={canvas}", spec)
        self.assertNotEqual(plan["cmd"][plan["cmd"].index("--size") + 1], canvas)


if __name__ == "__main__":
    unittest.main()
