#!/usr/bin/env bash
set -euo pipefail

STATE_FILE=/run/cn-netns-lab.state
SERVER_BRIDGE=br-cn-server

if [[ "${EUID}" -ne 0 ]]; then
    echo "Run this script with sudo/root." >&2
    exit 1
fi
if ! command -v iptables >/dev/null 2>&1; then
    echo "iptables is required to provide the server namespace with upstream DNS access." >&2
    echo "Install it with: sudo apt install -y iptables" >&2
    exit 1
fi
if ! command -v ethtool >/dev/null 2>&1; then
    echo "ethtool is required to disable TX checksum offload on router client links." >&2
    echo "Install it with: sudo apt install -y ethtool" >&2
    exit 1
fi

UPLINK=$(ip route show default | awk 'NR == 1 {print $5}')
if [[ -z "$UPLINK" ]]; then
    echo "No default-route interface found; the VM needs its NAT adapter online." >&2
    exit 1
fi

bash "$(dirname "$0")/cleanup_topology.sh"
PREVIOUS_FORWARD=$(sysctl -n net.ipv4.ip_forward)
printf '%s %s\n' "$PREVIOUS_FORWARD" "$UPLINK" > "$STATE_FILE"

ip netns add cn-server
ip netns add cn-router1
ip netns add cn-router2
ip netns add cn-client20
ip netns add cn-client30

ip link add "$SERVER_BRIDGE" type bridge
ip link set "$SERVER_BRIDGE" up

make_server_link() {
    local host_if=$1
    local namespace=$2
    local address=$3
    local temp_if=$4
    ip link add "$host_if" type veth peer name "$temp_if"
    ip link set "$temp_if" netns "$namespace"
    ip link set "$host_if" master "$SERVER_BRIDGE"
    ip link set "$host_if" up
    ip -n "$namespace" link set "$temp_if" name eth0
    ip -n "$namespace" address add "$address" dev eth0
    ip -n "$namespace" link set eth0 up
    ip -n "$namespace" link set lo up
}

make_server_link v-server-host cn-server 192.168.10.10/24 p-srv
make_server_link v-router1-host cn-router1 192.168.10.1/24 p-r1
make_server_link v-router2-host cn-router2 192.168.10.2/24 p-r2

make_client_link() {
    local router=$1
    local router_if=$2
    local client=$3
    local router_peer=$4
    local client_peer=$5
    local router_address=$6
    ip link add "$router_peer" type veth peer name "$client_peer"
    ip link set "$router_peer" netns "$router"
    ip link set "$client_peer" netns "$client"
    ip -n "$router" link set "$router_peer" name "$router_if"
    ip -n "$client" link set "$client_peer" name eth0
    ip -n "$router" address add "$router_address" dev "$router_if"
    ip -n "$router" link set "$router_if" up
    ip -n "$client" link set lo up
    ip -n "$client" link set eth0 up
}

make_client_link cn-router1 eth1 cn-client20 v-r1-client v-client20 192.168.20.1/24
make_client_link cn-router2 eth1 cn-client30 v-r2-client v-client30 192.168.30.1/24
ip netns exec cn-router1 ethtool -K eth1 tx off
ip netns exec cn-router2 ethtool -K eth1 tx off

ip link add v-server-uplink type veth peer name v-srv-ns
ip link set v-srv-ns netns cn-server
ip -n cn-server link set v-srv-ns name eth1
ip address add 172.31.255.1/30 dev v-server-uplink
ip link set v-server-uplink up
ip -n cn-server address add 172.31.255.2/30 dev eth1
ip -n cn-server link set eth1 up

ip -n cn-server route replace 192.168.20.0/24 via 192.168.10.1 dev eth0
ip -n cn-server route replace 192.168.30.0/24 via 192.168.10.2 dev eth0
ip -n cn-server route replace default via 172.31.255.1 dev eth1
ip -n cn-router1 route replace default via 192.168.10.10 dev eth0
ip -n cn-router2 route replace default via 192.168.10.10 dev eth0

ip netns exec cn-router1 sysctl -q -w net.ipv4.ip_forward=1
ip netns exec cn-router2 sysctl -q -w net.ipv4.ip_forward=1
sysctl -q -w net.ipv4.ip_forward=1

iptables -I FORWARD 1 -i v-server-uplink -o "$UPLINK" -s 172.31.255.0/30 -j ACCEPT
iptables -I FORWARD 1 -i "$UPLINK" -o v-server-uplink -d 172.31.255.0/30 \
    -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -t nat -A POSTROUTING -s 172.31.255.0/30 -o "$UPLINK" -j MASQUERADE

echo "Namespace topology is ready."
echo "Server: 192.168.10.10; router gateways: 192.168.20.1 and 192.168.30.1"
echo "Run scripts/cleanup_topology.sh to remove it and restore host forwarding."
