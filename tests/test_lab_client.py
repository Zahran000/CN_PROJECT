import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dhcp_protocol import build_client_packet, build_server_packet, ip_option, parse_bootp, uint32_option
from lab_client import dhcp_exchange, extract_dhcp_payload


def ipv4_udp(source_port: int, destination_port: int, payload: bytes, fragment: int = 0) -> bytes:
    udp = struct.pack("!HHHH", source_port, destination_port, 8 + len(payload), 0) + payload
    header = struct.pack(
        "!BBHHHBBH4s4s",
        0x45,
        0,
        20 + len(udp),
        0,
        fragment,
        64,
        17,
        0,
        b"\xc0\xa8\x14\x01",
        b"\xff\xff\xff\xff",
    )
    return header + udp


class DhcpClientPacketTests(unittest.TestCase):
    def test_extracts_udp_dhcp_server_response(self) -> None:
        payload = b"sample DHCP offer"
        packet = ipv4_udp(67, 68, payload)

        self.assertEqual(extract_dhcp_payload(packet), payload)
        ethernet_frame = b"\x00" * 12 + b"\x08\x00" + packet
        self.assertEqual(extract_dhcp_payload(ethernet_frame), payload)

    def test_ignores_non_dhcp_and_fragmented_packets(self) -> None:
        self.assertIsNone(extract_dhcp_payload(ipv4_udp(68, 67, b"discover")))
        self.assertIsNone(extract_dhcp_payload(ipv4_udp(67, 68, b"offer", fragment=1)))
        self.assertIsNone(extract_dhcp_payload(b"\x45"))

    def test_dora_timing_excludes_interface_setup(self) -> None:
        mac = bytes.fromhex("020000000001")
        xid = 1234
        server_ip = "192.168.10.10"
        client_ip = "192.168.20.100"
        router_ip = "192.168.20.1"
        options = [
            (54, ip_option(server_ip)),
            (51, uint32_option(120)),
            (1, ip_option("255.255.255.0")),
            (3, ip_option(router_ip)),
            (6, ip_option(server_ip)),
        ]
        discover = parse_bootp(build_client_packet(1, mac, xid))
        request = parse_bootp(
            build_client_packet(3, mac, xid, client_ip, server_ip)
        )
        offer = build_server_packet(discover, 2, server_ip, options, client_ip)
        acknowledgement = build_server_packet(
            request, 5, server_ip, options, client_ip
        )

        class FakeSocket:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def setsockopt(self, *_args):
                pass

            def bind(self, *_args):
                pass

            def sendto(self, *_args):
                pass

        class FakeClock:
            now = 100.0

            def monotonic(self):
                return self.now

        clock = FakeClock()
        packets = iter((offer, acknowledgement))
        receive_count = 0

        def fake_ip_command(*_args, **_kwargs):
            clock.now += 5

        def fake_receive(*_args):
            nonlocal receive_count
            clock.now += 0.01 if receive_count == 0 else 0.02
            receive_count += 1
            return next(packets)

        with (
            patch("lab_client.interface_mac", return_value=mac),
            patch("lab_client.secrets.randbits", return_value=xid),
            patch("lab_client.subprocess.run", side_effect=fake_ip_command),
            patch("lab_client.socket.socket", side_effect=(FakeSocket(), FakeSocket())),
            patch("lab_client.socket.AF_PACKET", 17, create=True),
            patch("lab_client.time.monotonic", side_effect=clock.monotonic),
            patch("lab_client.receive_dhcp_payload", side_effect=fake_receive),
        ):
            result, configuration = dhcp_exchange("eth0", timeout=1, retries=3)

        self.assertEqual(result["status"], "success")
        self.assertEqual(configuration["address"], client_ip)
        self.assertAlmostEqual(result["duration_ms"], 30.0, places=3)


if __name__ == "__main__":
    unittest.main()
