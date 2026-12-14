"""Model scan: kohya-format H3 LoRAs are accepted, ComfyUI grouped w4/w6 text encoders are rejected."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from studio import model_registry
from tests.test_v0520_adaptation import _write_dummy_safetensors


def _t(end: int) -> dict:
    return {"dtype": "F16", "shape": [1], "data_offsets": [end - 2, end]}


class KohyaH3LoraTests(unittest.TestCase):
    def test_kohya_h3_lora_without_h3_hint_in_name_is_valid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "loras" / "M3_Unlocked_v2.safetensors"
            _write_dummy_safetensors(p, tensors={
                "lora_unet_blocks_0_attn_qkv_proj.lora_down.weight": _t(2),
                "lora_unet_blocks_0_attn_qkv_proj.lora_up.weight": _t(4),
                "lora_unet_blocks_0_mlp_fc1.lora_down.weight": _t(6),
                "lora_unet_audio_patch_proj.lora_down.weight": _t(8),
            })
            res = model_registry.inspect_h3_lora_header(p)
            self.assertTrue(res["is_h3_family"], res)
            self.assertTrue(res["valid_tela_lora"], res)

    def test_kohya_lora_of_another_model_is_still_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "loras" / "some_sdxl_style.safetensors"
            _write_dummy_safetensors(p, tensors={
                "lora_unet_down_blocks_0_attentions_0_proj_in.lora_down.weight": _t(2),
                "lora_unet_mid_block_attentions_0_proj_out.lora_up.weight": _t(4),
            })
            self.assertFalse(model_registry.inspect_h3_lora_header(p)["valid_tela_lora"])


class GroupedTextEncoderTests(unittest.TestCase):
    def test_weight_s_rel_encoder_is_marked_unsupported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "text_encoders" / "qwen3_vl_minimax_h3_w4.safetensors"
            _write_dummy_safetensors(p, tensors={
                "model.layers.0.mlp.down_proj.weight": _t(2),
                "model.layers.0.mlp.down_proj.weight_s_rel": _t(4),
            })
            res = model_registry.inspect_text_encoder_header(p)
            self.assertTrue(res["is_h3"])
            self.assertFalse(res["valid"])
            self.assertIn("weight_s_rel", res["reason"])


if __name__ == "__main__":
    unittest.main()
