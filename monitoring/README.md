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

## Walk through the three states

Leave Prometheus and Grafana running as you change the exporter. Wait for the
next scrape (every 5 seconds) and dashboard refresh after each change.

| State | What to do | What to look for |
| --- | --- | --- |
| Normal | Start the normal fixture. | Scrape status is **UP**. Both XIDs are 0. |
| Device signal | Stop the exporter and restart as shown below. | Scrape status returns to **UP**. GPU 0 shows XID 31 and 0% utilization. GPU 1 keeps reporting. |
| Exporter offline | Stop the exporter and leave it stopped. | Scrape status is **DOWN**. GPU series have no fresh samples; previous points may still be visible. Missing is not zero. |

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

## What to check first

- **Down or no scrape status:** Check [Prometheus Targets](http://127.0.0.1:9090/targets)
  for the last error and verify that the exporter responds at
  `http://127.0.0.1:9400/metrics`. If `up` is absent, check data source health,
  the job name, and whether this instance loaded the configuration.
- **Up with a nonzero XID:** Identify the GPU label and compare its utilization
  with the other device. An XID is a code, not an error count. In a real
  incident you would next correlate timestamps with GPU and workload logs
  before deciding on a cause.
- **Grafana blank but both Prometheus queries work:** Confirm Grafana can
  reach the provisioned data source at `127.0.0.1:9090` and that the dashboard
  time range includes the test. Do not substitute zero for absent data.

Stop the three local processes when finished. The two temporary state
directories contain only this demo's local service data.

## Verification

The demo was exercised with native Prometheus 3.5.3 and Grafana 11.6.0.
Grafana loaded the dashboard and its data source; panel queries returned
the expected normal and incident values, and the scrape status changed
to down after the exporter stopped. All 25 Python regression tests passed.

References: [Prometheus query API](https://prometheus.io/docs/prometheus/latest/querying/api/)
and [Grafana provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/).
