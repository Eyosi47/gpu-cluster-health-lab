# GPU monitoring demo and troubleshooting runbook

The lab replays fixed GPU snapshots. The exporter, Prometheus and Grafana
actually run; the GPU data, node and fault are simulated. This does not
measure GPU performance or diagnose a hardware failure.

## Read the signals first

The same quiet GPU chart can have different explanations. The rules distinguish
these conditions for the fixed synthetic target before suggesting a next check.

| Observed signal | Alert | What to investigate next |
| --- | --- | --- |
| Recent `up = 1`, fresh nonzero XID on an expected GPU | GPUDeviceXID | Verify device/workload evidence; do not infer a root cause from the code alone. |
| Recent `up = 1`, no XID samples for one expected GPU in 30s | GPUDeviceTelemetryMissing | Compare exporter inventory with the expected device set. |
| Recent `up = 0` | GPUExporterDown | Inspect the failed scrape and exporter reachability. |
| No `up` sample for the expected target in 30s | GPUExpectedTargetStatusMissing | Check target configuration and whether Prometheus is still evaluating. |

The missing-device, failed-scrape, and missing-status alerts have a 15-second
pending period; XID is immediate once its sample is fresh (less than 15s).
Restoring the scrape alone does not prove the GPU can run a workload. In a
real environment, confirm fresh device telemetry and a known-good workload
before declaring recovery. All values in this lab are synthetic.

