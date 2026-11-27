import ipaddress
import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dhcp_protocol import build_client_packet, first_option, message_type, parse_bootp, parse_options
from dhcp_server import LeasePool, process_packet


def relayed(packet: bytes, giaddr: str) -> bytes:
    updated = bytearray(packet)
    updated[24:28] = ipaddress.IPv4Address(giaddr).packed
    return bytes(updated)


class DhcpProtocolTests(unittest.TestCase):
    def test_discover_gets_offer_from_giaddr_selected_scope(self) -> None:
        request = relayed(build_client_packet(1, b"\x02\x00\x00\x00\x00\x01", 123), "192.168.10.1")
        result = process_packet(request, LeasePool(120))

        self.assertIsNotNone(result)
        response, destination, port = result
        decoded = parse_bootp(response)
        self.assertEqual(message_type(response), 2)
        self.assertEqual(decoded.yiaddr, "192.168.20.100")
        self.assertEqual((destination, port), ("192.168.10.1", 67))
        options = parse_options(response)
        self.assertEqual(first_option(options, 3), ipaddress.IPv4Address("192.168.20.1").packed)
        self.assertEqual(first_option(options, 6), ipaddress.IPv4Address("192.168.10.10").packed)

    def test_request_acknowledges_offered_address(self) -> None:
        mac = b"\x02\x00\x00\x00\x00\x02"
        pool = LeasePool(120)
        discover = relayed(build_client_packet(1, mac, 456), "192.168.10.2")
        offer, _, _ = process_packet(discover, pool)
        offered_ip = parse_bootp(offer).yiaddr
        request = relayed(
            build_client_packet(3, mac, 456, offered_ip, "192.168.10.10"),
            "192.168.10.2",
        )

        response, _, _ = process_packet(request, pool)
        self.assertEqual(message_type(response), 5)
        self.assertEqual(parse_bootp(response).yiaddr, "192.168.30.100")

    def test_scopes_are_separate_and_relay_address_is_required(self) -> None:
        pool = LeasePool(120)
        first = relayed(build_client_packet(1, b"\x02\x00\x00\x00\x00\x03", 1), "192.168.10.1")
        second = relayed(build_client_packet(1, b"\x02\x00\x00\x00\x00\x04", 2), "192.168.10.2")
        self.assertEqual(parse_bootp(process_packet(first, pool)[0]).yiaddr, "192.168.20.100")
        self.assertEqual(parse_bootp(process_packet(second, pool)[0]).yiaddr, "192.168.30.100")

        direct = build_client_packet(1, b"\x02\x00\x00\x00\x00\x05", 3)
        self.assertIsNone(process_packet(direct, pool))

    def test_pool_exhaustion_does_not_duplicate_addresses(self) -> None:
        pool = LeasePool(120)
        allocated = {
            pool.reserve("192.168.20.0/24", index.to_bytes(6, "big"), None)
            for index in range(1, 103)
        }
        self.assertEqual(len([address for address in allocated if address]), 101)
        self.assertIn(None, allocated)

    def test_exhausted_discover_gets_no_offer(self) -> None:
        pool = LeasePool(120)
        for index in range(1, 102):
            self.assertIsNotNone(
                pool.reserve("192.168.20.0/24", index.to_bytes(6, "big"), None)
            )
        request = relayed(
            build_client_packet(1, b"\x02\x00\x00\x00\x00\xff", 999),
            "192.168.10.1",
        )

        self.assertIsNone(process_packet(request, pool))


if __name__ == "__main__":
    unittest.main()
