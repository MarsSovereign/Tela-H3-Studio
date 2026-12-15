"""Local additions on top of upstream's tela v0.5.18 support: DWD cfg gate and doctor text fallback."""

import unittest

from studio import app as studio_app


class CapabilityTests(unittest.TestCase):
    def test_dwd_cfg_gate(self):
        self.assertFalse(studio_app.compute_tela_capabilities("0.5.8")["dwd_cfg_rejected"])
        self.assertTrue(studio_app.compute_tela_capabilities("0.5.18")["dwd_cfg_rejected"])


class DoctorTextFallbackTests(unittest.TestCase):
    def test_parses_text_report(self):
        out = (
            "  .:=#  sfumato - tela doctor  v0.5.18 (abi v5)\n"
            "  .:=#  gpu         RTX 3070 (sm_86) | 14.9 GB / 16.0 GB free | supported\n"
            "  .:=#  build       CUDA 13.4 | l2_hints=on\n"
        )
        data = studio_app._doctor_from_text(out)
        self.assertEqual(data["abi_version"], 5)
        self.assertEqual(data["build"], {"cuda_toolkit": "13.4", "l2_hints": True})
        self.assertEqual(data["gpu"], {"cc": 86, "support": "supported"})
        self.assertIsNone(studio_app._doctor_from_text("tela: error"))


if __name__ == "__main__":
    unittest.main()
