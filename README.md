# GPU Cluster Health Lab

## Start here

These small, tested labs use synthetic data. No cloud deployment or GPU hardware is required.

| Demo | What it demonstrates |
| --- | --- |
| [GPU incident runbook](monitoring/README.md) | Distinguish device errors, failed scrapes, partial telemetry loss, and missing scrape status. |
| [Network inventory lab](network-ipam/README.md) | Detect CIDR conflicts and validate bidirectional transit route intent. |
| [Recovery handoff checker](recovery-handoff/README.md) | Block on missing, stale, or mismatched recovery evidence. |
| [Infrastructure telemetry](infrastructure-telemetry/README.md) | Group repeated events and quarantine contradictory log identities. |
| [Security group policy review](https://github.com/Eyosi47/cloud-security-lab/tree/main/security-group-review) | Compare fictional ingress snapshots for newly unrestricted sensitive access. |

## Verify the existing labs

Run from the repository root with Python 3.10+:

```sh
python3 verify.py --python-only
```

This runs the GPU, infrastructure telemetry, network IPAM, and recovery
handoff suites in separate discovery processes. To include monitoring rule
validation, install [Prometheus 3.5.3](https://github.com/prometheus/prometheus/releases/tag/v3.5.3)
for your platform and add its `promtool` executable to PATH, or give the
path explicitly:

```sh
python3 verify.py
python3 verify.py --promtool /path/to/promtool
```

Full verification requires the pinned promtool version and runs all four
Python suites, Prometheus config validation, and the ten alert-rule scenarios.
Missing or incompatible tools fail explicitly; only `--python-only` skips
Prometheus. The runner stops on the first failed check and returns a nonzero
exit status. Exit 0 means the selected checks passed, 1 means a check
failed, and 2 means an invalid option or execution/setup failure. No
credentials, live cloud services, GPU hardware, or running Prometheus
server are needed; the exporter tests use localhost. The script works
from any directory when invoked using its path.

This is repeatable local verification; it does not claim a hosted CI result
or live GPU performance.

## Kubernetes GPU node readiness


A Python 3.10+ CLI that checks a saved Kubernetes NodeList for GPU node readiness. No dependencies, credentials, live cluster, or GPU hardware are needed for this demo.

```sh
python3 gpu_health.py fixtures/healthy.json
python3 gpu_health.py fixtures/degraded.json
python3 -m unittest discover -s tests -v
```

The degraded fixture shows a Ready node that advertises one GPU but reports zero allocatable. The CLI treats that as a failed readiness check; it does not diagnose the underlying cause. CPU-only nodes are reported but do not fail a mixed cluster. A cluster without advertised GPUs fails the GPU readiness check. Exit codes: 0 = pass, 1 = not ready, 2 = invalid or unreadable input.

**Limitations:** These are synthetic fixtures, not hardware validation or performance results. Allocatable is a scheduler resource limit, not the number of currently unused GPUs. Passing this check does not prove that a workload can schedule or that the device works. The default resource key is `nvidia.com/gpu`; MIG-specific resource types are not checked.

Reference: [Kubernetes device plugins](https://kubernetes.io/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins/).

## Synthetic GPU telemetry replay

Compare two snapshots without GPU hardware or a running cluster:

```sh
python3 dcgm_snapshot.py fixtures/dcgm/normal.json > /tmp/gpu-normal.prom
python3 dcgm_snapshot.py fixtures/dcgm/incident.json > /tmp/gpu-incident.prom
diff -u /tmp/gpu-normal.prom /tmp/gpu-incident.prom
```

Both snapshots emit Prometheus-format temperature, utilization, framebuffer usage, and XID gauges. In the incident fixture, GPU 0 drops to zero utilization and reports a nonzero XID while GPU 1 continues working. XID is an error code, not a cumulative error count. These are synthetic examples, not hardware measurements or a diagnosis. Invalid data exits with code 2 without writing a partial snapshot. The snapshot CLI writes to stdout. The separate HTTP exporter below serves a selected snapshot.

Reference: [NVIDIA DCGM Exporter metrics](https://docs.nvidia.com/datacenter/dcgm/latest/reference/dcgm-exporter-metrics.html).

## Local Prometheus scrape demo

Start the loopback-only exporter from the repository root:

```sh
python3 dcgm_exporter.py fixtures/dcgm/incident.json
```

In another terminal, run `curl --fail http://127.0.0.1:9400/metrics`. For the normal case, stop the exporter and restart it with `fixtures/dcgm/normal.json` on the same port. To see the unavailable case, stop the exporter and run the same curl command again; the connection should fail rather than return zero samples.

If you already have Prometheus running natively on the same machine, use the included [scrape configuration](monitoring/prometheus.yml) (for a fresh instance: `prometheus --config.file=monitoring/prometheus.yml`). Compare `up{job="gpu_lab"}` with `DCGM_FI_DEV_XID_ERRORS{job="gpu_lab"}`:

| Case | Scrape status | GPU signal |
| --- | --- | --- |
| Normal fixture | `up = 1` | Both synthetic XID codes are zero |
| Incident fixture | `up = 1` | Synthetic GPU 0 emits nonzero XID; GPU 1 still emits its own sample |
| Stopped exporter | `up = 0` after a failed scrape | No fresh GPU samples; older points may remain visible in a chart |

The Python tests verify actual HTTP responses and a refused connection after stopping the exporter. The Prometheus config is optional; a running Prometheus server is not required for the Python tests. All metrics are synthetic. See [Prometheus job and scrape health](https://prometheus.io/docs/concepts/jobs_instances/).

The [Grafana dashboard and troubleshooting runbook](monitoring/README.md) walk through normal, device-error, exporter-outage, and partial-telemetry states with native Prometheus and Grafana. A separate [missing-target scenario](monitoring/README.md#detect-a-missing-scrape-target) distinguishes no recent scrape status from a failed scrape.

## Engineering portfolio

The [portfolio website source](index.html) is on `main`. Open `index.html` in a browser to view it. The GPU lab does not require the website to run.

## Related project

[Infrastructure Telemetry & Incident Analysis](infrastructure-telemetry/) includes a synthetic incident demo, a Python triage CLI, and an optional CloudWatch, Lambda, Bedrock, and S3 adapter.

## Related portfolio lab

- [Network IP inventory reconciliation](network-ipam/README.md): offline CIDR drift, overlap checks, and [transit route intent](network-ipam/README.md#validate-transit-route-intent).

- [Recovery handoff checker](recovery-handoff/README.md): offline recovery evidence gates and next-owner reporting.
