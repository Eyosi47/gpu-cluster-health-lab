"""Serve a validated synthetic DCGM snapshot on loopback for a local demo."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path

from dcgm_snapshot import MAX_BYTES, render

METRICS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


def make_server(snapshot, port):
    with snapshot.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("snapshot exceeds 128 KiB")
    payload = render(json.loads(raw)).encode("utf-8")

    class MetricsHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/metrics":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", METRICS_CONTENT_TYPE)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    return ThreadingHTTPServer(("127.0.0.1", port), MetricsHandler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--port", type=int, default=9400)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("port must be in 0..65535")
    try:
        with make_server(args.snapshot, args.port) as server:
            print(f"http://127.0.0.1:{server.server_port}/metrics", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return
    except (OSError, RecursionError, ValueError) as error:
        parser.exit(2, f"Cannot start demo exporter: {error}\n")


if __name__ == "__main__":
    main()
