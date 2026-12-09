"""
Device names on the Clients page (services/network.py): from the DHCP
lease or reservation, else from the router's own dnsmasq, never from
the system resolver (the modem's DNS knows nothing of the LAN, so every
device showed "Unknown").

    cd backend && ../.venv/bin/python -m unittest discover -s ../tests
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(ROOT, "backend"))

SANDBOX = tempfile.mkdtemp(prefix="chardsoft-test-")

for name, folder in (("CHARDSOFT_DEFAULTS_DIR", "etc"), ("CHARDSOFT_STATE_DIR", "var"), ("CHARDSOFT_RUNTIME_DIR", "tmp")):
    os.environ.setdefault(name, os.path.join(SANDBOX, folder))

os.environ.setdefault("CHARDSOFT_SKIP_STARTUP", "1")

from services import dhcp, dns, network  # noqa: E402

LEASES = [
    {"mac": "AA:BB:CC:DD:EE:01", "ip": "192.168.0.10", "hostname": "Pixel-8"},
    {"mac": "AA:BB:CC:DD:EE:02", "ip": "192.168.0.11", "hostname": ""},
]

RESERVATIONS = [{"mac": "AA:BB:CC:DD:EE:02", "ip": "192.168.0.11", "hostname": "nas"}]


class ClientNameTests(unittest.TestCase):

    def setUp(self):
        network._ptr_cache.clear()
        for patcher in (
            mock.patch.object(dhcp, "get_dhcp_leases", return_value=LEASES),
            mock.patch.object(dhcp, "get_dhcp_settings", return_value={"reservations": RESERVATIONS}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_lease_and_reservation_names(self):
        names = network.local_names()
        with mock.patch.object(dns, "dns_query") as query:
            self.assertEqual(network.lookup_hostname("192.168.0.10", names, "aa:bb:cc:dd:ee:01"), "Pixel-8")
            # No name in the lease: the reservation's.
            self.assertEqual(network.lookup_hostname("192.168.0.11", names, "aa:bb:cc:dd:ee:02"), "nas")
        query.assert_not_called()

    def test_local_dnsmasq_then_cached(self):
        answer = {"answers": [{"type": "PTR", "value": "printer.lan."}]}
        with mock.patch.object(dns, "dns_query", return_value=answer) as query:
            self.assertEqual(network.lookup_hostname("192.168.0.50", ({}, {}), "aa:bb:cc:dd:ee:09"), "printer")
            self.assertEqual(network.lookup_hostname("192.168.0.50", ({}, {}), "aa:bb:cc:dd:ee:09"), "printer")
        query.assert_called_once()
        self.assertEqual(query.call_args[0][:2], ("50.0.168.192.in-addr.arpa", "PTR"))
        self.assertLessEqual(query.call_args[1]["timeout"], 0.5)

    def test_unknown_without_answer(self):
        with mock.patch.object(dns, "dns_query", return_value={"answers": [], "error": "timed out"}):
            self.assertEqual(network.lookup_hostname("192.168.0.60", ({}, {})), "Unknown")

    def test_never_the_system_resolver(self):
        with mock.patch.object(network, "run") as run, \
                mock.patch.object(dns, "dns_query", return_value={"answers": []}):
            network.lookup_hostname("192.168.0.70", ({}, {}))
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
