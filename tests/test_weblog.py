"""
Website log (services/weblog.py): only devices and groups turned on are
recorded, never guest Wi-Fi; domains only; merging, daily summaries,
retention and deletion; dnsmasq logs queries only while it is on; the
root helper's take command.

    cd backend && ../.venv/bin/python -m unittest discover -s ../tests
"""

import importlib.machinery
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(ROOT, "backend"))

SANDBOX = tempfile.mkdtemp(prefix="chardsoft-test-")

for name, folder in (("CHARDSOFT_DEFAULTS_DIR", "etc"), ("CHARDSOFT_STATE_DIR", "var"), ("CHARDSOFT_RUNTIME_DIR", "tmp")):
    os.environ.setdefault(name, os.path.join(SANDBOX, folder))

os.environ.setdefault("CHARDSOFT_SKIP_STARTUP", "1")

from services import areas, backup, weblog as wl  # noqa: E402

loader = importlib.machinery.SourceFileLoader("root_helper_weblog", os.path.join(ROOT, "deploy", "root-helper"))
spec = importlib.util.spec_from_loader("root_helper_weblog", loader)
helper = importlib.util.module_from_spec(spec)
loader.exec_module(helper)

KID = "AA:BB:CC:DD:EE:01"
PARENT = "AA:BB:CC:DD:EE:02"
GUEST = "AA:BB:CC:DD:EE:03"

ADDRESSES = {
    "192.168.0.21": (KID, "br0"),
    "fd00::21": (KID, "br0"),
    "192.168.0.22": (PARENT, "br0"),
    "192.168.50.5": (GUEST, "wlan0-guest"),
}

# As dnsmasq writes them with log-facility=<file> and log-queries.
LINES = """Dec  3 14:02:11 dnsmasq[812]: query[A] www.youtube.com from 192.168.0.21
Dec  3 14:02:11 dnsmasq[812]: forwarded www.youtube.com to 1.1.1.1
Dec  3 14:02:11 dnsmasq[812]: reply www.youtube.com is 142.250.185.78
Dec  3 14:02:12 dnsmasq[812]: query[AAAA] www.youtube.com from fd00::21
Dec  3 14:02:12 dnsmasq[812]: query[A] mail.example.org from 192.168.0.22
Dec  3 14:02:13 dnsmasq[812]: query[A] games.example.com from 192.168.50.5
Dec  3 14:02:13 dnsmasq[812]: query[PTR] 21.0.168.192.in-addr.arpa from 192.168.0.21
Dec  3 14:02:14 dnsmasq[812]: query[A] printer from 192.168.0.21
Dec  3 14:02:14 dnsmasq[812]: query[A] nas.lan.home from 192.168.0.21
Dec  3 14:02:15 dnsmasq[812]: query[A] update.example.net from 127.0.0.1
Dec  3 14:02:16 dnsmasq-dhcp[812]: DHCPACK(br0) 192.168.0.21 aa:bb:cc:dd:ee:01 tablet
"""


def settings(devices=(), groups=(), retention=7, mode="detailed"):
    ok, clean = wl.validate_settings({
        "devices": [{"mac": m, "basis": "family", "since": 1} for m in devices],
        "groups": [{"id": g, "basis": "informed", "since": 1} for g in groups],
        "retention_days": retention, "mode": mode})
    assert ok, clean
    return clean


class SettingsTests(unittest.TestCase):

    def test_validation(self):
        self.assertTrue(wl.validate_settings(wl.EMPTY)[0])
        for bad in (
            {"devices": [{"mac": KID}]},                                    # no basis
            {"devices": [{"mac": KID, "basis": "because"}]},
            {"devices": [{"mac": "nope", "basis": "family"}]},
            {"groups": [{"id": "g1"}]},
            {"retention_days": 31},
            {"retention_days": 0},
            {"mode": "everything"},
        ):
            self.assertFalse(wl.validate_settings(bad)[0], bad)

    def test_off_by_default(self):
        self.assertFalse(wl.is_active(wl.get_settings()))
        self.assertTrue(wl.is_active(settings([KID])))

    def test_area_and_backup(self):
        self.assertIn("dns", areas.AREAS["web_log"].dependents)
        self.assertIn("web_log", backup.get_validators())


class SelectionTests(unittest.TestCase):

    LIMITS = {"groups": [{"id": "default", "name": "Default", "down": 0, "up": 0},
                         {"id": "g1", "name": "Kids", "down": 0, "up": 0}],
              "guest_group": None,
              "devices": [{"mac": KID, "name": "", "group": "g1"}]}

    def test_devices_and_groups(self):
        from services import rate_limit
        ok, limits = rate_limit.validate_settings(self.LIMITS)
        self.assertTrue(ok)

        self.assertTrue(wl.logged(settings([KID]), KID, "br0", limits))
        self.assertFalse(wl.logged(settings([KID]), PARENT, "br0", limits))

        # The group Kids: the kid, not the parent (Default).
        self.assertTrue(wl.logged(settings(groups=["g1"]), KID, "br0", limits))
        self.assertFalse(wl.logged(settings(groups=["g1"]), PARENT, "br0", limits))
        self.assertTrue(wl.logged(settings(groups=["default"]), PARENT, "br0", limits))

    def test_guests_never(self):
        everything = settings([GUEST], ["default"])
        self.assertFalse(wl.logged(everything, GUEST, "wlan0-guest"))
        self.assertTrue(wl.device_state(everything, GUEST, "wlan0-guest")["guest"])


