"""Read-only GPU readiness check for a saved Kubernetes NodeList."""
import argparse
import json
import sys
from pathlib import Path

GPU = "nvidia.com/gpu"


def gpu_count(resources):
    raw = resources.get(GPU, "0")
    if type(raw) not in (str, int) or not str(raw).isascii() or not str(raw).isdigit():
        raise ValueError(f"invalid {GPU} quantity: {raw!r}")
    return int(raw)


def inspect(snapshot):
    if not isinstance(snapshot, dict) or snapshot.get("kind") != "NodeList":
        raise ValueError("expected a Kubernetes NodeList")
    nodes = snapshot.get("items")
    if not isinstance(nodes, list):
        raise ValueError("NodeList.items must be a list")

    rows = []
    names = set()
    for node in nodes:
        metadata, status = node["metadata"], node["status"]
        name = metadata["name"]
        if not isinstance(name, str) or not name or name in names:
            raise ValueError("node names must be nonempty and unique")
        names.add(name)
        capacity = gpu_count(status.get("capacity", {}))
        allocatable = gpu_count(status.get("allocatable", {}))
        if allocatable > capacity:
            raise ValueError(f"{name}: GPU allocatable exceeds capacity")

        ready = any(
            condition.get("type") == "Ready" and condition.get("status") == "True"
            for condition in status.get("conditions", [])
        )
        cordoned = node.get("spec", {}).get("unschedulable", False)
        if type(cordoned) is not bool:
            raise ValueError(f"{name}: spec.unschedulable must be a boolean")

        if not capacity:
            reason = "GPU not advertised"
        else:
            findings = []
            if not ready:
                findings.append("node not Ready")
            if cordoned:
                findings.append("node cordoned")
            if not allocatable:
                findings.append("GPU advertised but zero allocatable")
            reason = "; ".join(findings) or "GPU node passed readiness checks"
        rows.append({
            "node": name, "ready": ready, "cordoned": cordoned, "capacity": capacity,
            "allocatable": allocatable, "reason": reason,
        })
    rows.sort(key=lambda row: row["node"])
    gpu_nodes = [row for row in rows if row["capacity"]]
    passed = bool(gpu_nodes) and all(
        row["ready"] and not row["cordoned"] and row["allocatable"] > 0
        for row in gpu_nodes
    )
    return {"passed": passed, "gpu_nodes": len(gpu_nodes), "nodes": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    try:
        report = inspect(json.loads(args.snapshot.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(f"Invalid snapshot: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
