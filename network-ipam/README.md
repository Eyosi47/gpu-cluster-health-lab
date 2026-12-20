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
parent. Separate scopes can reuse addresses. The report identifies the
snapshot each overlap comes from. Compare IP versions independently.

The model supports one allocation layer and one subnet layer. Scope boundaries
must be supplied correctly: sharing a route between two scopes is not inferred.
This is a small-snapshot tool; overlap checks are quadratic within each peer
group. Review findings against approved network intent before making any change.
