#!/usr/bin/env bash
set -euo pipefail

STATE_FILE=/run/cn-netns-lab.state

if [[ "${EUID}" -ne 0 ]]; then
    echo "Run this script with sudo/root." >&2
    exit 1
fi

if [[ -f "$STATE_FILE" ]]; then
    read -r previous_forward uplink < "$STATE_FILE"
    if command -v iptables >/dev/null 2>&1 && [[ -n "${uplink:-}" ]]; then
        iptables -C FORWARD -i v-server-uplink -o "$uplink" -s 172.31.255.0/30 -j ACCEPT 2>/dev/null \
            && iptables -D FORWARD -i v-server-uplink -o "$uplink" -s 172.31.255.0/30 -j ACCEPT || true
        iptables -C FORWARD -i "$uplink" -o v-server-uplink -d 172.31.255.0/30 \
            -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT 2>/dev/null \
            && iptables -D FORWARD -i "$uplink" -o v-server-uplink -d 172.31.255.0/30 \
            -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT || true
        iptables -t nat -C POSTROUTING -s 172.31.255.0/30 -o "$uplink" -j MASQUERADE 2>/dev/null \
            && iptables -t nat -D POSTROUTING -s 172.31.255.0/30 -o "$uplink" -j MASQUERADE || true
    fi
    if [[ "${previous_forward:-}" == "0" || "${previous_forward:-}" == "1" ]]; then
        sysctl -q -w "net.ipv4.ip_forward=$previous_forward"
    fi
    rm -f -- "$STATE_FILE"
fi

for namespace in cn-client20 cn-client30 cn-router1 cn-router2 cn-server; do
    ip netns del "$namespace" 2>/dev/null || true
done

for link in v-server-host v-router1-host v-router2-host v-server-uplink; do
    ip link del "$link" 2>/dev/null || true
done

ip link set br-cn-server down 2>/dev/null || true
ip link del br-cn-server type bridge 2>/dev/null || true
