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
