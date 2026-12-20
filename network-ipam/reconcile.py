"""Compare planned and observed network allocations without contacting a network."""
import argparse
from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Network, ip_network
from itertools import combinations
import json
from pathlib import Path
import sys


@dataclass(frozen=True)
class Allocation:
    scope: str
    resource: str
    network: IPv4Network | IPv6Network
    parent: str | None

    @property
    def details(self):
        return {"cidr": str(self.network), "parent": self.parent}


def parse(rows):
    if not isinstance(rows, list):
        raise ValueError("inventory must be a JSON array")
    result = {}
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"row {index}: expected an object")
        for field in ("scope", "resource", "cidr"):
            if not isinstance(row.get(field), str) or not row[field].strip():
                raise ValueError(f"row {index}: {field} must be a nonempty string")
        scope, resource = row["scope"], row["resource"]
        parent = row.get("parent")
        if parent is not None and (not isinstance(parent, str) or not parent.strip()):
            raise ValueError(f"row {index}: parent must be null or a nonempty string")
        key = scope, resource
        if key in result:
            raise ValueError(f"row {index}: duplicate {scope}/{resource}")
        if "/" not in row["cidr"]:
            raise ValueError(f"row {index}: CIDR prefix length is required")
        try:
            network = ip_network(row["cidr"], strict=True)
        except ValueError as exc:
            raise ValueError(f"row {index}: {exc}") from exc
        result[key] = Allocation(scope, resource, network, parent)
    return result


def topology(inventory, source):
    """Check one allocation layer with an optional subnet layer."""
    findings = []
    groups = {}
    for key in sorted(inventory):
        item = inventory[key]
        if item.parent is not None:
            parent = inventory.get((item.scope, item.parent))
            if (
                parent is None or parent.parent is not None
                or item.network.version != parent.network.version
                or item.network == parent.network
                or not item.network.subnet_of(parent.network)
            ):
                findings.append({
                    "type": "invalid_parent", "inventory": source, "scope": item.scope,
                    "resource": item.resource, **item.details,
                })
        # Compare top-level allocations together, and siblings within each allocation.
        groups.setdefault((item.scope, item.parent, item.network.version), []).append(item)
    for peers in groups.values():
        for left, right in combinations(peers, 2):
            if left.network.overlaps(right.network):
                findings.append({
                    "type": "overlap", "inventory": source, "scope": left.scope,
                    "parent": left.parent, "resources": [left.resource, right.resource],
                    "cidrs": [str(left.network), str(right.network)],
                })
    return findings


def reconcile(expected, observed):
    findings = []
    for scope, resource in sorted(expected.keys() | observed.keys()):
        left, right = expected.get((scope, resource)), observed.get((scope, resource))
        if left == right:
            continue
        findings.append({
            "type": "unexpected" if left is None else "missing" if right is None else "changed",
            "scope": scope, "resource": resource,
            "expected": left.details if left else None,
            "observed": right.details if right else None,
        })
    # Check both datasets: a clean comparison cannot validate a broken plan.
    findings += topology(expected, "expected")
    findings += topology(observed, "observed")
    return {
        "expected_count": len(expected), "observed_count": len(observed),
        "status": "review" if findings else "clean", "findings": findings,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected", type=Path)
    parser.add_argument("observed", type=Path)
    args = parser.parse_args(argv)
    inventories = []
    for path in (args.expected, args.observed):
        try:
            inventories.append(parse(json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, ValueError) as exc:
            print(f"{path}: {exc}", file=sys.stderr)
            return 2
    report = reconcile(*inventories)
    print(json.dumps(report, indent=2))
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
