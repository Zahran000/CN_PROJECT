#!/usr/bin/env python3
"""Perform one DHCP DORA exchange, configure the client, then issue DNS queries."""

import argparse
import ipaddress
import json
import secrets
import socket
import struct
import subprocess
import time
from typing import Dict, Optional, Tuple

from dhcp_protocol import build_client_packet, first_option, message_type, parse_bootp, parse_options
from dns_protocol import build_query, response_answers


def interface_mac(interface: str) -> bytes:
    try:
        import fcntl
    except ImportError as error:
        raise RuntimeError("DHCP client execution requires Linux network interfaces") from error
    request = struct.pack("256s", interface.encode("ascii")[:15])
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as control:
        result = fcntl.ioctl(control.fileno(), 0x8927, request)
    return result[18:24]


def dhcp_exchange(
    interface: str, timeout: float, retries: int
) -> Tuple[Dict[str, object], Optional[Dict[str, str]]]:
    mac = interface_mac(interface)
    xid = secrets.randbits(32)
    started = time.monotonic()
    subprocess.run(
        ["ip", "-4", "addr", "flush", "dev", interface, "scope", "global"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    report: Dict[str, object] = {
        "test": "dhcp_dora",
        "status": "failure",
        "duration_ms": None,
        "address": "",
        "query": "",
        "detail": "",
    }

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        client.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        client.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        client.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface.encode() + b"\0")
        client.bind(("0.0.0.0", 68))

        offer = None
        for _ in range(retries):
            client.sendto(build_client_packet(1, mac, xid), ("255.255.255.255", 67))
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                client.settimeout(max(0.01, deadline - time.monotonic()))
                try:
                    packet, _ = client.recvfrom(4096)
                    bootp = parse_bootp(packet)
                    if bootp.xid == xid and bootp.mac == mac and message_type(packet) == 2:
                        offer = (packet, bootp)
                        break
                except socket.timeout:
                    break
                except ValueError:
                    continue
            if offer:
                break

        if not offer:
            report["detail"] = "No DHCP OFFER received after %d attempts" % retries
            report["duration_ms"] = round((time.monotonic() - started) * 1000, 3)
            return report, None

        offer_packet, offer_bootp = offer
        offer_options = parse_options(offer_packet)
        server_id = first_option(offer_options, 54)
        if not server_id or len(server_id) != 4:
            report["detail"] = "DHCP OFFER did not include a valid server identifier"
            report["duration_ms"] = round((time.monotonic() - started) * 1000, 3)
            return report, None
        server_ip = str(ipaddress.IPv4Address(server_id))
        request = build_client_packet(3, mac, xid, offer_bootp.yiaddr, server_ip)
        acknowledgement = None
        for _ in range(retries):
            client.sendto(request, ("255.255.255.255", 67))
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                client.settimeout(max(0.01, deadline - time.monotonic()))
                try:
                    packet, _ = client.recvfrom(4096)
                    bootp = parse_bootp(packet)
                    if bootp.xid != xid or bootp.mac != mac:
                        continue
                    kind = message_type(packet)
                    if kind == 5:
                        acknowledgement = (packet, bootp)
                        break
                    if kind == 6:
                        report["detail"] = "DHCP server sent NAK"
                        report["duration_ms"] = round((time.monotonic() - started) * 1000, 3)
                        return report, None
                except socket.timeout:
                    break
                except ValueError:
                    continue
            if acknowledgement:
                break

        if not acknowledgement:
            report["detail"] = "No DHCP ACK received after %d attempts" % retries
            report["duration_ms"] = round((time.monotonic() - started) * 1000, 3)
            return report, None

        ack_packet, ack_bootp = acknowledgement
        ack_options = parse_options(ack_packet)
        router = first_option(ack_options, 3)
        dns_server = first_option(ack_options, 6)
        mask = first_option(ack_options, 1)
        if not router or len(router) != 4 or not dns_server or len(dns_server) != 4:
            report["detail"] = "DHCP ACK lacks router or DNS configuration"
            report["duration_ms"] = round((time.monotonic() - started) * 1000, 3)
            return report, None
        prefix = ipaddress.IPv4Network("0.0.0.0/" + str(ipaddress.IPv4Address(mask))).prefixlen if mask else 24
        configuration = {
            "address": ack_bootp.yiaddr,
            "prefix": str(prefix),
            "router": str(ipaddress.IPv4Address(router)),
            "dns": str(ipaddress.IPv4Address(dns_server)),
        }

    subprocess.run(
        ["ip", "addr", "add", "%s/%s" % (configuration["address"], configuration["prefix"]), "dev", interface],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    subprocess.run(
        ["ip", "route", "replace", "default", "via", configuration["router"], "dev", interface],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    report.update(
        status="success",
        duration_ms=round((time.monotonic() - started) * 1000, 3),
        address=configuration["address"],
        detail="DORA completed; client address and default route configured",
    )
    return report, configuration


def dns_query(
    name: str,
    dns_server: str,
    expected_ip: Optional[str],
    timeout: float,
    retries: int,
    test_name: str,
) -> Dict[str, object]:
    started = time.monotonic()
    query_id = secrets.randbelow(65536)
    query = build_query(name, query_id)
    result: Dict[str, object] = {
        "test": test_name,
        "status": "failure",
        "duration_ms": None,
        "address": "",
        "query": name,
        "detail": "",
    }
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        client.settimeout(timeout)
        for _ in range(retries):
            client.sendto(query, (dns_server, 53))
            try:
                response, _ = client.recvfrom(65535)
                if len(response) < 12 or response[:2] != query[:2]:
                    continue
                flags = struct.unpack("!H", response[2:4])[0]
                if not flags & 0x8000:
                    continue
                if flags & 0xF:
                    result["detail"] = "DNS response rcode=%d" % (flags & 0xF)
                    break
                answers = response_answers(response)
                addresses = [address for _, address, _ in answers]
                if not addresses:
                    result["detail"] = "DNS response contained no A records"
                    break
                if expected_ip and expected_ip not in addresses:
                    result["detail"] = "Unexpected A record(s): " + ", ".join(addresses)
                    break
                result.update(
                    status="success",
                    address=",".join(addresses),
                    detail="A record received",
                )
                break
            except socket.timeout:
                result["detail"] = "DNS query timed out"
            except (ValueError, OSError) as error:
                result["detail"] = str(error)
                break
    result["duration_ms"] = round((time.monotonic() - started) * 1000, 3)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interface", default="eth0")
    parser.add_argument("--dhcp-timeout", type=float, default=1.0)
    parser.add_argument("--dhcp-retries", type=int, default=3)
    parser.add_argument("--dns-timeout", type=float, default=2.0)
    parser.add_argument("--dns-retries", type=int, default=2)
    parser.add_argument("--dns-local-name", default="server.lab.test")
    parser.add_argument("--dns-local-ip", default="192.168.10.10")
    parser.add_argument("--dns-upstream-name", default="example.com")
    args = parser.parse_args()
    if min(args.dhcp_timeout, args.dns_timeout) <= 0 or min(args.dhcp_retries, args.dns_retries) < 1:
        parser.error("timeouts and retry counts must be positive")

    report: Dict[str, object] = {"dhcp": None, "dns": []}
    dhcp_result, config = dhcp_exchange(args.interface, args.dhcp_timeout, args.dhcp_retries)
    report["dhcp"] = dhcp_result
    if config:
        dns_results = [
            dns_query(
                args.dns_local_name,
                config["dns"],
                args.dns_local_ip,
                args.dns_timeout,
                args.dns_retries,
                "dns_local",
            ),
            dns_query(
                args.dns_upstream_name,
                config["dns"],
                None,
                args.dns_timeout,
                args.dns_retries,
                "dns_upstream_first",
            ),
            dns_query(
                args.dns_upstream_name,
                config["dns"],
                None,
                args.dns_timeout,
                args.dns_retries,
                "dns_upstream_repeat",
            ),
        ]
    else:
        dns_results = [
            {
                "test": test_name,
                "status": "skipped",
                "duration_ms": "",
                "address": "",
                "query": name,
                "detail": "Skipped because DHCP configuration failed",
            }
            for name, test_name in (
                (args.dns_local_name, "dns_local"),
                (args.dns_upstream_name, "dns_upstream_first"),
                (args.dns_upstream_name, "dns_upstream_repeat"),
            )
        ]
    report["dns"] = dns_results
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
