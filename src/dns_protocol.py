"""Wire-format helpers for the lab's small UDP DNS resolver."""

import ipaddress
import struct
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple


HEADER_SIZE = 12


@dataclass(frozen=True)
class DNSQuestion:
    name: str
    qtype: int
    qclass: int
    question_end: int
    wire: bytes


def decode_name(packet: bytes, offset: int) -> Tuple[str, int]:
    labels: List[str] = []
    cursor = offset
    consumed_end: Optional[int] = None
    visited = set()
    while True:
        if cursor >= len(packet):
            raise ValueError("truncated DNS name")
        length = packet[cursor]
        if length & 0xC0 == 0xC0:
            if cursor + 1 >= len(packet):
                raise ValueError("truncated DNS compression pointer")
            pointer = ((length & 0x3F) << 8) | packet[cursor + 1]
            if pointer >= len(packet) or pointer in visited:
                raise ValueError("invalid or cyclic DNS compression pointer")
            visited.add(pointer)
            if consumed_end is None:
                consumed_end = cursor + 2
            cursor = pointer
            continue
        if length & 0xC0:
            raise ValueError("unsupported DNS label encoding")
        cursor += 1
        if length == 0:
            if consumed_end is None:
                consumed_end = cursor
            return ".".join(labels).lower(), consumed_end
        if length > 63 or cursor + length > len(packet):
            raise ValueError("invalid DNS label length")
        try:
            labels.append(packet[cursor : cursor + length].decode("ascii"))
        except UnicodeDecodeError as error:
            raise ValueError("non-ASCII DNS label") from error
        cursor += length


def parse_question(packet: bytes, allow_response: bool = False) -> DNSQuestion:
    if len(packet) < HEADER_SIZE:
        raise ValueError("truncated DNS header")
    _, flags, qdcount, _, _, _ = struct.unpack("!HHHHHH", packet[:HEADER_SIZE])
    if flags & 0x8000 and not allow_response:
        raise ValueError("DNS packet is a response, not a query")
    if qdcount != 1:
        raise ValueError("exactly one DNS question is required")
    name, offset = decode_name(packet, HEADER_SIZE)
    if offset + 4 > len(packet):
        raise ValueError("truncated DNS question")
    qtype, qclass = struct.unpack("!HH", packet[offset : offset + 4])
    end = offset + 4
    return DNSQuestion(name, qtype, qclass, end, packet[HEADER_SIZE:end])


def encode_name(name: str) -> bytes:
    stripped = name.rstrip(".")
    if not stripped:
        return b"\0"
    encoded = bytearray()
    for label in stripped.split("."):
        label_bytes = label.encode("idna")
        if not 1 <= len(label_bytes) <= 63:
            raise ValueError("DNS labels must be between 1 and 63 bytes")
        encoded.append(len(label_bytes))
        encoded.extend(label_bytes)
    encoded.append(0)
    if len(encoded) > 255:
        raise ValueError("DNS name exceeds 255 bytes")
    return bytes(encoded)


def build_query(name: str, query_id: int, qtype: int = 1) -> bytes:
    header = struct.pack("!HHHHHH", query_id, 0x0100, 1, 0, 0, 0)
    return header + encode_name(name) + struct.pack("!HH", qtype, 1)


def build_local_response(
    query: bytes,
    question: DNSQuestion,
    zone: str,
    records: Dict[str, str],
    ttl: int,
) -> Optional[bytes]:
    zone = zone.rstrip(".").lower()
    if question.name != zone and not question.name.endswith("." + zone):
        return None

    record_address = records.get(question.name)
    nxdomain = record_address is None
    answer_count = int(not nxdomain and question.qtype == 1 and question.qclass == 1)
    query_id, query_flags = struct.unpack("!HH", query[:4])
    flags = 0x8000 | 0x0400 | 0x0080 | (query_flags & 0x0100) | (3 if nxdomain else 0)
    header = struct.pack("!HHHHHH", query_id, flags, 1, answer_count, 0, 0)
    response = bytearray(header + query[HEADER_SIZE : question.question_end])
    if answer_count:
        response.extend(b"\xc0\x0c")
        response.extend(struct.pack("!HHIH", 1, 1, ttl, 4))
        response.extend(ipaddress.IPv4Address(record_address).packed)
    return bytes(response)


