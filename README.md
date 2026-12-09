# GPU Cluster Health Lab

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

Both snapshots emit Prometheus-format temperature, utilization, framebuffer usage, and XID gauges. In the incident fixture, GPU 0 drops to zero utilization and reports a nonzero XID while GPU 1 continues working. XID is an error code, not a cumulative error count. These are synthetic examples, not hardware measurements or a diagnosis. Invalid data exits with code 2 without writing a partial snapshot. The exporter writes a static snapshot to stdout; it does not start a scrape endpoint.

Reference: [NVIDIA DCGM Exporter metrics](https://docs.nvidia.com/datacenter/dcgm/latest/reference/dcgm-exporter-metrics.html).

## Engineering portfolio

The [portfolio website source](index.html) is on `main`. Open `index.html` in a browser to view it. The GPU lab does not require the website to run.

## Related project

[Infrastructure Telemetry & Incident Analysis](infrastructure-telemetry/) includes a synthetic incident demo, a Python triage CLI, and an optional CloudWatch, Lambda, Bedrock, and S3 adapter.
