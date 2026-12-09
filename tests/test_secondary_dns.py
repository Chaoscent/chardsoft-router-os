"""
Secondary DNS server on the Network page: optional, checked, and written
to NetworkManager after the primary (ipv4.dns "primary,secondary").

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
    os.makedirs(os.environ[name], exist_ok=True)

from services import network  # noqa: E402

STATIC = {"interface": "eth0", "mode": "Static", "ip": "192.168.1.1",
          "subnet": "255.255.255.0", "gateway": "192.168.1.254", "dns": "1.1.1.1"}


class SecondaryDnsTests(unittest.TestCase):

    def test_optional_and_checked(self):
        self.assertTrue(network.validate_lan_config(dict(STATIC))[0])
        self.assertTrue(network.validate_lan_config(dict(STATIC, dns2=""))[0])
        self.assertTrue(network.validate_lan_config(dict(STATIC, dns2="8.8.8.8"))[0])

        ok, message = network.validate_lan_config(dict(STATIC, dns2="8.8.8"))
        self.assertEqual((ok, message), (False, "Invalid secondary DNS."))

        ok, message = network.validate_lan_config(dict(STATIC, dns2="1.1.1.1"))
        self.assertFalse(ok)
        self.assertIn("same as the primary", message)

    def test_written_after_the_primary(self):
        self.assertEqual(network.dns_servers(STATIC), "1.1.1.1")
        self.assertEqual(network.dns_servers(dict(STATIC, dns2=" 8.8.8.8 ")), "1.1.1.1,8.8.8.8")

        commands = []

        with mock.patch.object(network, "privileged", side_effect=lambda cmd: cmd), \
                mock.patch.object(network, "run_command", side_effect=lambda cmd, **kw: commands.append(cmd) or (True, "")), \
                mock.patch.object(network, "require_networkmanager", return_value=(True, "")), \
                mock.patch.object(network, "get_connection_for_interface", return_value="lan"):
            ok, _ = network.apply_interface_config(dict(STATIC, dns2="8.8.8.8"), dry_run=False)

        self.assertTrue(ok)
        modify = commands[0]
        self.assertEqual(modify[modify.index("ipv4.dns") + 1], "1.1.1.1,8.8.8.8")

    def test_read_back(self):
        with mock.patch.object(network, "has_networkmanager", return_value=True), \
                mock.patch.object(network, "run_command", return_value=(True, "1.1.1.1,8.8.8.8")):
            self.assertEqual(network.get_connection_dns_list("lan"), ["1.1.1.1", "8.8.8.8"])
            self.assertEqual(network.get_connection_dns("lan"), "1.1.1.1")

        with mock.patch.object(network, "has_networkmanager", return_value=True), \
                mock.patch.object(network, "run_command", return_value=(True, "")):
            self.assertEqual(network.get_connection_dns("lan"), "Unknown")

    def test_kept_in_backups(self):
        self.assertIn("dns2", network.INTERFACE_FIELDS)



class BridgeDnsTests(unittest.TestCase):

    BRIDGE = {"bridge": False, "ip": "192.168.0.1", "subnet": "255.255.255.0", "ports": None}

    def test_optional_and_checked(self):
        ok, lan = network.validate_lan_bridge(dict(self.BRIDGE))
        self.assertTrue(ok, lan)
        self.assertEqual((lan["dns"], lan["dns2"]), ("", ""))

        ok, lan = network.validate_lan_bridge(dict(self.BRIDGE, dns="1.1.1.1", dns2="9.9.9.9"))
        self.assertTrue(ok, lan)
        self.assertEqual((lan["dns"], lan["dns2"]), ("1.1.1.1", "9.9.9.9"))

        for dns, dns2, wanted in (
            ("1.1.1", "", "Invalid primary DNS."),
            ("1.1.1.1", "x", "Invalid secondary DNS."),
            ("", "9.9.9.9", "Enter a primary DNS server before the secondary."),
            ("1.1.1.1", "1.1.1.1", "The secondary DNS server is the same as the primary."),
        ):
            self.assertEqual(network.validate_lan_bridge(dict(self.BRIDGE, dns=dns, dns2=dns2)), (False, wanted))

    def test_set_on_br0(self):
        calls = []

        with mock.patch.object(network, "require_networkmanager", return_value=(True, "")), \
                mock.patch.object(network, "_connection_names", return_value=[network.BRIDGE_CONNECTION]), \
                mock.patch.object(network, "_nmcli", side_effect=lambda *a: calls.append(a) or (True, "")):
            network.apply_lan_bridge(dict(self.BRIDGE, dns="1.1.1.1", dns2="9.9.9.9"))
            network.apply_lan_bridge(dict(self.BRIDGE, dns="", dns2=""))

        first, second = calls[0], calls[2]
        self.assertEqual(first[first.index("ipv4.dns") + 1], "1.1.1.1,9.9.9.9")
        # Empty clears what was set before.
        self.assertEqual(second[second.index("ipv4.dns") + 1], "")


if __name__ == "__main__":
    unittest.main()
