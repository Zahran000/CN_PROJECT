# CS3001 Computer Networks Project

This project builds and evaluates a small routed lab in Ubuntu Linux network namespaces. It implements a relay-aware DHCP server, DHCP relay agents, and a DNS resolver, then measures their behavior under three network conditions.

## Architecture

| Component | Namespace / address | Purpose |
|---|---|---|
| Central DHCP and DNS server | `cn-server`, `192.168.10.10/24` | Serves DHCP requests relayed from both client LANs and resolves local or upstream DNS names. |
| Router 1 | `cn-router1`, server-side `192.168.10.1/24`, client-side `192.168.20.1/24` | Routes the first client LAN and relays DHCP broadcasts. |
| Router 2 | `cn-router2`, server-side `192.168.10.2/24`, client-side `192.168.30.1/24` | Routes the second client LAN and relays DHCP broadcasts. |
| Client 1 | `cn-client20`, DHCP address `192.168.20.100` | Exercises DHCP and DNS through Router 1. |
| Client 2 | `cn-client30`, DHCP address `192.168.30.100` | Exercises DHCP and DNS through Router 2. |

![Routed DHCP and DNS namespace topology](docs/network_architecture.svg)

Both DHCP pools span `.100`–`.200`. The relay sets `giaddr` to the client-facing gateway (`192.168.20.1` or `192.168.30.1`) so the server can choose the correct subnet scope. The local DNS zone serves `server.lab.test` (`192.168.10.10`) and returns authoritative NXDOMAIN for other names inside `lab.test`. Names outside that zone are forwarded to `8.8.8.8`, with a cache TTL capped at 30 seconds.

## Requirements

- Ubuntu Server 24.04 with Python 3, `iproute2`, `iptables`, `ethtool`, `tcpdump`, and `editcap`.
- Root privileges for namespace setup, packet capture, and experiment execution.
- Run end-to-end testing in the Ubuntu VM; Windows alone does not provide the Linux namespaces and `tc netem` behavior used by this project.

## Run the experiment

From the project directory in the Ubuntu VM:

```bash
sudo bash scripts/run_corrected_evaluation.sh
```

The script runs the unit tests, creates the topology, disables TX checksum offload on both router client-facing links, executes three runs per condition, and validates the output. It writes four measurements per client/run: Discover-to-ACK time, local DNS, first upstream DNS lookup, and repeated upstream DNS lookup. It reports failed operations but preserves them as measured outcomes instead of treating them as a runner crash. The default corrected evaluation and fresh logs go under `submission/updated-evaluation/`. It refuses to overwrite an existing output or log directory; provide a new CSV path as an argument for another run.

The DHCP duration starts immediately before the first Discover send and stops when the matching ACK is received. Client interface address and route configuration occur outside the measured interval. The CSV describes completed exchanges under the configured retry policy; it does not record how many retries each measurement needed.

For an instructor demonstration, run the evaluation and display its topology/results as two steps:

```bash
sudo bash scripts/run_instructor_demo.sh
sudo bash scripts/show_instructor_demo.sh
```

The first script chooses a new timestamped output folder, runs the tests, creates the topology, and records the three-condition evaluation. The second displays the namespaces, router routes, and success/failure counts from that exact CSV. The topology remains running for inspection.

After the demonstration, remove the namespaces and restore the host forwarding state:

```bash
sudo bash scripts/cleanup_topology.sh
```

The three conditions are:

1. `reliable`: no impairment qdisc.
2. `loss`: 10% packet loss.
3. `mixed`: 100 ms delay and 5% packet loss.

## Tests

Run the standard-library unit tests on a machine with Python:

```bash
python3 -m unittest discover -s tests -v
```

This does not replace end-to-end validation in the Ubuntu VM.

## Evidence and submission checklist

The corrected measurements are in `submission/updated-evaluation/results.csv` with fresh service logs under `submission/updated-evaluation/logs/`. The corrected Word report is `submission/updated-evaluation/report/technical_report.docx`; the expanded study guide is `submission/updated-evaluation/Project_Study_and_Viva_Guide_Expanded.docx`.

The corrected CSV has 72 measurements: 69 successes and three DNS timeouts under 10% loss. The previous all-success CSV and three older evidence files have been moved to `submission/archive-original/` for historical reference; they are not current-run evidence. The original `CN_Project_Submission.zip` remains unchanged.

To collect fresh packet captures in Ubuntu, first run `sudo bash scripts/run_instructor_demo.sh`, then run `sudo bash capture_evidence.sh` while the namespaces are still running. This helper saves new router PCAPNGs in a timestamped `submission/evidence/capture-*` folder and performs a separate one-run-per-condition diagnostic; that diagnostic is not the 72-row corrected dataset. The helper does not create screenshots automatically. The PDFs under `report/` and `submission/report/` remain pre-correction copies; do not present them as containing corrected results. The submitted proposal is under `submission/proposal/`. Do not replace the corrected run's three DNS timeouts with selectively rerun or omitted results.

## Project map

- `src/`: DHCP, relay, DNS, and client implementations.
- `scripts/`: topology setup and cleanup.
- `experiments/`: impairment and experiment runner.
- `tests/`: focused protocol/client tests.
- `docs/implementation.md`: detailed implementation notes and runbook.
- `report/technical_report.md`: report draft and results analysis.
- `submission/evidence/`: fresh packet captures created by `capture_evidence.sh`.
- `submission/archive-original/`: pre-correction CSV and evidence preserved for history.
- `submission/updated-evaluation/`: corrected CSV, logs, updated report, and study guide.
- `run.sh OUTPUT.csv [RUNS]`: optional wrapper; requires an explicit output path and defaults to three runs.
- `scripts/run_corrected_evaluation.sh [OUTPUT.csv]`: runs unit tests, topology setup, the corrected three-condition experiment, and CSV validation without overwriting existing results.
- `scripts/run_instructor_demo.sh`: runs the full evaluation in a fresh timestamped folder and remembers its CSV path for the display step.
- `scripts/show_instructor_demo.sh`: displays the topology and summarizes the CSV from the most recent instructor demo.
- `capture_evidence.sh [OUTPUT_DIR]`: optional capture helper; writes to a new timestamped evidence folder by default.
- `diagnose_dhcp.sh [OUTPUT.csv]`: optional DHCP diagnostic; writes to `/tmp/cn-dhcp-diagnostic/results.csv` by default.