def build_error_response(query: bytes, question: Optional[DNSQuestion], rcode: int) -> bytes:
    query_id = struct.unpack("!H", query[:2])[0] if len(query) >= 2 else 0
    query_flags = struct.unpack("!H", query[2:4])[0] if len(query) >= 4 else 0
    flags = 0x8000 | 0x0080 | (query_flags & 0x0100) | (rcode & 0xF)
    question_wire = query[HEADER_SIZE : question.question_end] if question else b""
    return struct.pack("!HHHHHH", query_id, flags, int(question is not None), 0, 0, 0) + question_wire


def response_answers(packet: bytes) -> List[Tuple[str, str, int]]:
    if len(packet) < HEADER_SIZE:
        raise ValueError("truncated DNS response")
    _, flags, qdcount, ancount, _, _ = struct.unpack("!HHHHHH", packet[:HEADER_SIZE])
    if not flags & 0x8000:
        raise ValueError("DNS packet is not a response")
    offset = HEADER_SIZE
    for _ in range(qdcount):
        _, offset = decode_name(packet, offset)
        if offset + 4 > len(packet):
            raise ValueError("truncated DNS question")
        offset += 4
    answers: List[Tuple[str, str, int]] = []
    for _ in range(ancount):
        name, offset = decode_name(packet, offset)
        if offset + 10 > len(packet):
            raise ValueError("truncated DNS resource record")
        rtype, rclass, ttl, rdlength = struct.unpack("!HHIH", packet[offset : offset + 10])
        offset += 10
        if offset + rdlength > len(packet):
            raise ValueError("truncated DNS resource data")
        data = packet[offset : offset + rdlength]
        if rtype == 1 and rclass == 1 and rdlength == 4:
            answers.append((name, str(ipaddress.IPv4Address(data)), ttl))
        offset += rdlength
    return answers


def _resource_record_offsets(packet: bytes) -> Iterable[Tuple[int, int]]:
    if len(packet) < HEADER_SIZE:
        raise ValueError("truncated DNS response")
    _, _, qdcount, ancount, nscount, arcount = struct.unpack("!HHHHHH", packet[:HEADER_SIZE])
    offset = HEADER_SIZE
    for _ in range(qdcount):
        _, offset = decode_name(packet, offset)
        offset += 4
    if offset > len(packet):
        raise ValueError("truncated DNS question")
    for count in (ancount, nscount, arcount):
        for _ in range(count):
            _, offset = decode_name(packet, offset)
            if offset + 10 > len(packet):
                raise ValueError("truncated DNS resource record")
            ttl_offset = offset + 4
            ttl = struct.unpack("!I", packet[ttl_offset : ttl_offset + 4])[0]
            rdlength = struct.unpack("!H", packet[offset + 8 : offset + 10])[0]
            offset += 10 + rdlength
            if offset > len(packet):
                raise ValueError("truncated DNS resource data")
            yield ttl_offset, ttl


def minimum_answer_ttl(packet: bytes) -> Optional[int]:
    if len(packet) < HEADER_SIZE:
        raise ValueError("truncated DNS response")
    answer_count = struct.unpack("!H", packet[6:8])[0]
    offsets = list(_resource_record_offsets(packet))
    answer_ttls = [ttl for _, ttl in offsets[:answer_count]]
    return min(answer_ttls) if answer_ttls else None


def cap_resource_ttls(packet: bytes, ttl_cap: int) -> bytes:
    result = bytearray(packet)
    for ttl_offset, ttl in _resource_record_offsets(packet):
        result[ttl_offset : ttl_offset + 4] = struct.pack("!I", min(ttl, ttl_cap))
    return bytes(result)


def prepare_cached_response(
    response: bytes, query: bytes, question: DNSQuestion, elapsed: float
) -> bytes:
    response_question = parse_question(response, allow_response=True)
    response_question_length = response_question.question_end - HEADER_SIZE
    if response_question_length != len(question.wire):
        raise ValueError("upstream response question length differs from the query")
    result = bytearray(response)
    result[:2] = query[:2]
    result[HEADER_SIZE : response_question.question_end] = question.wire
    for ttl_offset, ttl in _resource_record_offsets(bytes(result)):
        remaining = max(0, ttl - int(elapsed))
        result[ttl_offset : ttl_offset + 4] = struct.pack("!I", remaining)
    return bytes(result)
