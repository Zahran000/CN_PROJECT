#!/usr/bin/env python3
"""Caching DNS forwarder with authoritative records for lab.test."""

import argparse
import ipaddress
import logging
import socket
import struct
import time
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from dns_protocol import (
    build_error_response,
    build_local_response,
    cap_resource_ttls,
    minimum_answer_ttl,
    parse_question,
    prepare_cached_response,
)


LOG = logging.getLogger("dns-resolver")
DEFAULT_ZONE = "lab.test"
DEFAULT_RECORDS = {"server.lab.test": "192.168.10.10"}
UPSTREAM = "8.8.8.8"
CACHE_TTL_CAP = 30
CACHE_LIMIT = 512


@dataclass
class CacheEntry:
    response: bytes
    expires_at: float
    stored_at: float


class Resolver:
    def __init__(
        self,
        zone: str,
        records: Dict[str, str],
        upstream: str,
        cache_ttl_cap: int,
        timeout: float,
    ) -> None:
        self.zone = zone.rstrip(".").lower()
        self.records = {name.rstrip(".").lower(): address for name, address in records.items()}
        for name, address in self.records.items():
            if name != self.zone and not name.endswith("." + self.zone):
                raise ValueError("local DNS record is outside the configured zone: " + name)
            ipaddress.IPv4Address(address)
        self.upstream = upstream
        self.cache_ttl_cap = cache_ttl_cap
        self.timeout = timeout
        self.cache: Dict[Tuple[str, int, int], CacheEntry] = {}

    def answer(self, query: bytes) -> bytes:
        try:
            question = parse_question(query)
        except ValueError:
            return build_error_response(query, None, 1)

        local = build_local_response(
            query, question, self.zone, self.records, self.cache_ttl_cap
        )
        if local is not None:
            return local

        key = (question.name, question.qtype, question.qclass)
        now = time.monotonic()
        entry = self.cache.get(key)
        if entry and entry.expires_at > now:
            LOG.info("Cache hit: %s type %d", question.name, question.qtype)
            return prepare_cached_response(
                entry.response, query, question, now - entry.stored_at
            )
        if entry:
            del self.cache[key]

        LOG.info("Cache miss: %s type %d; forwarding to %s", question.name, question.qtype, self.upstream)
        try:
            response = self._query_upstream(query)
            normalized = prepare_cached_response(response, query, question, 0)
            normalized = cap_resource_ttls(normalized, self.cache_ttl_cap)
        except (OSError, ValueError, struct.error) as error:
            LOG.error("Upstream query failed for %s: %s", question.name, error)
            return build_error_response(query, question, 2)

        ttl = minimum_answer_ttl(normalized)
        if ttl is not None and ttl > 0 and self.cache_ttl_cap > 0:
            lifetime = min(ttl, self.cache_ttl_cap)
            if len(self.cache) >= CACHE_LIMIT:
                oldest = min(self.cache, key=lambda cache_key: self.cache[cache_key].expires_at)
                del self.cache[oldest]
            self.cache[key] = CacheEntry(
                normalized,
                time.monotonic() + lifetime,
                time.monotonic(),
            )
        return normalized

    def _query_upstream(self, query: bytes) -> bytes:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as upstream:
            upstream.settimeout(self.timeout)
            upstream.connect((self.upstream, 53))
            upstream.send(query)
            response = upstream.recv(65535)
        if len(response) < 12:
            raise ValueError("upstream returned a truncated DNS response")
        flags = struct.unpack("!H", response[2:4])[0]
        if response[:2] != query[:2] or not flags & 0x8000:
            raise ValueError("upstream returned an invalid DNS response")
        requested = parse_question(query)
        answered = parse_question(response, allow_response=True)
        if (answered.name, answered.qtype, answered.qclass) != (
            requested.name,
            requested.qtype,
            requested.qclass,
        ):
            raise ValueError("upstream response does not match the DNS question")
        return response


def parse_record(value: str) -> Tuple[str, str]:
    if "=" not in value:
        raise argparse.ArgumentTypeError("record must be NAME=IPv4")
    name, address = value.split("=", 1)
    try:
        ipaddress.IPv4Address(address)
    except ipaddress.AddressValueError as error:
        raise argparse.ArgumentTypeError("record address must be IPv4") from error
    return name.rstrip(".").lower(), address


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=53)
    parser.add_argument("--zone", default=DEFAULT_ZONE)
    parser.add_argument(
        "--record",
        action="append",
        type=parse_record,
        help="local A record in NAME=IPv4 form (overrides the built-in server.lab.test record)",
    )
    parser.add_argument("--upstream", default=UPSTREAM)
    parser.add_argument("--cache-ttl-cap", type=int, default=CACHE_TTL_CAP)
    parser.add_argument("--timeout", type=float, default=3.0)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or args.cache_ttl_cap < 0 or args.timeout <= 0:
        parser.error("port, cache TTL cap, and timeout must be valid positive values")
    records = dict(DEFAULT_RECORDS)
    if args.record:
        records = dict(args.record)
    resolver = Resolver(args.zone, records, args.upstream, args.cache_ttl_cap, args.timeout)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((args.bind, args.port))
    LOG.info(
        "Listening on %s:%d; zone %s; upstream %s; cache TTL cap %ds",
        args.bind,
        args.port,
        args.zone,
        args.upstream,
        args.cache_ttl_cap,
    )
    while True:
        query, peer = sock.recvfrom(65535)
        try:
            sock.sendto(resolver.answer(query), peer)
        except OSError as error:
            LOG.error("Could not send DNS response to %s: %s", peer, error)


if __name__ == "__main__":
    main()
