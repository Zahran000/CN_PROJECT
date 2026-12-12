# Relay-Aware DHCP and DNS Services in a Routed Linux Namespace Lab

**Course:** CS3001 Computer Networks  
**Project:** Custom DHCP server, relay agents, and DNS resolver  
**Group members:**
- Syed Zahran Ali - 24K_0672
- Burair - 24K_0775
- Maaz - 24K_0542

**Submission date:** 29 November 2026

**Correction note:** This is a post-submission corrected evaluation. The original submission archive is retained unchanged; this version corrects the DHCP timing boundary and uses fresh logs.

## Abstract

This project implements a small routed network lab using Linux network namespaces. A central server runs a custom DHCP server and DNS resolver. Two routers connect the server network to two separate client subnets and run DHCP relay agents. Each client obtains its address through a relayed DHCP exchange, then tests local and upstream DNS resolution. The experiment evaluates DHCP DORA completion and three DNS operations under reliable, packet-loss, and mixed delay/loss conditions.

The corrected experiment dataset contains 72 measurements: three conditions, three runs per condition, two clients, and four measurements per client/run. Sixty-nine operations succeeded; the three failures were DNS timeouts under 10% packet loss. The corrected DHCP timer measures from the first Discover send through receipt of the matching ACK, excluding interface configuration. Reliable-condition means were 2.42 ms for DHCP DORA, 2.15 ms for local DNS, 80.42 ms for the first upstream DNS lookup, and 0.81 ms for the repeated upstream lookup. Loss and mixed conditions showed higher timings and greater variability. These results are descriptive rather than conclusive: each condition/test cell has six observations, and the loss condition includes timeout failures and substantial outliers.

## 1. Introduction and objectives

DHCP clients commonly begin with a broadcast because they do not yet have a configured address or know the server's location. Routers do not normally forward local broadcast traffic between IP subnets. A DHCP relay agent solves this problem by receiving the client's broadcast, adding information about the originating subnet, and forwarding the request to a server reachable on another network. The server uses this relay information to choose an address pool and sends its reply back through the relay.

DNS provides name-to-address resolution. This implementation answers a configured local name itself and forwards non-local queries to an upstream resolver. It also caches upstream answers for a bounded period. The project objectives were:

1. Implement and observe the DHCP Discover, Offer, Request, and ACK (DORA) exchange across routed subnets.
2. Use relay `giaddr` information to select the correct DHCP scope for each client LAN.
3. Provide a local DNS answer and resolve upstream names through a caching resolver.
4. Compare measured service timings under three controlled `tc netem` conditions.
5. Capture packet-level evidence and document routing and reproducibility.

## 2. Topology and addressing

The lab has three IP networks and five namespaces: one server, two routers, and two clients. The server and server-facing router interfaces share `192.168.10.0/24`. Router 1 serves `192.168.20.0/24`; Router 2 serves `192.168.30.0/24`. Each client LAN uses a point-to-point virtual Ethernet link to its router. A server-side Linux bridge connects the central server and both routers. The server also uses a dedicated virtual uplink and the VM's NAT connection for upstream DNS access. The companion diagram, `../docs/network_architecture.svg`, shows the subnets, interfaces, service ports, routes, relay paths, and upstream DNS path.

| Node / interface | Address | Function |
|---|---:|---|
| Central server, `cn-server` | `192.168.10.10/24` | DHCP server and DNS resolver |
| Router 1, server-facing `eth0` | `192.168.10.1/24` | Route toward central server |
| Router 1, client-facing `eth1` | `192.168.20.1/24` | Gateway and DHCP relay for LAN 1 |
| Client 1, `cn-client20` | `192.168.20.100/24` | DHCP client on LAN 1 |
| Router 2, server-facing `eth0` | `192.168.10.2/24` | Route toward central server |
| Router 2, client-facing `eth1` | `192.168.30.1/24` | Gateway and DHCP relay for LAN 2 |
| Client 2, `cn-client30` | `192.168.30.100/24` | DHCP client on LAN 2 |
| Server namespace uplink | `172.31.255.2/30` | Upstream connectivity via host-side `.1` |

IPv4 forwarding is enabled on the two router namespaces. The server has static routes for both client networks via their corresponding router addresses. Route-table evidence collected during validation showed Router 1's default route via `192.168.10.10`, Router 2's default route via `192.168.10.10`, and server routes for `192.168.20.0/24` via `192.168.10.1` and `192.168.30.0/24` via `192.168.10.2`.

