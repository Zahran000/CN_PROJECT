# CS3001 Namespace Lab: Implementation and Runbook

## Confirmed experiment design

- Ubuntu Server 24.04.5 VM, with Linux network namespaces and real routed veth links.
- Server/DHCP/DNS: `192.168.10.10/24`; router server-side addresses: `.1` and `.2`.
- Client LANs: `192.168.20.0/24` and `192.168.30.0/24`, gateways `.1` on each LAN.
- One client namespace per LAN for the initial experiment. Each DHCP pool is `.100` through `.200`.
- DHCP lease: 120 seconds. Client DNS: `192.168.10.10`.
- DNS zone: `lab.test`; `server.lab.test` resolves to `192.168.10.10`; other names in the zone return authoritative NXDOMAIN.
- DNS cache TTL is capped at 30 seconds; cache misses are forwarded to `8.8.8.8`.
- Conditions: baseline (no qdisc), 10% loss, and 100 ms delay plus 5% loss. Impairments are attached to both egress interfaces of both routers.
- Three runs per condition, from each of the two client namespaces. The CSV has one row each for DORA, local DNS, first upstream DNS lookup, and repeated upstream lookup.
- DHCP duration is measured from immediately before the first Discover send to receipt of the matching ACK; client address and route configuration are excluded.

The initial namespace layout intentionally uses one direct veth link per client LAN. When adding a second client to either LAN, put a Linux bridge on that LAN and connect both client veths and the router-facing veth to it.

## Code map

- `scripts/setup_topology.sh` builds the five namespaces, shared server-side bridge, veth links, IP addresses, routes, router forwarding, and narrowly scoped NAT for server-namespace upstream DNS.
- `scripts/cleanup_topology.sh` removes only the lab namespaces/links and restores the host namespace's previous IPv4 forwarding setting.
- `src/dhcp_protocol.py` contains BOOTP/DHCP packet parsing and encoding.
- `src/dhcp_server.py` handles Discover/Request, relay `giaddr` scope selection, leases, and Offer/Ack/Nak responses.
- `src/dhcp_relay.py` forwards client broadcasts to the central server and sends relay replies back onto the correct client LAN.
- `src/dns_protocol.py` contains DNS message parsing and encoding; `src/dns_resolver.py` serves local authoritative data and a TTL-limited upstream cache.
- `src/lab_client.py` performs DORA, configures the assigned client address and route, then sends local and upstream DNS queries.
- `experiments/apply_netem.sh` applies or removes the selected impairment; `experiments/run_experiments.py` starts services, runs all clients/conditions, and writes CSV and service logs under `experiments/results/`.
- `run.sh OUTPUT.csv [RUNS]` is an optional wrapper that requires an explicit output path and defaults to three runs. `capture_evidence.sh [OUTPUT_DIR]` writes into a new timestamped directory by default. `diagnose_dhcp.sh [OUTPUT.csv]` writes its diagnostic results under `/tmp` by default.

## Windows-to-VM code transfer

The selected iterative workflow is a VirtualBox shared folder:

1. Power off `cn-netns-lab`.
2. In VirtualBox, open **Settings > Shared Folders**, add `D:\FAST\CN-Project`, set the share name to `CN-Project`, and select **Auto-mount** and **Make Permanent**.
3. In Ubuntu, install the guest mount tools and firewall utility, then grant the login user access:

   ```bash
   sudo apt update
   sudo apt install -y virtualbox-guest-utils iptables ethtool
   sudo usermod -aG vboxsf vboxuser
   sudo reboot
   ```

4. After logging in again, verify the mount:

   ```bash
   ls -la /media/sf_CN-Project
   ```

   The project should be visible at `/media/sf_CN-Project`. If it is not, confirm Guest Additions are active and the share is enabled in the VM settings.

This makes Windows edits visible immediately in the guest; Git can be initialized separately if version history is needed. The scripts are run through `bash`/`python3`, so executable-bit preservation by the shared folder is not required.

## Build and run in Ubuntu

From the mounted project folder:

```bash
cd /media/sf_CN-Project
sudo bash scripts/run_corrected_evaluation.sh
```

The evaluation script runs the unit tests, then builds the topology and runs the corrected experiment. Topology setup requires `iproute2`, `iptables`, and `ethtool`; it disables TX checksum offload on each router's client-facing veth interface, as required by the validated lab setup. It uses the VM's existing default interface for source NAT so the resolver in `cn-server` can reach `8.8.8.8`; it only adds forwarding/NAT rules for the lab's dedicated `172.31.255.0/30` uplink. It saves and restores the host network namespace's previous `net.ipv4.ip_forward` value.

Check the namespace links and routed reachability before running the measurements:

```bash
sudo ip netns list
sudo ip netns exec cn-router1 ping -c 2 192.168.10.10
sudo ip netns exec cn-router2 ping -c 2 192.168.10.10
```

The evaluation wrapper writes the corrected CSV to `submission/updated-evaluation/results.csv` and fresh logs alongside it. It refuses to overwrite an existing CSV or log directory; pass a new path when intentionally running another complete evaluation:

```bash
sudo bash scripts/run_corrected_evaluation.sh submission/updated-evaluation/second-run/results.csv
```

The runner starts one DHCP server and two relays, and starts a fresh DNS resolver for each client/run pair so each pair can measure a cache miss followed by a repeat/cache-hit query. It records Discover-to-ACK and DNS status/timing; component logs are written beside the selected output under `logs/`. Each run truncates those log files to prevent messages from earlier runs appearing as current results. The resolver log labels cache hits and misses. A failed upstream query is recorded as a DNS failure, not reported as success.

To select another output file or run count:

The output path is deliberately separate from the originally submitted results. Preserve it together with the regenerated report for any revised evaluation.

After the experiment, remove the topology:

```bash
sudo bash scripts/cleanup_topology.sh
```

For packet-level evidence, capture in the relevant namespace while the runner is active, for example:

```bash
sudo ip netns exec cn-router1 tcpdump -ni eth1 'port 67 or port 68 or port 53'
```

Do not run two experiment runners simultaneously; they bind the same DHCP/DNS service ports and share the same namespace topology.

## Focused local checks

The protocol unit tests need only Python's standard library:

```bash
python3 -m unittest discover -s tests -v
```

The Windows development host can run these unit tests, but end-to-end validation must run inside Ubuntu because Windows does not provide the Linux namespace, routing, and `tc netem` behavior being evaluated.
