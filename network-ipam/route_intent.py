"""Check synthetic transit route-table intent for endpoint pairs and optional CIDR ranges."""
import argparse
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address, IPv4Network, IPv6Network, ip_address, ip_network
from itertools import combinations
import json
from pathlib import Path
import sys


@dataclass(frozen=True)
class Route:
    prefix: IPv4Network | IPv6Network
    target: str


@dataclass(frozen=True)
class Attachment:
    table: str
    networks: tuple


def require_record(value, fields, label):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise ValueError(f"{label}: expected fields {', '.join(fields)}")
    return value


def identifier(value, label):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{label}: expected a nonempty identifier")
    return value


def array(value, label, nonempty=False):
    if not isinstance(value, list) or (nonempty and not value):
        raise ValueError(f"{label}: expected {'nonempty ' if nonempty else ''}array")
    return value


def network(value, label):
    if not isinstance(value, str) or "/" not in value or "%" in value:
        raise ValueError(f"{label}: expected CIDR with prefix length")
    return ip_network(value, strict=True)


def address(value, label):
    if not isinstance(value, str) or "%" in value:
        raise ValueError(f"{label}: expected an IP address")
    return ip_address(value)


def parse(document):
    fields = ("attachments", "route_tables", "checks")
    if isinstance(document, dict) and "range_checks" in document:
        fields += ("range_checks",)
    require_record(document, fields, "document")
    tables, attachments = {}, {}
    for row in array(document["route_tables"], "route_tables", nonempty=True):
        require_record(row, ("id", "routes"), "route table")
        name = identifier(row["id"], "route table ID")
        if name in tables:
            raise ValueError(f"duplicate route table {name}")
        seen, routes = set(), []
        for rule in array(row["routes"], f"{name}.routes"):
            require_record(rule, ("cidr", "target"), f"{name} route")
            prefix = network(rule["cidr"], f"{name} route")
            target = identifier(rule["target"], f"{name} route target")
            if prefix in seen:
                raise ValueError(f"{name}: duplicate route prefix {prefix}")
            seen.add(prefix)
            routes.append(Route(prefix, target))
        tables[name] = tuple(routes)

    for row in array(document["attachments"], "attachments", nonempty=True):
        require_record(row, ("id", "route_table", "cidrs"), "attachment")
        name = identifier(row["id"], "attachment ID")
        table = identifier(row["route_table"], "associated table")
        if name == "blackhole" or name in attachments:
            raise ValueError(f"duplicate or reserved attachment ID {name}")
        if table not in tables:
            raise ValueError(f"{name}: unknown associated table {table}")
        cidrs = tuple(network(cidr, f"{name}.cidrs")
                      for cidr in array(row["cidrs"], f"{name}.cidrs", nonempty=True))
        attachments[name] = Attachment(table, cidrs)

    allocations = [(name, cidr) for name, item in attachments.items() for cidr in item.networks]
    for (left, a), (right, b) in combinations(allocations, 2):
        if a.version == b.version and a.overlaps(b):
            raise ValueError(f"overlapping attachment CIDRs: {left} {a}, {right} {b}")
    for name, routes in tables.items():
        for route in routes:
            if route.target != "blackhole" and route.target not in attachments:
                raise ValueError(f"{name}: unknown route target {route.target}")

    checks, names = [], set()
    for row in array(document["checks"], "checks"):
        require_record(row, ("name", "source", "source_ip", "destination",
                             "destination_ip", "expected"), "check")
        name = identifier(row["name"], "check name")
        source = identifier(row["source"], "source attachment")
        destination = identifier(row["destination"], "destination attachment")
        if name in names:
            raise ValueError(f"duplicate check {name}")
        names.add(name)
        if source == destination or source not in attachments or destination not in attachments:
            raise ValueError(f"{name}: expected two distinct known attachments")
        a = address(row["source_ip"], "source_ip")
        b = address(row["destination_ip"], "destination_ip")
        if a.version != b.version:
            raise ValueError(f"{name}: endpoints must use the same IP family")
        for endpoint, attachment in ((a, source), (b, destination)):
            if not any(endpoint.version == cidr.version and endpoint in cidr
                       for cidr in attachments[attachment].networks):
                raise ValueError(f"{name}: {endpoint} not in {attachment} CIDRs")
        if row["expected"] not in ("allow", "deny"):
            raise ValueError(f"{name}: expected must be allow or deny")
        checks.append((name, source, a, destination, b, row["expected"]))
    ranges = []
    for row in array(document.get("range_checks", []), "range_checks"):
        require_record(row, ("name", "source", "source_cidr", "destination",
                             "destination_cidr", "expected"), "range check")
        name = identifier(row["name"], "check name")
        source = identifier(row["source"], "source attachment")
        destination = identifier(row["destination"], "destination attachment")
        if name in names:
            raise ValueError(f"duplicate check {name}")
        names.add(name)
        if source == destination or source not in attachments or destination not in attachments:
            raise ValueError(f"{name}: expected two distinct known attachments")
        a = network(row["source_cidr"], "source_cidr")
        b = network(row["destination_cidr"], "destination_cidr")
        if a.version != b.version:
            raise ValueError(f"{name}: ranges must use the same IP family")
        for endpoint, attachment in ((a, source), (b, destination)):
            if not any(endpoint.version == cidr.version and endpoint.subnet_of(cidr)
                       for cidr in attachments[attachment].networks):
                raise ValueError(f"{name}: {endpoint} not within one {attachment} CIDR")
        if row["expected"] not in ("allow", "deny"):
            raise ValueError(f"{name}: expected must be allow or deny")
        ranges.append((name, source, a, destination, b, row["expected"]))
    if not checks and not ranges:
        raise ValueError("expected at least one point or range check")
    return attachments, tables, checks, ranges