The client-to-server traceroute completed with hop 1 at `192.168.20.1` and hop 2 at `192.168.10.10`. This confirms that the client reaches the central server through Router 1. Client-to-client forwarding is not claimed as a tested project feature.

## 3. Software implementation

### 3.1 DHCP server

The DHCP server implements packet encoding/decoding and the DORA workflow. It maintains separate address pools for the two client LANs, with leases in the `.100`–`.200` range and a configured lease duration of 120 seconds. When a relayed request arrives, the server uses `giaddr` to identify the client-facing subnet and select that subnet's pool. The server returns the selected address, subnet mask, default gateway, DNS server, lease information, and server identifier in the DHCP options.

The configured relay addresses are `192.168.20.1` and `192.168.30.1`, not the routers' server-facing addresses. For example, the Router 1 Offer evidence shows a transaction ID, offered address `192.168.20.100`, and “Relay agent IP address” `192.168.20.1`. In the BOOTP header that relay-agent address is `giaddr`.

### 3.2 DHCP relay agents

Each router runs a relay agent on its client-facing network. It receives DHCP client broadcasts, forwards them to the central server, and uses the relay information to associate replies with the correct client LAN. The relay sends the server's Offer/ACK onto the relevant client-facing link. The packet captures are intended to show the full Discover/Offer/Request/ACK sequence on both routed client networks.

### 3.3 DNS resolver

The resolver serves the local `lab.test` zone, including `server.lab.test` mapped to `192.168.10.10`. Other names under the local zone that are not configured are answered authoritatively as nonexistent. Non-local queries are forwarded to `8.8.8.8`. Successful upstream answers are cached with a maximum TTL of 30 seconds. The experiment distinguishes a first upstream lookup from a repeated lookup to observe the effect of the resolver cache.

## 4. Experimental method

The experiment runner starts the services, runs the test client in each client namespace, and records the condition, run, client namespace, subnet, test, status, duration, address/query, and details in `submission/updated-evaluation/results.csv`. Each of three runs under each condition tests both clients. Each client/run records four operations:

- DHCP DORA completion.
- Local DNS lookup for `server.lab.test`.
- First upstream DNS lookup.
- Repeated upstream DNS lookup.

The three impairment conditions are:

| Condition | Router-interface impairment |
|---|---|
| Reliable | No impairment qdisc |
| Loss | 10% packet loss |
| Mixed | 100 ms delay plus 5% packet loss |

The impairments are applied to router egress interfaces. The corrected CSV has 72 rows, with 24 observations per condition and six observations per condition/test cell. The reliable and mixed conditions each had 24/24 successful operations; the 10% loss condition had 21/24. For each cell, the report gives the arithmetic mean and sample standard deviation (`n = 6`) of all recorded durations, including failed attempts that timed out. A failed DNS operation's duration is the time until the client stopped retrying. These statistics describe this dataset; they are not estimates from a large-scale or repeated independent deployment.

## 5. Results

**Mean duration ± sample standard deviation (milliseconds; six observations per cell). Successes are shown as `x/6`; durations include timed-out failures.**

| Operation | Reliable | 10% loss | 100 ms + 5% loss |
|---|---:|---:|---:|
| DHCP Discover-to-ACK | 2.42 ± 0.49 (6/6) | 339.97 ± 523.83 (6/6) | 1,385.37 ± 584.17 (6/6) |
| Local DNS | 2.15 ± 0.33 (6/6) | 2,122.14 ± 2,642.00 (4/6) | 1,173.99 ± 900.64 (6/6) |
| First upstream DNS | 80.42 ± 45.79 (6/6) | 1,414.42 ± 1,630.46 (5/6) | 315.09 ± 125.73 (6/6) |
| Repeated upstream DNS | 0.81 ± 0.07 (6/6) | 334.61 ± 817.77 (6/6) | 349.96 ± 206.67 (6/6) |

The reliable condition completed all 24 operations. Its repeated upstream lookup was much faster on average than its first lookup, consistent with a cache hit avoiding another upstream query. The client-to-resolver packets still traverse the routed lab on a cache hit.

