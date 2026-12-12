#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

if [[ "${EUID}" -ne 0 ]]; then
    echo "Run this script with sudo/root." >&2
    exit 1
fi

for command_name in ip tcpdump editcap python3; do
    if ! command -v "$command_name" >/dev/null 2>&1; then
        echo "Required command not found: $command_name" >&2
        exit 1
    fi
done

if ! ip netns exec cn-router1 true >/dev/null 2>&1 ||
   ! ip netns exec cn-router2 true >/dev/null 2>&1; then
    echo "Lab namespaces are not running. Start the topology first, then rerun this script." >&2
    exit 1
fi

EVIDENCE_DIR=${1:-"$PROJECT_DIR/submission/evidence/capture-$(date +%Y%m%d-%H%M%S)"}
mkdir -p "$EVIDENCE_DIR"

CAPTURE_PIDS=()
stop_captures() {
    local pid
    for pid in "${CAPTURE_PIDS[@]}"; do
        kill -INT "$pid" 2>/dev/null || true
    done
    for pid in "${CAPTURE_PIDS[@]}"; do
        wait "$pid" 2>/dev/null || true
    done
}
trap stop_captures EXIT INT TERM

FILTER="udp port 67 or udp port 68 or udp port 53"
ip netns exec cn-router1 tcpdump -i any -s 0 -U -w /tmp/cn-router1.pcap "$FILTER" \
    > /tmp/cn-router1-capture.log 2>&1 &
CAPTURE_PIDS+=("$!")
ip netns exec cn-router2 tcpdump -i any -s 0 -U -w /tmp/cn-router2.pcap "$FILTER" \
    > /tmp/cn-router2-capture.log 2>&1 &
CAPTURE_PIDS+=("$!")

sleep 2
for pid in "${CAPTURE_PIDS[@]}"; do
    if ! kill -0 "$pid" 2>/dev/null; then
        echo "A tcpdump capture process failed to start. Check /tmp/cn-router*-capture.log." >&2
        exit 1
    fi
done

python3 experiments/run_experiments.py --runs 1 --output /tmp/evidence-run.csv

stop_captures
CAPTURE_PIDS=()
trap - EXIT INT TERM

editcap -F pcapng /tmp/cn-router1.pcap "$EVIDENCE_DIR/router1_protocols.pcapng"
editcap -F pcapng /tmp/cn-router2.pcap "$EVIDENCE_DIR/router2_protocols.pcapng"

echo "Packet traces saved:"
ls -lh "$EVIDENCE_DIR/router1_protocols.pcapng" "$EVIDENCE_DIR/router2_protocols.pcapng"
echo "One-run diagnostic results saved separately at /tmp/evidence-run.csv."
