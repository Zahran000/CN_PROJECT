#!/usr/bin/env python3
"""A small, relay-aware DHCPv4 server for the CS3001 namespace lab."""

import argparse
import ipaddress
import logging
import socket
import time
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from dhcp_protocol import (
    build_server_packet,
    first_option,
    ip_option,
    message_type,
    parse_bootp,
    parse_options,
    uint32_option,
)


LOG = logging.getLogger("dhcp-server")
SERVER_IP = "192.168.10.10"
LEASE_SECONDS = 120
SCOPES = {
    "192.168.10.1": ("192.168.20.0/24", "192.168.20.1"),
    "192.168.10.2": ("192.168.30.0/24", "192.168.30.1"),
}


@dataclass
class Lease:
    address: str
    expires_at: float


class LeasePool:
    def __init__(self, lease_seconds: int) -> None:
        self.lease_seconds = lease_seconds
        self.leases: Dict[Tuple[str, bytes], Lease] = {}

    def _active(self) -> Dict[Tuple[str, bytes], Lease]:
        now = time.monotonic()
        self.leases = {key: lease for key, lease in self.leases.items() if lease.expires_at > now}
        return self.leases

    def reserve(
        self, network: str, mac: bytes, requested: Optional[str], strict: bool = False
    ) -> Optional[str]:
        active = self._active()
        key = (network, mac)
        current = active.get(key)
        if current:
            if requested is None or requested == current.address:
                current.expires_at = time.monotonic() + self.lease_seconds
                return current.address

        subnet = ipaddress.IPv4Network(network)
        usable = [str(address) for address in subnet.hosts() if 100 <= address.packed[3] <= 200]
        occupied = {
            lease.address
            for other_key, lease in active.items()
            if other_key != key
        }
        candidate = None
        if requested:
            try:
                parsed = ipaddress.IPv4Address(requested)
                if parsed in subnet and 100 <= parsed.packed[3] <= 200 and requested not in occupied:
                    candidate = str(parsed)
            except ipaddress.AddressValueError:
                pass
        if strict and requested and candidate is None:
            return None
        if candidate is None:
            candidate = next((address for address in usable if address not in occupied), None)
        if candidate is None:
            return None
        active[key] = Lease(candidate, time.monotonic() + self.lease_seconds)
        return candidate

    def owns(self, network: str, mac: bytes, address: str) -> bool:
        lease = self._active().get((network, mac))
        if lease:
            return lease.address == address
        return False


def select_scope(giaddr: str) -> Optional[Tuple[str, str]]:
    selected = SCOPES.get(giaddr)
    if not selected:
        return None
    return selected


def response_options(router: str, lease_seconds: int) -> list:
    return [
        (54, ip_option(SERVER_IP)),
        (51, uint32_option(lease_seconds)),
        (1, ip_option("255.255.255.0")),
        (3, ip_option(router)),
        (6, ip_option(SERVER_IP)),
    ]


def process_packet(packet: bytes, pool: LeasePool) -> Optional[Tuple[bytes, str, int]]:
    request = parse_bootp(packet)
    if request.op != 1:
        return None
    options = parse_options(packet)
    kind = message_type(packet)
    scope = select_scope(request.giaddr)
    if not scope:
        LOG.warning("Ignoring packet with unsupported giaddr %s", request.giaddr)
        return None
    network, router = scope
    subnet = ipaddress.IPv4Network(network)

    server_id = first_option(options, 54)
    if kind == 3 and server_id and str(ipaddress.IPv4Address(server_id)) != SERVER_IP:
        return None

    requested = first_option(options, 50)
    requested_ip = str(ipaddress.IPv4Address(requested)) if requested and len(requested) == 4 else None
    if kind == 3 and requested_ip is None and request.ciaddr != "0.0.0.0":
        requested_ip = request.ciaddr

    if kind not in (1, 3):
        return None
    if kind == 3 and requested_ip is None:
        response = build_server_packet(
            request, 6, SERVER_IP, [(54, ip_option(SERVER_IP))], "0.0.0.0"
        )
        return response, request.giaddr, 67

    address = pool.reserve(network, request.mac, requested_ip, strict=(kind == 3))
    if not address:
        LOG.warning("No free address in %s for %s", subnet, request.mac.hex(":"))
        if kind == 1:
            return None
        response = build_server_packet(
            request, 6, SERVER_IP, [(54, ip_option(SERVER_IP))], "0.0.0.0"
        )
        return response, request.giaddr, 67

    if kind == 3 and requested_ip and address != requested_ip:
        response = build_server_packet(
            request, 6, SERVER_IP, [(54, ip_option(SERVER_IP))], "0.0.0.0"
        )
        return response, request.giaddr, 67

    reply_kind = 2 if kind == 1 else 5
    response = build_server_packet(
        request,
        reply_kind,
        SERVER_IP,
        response_options(router, pool.lease_seconds),
        address,
    )
    return response, request.giaddr, 67


def serve(bind_ip: str, port: int, lease_seconds: int) -> None:
    pool = LeasePool(lease_seconds)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind((bind_ip, port))
    LOG.info("Listening on %s:%d with %d-second leases", bind_ip, port, lease_seconds)
    while True:
        packet, peer = sock.recvfrom(4096)
        try:
            result = process_packet(packet, pool)
            if result is None:
                continue
            response, giaddr, destination_port = result
            destination = (giaddr, destination_port) if giaddr != "0.0.0.0" else (
                "255.255.255.255",
                68,
            )
            sock.sendto(response, destination)
            decoded = parse_bootp(response)
            LOG.info(
                "Sent DHCP type %s to %s for %s (%s)",
                message_type(response),
                destination,
                decoded.mac.hex(":"),
                decoded.yiaddr,
            )
        except (ValueError, OSError) as error:
            LOG.error("Discarding malformed DHCP packet from %s: %s", peer, error)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=67)
    parser.add_argument("--lease-seconds", type=int, default=LEASE_SECONDS)
    args = parser.parse_args()
    if args.lease_seconds <= 0 or not 1 <= args.port <= 65535:
        parser.error("port and lease duration must be positive valid values")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    serve(args.bind, args.port, args.lease_seconds)


if __name__ == "__main__":
    main()
