import importlib.util
import pathlib
import unittest

path = pathlib.Path(__file__).resolve().parents[2] / "scripts/model_factory/preflight.py"
spec = importlib.util.spec_from_file_location("preflight", path)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class AuditTest(unittest.TestCase):
    def fixture(self):
        return {
            "fixed_d": True,
            "root_directory": True,
            "free_bytes": 100 * m.GIB,
            "wsl_version": 2,
            "vhdx": r"D:\aura-model-factory\wsl\ext4.vhdx",
            "vhdx_regular": True,
            "unsafe_paths": [],
            "swap": "disabled",
            "gpus": [{"name": "Synthetic NVIDIA", "memory_mib": 6144}],
        }

    def test_synthetic_success(self):
        self.assertEqual(m.evaluate(self.fixture(), 80 * m.GIB), [])

    def test_unsafe_storage(self):
        for key, value in {
            "fixed_d": False, "root_directory": False, "free_bytes": 0,
            "vhdx": r"C:\wsl\ext4.vhdx",
            "vhdx_regular": False, "unsafe_paths": [r"D:\junction"],
            "swap": "unverified",
        }.items():
            with self.subTest(key=key):
                self.assertTrue(m.evaluate(self.fixture() | {key: value}, 80 * m.GIB))

    def test_gpu_and_wsl_required(self):
        self.assertTrue(m.evaluate(self.fixture() | {"wsl_version": 1}, 0))
        self.assertTrue(m.evaluate(self.fixture() | {"gpus": []}, 0))

    def test_windows_path_traversal_and_aliases_rejected(self):
        for value in (r"D:relative", r"D:\aura-model-factory\..\x.vhdx",
                      r"D:\aura-model-factory-other\x.vhdx",
                      r"\\?\D:\aura-model-factory\x.vhdx",
                      r"D:\aura-model-factory\foo:bar.vhdx",
                      r"D:\aura-model-factory\space.\x.vhdx"):
            with self.subTest(path=value):
                self.assertFalse(m.under_root(value))

    def test_swap_rules(self):
        self.assertEqual(m.swap_mode("[wsl2]\nswap=0\n", lambda p: False), "disabled")
        self.assertEqual(m.swap_mode("[wsl2]\nswap=0\nswap=8GB\n", lambda p: True), "unverified")
        self.assertEqual(m.swap_mode("[wsl2]\nswapFile=D:\\\\aura-model-factory\\\\swap.vhdx", lambda p: True), "verified-d")
        self.assertEqual(m.swap_mode("[wsl2]\nswapFile=D:\\\\aura-model-factory\\\\swap.vhdx", lambda p: False), "unverified")
        self.assertEqual(m.swap_mode("[wsl2]\nswapFile=C:\\\\swap.vhdx", lambda p: True), "unverified")
