"""
Changes to NetworkManager connections go through the root helper:
NetworkManager refuses them from the router's own account ("Insufficient
privileges") unless a local desktop session is open, so they only
seemed to work on a Pi with someone logged in.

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


class NmcliPrivilegeTests(unittest.TestCase):

    def setUp(self):
        self.commands = []
        self.patches = [
            mock.patch.object(network, "privileged", side_effect=lambda cmd: ["HELPER", *cmd]),
            mock.patch.object(network, "run_command", side_effect=lambda cmd, **kw: self.commands.append(cmd) or (True, "")),
            mock.patch.object(network, "require_networkmanager", return_value=(True, "")),
            mock.patch.object(network, "get_connection_for_interface", return_value="lan"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_interface_changes_use_the_root_helper(self):
        ok, _ = network.apply_interface_config({
            "interface": "eth0", "mode": "Static", "ip": "192.168.1.1",
            "subnet": "255.255.255.0", "gateway": "192.168.1.1", "dns": "192.168.1.1"
        }, dry_run=False)
        self.assertTrue(ok)
        self.assertTrue(self.commands)
        for cmd in self.commands:
            self.assertEqual(cmd[:2], ["HELPER", "nmcli"], cmd)

    def test_bridge_commands_use_the_root_helper(self):
        network._nmcli("connection", "up", "br0")
        self.assertEqual(self.commands, [["HELPER", "nmcli", "connection", "up", "br0"]])


if __name__ == "__main__":
    unittest.main()