Under 10% loss, 21 of 24 operations succeeded. DHCP completed on all six client/run observations. Local DNS succeeded four times and timed out twice; first upstream DNS succeeded five times and timed out once; repeated upstream DNS succeeded all six times. The three DNS failures were `dns_local` for `cn-client20` in runs 1 and 3, and `dns_upstream_first` for `cn-client30` in run 1. Their recorded durations include time spent waiting for configured retries to time out. The CSV does not record per-query attempt counts, and the logs do not identify which specific packet loss caused each timeout, so no more specific cause is claimed.

The mixed condition completed all 24 operations. DHCP's mean was 1,385.37 ms, local DNS's was 1,173.99 ms, first upstream DNS's was 315.09 ms, and repeated upstream DNS's was 349.96 ms. The repeated lookup was not always faster under impairment because the client-to-resolver path remains affected by the router qdiscs, and timing can include retries. The high spread—especially for DNS under loss—should be reported as observed, not attributed to a specific cause without packet-level evidence.

## 6. Packet and routing evidence

Previously collected DHCP and DNS captures at both routers remain in `submission/evidence/router1_protocols.pcapng` and `submission/evidence/router2_protocols.pcapng`. They illustrate the protocol exchanges but were not captured during the corrected timing run. The annotated Wireshark and terminal screenshots are assembled in `submission/evidence/evidence images.docx`; they identify DHCP message types, transaction IDs, offered addresses, relay `giaddr`, DNS questions and answers, route tables, client addresses, and the client-to-server traceroute.

The annotated evidence document contains terminal captures for:

1. Router 1, Router 2, and server route tables.
2. Client 1 and Client 2 addresses confirming `.20.100` and `.30.100`.
3. Traceroute from `cn-client20` to `192.168.10.10`, showing `192.168.20.1` followed by `192.168.10.10`.

## 7. Scope differences from the proposal

The final implementation and evaluation do not cover every planned feature. The updated proposal now reflects the implemented local DNS data (`server.lab.test`) and the external test name (`example.com`). The DHCP lease-pool code expires stale leases and reuses an existing client's lease, but no timed, end-to-end renewal or expiry experiment was performed. Pool exhaustion is covered by a focused unit test, not by the two-client namespace experiment. The measured CSV therefore reports DORA and DNS timings only; it should not be read as evidence for unmeasured lease lifecycle or multi-client behavior.


## 8. Limitations and future work

The experiment uses one client per subnet and a total of six samples for each condition/test cell. It therefore demonstrates the basic routed service workflow but does not measure large-client scaling, pool exhaustion, or long-term lease renewal/expiry behavior. The namespace topology and virtual interfaces are controlled software emulation, not physical routers. The upstream path depends on the VM's NAT connectivity and the availability of the configured external resolver.

The high timing spread and three DNS timeouts under packet loss warrant follow-up runs and packet-level investigation. Per-query retry counts are not present in the CSV, so the exact contribution of retransmissions cannot be quantified from this run. Any follow-up should preserve this corrected CSV, use a separate output path, and report the sample counts and statistics independently. Additional useful tests include pool exhaustion, lease renewal, lease expiration, and address uniqueness with multiple clients per LAN.

## 9. Reproducibility

From the project directory in the Ubuntu VM, run the corrected evaluation:

```bash
sudo bash scripts/run_corrected_evaluation.sh
```

The script runs the unit tests, sets up the topology, and records three runs per condition to `submission/updated-evaluation/results.csv` with fresh service logs alongside it. It refuses to overwrite an existing output or log directory. It preserves completed measurements even when some operations time out; report those as failures rather than silently discarding them. The focused unit tests use Python's standard library:

```bash
python3 -m unittest discover -s tests -v
```

Remove the lab namespaces and restore the host forwarding state after testing:

```bash
sudo bash scripts/cleanup_topology.sh
```

Detailed setup and troubleshooting notes are in `docs/implementation.md`.

## 10. AI-use disclosure

Generative AI tools were used to assist with project code drafting and debugging, troubleshooting explanations, and preparation of the report and README. The project group ran the namespace experiments and collected the CSV, packet captures, and routing evidence. The corrected measurements in this report are summarized from `submission/updated-evaluation/results.csv`. The group remains responsible for checking the submitted materials and for the final work.

## References

- D. Droms, “Dynamic Host Configuration Protocol,” RFC 2131, 1997.
- P. Mockapetris, “Domain Names—Concepts and Facilities,” RFC 1034, 1987.
- P. Mockapetris, “Domain Names—Implementation and Specification,” RFC 1035, 1987.
- Linux `ip-netns(8)`, `tc-netem(8)`, and `tcpdump(8)` manual pages.
