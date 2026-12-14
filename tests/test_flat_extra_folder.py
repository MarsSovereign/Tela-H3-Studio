"""Extra model folders that are just a plain folder of .safetensors (no diffusion_models/ loras/ ... inside)."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from studio import model_registry
from tests.test_v0415_features import _write_h3_dit_stub
from tests.test_v0520_adaptation import _write_base_models, _write_dummy_safetensors


def _write_h3_lora(path: Path) -> None:
    _write_dummy_safetensors(path, tensors={
        "blocks.40.attn.qkv_proj.lora_A.weight": {"dtype": "BF16", "shape": [1], "data_offsets": [0, 2]},
        "audio_proj.lora_B.weight": {"dtype": "BF16", "shape": [1], "data_offsets": [0, 2]},
    })
    with open(path, "r+b") as f:
        f.truncate(2 * 1024 * 1024)


class FlatExtraFolderTests(unittest.TestCase):
    def test_flat_folder_contents_are_found_by_category(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prim = root / "models"
            flat = root / "downloads"
            _write_base_models(prim)
            dit = flat / "my_h3_ref2va_int8.safetensors"
            lora = flat / "styles" / "my_h3_style_lora.safetensors"
            _write_h3_dit_stub(dit)
            _write_h3_lora(lora)
            # a nested upscaler VAE used to crash the scan (relative_to the non-existent <root>/vae)
            _write_dummy_safetensors(flat / "upscalers" / "seedvr2_ema_vae.safetensors",
                                     tensors={"encoder.conv_in.weight": {"dtype": "BF16", "shape": [1], "data_offsets": [0, 2]}})

            scan = model_registry.scan_models_directory(prim, gpu_cc=89, extra_roots=[flat], tela_version="0.5.20")

            dits = {Path(d["abs_path"]).resolve() for d in scan["available_dit"]}
            self.assertIn(dit.resolve(), dits)
            loras = {d.get("filename") for d in scan["available_loras"]}
            self.assertIn("styles/my_h3_style_lora.safetensors", loras)
            # the 11 MB DiT is not mistaken for a LoRA, and a real models tree is not treated as flat
            self.assertNotIn("my_h3_ref2va_int8.safetensors", loras)

    def test_real_models_tree_is_not_flattened(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "loras").mkdir()
            self.assertEqual(model_registry._cat_base(root, "diffusion_models"), root / "diffusion_models")
            only_unet = Path(tmp) / "comfy"
            (only_unet / "unet").mkdir(parents=True)
            self.assertEqual(model_registry._cat_base(only_unet, "diffusion_models"), only_unet / "diffusion_models")
            flat = Path(tmp) / "flat"
            flat.mkdir()
            self.assertEqual(model_registry._cat_base(flat, "loras"), flat)
            self.assertEqual(model_registry._cat_base(flat, "refmods"), flat / "refmods")


if __name__ == "__main__":
    unittest.main()