class ProcessTests(unittest.TestCase):

    def test_only_logged_devices_and_real_domains(self):
        lookups, other = wl.process(LINES, settings([KID, GUEST]), ADDRESSES, local_domain="lan.home")

        self.assertEqual(lookups, [(KID, "www.youtube.com"), (KID, "www.youtube.com")])

        # DHCP goes back to the journal; replies and forwards are dropped.
        self.assertEqual(other, [("dnsmasq-dhcp", "DHCPACK(br0) 192.168.0.21 aa:bb:cc:dd:ee:01 tablet")])

    def test_wanted_domain(self):
        self.assertEqual(wl.wanted_domain("WWW.Example.COM."), "www.example.com")
        for skipped in ("printer", "1.0.168.192.in-addr.arpa", "_dns.resolver.arpa", "wpad.lan",
                        "use-application-dns.net", "tv.local"):
            self.assertIsNone(wl.wanted_domain(skipped), skipped)
        self.assertIsNone(wl.wanted_domain("nas.lan.home", "lan.home"))


class StorageTests(unittest.TestCase):

    def setUp(self):
        self.db = Path(tempfile.mkdtemp()) / "web_log.db"
        patcher = mock.patch.object(wl, "DB_PATH", self.db)
        patcher.start()
        self.addCleanup(patcher.stop)
        wl._recent.clear()
        log = mock.patch.object(wl, "log_event")
        self.log = log.start()
        self.addCleanup(log.stop)

    def test_merging_within_a_minute(self):
        wl.record([(KID, "a.example")], "detailed", now=1000)
        wl.record([(KID, "a.example")], "detailed", now=1030)
        wl.record([(KID, "a.example")], "detailed", now=1100)
        rows = wl.entries()
        self.assertEqual([(r["ts"], r["count"]) for r in rows], [(1100, 1), (1000, 2)])

    def test_daily_has_no_times(self):
        wl.record([(KID, "a.example"), (KID, "a.example"), (PARENT, "b.example")], "daily", now=1_700_000_000)
        rows = wl.entries(mac=KID)
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["ts"])
        self.assertEqual(rows[0]["count"], 2)

    def test_retention_and_delete(self):
        now = 1_800_000_000
        wl.record([(KID, "old.example")], "detailed", now=now - 8 * 86400)
        wl.record([(KID, "new.example")], "detailed", now=now)
        wl.record([(PARENT, "p.example")], "detailed", now=now)

        with mock.patch.object(wl, "get_settings", return_value=settings(retention=7)):
            wl.prune(now=now)

        self.assertEqual(sorted(r["domain"] for r in wl.entries()), ["new.example", "p.example"])

        wl.delete(KID, "admin")
        self.assertEqual([r["domain"] for r in wl.entries()], ["p.example"])
        self.assertIn("deleted by admin", self.log.call_args[0][1])

        self.assertEqual(wl.summary(), {PARENT: {"entries": 1, "last": now}})

    def test_search(self):
        wl.record([(KID, "www.youtube.com"), (KID, "example.org")], "detailed", now=5000)
        self.assertEqual([r["domain"] for r in wl.entries(search="TUBE")], ["www.youtube.com"])


class DnsConfigTests(unittest.TestCase):

    def test_queries_only_while_active_and_never_to_the_journal(self):
        from services import dns
        base = dict(dns.DEFAULT_SETTINGS, enabled=True, interfaces=[])

        with mock.patch.object(wl, "is_active", return_value=False):
            self.assertNotIn("log-queries", dns.render_dns_config(base))

        with mock.patch.object(wl, "is_active", return_value=True):
            config = dns.render_dns_config(base)

        self.assertIn("log-queries", config)
        self.assertIn(f"log-facility={wl.QUERY_LOG}", config)


class RootHelperTests(unittest.TestCase):

    def test_generated_dns_config_passes(self):
        from services import dns
        base = dict(dns.DEFAULT_SETTINGS, enabled=True, interfaces=[])

        with mock.patch.object(wl, "is_active", return_value=True):
            helper.check_dnsmasq(dns.render_dns_config(base))

        self.assertEqual(helper.DNS_QUERY_LOG, wl.QUERY_LOG)

        for other in ("/etc/shadow", "/run/dnsmasq/other.log", "DAEMON"):
            with self.assertRaises(helper.Refused, msg=other):
                helper.check_dnsmasq(f"log-facility={other}\n")

    def test_take(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "chardsoft-dns.log")

        with open(path, "w") as f:
            f.write(LINES)

        out = io.StringIO()

        with mock.patch.object(helper, "DNS_QUERY_LOG", path), \
                mock.patch.object(helper.subprocess, "run") as run, \
                mock.patch.object(helper.time, "sleep"), \
                mock.patch.object(helper.sys, "stdout", out):
            self.assertIsNone(helper.plan(["dns-query-log", "take"]))

        self.assertEqual(out.getvalue(), LINES)
        self.assertIn("USR2", run.call_args[0][0])
        self.assertFalse(os.path.exists(path))
        self.assertFalse(os.path.exists(path + ".taking"))

        # Nothing new: nothing printed.
        with mock.patch.object(helper, "DNS_QUERY_LOG", path):
            self.assertIsNone(helper.plan(["dns-query-log", "take"]))

    def test_refused(self):
        with self.assertRaises(helper.Refused):
            helper.plan(["dns-query-log", "cat", "/etc/shadow"])


if __name__ == "__main__":
    unittest.main()
