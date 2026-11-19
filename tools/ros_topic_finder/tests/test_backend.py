"""Dependency/metadata behavior without network, ROS, CUDA or native LLM installs."""

import configparser
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ros_topic_finder import backend
from ros_topic_finder.cli import main, make_parser
from ros_topic_finder.llm import MODELS


class BackendTests(unittest.TestCase):
    def test_cuda_13_driver_selects_cu130(self):
        with patch("ros_topic_finder.backend.driver_cuda_version", return_value=(13, 0)):
            self.assertEqual(backend.wheel_choice("gpu", "auto"), "cu130")
            self.assertEqual(backend.wheel_choice("cpu", "auto"), "cpu")

    def test_driver_cuda_is_not_nvcc_toolkit(self):
        class MockResult:
            stdout = "NVIDIA-SMI 580.95.05   Driver Version: 580.95.05 CUDA Version: 13.0"
            returncode = 0
        with patch("ros_topic_finder.backend.shutil.which", return_value="/usr/bin/nvidia-smi"), \
                patch("ros_topic_finder.backend.subprocess.run", return_value=MockResult()):
            self.assertEqual(backend.driver_cuda_version(), (13, 0))

    def test_invalid_cuda_and_missing_driver_do_not_fallback(self):
        with self.assertRaises(backend.BackendError):
            backend.wheel_choice("gpu", "cu999")
        with patch("ros_topic_finder.backend.driver_cuda_version", return_value=None):
            with self.assertRaisesRegex(backend.BackendError, "nvidia-smi"):
                backend.wheel_choice("gpu", "auto")

    def test_dry_run_does_not_call_pip(self):
        with patch("ros_topic_finder.backend.subprocess.run") as subprocess_call:
            backend.install_backend("gpu", "cu130", dry_run=True)
            subprocess_call.assert_not_called()

    def test_source_gpu_requires_nvcc(self):
        with patch("ros_topic_finder.backend.shutil.which", return_value=None):
            with self.assertRaisesRegex(backend.BackendError, "nvcc"):
                backend.install_backend("gpu", "cu130", source=True)

    def test_cli_backend_without_ros_scan(self):
        parsed = make_parser().parse_args(["backend", "install", "--device", "gpu", "--cuda", "cu130", "--dry-run"])
        self.assertEqual(parsed.command, "backend")
        with patch("ros_topic_finder.cli.install_backend") as run:
            self.assertEqual(main(["backend", "install", "--device", "gpu", "--cuda", "cu130", "--dry-run"]), 0)
            run.assert_called_once_with("gpu", "cu130", False, True)

    def test_packaging_metadata_complete(self):
        root = Path(__file__).resolve().parents[1]
        cfg = configparser.ConfigParser()
        self.assertTrue(cfg.read(root / "setup.cfg"))
        self.assertEqual(cfg["metadata"]["name"], "ros-topic-finder")
        self.assertEqual(cfg["metadata"]["version"], "0.2.0")
        self.assertIn("ros-topic-finder", cfg["options.entry_points"]["console_scripts"])
        self.assertTrue((root / "ros_topic_finder/static/index.html").exists())
        self.assertTrue((root / "setup.py").exists())

    def test_model_choices(self):
        self.assertIn("small", MODELS)
        self.assertIn("better", MODELS)
        self.assertIn("large", MODELS)


if __name__ == "__main__":
    unittest.main()
