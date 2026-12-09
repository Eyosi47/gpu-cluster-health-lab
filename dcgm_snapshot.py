"""Render a synthetic GPU snapshot as Prometheus text exposition."""
import argparse
import json
import math
from pathlib import Path
import re
import sys

METRICS = (
    ("temperature_c", "DCGM_FI_DEV_GPU_TEMP", "GPU temperature in degrees Celsius", -40, 150),
    ("utilization_pct", "DCGM_FI_DEV_GPU_UTIL", "GPU utilization as a percent", 0, 100),
    ("memory_used_mib", "DCGM_FI_DEV_FB_USED", "Framebuffer memory used in MiB", 0, 10**7),
    ("xid", "DCGM_FI_DEV_XID_ERRORS", "Most recent XID code (zero in this demo means none)", 0, 65535),
)
LABEL = re.compile(r"[A-Za-z0-9_.:-]{1,64}\Z")
MAX_BYTES = 128 * 1024


def validate(snapshot):
    if not isinstance(snapshot, dict) or snapshot.get("synthetic") is not True:
        raise ValueError("expected a synthetic snapshot")
    devices = snapshot.get("devices")
    if not isinstance(devices, list) or not 1 <= len(devices) <= 128:
        raise ValueError("expected between 1 and 128 devices")
    seen = set()
    for device in devices:
        if not isinstance(device, dict):
            raise ValueError("each device must be an object")
        node = device.get("node")
        gpu = device.get("gpu")
        if not isinstance(node, str) or not LABEL.fullmatch(node):
            raise ValueError("invalid node label")
        if type(gpu) is not int or not 0 <= gpu <= 255:
            raise ValueError("invalid GPU index")
        if (node, gpu) in seen:
            raise ValueError("duplicate GPU on node")
        seen.add((node, gpu))
        for key, _, _, minimum, maximum in METRICS:
            value = device.get(key)
            if (type(value) not in (int, float) or not minimum <= value <= maximum
                    or not math.isfinite(value) or (key == "xid" and type(value) is not int)):
                raise ValueError(f"invalid {key}")
    return sorted(devices, key=lambda device: (device["node"], device["gpu"]))


def render(snapshot):
    devices = validate(snapshot)
    output = [
        "# HELP gpu_lab_synthetic Static test data; not measured on GPU hardware.",
        "# TYPE gpu_lab_synthetic gauge",
        "gpu_lab_synthetic 1",
    ]
    for key, name, description, _, _ in METRICS:
        output.extend([f"# HELP {name} {description}.", f"# TYPE {name} gauge"])
        for device in devices:
            output.append(
                f'{name}{{Hostname="{device["node"]}",gpu="{device["gpu"]}"}} {device[key]}'
            )
    return "\n".join(output) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    try:
        with args.snapshot.open("rb") as source:
            raw = source.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("snapshot exceeds 128 KiB")
        output = render(json.loads(raw))
    except (OSError, RecursionError, ValueError) as err:
        print(f"Invalid snapshot: {err}", file=sys.stderr)
        return 2
    sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
