import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from dcgm_snapshot import render

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures/dcgm"


class SnapshotTest(unittest.TestCase):
    def cli(self, path):
        return subprocess.run([sys.executable, str(ROOT / "dcgm_snapshot.py"), str(path)],
                              capture_output=True, text=True, check=False)

    def test_distinct_profiles(self):
        normal, incident = (self.cli(FIXTURES / name) for name in ("normal.json", "incident.json"))
        for result in (normal, incident):
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("gpu_lab_synthetic 1\n", result.stdout)
            self.assertIn("# TYPE DCGM_FI_DEV_GPU_TEMP gauge", result.stdout)
            self.assertTrue(result.stdout.endswith("\n"))
        for result, xid in ((normal, 0), (incident, 31)):
            self.assertIn(f'DCGM_FI_DEV_XID_ERRORS{{Hostname="demo-worker",gpu="0"}} {xid}\n',
                          result.stdout)

    def test_stable_gpu_order(self):
        snapshot = json.loads((FIXTURES / "normal.json").read_text())
        copy_with_reversed_order = copy.deepcopy(snapshot)
        copy_with_reversed_order["devices"].reverse()
        self.assertEqual(render(snapshot), render(copy_with_reversed_order))

    def test_malformed_snapshot_has_no_partial_output(self):
        snapshot = json.loads((FIXTURES / "normal.json").read_text())
        snapshot["devices"][1]["utilization_pct"] = 101
        with tempfile.TemporaryDirectory() as directory:
            bad = Path(directory) / "bad.json"
            bad.write_text(json.dumps(snapshot))
            result = self.cli(bad)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("invalid utilization_pct", result.stderr)

    def test_rejects_duplicate_gpu_and_unmarked_data(self):
        snapshot = json.loads((FIXTURES / "normal.json").read_text())
        snapshot["devices"].append(snapshot["devices"][0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            render(snapshot)
        with self.assertRaisesRegex(ValueError, "synthetic"):
            render({"devices": snapshot["devices"]})

    def test_rejects_invalid_label_and_nonfinite_metric(self):
        snapshot = json.loads((FIXTURES / "normal.json").read_text())
        snapshot["devices"][0]["temperature_c"] = float("nan")
        with self.assertRaisesRegex(ValueError, "invalid temperature_c"):
            render(snapshot)
        snapshot["devices"][0]["node"] = 'unexpected"label'
        with self.assertRaisesRegex(ValueError, "invalid node label"):
            render(snapshot)
