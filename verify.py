"""Run the existing portfolio lab regression suites from one entry point."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
PROMTOOL_VERSION = "3.5.3"
SUITES = (
    "tests",
    "infrastructure-telemetry/tests",
    "network-ipam/tests",
    "recovery-handoff/tests",
)


def resolve_promtool(command):
    path = shutil.which(command)
    if not path:
        raise ValueError(f"promtool not found: {command}. Install {PROMTOOL_VERSION} or use --python-only.")
    path = str(Path(path).resolve())
    result = subprocess.run([path, "--version"], cwd=ROOT, text=True,
                            capture_output=True, timeout=10)
    version = re.search(r"^promtool, version ([^\s]+)", result.stdout, re.MULTILINE)
    if result.returncode or not version or version.group(1) != PROMTOOL_VERSION:
        raise ValueError(f"Expected promtool {PROMTOOL_VERSION}; check {path} or use --python-only.")
    return path


def checks(promtool=None):
    for suite in SUITES:
        yield f"Python: {suite}", [sys.executable, "-m", "unittest", "discover", "-s", suite, "-v"]
    if promtool:
        yield "Prometheus configuration", [promtool, "check", "config", "monitoring/prometheus.yml"]
        yield "Prometheus rule scenarios", [promtool, "test", "rules", "monitoring/gpu-alerts.test.yml"]


def run_checks(promtool=None):
    for label, cmd in checks(promtool):
        print(f"==> {label}", flush=True)
        result = subprocess.run(cmd, cwd=ROOT)
        if result.returncode != 0:
            print(f"FAILED: {label} (exit {result.returncode}); remaining checks not run.",
                  file=sys.stderr)
            return 1
    if promtool:
        print("PASS: all Python suites and Prometheus checks.")
    else:
        print("PASS: all Python suites. Prometheus checks explicitly skipped.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--python-only", action="store_true",
                           help="Run Python suites only; explicitly skip Prometheus checks.")
    selection.add_argument("--promtool", default="promtool",
                           help=f"Path to promtool {PROMTOOL_VERSION} (default: find on PATH).")
    args = parser.parse_args(argv)
    if sys.version_info < (3, 10):
        print("Python 3.10 or newer is required.", file=sys.stderr)
        return 2
    try:
        promtool = None if args.python_only else resolve_promtool(args.promtool)
        return run_checks(promtool)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"Cannot run verification: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
