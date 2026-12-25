"""Compare planned and observed network allocations without contacting a network."""
import argparse
from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Network, ip_network
from itertools import combinations, product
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


def parse_connections(rows, known_scopes):
    """Validate explicitly connected scope pairs; no inferred transitivity."""
    if not isinstance(rows, list):
        raise ValueError("connected scopes must be a JSON array")
    pairs = set()
    for index, row in enumerate(rows, 1):
        if (not isinstance(row, list) or len(row) != 2
                or any(not isinstance(scope, str) or not scope.strip() for scope in row)):
            raise ValueError(f"connection {index}: expected two nonempty scope names")
        left, right = row
        if left == right:
            raise ValueError(f"connection {index}: scopes must be distinct")
        if left not in known_scopes or right not in known_scopes:
            raise ValueError(f"connection {index}: unknown scope")
        pair = tuple(sorted(row))
        if pair in pairs:
            raise ValueError(f"connection {index}: duplicate pair")
        pairs.add(pair)
    return sorted(pairs)


def connected_overlaps(inventory, source, pairs):
    """Compare top-level allocations of explicitly connected scopes."""
    roots = {}
    for key in sorted(inventory):
        item = inventory[key]
        if item.parent is None:
            roots.setdefault(item.scope, []).append(item)
    findings = []
    for scope_a, scope_b in pairs:
        for left, right in product(roots.get(scope_a, ()), roots.get(scope_b, ())):
            if (left.network.version == right.network.version
                    and left.network.overlaps(right.network)):
                findings.append({
                    "type": "connected_scope_overlap", "inventory": source,
                    "scopes": [scope_a, scope_b],
                    "allocations": [
                        {"scope": item.scope, "resource": item.resource, "cidr": str(item.network)}
                        for item in (left, right)
                    ],
                })
    return findings


def reconcile(expected, observed, connected_scopes=None):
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
    report = {"expected_count": len(expected), "observed_count": len(observed), "findings": findings}
    if connected_scopes is not None:
        known_scopes = {scope for scope, _ in expected.keys() | observed.keys()}
        pairs = parse_connections(connected_scopes, known_scopes)
        findings += connected_overlaps(expected, "expected", pairs)
        findings += connected_overlaps(observed, "observed", pairs)
        report["connected_scope_pairs"] = [list(pair) for pair in pairs]
    report["status"] = "review" if findings else "clean"
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected", type=Path)
    parser.add_argument("observed", type=Path)
    parser.add_argument("--connected-scopes", type=Path,
                        help="JSON file of scope pairs intended to share routing.")
    args = parser.parse_args(argv)
    inventories = []
    for path in (args.expected, args.observed):
        try:
            inventories.append(parse(json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, ValueError) as exc:
            print(f"{path}: {exc}", file=sys.stderr)
            return 2
    if args.connected_scopes is None:
        report = reconcile(*inventories)
    else:
        try:
            connections = json.loads(args.connected_scopes.read_text(encoding="utf-8"))
            # A JSON null is malformed when a connection file was requested.
            if connections is None:
                raise ValueError("connected scopes must be a JSON array")
            report = reconcile(*inventories, connected_scopes=connections)
        except (OSError, ValueError) as exc:
            print(f"{args.connected_scopes}: {exc}", file=sys.stderr)
            return 2
    print(json.dumps(report, indent=2))
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