def lookup(attachments, tables, source, destination, destination_ip):
    """Inspect the source attachment's associated table, not the receiver's."""
    table = attachments[source].table
    matches = [route for route in tables[table]
               if route.prefix.version == destination_ip.version and destination_ip in route.prefix]
    route = max(matches, key=lambda r: r.prefix.prefixlen, default=None)
    if route is None:
        outcome = "no_route"
    elif route.target == "blackhole":
        outcome = "blackhole"
    elif route.target == destination:
        outcome = "direct_route"
    else:
        outcome = "wrong_attachment"
    return {"from": source, "to": destination, "destination_ip": str(destination_ip),
            "route_table": table, "matched_prefix": str(route.prefix) if route else None,
            "target": route.target if route else None, "outcome": outcome}


def range_lookup(attachments, tables, source, destination, cidr, expected):
    """Partition a CIDR at route boundaries, not at individual IP addresses."""
    start = int(cidr.network_address)
    stop = int(cidr.broadcast_address) + 1  # exclusive, may be 2**128
    boundaries = {start, stop}
    for route in tables[attachments[source].table]:
        prefix = route.prefix
        if prefix.version == cidr.version and prefix.overlaps(cidr):
            boundaries.add(max(start, int(prefix.network_address)))
            boundaries.add(min(stop, int(prefix.broadcast_address) + 1))
    address_type = IPv4Address if cidr.version == 4 else IPv6Address
    edges = sorted(boundaries)
    segments = []
    for left, right in zip(edges, edges[1:]):
        result = lookup(attachments, tables, source, destination, address_type(left))
        del result["destination_ip"]
        result["first_ip"] = str(address_type(left))
        result["last_ip"] = str(address_type(right - 1))
        result["passed"] = (result["outcome"] == "direct_route" if expected == "allow"
                            else result["outcome"] in ("no_route", "blackhole"))
        # More-specific routes can introduce boundaries that do not change the winner.
        # Keep only adjacent intervals with identical winning route and outcome.
        if segments and all(segments[-1][key] == value for key, value in result.items()
                            if key not in ("first_ip", "last_ip")):
            segments[-1]["last_ip"] = result["last_ip"]
        else:
            segments.append(result)
    return segments


def evaluate(document):
    attachments, tables, checks, ranges = parse(document)
    results = []
    for name, source, a, destination, b, expected in checks:
        forward = lookup(attachments, tables, source, destination, b)
        reverse = lookup(attachments, tables, destination, source, a)
        outcomes = (forward["outcome"], reverse["outcome"])
        if "wrong_attachment" in outcomes:
            observed = "misdirected"
        elif outcomes == ("direct_route", "direct_route"):
            observed = "allow"
        elif all(outcome in ("no_route", "blackhole") for outcome in outcomes):
            observed = "deny"
        else:
            observed = "asymmetric"
        results.append({"name": name, "expected": expected, "observed": observed,
                        "passed": observed == expected, "forward": forward, "reverse": reverse})
    range_results = []
    for name, source, a, destination, b, expected in ranges:
        forward = range_lookup(attachments, tables, source, destination, b, expected)
        reverse = range_lookup(attachments, tables, destination, source, a, expected)
        range_results.append({"name": name, "source_cidr": str(a), "destination_cidr": str(b),
                              "expected": expected, "passed": all(s["passed"] for s in forward + reverse),
                              "forward": forward, "reverse": reverse})
    all_results = results + range_results
    passed = sum(check["passed"] for check in all_results)
    report = {"status": "pass" if passed == len(all_results) else "review",
              "passed": passed, "failed": len(all_results) - passed, "checks": results}
    if "range_checks" in document:
        report["range_checks"] = range_results
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="synthetic route tables, attachments and checks")
    args = parser.parse_args(argv)
    try:
        report = evaluate(json.loads(args.snapshot.read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        print(f"Invalid route intent: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
