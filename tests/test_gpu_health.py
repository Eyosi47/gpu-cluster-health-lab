import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest

from gpu_health import inspect

ROOT = Path(__file__).resolve().parents[1]


class ReadinessTest(unittest.TestCase):
    def run_demo(self, name):
        return subprocess.run(
            [sys.executable, str(ROOT / "gpu_health.py"), str(ROOT / "fixtures" / name)],
            capture_output=True, text=True, check=False,
        )

    def test_healthy_demo(self):
        run = self.run_demo("healthy.json")
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertTrue(report["passed"])
        self.assertEqual(report["gpu_nodes"], 1)
        self.assertEqual(report["nodes"][0]["reason"], "GPU not advertised")

    def test_degraded_demo(self):
        run = self.run_demo("degraded.json")
        self.assertEqual(run.returncode, 1)
        report = json.loads(run.stdout)
        self.assertFalse(report["passed"])
        gpu = report["nodes"][1]
        self.assertTrue(gpu["ready"])
        self.assertEqual((gpu["capacity"], gpu["allocatable"]), (1, 0))
        self.assertEqual(gpu["reason"], "GPU advertised but zero allocatable")

    def test_invalid_cli_input(self):
        run = self.run_demo("missing.json")
        self.assertEqual(run.returncode, 2)
        self.assertIn("Invalid snapshot:", run.stderr)

    def test_no_gpu_nodes(self):
        self.assertFalse(inspect({"kind": "NodeList", "items": []})["passed"])

    def test_cordoned_node(self):
        data = json.loads((ROOT / "fixtures/healthy.json").read_text())
        data["items"][0]["spec"]["unschedulable"] = True
        report = inspect(data)
        self.assertFalse(report["passed"])
        self.assertIn("node cordoned", report["nodes"][1]["reason"])

    def test_invalid_quantity(self):
        data = json.loads((ROOT / "fixtures/healthy.json").read_text())
        invalid = copy.deepcopy(data)
        invalid["items"][0]["status"]["allocatable"]["nvidia.com/gpu"] = "-1"
        with self.assertRaises(ValueError):
            inspect(invalid)
