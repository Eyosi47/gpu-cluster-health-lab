# Network IP inventory reconciliation

Before approving a network change, compare the intended IP inventory with an
observed snapshot. This lab flags missing, unexpected, and changed allocations
and detects overlapping peers. It is separate from the GPU lab and uses only
synthetic data. It does not scan networks, query a cloud API, test reachability,
or provision resources.

## Run the demo

From the repository root, with Python 3.10+ and no third-party packages:

```sh
python3 network-ipam/reconcile.py network-ipam/examples/expected.json network-ipam/examples/observed.json
python3 -m unittest discover -s network-ipam/tests -v
```

The first command deliberately exits **1** and prints five findings: a changed
subnet, an unexpected allocation, a missing allocation, and two observed
overlaps. A clean comparison exits **0**. Invalid inputs exit **2** and print an
error to stderr without a partial report on stdout.

## How it works

Each JSON row has a `scope`, `resource`, `cidr`, and optional `parent`
(resource ID in the same scope). The pair `(scope, resource)` uniquely
identifies each row. Compare top-level allocations in the same scope and
subnets under the same parent; a subnet must be strictly contained in its
parent. Disconnected scopes can reuse addresses. The report identifies the
snapshot each overlap comes from. Compare IP versions independently.

The model supports one allocation layer and one subnet layer. Scope boundaries
must be supplied correctly; actual routes between scopes are not inferred.
This is a small-snapshot tool; overlap checks are quadratic within each peer
group. Review findings against approved network intent before making any change.


## Check overlaps before connecting routing scopes

The same CIDR may be intentional in disconnected networks. If those networks
are planned to share routing, the overlap deserves review before the change.

Compare the unchanged expected inventory with itself, first without a
connection plan and then with the fictional prod/lab connection:

```sh
python3 network-ipam/reconcile.py network-ipam/examples/expected.json network-ipam/examples/expected.json
python3 network-ipam/reconcile.py network-ipam/examples/expected.json network-ipam/examples/expected.json --connected-scopes network-ipam/examples/connect-prod-lab.json
```

The first exits 0: the inventory has no drift or within-scope conflict.
The second exits 1: the prod app and lab sandbox both claim 10.10.0.0/16.
It reports the conflict in each snapshot, despite there being no drift.

A connection file is a JSON array of unordered pairs of known, distinct
scope names, for example `[["prod", "lab"]]`. An explicit empty array
represents no connected pairs. Duplicate pairs, unknown scopes, self-pairs
and malformed files exit 2. The report lists the normalized pairs it checked
and any top-level allocations that overlap across them. Subnets are not
double-counted when their containing roots already overlap.

These pairs describe declared intent, not actual routing. Only explicitly
listed pairs are compared; there is no inference that A–B and B–C provide
A–C reachability. This checker does not model route propagation, NAT,
route tables, or packet flow. Compare its warnings with the approved network
design before changing connectivity.

## Validate transit route intent

Once inventory conflicts are resolved, a separate offline checker evaluates
synthetic, explicit transit route tables. The example has three fictional
attachments: app, shared services, and isolated sandbox. Each is associated
with exactly one table. App and shared should have direct routes in both
directions; sandbox should have neither. These are routing-intent checks
for specific endpoint pairs, not live connectivity tests.

```sh
python3 network-ipam/route_intent.py network-ipam/examples/transit-intent.json
python3 network-ipam/route_intent.py network-ipam/examples/transit-drift.json
```

The first exits 0, with three passing checks. The drift example exits 1:
app to shared loses its return route, and app to sandbox gains unintended
bidirectional routes. Shared to sandbox remains isolated. Each direction
reports the ingress attachment's associated table, longest matching prefix,
next attachment (or blackhole), and outcome.

The JSON document has three arrays:

| Array | Required fields |
| --- | --- |
| `attachments` | `id`, `route_table`, `cidrs` (nonoverlapping IPv4/IPv6 networks) |
| `route_tables` | `id`, `routes` (each with `cidr` and `target`, either an attachment ID or `blackhole`) |
| `checks` | `name`, `source`, `source_ip`, `destination`, `destination_ip`, `expected` (allow or deny) |

Require distinct known endpoint attachments and addresses inside their
declared CIDRs. Compare each IP family separately using longest-prefix
match. Equal prefixes in one table are invalid in this simplified static
model; more-specific blackhole routes take precedence over broader routes.
The forward lookup uses the sender's table; the reverse lookup uses the
receiver's associated table. Allow requires a direct route to the intended
attachment in both directions. Deny requires no route or a blackhole in
both directions. One direct route and one blocked lookup is asymmetric,
and a route to another attachment is misdirected; neither can pass either
expectation. Invalid input exits 2 without a partial report.

This is a small **transit route-table model**, inspired by AWS Transit
Gateway's attachment associations and static routing. It assumes packets
arrive at the gateway and does not simulate VPC subnet routes, BGP,
propagation, NAT, inspection chains, firewall rules, availability zones,
DNS, or service health. A passing endpoint pair does not establish
reachability or cover every address in a CIDR. No AWS API or Terraform
execution is needed.

Reference: [How AWS Transit Gateway works](https://docs.aws.amazon.com/vpc/latest/tgw/how-transit-gateways-work.html).

## Check whole CIDR route intent

A sample endpoint can pass even when a more-specific route disrupts part of
the expected subnet. Add an optional `range_checks` array to the same
document, using `source_cidr` and `destination_cidr` instead of the
point-check IP fields. Each range must be fully contained in one declared
CIDR on its attachment, with matching IP families. Names must be unique
across point and range checks. An empty `checks` array is valid if at
least one range check is supplied.

```sh
python3 network-ipam/route_intent.py network-ipam/examples/transit-range-intent.json
python3 network-ipam/route_intent.py network-ipam/examples/transit-range-drift.json
```

The first exits 0 with five passing checks (three points and two ranges).
The second exits 1: all three point checks still pass, but the app table
blackholes 10.20.99.0/24 and introduces an unintended route to
10.30.99.0/24. These narrow changes violate whole-range availability and
isolation respectively, even though the sample endpoint addresses are
unaffected.

Each forward and reverse direction reports inclusive `first_ip` and
`last_ip` for contiguous segments, their winning prefix, target, outcome
and pass status. The checker divides the requested CIDR at intersecting
route-prefix boundaries, using one lookup per interval rather than
enumerating every address. This also supports large IPv6 ranges.
An allow range passes only when every segment in both directions routes
directly to the intended attachment. A deny range passes only when every
segment in both directions has no route or is blackholed; a one-way leak
or misdirected route fails. The summary counts both kinds of checks,
and the original point-only report is unchanged when `range_checks`
is omitted. Invalid input still exits 2.

The result covers only the declared static transit routes and ranges,
not actual subnet routing, security groups, packet delivery or workload
health. Reviewing the full CIDR is stronger evidence of modeled routing
intent than a point sample, but not proof of live connectivity.
