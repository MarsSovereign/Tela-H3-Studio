"""Ideogram 4.6 reads Qwen3-VL-8B: the scan lists the 8B files and a run names the one it uses."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from studio import local_ext


class IdeogramTextEncoderTests(unittest.TestCase):
    def _scan(self, names: list[str]) -> dict:
        tmp = Path(tempfile.mkdtemp())
        te = tmp / "text_encoders"
        te.mkdir()
        for n in names:
            (te / n).write_bytes(b"x")
        with patch.object(local_ext, "_local_model_roots", return_value=[tmp]):
            return local_ext.ideogram_scan({})

    def test_scan_lists_only_8b_files_int8_first(self) -> None:
        scan = self._scan(["qwen3vl_8b_bf16.safetensors", "qwen3vl_32b_minimax_h3_int4.safetensors",
                           "qwen3vl_8b_int8_convrot.safetensors"])
        self.assertEqual([t["filename"] for t in scan["text_encoders"]],
                         ["qwen3vl_8b_int8_convrot.safetensors", "qwen3vl_8b_bf16.safetensors"])
        self.assertTrue(scan["has_text_encoder"])

    def test_a_32b_pick_is_never_used_and_an_8b_pick_is(self) -> None:
        scan = self._scan(["qwen3vl_8b_int8_convrot.safetensors", "qwen3vl_8b_bf16.safetensors"])
        pick = local_ext.ideogram_text_encoder
        self.assertEqual(pick(scan, "qwen3vl_32b_minimax_h3_int4.safetensors")["filename"], "qwen3vl_8b_int8_convrot.safetensors")
        self.assertEqual(pick(scan, "")["filename"], "qwen3vl_8b_int8_convrot.safetensors")
        self.assertEqual(pick(scan, "qwen3vl_8b_bf16.safetensors")["filename"], "qwen3vl_8b_bf16.safetensors")

    def test_no_8b_file_is_reported_missing(self) -> None:
        scan = self._scan(["qwen3vl_32b_minimax_h3_int4.safetensors"])
        self.assertEqual(scan["text_encoders"], [])
        self.assertIsNone(local_ext.ideogram_text_encoder(scan, ""))
        self.assertTrue(any("qwen3vl_8b" in m for m in scan["missing"]))


if __name__ == "__main__":
    unittest.main()
