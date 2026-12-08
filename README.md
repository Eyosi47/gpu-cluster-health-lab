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

## Engineering portfolio

The [portfolio website source](index.html) is also available on `main` and on the separate [`portfolio` branch](https://github.com/Eyosi47/gpu-cluster-health-lab/tree/portfolio). Open `index.html` in a browser to view it. The GPU lab does not require the website to run.

## Related project

[Infrastructure Telemetry & Incident Analysis](infrastructure-telemetry/) includes a synthetic incident demo, a Python triage CLI, and an optional CloudWatch, Lambda, Bedrock, and S3 adapter.
