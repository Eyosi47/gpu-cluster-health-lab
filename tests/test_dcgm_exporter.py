import contextlib
from http.client import HTTPConnection
from pathlib import Path
import subprocess
import sys
from threading import Thread
import unittest

from dcgm_exporter import METRICS_CONTENT_TYPE, make_server

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures/dcgm"


def scrape(port, path="/metrics"):
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        return response.status, response.getheader("Content-Type"), response.read()
    finally:
        connection.close()


@contextlib.contextmanager
def serving(fixture):
    with make_server(FIXTURES / fixture, 0) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        worker.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            worker.join(timeout=2)


class ExporterTest(unittest.TestCase):
    def test_normal_and_incident_are_both_reachable(self):
        for fixture, xid in [("normal.json", 0), ("incident.json", 31)]:
            with self.subTest(fixture=fixture), serving(fixture) as port:
                status, mime, body = scrape(port)
                self.assertEqual((status, mime), (200, METRICS_CONTENT_TYPE))
                self.assertIn(b"gpu_lab_synthetic 1\n", body)
                self.assertIn(f'DCGM_FI_DEV_XID_ERRORS{{Hostname="demo-worker",gpu="0"}} {xid}\n'.encode(),
                              body)

    def test_partial_fixture_is_reachable_but_one_expected_gpu_is_absent(self):
        with serving("partial.json") as port:
            status, mime, body = scrape(port)
            self.assertEqual((status, mime), (200, METRICS_CONTENT_TYPE))
            xid_samples = [line for line in body.splitlines()
                           if line.startswith(b"DCGM_FI_DEV_XID_ERRORS{")]
            self.assertEqual(xid_samples, [
                b'DCGM_FI_DEV_XID_ERRORS{Hostname="demo-worker",gpu="1"} 0',
            ])

    def test_stopped_exporter_is_not_a_zero_sample(self):
        with serving("incident.json") as port:
            self.assertEqual(scrape(port)[0], 200)
        with self.assertRaises(ConnectionRefusedError):
            scrape(port)

    def test_does_not_serve_the_fixture_as_a_file(self):
        with serving("normal.json") as port:
            self.assertEqual(scrape(port, "/fixtures/dcgm/normal.json")[0], 404)

    def test_cli_rejects_missing_fixture(self):
        run = subprocess.run([sys.executable, str(ROOT / "dcgm_exporter.py"), "missing.json"],
                             cwd=ROOT, capture_output=True, text=True, timeout=5)
        self.assertEqual(run.returncode, 2)
        self.assertEqual(run.stdout, "")
        self.assertIn("Cannot start demo exporter", run.stderr)