[Walk through the four original states](#walk-through-four-states), then
[remove and restore the scrape target](#detect-a-missing-scrape-target).
The [one-command verification guide](../README.md#verify-the-existing-labs)
runs the Python suites and Prometheus rule checks locally without hardware.

## Start the stack

Use Python 3.10+, native Prometheus (with `promtool`), and a native Grafana
distribution on the same machine. Use a fresh instance of each service.
Ports 9400, 9090 and 3000 should be free. Run these from the repository root
in three terminals:

1. Start the normal exporter:
   ```sh
   python3 dcgm_exporter.py fixtures/dcgm/normal.json
   ```
2. Check the scrape configuration and start Prometheus on loopback:
   ```sh
   promtool check config monitoring/prometheus.yml
   prometheus --config.file=monitoring/prometheus.yml \
     --web.listen-address=127.0.0.1:9090 \
     --storage.tsdb.path="$(mktemp -d)"
   ```
3. Set `GRAFANA_HOME` to the extracted Grafana installation directory. Then
   start a separate loopback-only Grafana instance with the included dashboard:
   ```sh
   export GPU_LAB_DASHBOARDS="$PWD/monitoring/grafana/dashboards"
   export GF_PATHS_PROVISIONING="$PWD/monitoring/grafana/provisioning"
   export GF_PATHS_DATA="$(mktemp -d)"
   export GF_SERVER_HTTP_ADDR=127.0.0.1
   export GF_SERVER_HTTP_PORT=3000
   "$GRAFANA_HOME/bin/grafana" server --homepath "$GRAFANA_HOME"
   ```
   Open [GPU Health Lab (Synthetic)](http://127.0.0.1:3000/d/gpu-lab-demo/gpu-health-lab-synthetic)
   after signing into your local Grafana. If you already run Grafana, you can
   instead provision the included configuration in a separate lab instance.
   These instructions assume native processes; container loopback is different.

## Walk through four states

Leave Prometheus and Grafana running as you change the exporter. Wait for the
next scrape (every 5 seconds) and dashboard refresh after each change.

| State | What to do | What to look for |
| --- | --- | --- |
| Normal | Start the normal fixture. | Scrape status is **UP**. Both XIDs are 0. |
| Device signal | Stop the exporter and restart as shown below. | Scrape status returns to **UP**. GPU 0 shows XID 31 and 0% utilization. GPU 1 keeps reporting. |
| Exporter offline | Stop the exporter and leave it stopped. | Scrape status is **DOWN**. GPU series have no fresh samples; previous points may still be visible. Missing is not zero. |
| Partial telemetry | Restart the exporter with the partial fixture shown below. | Scrape status returns to **UP**; GPU 1 reports XID 0, but expected GPU 0 is absent. |

```sh
python3 dcgm_exporter.py fixtures/dcgm/incident.json
```

Check the current values directly in the [local Prometheus UI](http://127.0.0.1:9090/query)
or through its HTTP API:

```sh
curl --fail --get http://127.0.0.1:9090/api/v1/query \
  --data-urlencode 'query=up{job="gpu_lab"}'
curl --fail --get http://127.0.0.1:9090/api/v1/query \
  --data-urlencode 'query=DCGM_FI_DEV_XID_ERRORS{job="gpu_lab"}'
```

## Alert when a single expected GPU disappears

The new rules use an independent synthetic inventory with both expected
devices (`demo-worker`, GPU 0 and 1, target `127.0.0.1:9400`). They do not
infer expected devices from whatever happens to be scraped.

After running the normal or incident fixture, stop the exporter, then run:

```sh
python3 dcgm_exporter.py fixtures/dcgm/partial.json
```

Leave Prometheus running. Its [Alerts page](http://127.0.0.1:9090/alerts)
shows four distinct conditions:

| Alert | Condition |
| --- | --- |
| GPUExporterDown | Recent target status is 0 continuously for 15 seconds. |
| GPUExpectedTargetStatusMissing | No scrape-status samples for the fixed target in the last 30 seconds, continuously for 15 seconds. |
| GPUDeviceXID | Expected device has a nonzero XID sample less than 15 seconds old, and recent target status is 1. |
| GPUDeviceTelemetryMissing | Expected device has no XID samples in the last 30 seconds while recent target status is 1, continuously for 15 seconds. |

After the previous GPU 0 sample ages out of the 30-second window and the
15-second pending period elapses (allow roughly 45–50 seconds after the last
sample), only GPU 0 should fire the missing-data alert. GPU 1's zero is a real
reported zero, not evidence that GPU 0 is healthy. If GPU 0 never reported,
the missing condition can become active after 15 seconds of healthy scrapes.
Restart the normal fixture to clear the missing-data alert.

A failed scrape suppresses device alerts, even when an old XID is in storage.
The exporter-down and device rules require a status sample less than 30
seconds old. This prevents an old value retained without a stale marker
from being treated as current when the expected target loses scrape status.
The inventory labels in `gpu-alerts.yml` are fixed to this local demo, and
must be updated if the expected device set or target changes.

## Detect a missing scrape target

A failing exporter produces fresh `up == 0` samples. A removed target or
interrupted scrape series may instead produce no recent `up` at all. The
new rule checks for absence over 30 seconds, then waits 15 seconds.
With no samples since startup it can fire after 15 seconds; with prior
samples, allow roughly 45–50 seconds from the last sample. An aged value
ceases to satisfy the freshness gate after 30 seconds, before the
missing-status pending period elapses. Scrape-status absence is not a
diagnosis of the cause.

For a local-only reproduction, stop any earlier lab Prometheus and Grafana
processes to free their ports. Keep the normal exporter running and start a
**separate test Prometheus** with a copy of
`monitoring/prometheus.yml` and `gpu-alerts.yml` in the same temporary
directory. Keep the rules, globals, and data directory unchanged. Once the
target reports up, replace only the `scrape_configs` section of the copied
configuration with `scrape_configs: []`, then reload that test process
(e.g. SIGHUP to its own PID). The expected-target status alert should fire
while exporter-down and device alerts remain quiet. Restore the copied
configuration and reload; fresh status should clear the absence alert.
Never remove targets from a real monitoring configuration for this demo.
The alert works only while Prometheus itself is evaluating rules; an
unavailable Prometheus needs an independent external health check.

Run the deterministic rules test from the repository root:

```sh
promtool check config monitoring/prometheus.yml
promtool test rules monitoring/gpu-alerts.test.yml
```

The ten rule-test scenarios cover healthy scrapes, fresh XID, exporter outage,
partial recovery, aged XID, startup without scrapes, a different target
reporting, target removal and recovery, and aged zero/one status without
stale markers. They verify alert logic, not GPU
hardware or workload readiness. Alerts are visible in Prometheus; no
Alertmanager or external paging service is configured.

## What to check first

- **Down:** Check [Prometheus Targets](http://127.0.0.1:9090/targets)
  for the last error and verify that the exporter responds at
  `http://127.0.0.1:9400/metrics`.
- **Missing scrape status:** Verify Prometheus is alive, the expected target
  and job labels match, and the intended scrape configuration is loaded.
  Another target reporting up does not establish this target is healthy.
- **Up with a nonzero XID:** Identify the GPU label and compare its utilization
  with the other device. An XID is a code, not an error count. In a real
  incident you would next correlate timestamps with GPU and workload logs
  before deciding on a cause.
- **Up with only one expected GPU:** Check the independent inventory and per-device missing-data alert; a target health metric cannot establish device completeness.
- **Grafana blank but both Prometheus queries work:** Confirm Grafana can
  reach the provisioned data source at `127.0.0.1:9090` and that the dashboard
  time range includes the test. Do not substitute zero for absent data.

Stop the three local processes when finished. The two temporary state
directories contain only this demo's local service data.

## Verification

The demo was exercised with native Prometheus 3.5.3 and Grafana 11.6.0.
Grafana loaded the dashboard and its data source; panel queries returned
the expected normal and incident values, and the scrape status changed
to down after the exporter stopped. The original run passed 25 Python
regression tests. The partial-loss extension was separately exercised with
Prometheus/promtool 3.5.3 and a real localhost exporter: both devices reported
zero XID, the partial fixture triggered only the GPU 0 missing-data alert,
and restarting the normal fixture cleared it. All five rule-test scenarios
and 52 Python repository tests passed for this extension.

The missing-target extension was verified with Prometheus/promtool 3.5.3
using a separate temporary configuration and localhost exporter. Normal
scrapes reported up; after removing the expected target only the
missing-status alert fired; restoring the target cleared it. All ten rule
scenarios and 76 Python repository tests passed. No external paging,
Grafana changes, or GPU hardware were involved in this extension.

References: [Prometheus query API](https://prometheus.io/docs/prometheus/latest/querying/api/),
[Prometheus absent_over_time](https://prometheus.io/docs/prometheus/latest/querying/functions/#absent_over_time) and [Grafana provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/).
