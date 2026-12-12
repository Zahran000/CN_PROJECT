#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

if [[ "${EUID}" -ne 0 ]]; then
    echo "Run this script with sudo/root." >&2
    exit 1
fi

if ! ip netns exec cn-client20 true >/dev/null 2>&1; then
    bash scripts/setup_topology.sh
fi

CAPTURE_FILE=/tmp/cn-project-dhcp-offer-hex.txt
RESULTS_FILE=${1:-/tmp/cn-dhcp-diagnostic/results.csv}
timeout 90s ip netns exec cn-client20 python3 -u -c '
import socket
import struct

sock = socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, socket.htons(3))
sock.bind(("eth0", 0))
while True:
    packet = sock.recvfrom(65535)[0]
    if not packet or packet[0] >> 4 != 4:
        continue
    header_length = (packet[0] & 15) * 4
    if len(packet) < header_length + 8 or packet[9] != 17:
        continue
    source_port, destination_port = struct.unpack(
        "!HH", packet[header_length : header_length + 4]
    )
    if source_port == 67 and destination_port == 68:
        print(packet.hex(), flush=True)
        break
' > "$CAPTURE_FILE" 2>&1 &
CAPTURE_PID=$!

if python3 experiments/run_experiments.py --runs 1 --output "$RESULTS_FILE"; then
    EXPERIMENT_STATUS=0
else
    EXPERIMENT_STATUS=$?
fi

if wait "$CAPTURE_PID"; then
    CAPTURE_STATUS=0
else
    CAPTURE_STATUS=$?
fi

echo
echo "DHCP Offer packet capture:"
if [[ -s "$CAPTURE_FILE" ]]; then
    cat "$CAPTURE_FILE"
else
    echo "No DHCP Offer was captured by the Python packet socket (timeout status $CAPTURE_STATUS)."
fi

echo
echo "DORA results:"
grep ',dhcp_dora,' "$RESULTS_FILE" || true

exit "$EXPERIMENT_STATUS"
