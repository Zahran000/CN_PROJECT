"""Small BOOTP/DHCP wire-format helpers shared by the server and relay."""

import ipaddress
import struct
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple


BOOTP_HEADER_SIZE = 236
DHCP_COOKIE = b"\x63\x82\x53\x63"
OPTION_END = 255


@dataclass(frozen=True)
class BootpPacket:
    op: int
    htype: int
    hlen: int
    hops: int
    xid: int
    secs: int
    flags: int
    ciaddr: str
    yiaddr: str
    siaddr: str
    giaddr: str
    chaddr: bytes
    raw: bytes

    @property
    def mac(self) -> bytes:
        return self.chaddr[: self.hlen]


def parse_options(packet: bytes) -> Dict[int, List[bytes]]:
    if len(packet) < BOOTP_HEADER_SIZE + 4 or packet[BOOTP_HEADER_SIZE : BOOTP_HEADER_SIZE + 4] != DHCP_COOKIE:
        raise ValueError("packet has no complete DHCP options field")

    options: Dict[int, List[bytes]] = {}
    offset = BOOTP_HEADER_SIZE + 4
    while offset < len(packet):
        code = packet[offset]
        offset += 1
        if code == 0:
            continue
        if code == OPTION_END:
            break
        if offset >= len(packet):
            raise ValueError("truncated DHCP option length")
        length = packet[offset]
        offset += 1
        end = offset + length
        if end > len(packet):
            raise ValueError("truncated DHCP option value")
        options.setdefault(code, []).append(packet[offset:end])
        offset = end
    return options


def first_option(options: Dict[int, List[bytes]], code: int) -> Optional[bytes]:
    values = options.get(code)
    return values[0] if values else None


def message_type(packet: bytes) -> Optional[int]:
    value = first_option(parse_options(packet), 53)
    return value[0] if value and len(value) == 1 else None


def parse_bootp(packet: bytes) -> BootpPacket:
    if len(packet) < BOOTP_HEADER_SIZE:
        raise ValueError("truncated BOOTP header")
    values = struct.unpack("!BBBBIHH4s4s4s4s16s64s128s", packet[:BOOTP_HEADER_SIZE])
    op, htype, hlen, hops, xid, secs, flags = values[:7]
    if not 1 <= hlen <= 16:
        raise ValueError("invalid BOOTP hardware address length")
    return BootpPacket(
        op=op,
        htype=htype,
        hlen=hlen,
        hops=hops,
        xid=xid,
        secs=secs,
        flags=flags,
        ciaddr=str(ipaddress.IPv4Address(values[7])),
        yiaddr=str(ipaddress.IPv4Address(values[8])),
        siaddr=str(ipaddress.IPv4Address(values[9])),
        giaddr=str(ipaddress.IPv4Address(values[10])),
        chaddr=values[11],
        raw=packet,
    )


def build_client_packet(
    message: int,
    mac: bytes,
    xid: int,
    requested_ip: Optional[str] = None,
    server_id: Optional[str] = None,
) -> bytes:
    if not 1 <= len(mac) <= 16:
        raise ValueError("hardware address must contain 1 to 16 bytes")
    header = struct.pack(
        "!BBBBIHH4s4s4s4s16s64s128s",
        1,
        1,
        len(mac),
        0,
        xid,
        0,
        0x8000,
        b"\0" * 4,
        b"\0" * 4,
        b"\0" * 4,
        b"\0" * 4,
        mac.ljust(16, b"\0"),
        b"\0" * 64,
        b"\0" * 128,
    )
    options = bytearray(DHCP_COOKIE)
    options.extend((53, 1, message))
    if requested_ip:
        options.extend((50, 4))
        options.extend(ipaddress.IPv4Address(requested_ip).packed)
    if server_id:
        options.extend((54, 4))
        options.extend(ipaddress.IPv4Address(server_id).packed)
    if message == 1:
        options.extend((55, 5, 1, 3, 6, 51, 54))
    options.append(OPTION_END)
    return header + bytes(options)


def build_server_packet(
    request: BootpPacket,
    message: int,
    server_ip: str,
    options: Iterable[Tuple[int, bytes]],
    yiaddr: str = "0.0.0.0",
) -> bytes:
    header = struct.pack(
        "!BBBBIHH4s4s4s4s16s64s128s",
        2,
        request.htype,
        request.hlen,
        request.hops,
        request.xid,
        request.secs,
        request.flags,
        ipaddress.IPv4Address(request.ciaddr).packed,
        ipaddress.IPv4Address(yiaddr).packed,
        ipaddress.IPv4Address(server_ip).packed,
        ipaddress.IPv4Address(request.giaddr).packed,
        request.chaddr,
        b"\0" * 64,
        b"\0" * 128,
    )
    encoded = bytearray(DHCP_COOKIE)
    encoded.extend((53, 1, message))
    for code, value in options:
        if len(value) > 255:
            raise ValueError("DHCP option value exceeds 255 bytes")
        encoded.extend((code, len(value)))
        encoded.extend(value)
    encoded.append(OPTION_END)
    return header + bytes(encoded)


def ip_option(address: str) -> bytes:
    return ipaddress.IPv4Address(address).packed


def uint32_option(value: int) -> bytes:
    return struct.pack("!I", value)
