import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dns_protocol import (
    build_error_response,
    build_local_response,
    build_query,
    minimum_answer_ttl,
    parse_question,
    prepare_cached_response,
    response_answers,
)
from dns_resolver import Resolver


class DNSProtocolTests(unittest.TestCase):
    def test_local_record_is_authoritative_with_configured_address(self) -> None:
        query = build_query("server.lab.test", 101)
        question = parse_question(query)
        response = build_local_response(
            query, question, "lab.test", {"server.lab.test": "192.168.10.10"}, 30
        )

        self.assertIsNotNone(response)
        flags = struct.unpack("!H", response[2:4])[0]
        self.assertTrue(flags & 0x0400)
        self.assertEqual(response_answers(response), [("server.lab.test", "192.168.10.10", 30)])

    def test_unknown_name_in_zone_is_authoritative_nxdomain(self) -> None:
        query = build_query("missing.lab.test", 102)
        response = build_local_response(query, parse_question(query), "lab.test", {}, 30)

        self.assertIsNotNone(response)
        flags = struct.unpack("!H", response[2:4])[0]
        self.assertTrue(flags & 0x0400)
        self.assertEqual(flags & 0xF, 3)

    def test_outside_zone_is_not_answered_locally(self) -> None:
        query = build_query("example.com", 103)
        self.assertIsNone(
            build_local_response(query, parse_question(query), "lab.test", {}, 30)
        )

    def test_cached_answer_uses_new_id_and_decrements_ttl(self) -> None:
        original_query = build_query("example.com", 104)
        question = parse_question(original_query)
        response = bytearray(original_query[:2] + b"\x81\x80" + b"\x00\x01\x00\x01\x00\x00\x00\x00")
        response.extend(original_query[12:])
        response.extend(b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 45, 4))
        response.extend(bytes((203, 0, 113, 9)))
        self.assertEqual(minimum_answer_ttl(bytes(response)), 45)

        next_query = build_query("EXAMPLE.com", 105)
        rewritten = prepare_cached_response(bytes(response), next_query, question, 12.4)
        self.assertEqual(rewritten[:2], next_query[:2])
        self.assertEqual(response_answers(rewritten), [("example.com", "203.0.113.9", 33)])

    def test_resolver_caps_upstream_ttl_and_serves_repeat_from_cache(self) -> None:
        query = build_query("example.com", 201)
        upstream_response = (
            struct.pack("!HHHHHH", 201, 0x8180, 1, 1, 0, 0)
            + query[12:]
            + b"\xc0\x0c"
            + struct.pack("!HHIH", 1, 1, 90, 4)
            + bytes((203, 0, 113, 9))
        )
        resolver = Resolver("lab.test", {}, "8.8.8.8", 30, 1)

        with patch.object(resolver, "_query_upstream", return_value=upstream_response) as upstream:
            first = resolver.answer(query)
            repeated = resolver.answer(build_query("example.com", 202))

        upstream.assert_called_once()
        self.assertEqual(response_answers(first)[0][2], 30)
        self.assertEqual(repeated[:2], struct.pack("!H", 202))
        self.assertLessEqual(response_answers(repeated)[0][2], 30)

    def test_short_malformed_query_gets_formerr_without_crashing(self) -> None:
        response = build_error_response(b"\x01", None, 1)
        self.assertEqual(len(response), 12)
        self.assertEqual(struct.unpack("!H", response[2:4])[0] & 0xF, 1)


if __name__ == "__main__":
    unittest.main()
