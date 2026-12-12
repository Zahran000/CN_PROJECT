#!/usr/bin/env python3
"""Relay DHCP broadcasts between a client LAN and the central DHCP server."""

import argparse
import ipaddress
import logging
import socket
import struct

from dhcp_protocol import message_type, parse_bootp


LOG = logging.getLogger("dhcp-relay")
IP_PKTINFO = getattr(socket, "IP_PKTINFO", 8)


def pktinfo(ifindex: int, source_ip: str) -> tuple:
    return (
        socket.IPPROTO_IP,
        IP_PKTINFO,
        struct.pack("=I4s4s", ifindex, socket.inet_aton(source_ip), b"\0" * 4),
    )


def serve(client_if: str, server_if: str, client_ip: str, server_ip: str) -> None:
    client_index = socket.if_nametoindex(client_if)
    server_index = socket.if_nametoindex(server_if)
    relay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    relay.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    relay.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    relay.setsockopt(socket.IPPROTO_IP, IP_PKTINFO, 1)
    relay.bind(("0.0.0.0", 67))
    LOG.info(
        "Listening on %s (giaddr %s), forwarding to %s via %s",
        client_if,
        client_ip,
        server_ip,
        server_if,
    )

    while True:
        packet, ancillary, _, peer = relay.recvmsg(4096, socket.CMSG_SPACE(12))
        incoming_index = None
        for level, kind, value in ancillary:
            if level == socket.IPPROTO_IP and kind == IP_PKTINFO and len(value) >= 4:
                incoming_index = struct.unpack("=I", value[:4])[0]
                break
        try:
            bootp = parse_bootp(packet)
            dhcp_type = message_type(packet)
            if incoming_index == client_index and bootp.op == 1 and bootp.giaddr == "0.0.0.0":
                if bootp.hops >= 16:
                    LOG.warning("Dropping packet with exhausted relay hop count")
                    continue
                relayed = bytearray(packet)
                relayed[3] = bootp.hops + 1
                relayed[24:28] = ipaddress.IPv4Address(client_ip).packed
                relay.sendto(relayed, (server_ip, 67))
                LOG.info("Relayed client DHCP type %s from %s", dhcp_type, peer)
                continue

            if (
                incoming_index == server_index
                and bootp.op == 2
                and bootp.giaddr == client_ip
                and dhcp_type in (2, 5, 6)
                and peer[0] == server_ip
                and peer[1] == 67
            ):
                destination_ip = (
                    "255.255.255.255"
                    if bootp.flags & 0x8000 or bootp.yiaddr == "0.0.0.0"
                    else bootp.yiaddr
                )
                relay.sendmsg(
                    [packet],
                    [pktinfo(client_index, client_ip)],
                    0,
                    (destination_ip, 68),
                )
                LOG.info("Forwarded server DHCP type %s to %s", dhcp_type, destination_ip)
        except (ValueError, OSError, struct.error) as error:
            LOG.error("Discarding malformed DHCP packet from %s: %s", peer, error)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-if", required=True)
    parser.add_argument("--server-if", required=True)
    parser.add_argument("--client-ip", required=True)
    parser.add_argument("--server", default="192.168.10.10")
    args = parser.parse_args()
    for address in (args.client_ip, args.server):
        ipaddress.IPv4Address(address)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    serve(args.client_if, args.server_if, args.client_ip, args.server)


if __name__ == "__main__":
    main()
