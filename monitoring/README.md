# GPU monitoring demo and troubleshooting runbook

The lab replays fixed GPU snapshots. The exporter, Prometheus and Grafana
actually run; the GPU data, node and fault are simulated. This does not
measure GPU performance or diagnose a hardware failure.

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
shows the three independent conditions:

| Alert | Condition |
| --- | --- |
| GPUExporterDown | Target reports failed scrapes for 15 seconds. |
| GPUDeviceXID | Expected device has a nonzero XID sample less than 15 seconds old, and target is up. |
| GPUDeviceTelemetryMissing | Expected device has no XID samples in the last 30 seconds while target is up, continuously for 15 seconds. |

After the previous GPU 0 sample ages out of the 30-second window and the
15-second pending period elapses (allow roughly 45–50 seconds after the last
sample), only GPU 0 should fire the missing-data alert. GPU 1's zero is a real
reported zero, not evidence that GPU 0 is healthy. If GPU 0 never reported,
the missing condition can become active after 15 seconds of healthy scrapes.
Restart the normal fixture to clear the missing-data alert.

A failed scrape suppresses device alerts, even when an old XID is in storage.
If the `up` series itself is absent, investigate Prometheus target and data
source configuration separately; the down alert requires an observed
`up == 0`. The inventory labels in `gpu-alerts.yml` are fixed to this local
demo, and must be updated if the expected device set or target changes.

Run the deterministic rules test from the repository root:

```sh
promtool check config monitoring/prometheus.yml
promtool test rules monitoring/gpu-alerts.test.yml
```

The tests cover healthy scrapes, fresh XID, exporter outage, partial recovery,
and old samples without a stale marker. They verify alert logic, not GPU
hardware or workload readiness. Alerts are visible in Prometheus; no
Alertmanager or external paging service is configured.

## What to check first

- **Down or no scrape status:** Check [Prometheus Targets](http://127.0.0.1:9090/targets)
  for the last error and verify that the exporter responds at
  `http://127.0.0.1:9400/metrics`. If `up` is absent, check data source health,
  the job name, and whether this instance loaded the configuration.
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

References: [Prometheus query API](https://prometheus.io/docs/prometheus/latest/querying/api/)
and [Grafana provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/).
