#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    echo "Run this script with sudo/root." >&2
    exit 1
fi
if [[ $# -ne 1 ]]; then
    echo "Usage: $0 reliable|loss|mixed" >&2
    exit 2
fi

condition=$1
case "$condition" in
    reliable|loss|mixed) ;;
    *)
        echo "Unknown condition: $condition (expected reliable, loss, or mixed)" >&2
        exit 2
        ;;
esac

for namespace in cn-router1 cn-router2; do
    for interface in eth0 eth1; do
        ip netns exec "$namespace" tc qdisc del dev "$interface" root 2>/dev/null || true
        case "$condition" in
            reliable)
                ;;
            loss)
                ip netns exec "$namespace" tc qdisc replace dev "$interface" root netem loss 10%
                ;;
            mixed)
                ip netns exec "$namespace" tc qdisc replace dev "$interface" root netem delay 100ms loss 5%
                ;;
        esac
    done
done

echo "Applied '$condition' to router egress interfaces."
