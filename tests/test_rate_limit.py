"""
Speed limits (services/rate_limit.py): settings, the plan, the tc lines,
adding devices without a rebuild, and the root helper's tc rules. tc is
faked; the lines were checked against a real kernel in network
namespaces (20/200/800 Mbit/s land at the limit minus TCP/IP headers).

    cd backend && ../.venv/bin/python -m unittest discover -s ../tests
"""

import importlib.machinery
import importlib.util
import io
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

from services import areas, backup, config, rate_limit as rl  # noqa: E402

loader = importlib.machinery.SourceFileLoader("root_helper_rl", os.path.join(ROOT, "deploy", "root-helper"))
spec = importlib.util.spec_from_loader("root_helper_rl", loader)
helper = importlib.util.module_from_spec(spec)
loader.exec_module(helper)

PHONE = "AA:BB:CC:DD:EE:01"
LAPTOP = "AA:BB:CC:DD:EE:02"
GUEST = "AA:BB:CC:DD:EE:03"

LOCAL = (("192.168.0.0/24",) + rl.ALWAYS_LOCAL_V4, rl.ALWAYS_LOCAL_V6)


def old(down=0, up=0, guest=None, devices=()):
    """Settings as saved before groups."""
    return {"default": {"down": down, "up": up}, "guest": guest, "devices": list(devices)}


def settings(down=0, up=0, guest=None, devices=()):
    """The same, as groups (what the router reads them as)."""
    ok, clean = rl.validate_settings(old(down, up, guest, devices))
    assert ok, clean
    return clean


class SettingsTests(unittest.TestCase):

    def test_mbit_from_the_page(self):
        self.assertEqual(rl.mbit_to_kbit(""), 0)
        self.assertEqual(rl.mbit_to_kbit(None), 0)
        self.assertEqual(rl.mbit_to_kbit("0"), 0)
        self.assertEqual(rl.mbit_to_kbit("20"), 20000)
        self.assertEqual(rl.mbit_to_kbit("2.5"), 2500)
        self.assertEqual(rl.mbit_to_kbit(0.1), 100)
        for bad in ("abc", "-1", "0.05", "10001", "nan", True):
            with self.assertRaises(ValueError, msg=bad):
                rl.mbit_to_kbit(bad)

    def test_validate(self):
        ok, clean = rl.validate_settings(old(20000, 5000, devices=[{"mac": PHONE.lower(), "down": 0, "up": 0}]))
        self.assertTrue(ok)
        self.assertEqual(clean["devices"][0], {"mac": PHONE, "name": "", "down": 0, "up": 0})

        for bad in (
            old(50),                                          # below 100 kbit/s
            old(20000, "5"),                                  # not a number
            old(devices=[{"mac": "nope"}]),
            old(devices=[{"mac": PHONE}, {"mac": PHONE.lower()}]),
            {**old(), "guest": {"down": -1, "up": 0}},
        ):
            self.assertFalse(rl.validate_settings(bad)[0], bad)

    def test_device_state(self):
        s = settings(20000, 5000, guest={"down": 5000, "up": 1000},
                     devices=[{"mac": PHONE, "name": "", "down": 50000, "up": 0},
                              {"mac": LAPTOP, "name": "", "down": 0, "up": 0}])

        self.assertEqual(rl.device_state(s, PHONE)["mode"], "own")
        self.assertEqual(rl.device_state(s, PHONE)["label"], "↓ 50 Mbit/s · ↑ no limit")
        self.assertEqual(rl.device_state(s, LAPTOP)["mode"], "none")

        other = rl.device_state(s, GUEST)
        self.assertEqual((other["mode"], other["down"]), ("default", 20000))
        self.assertIn("(Default)", other["label"])

        guest = rl.device_state(s, GUEST, guest=True)
        self.assertEqual(guest["down"], 5000)
        self.assertIn("(Guest Wi-Fi)", guest["label"])

        self.assertEqual(rl.device_state(settings(), PHONE)["label"], "No limit")

    def test_format(self):
        self.assertEqual(rl.format_rate(500), "500 kbit/s")
        self.assertEqual(rl.format_rate(2500), "2.5 Mbit/s")
        self.assertEqual(rl.format_rate(100000), "100 Mbit/s")

    def test_area_and_backup(self):
        self.assertIn("rate_limits", areas.AREAS)
        self.assertFalse(areas.AREAS["rate_limits"].confirm)
        self.assertIn("rate_limits", backup.get_validators())


class GroupTests(unittest.TestCase):

    def test_migration(self):
        s = settings(20000, 5000, guest={"down": 2000, "up": 0}, devices=[{"mac": PHONE, "down": 0, "up": 0}])
        self.assertEqual(s["groups"], [
            {"id": "default", "name": "Default", "down": 20000, "up": 5000},
            {"id": "g1", "name": "Guest Wi-Fi", "down": 2000, "up": 0}])
        self.assertEqual(s["guest_group"], "g1")
        self.assertEqual(s["devices"], [{"mac": PHONE, "name": "", "down": 0, "up": 0}])
        self.assertIsNone(settings(1000)["guest_group"])

    def kids(self, **extra):
        return {"groups": [{"id": "default", "name": "Default", "down": 0, "up": 0},
                           {"id": "g1", "name": "Kids", "down": 10000, "up": 2000}],
                "guest_group": None,
                "devices": [{"mac": PHONE, "name": "Tablet", "group": "g1"}], **extra}

    def test_group_members_get_the_group_limit(self):
        ok, s = rl.validate_settings(self.kids())
        self.assertTrue(ok, s)
        self.assertEqual(rl.rates_for(s, PHONE), (10000, 2000))
        self.assertEqual(rl.rates_for(s, LAPTOP), (0, 0))

        state = rl.device_state(s, PHONE)
        self.assertEqual((state["mode"], state["group"], state["group_name"]), ("group", "g1", "Kids"))
        self.assertEqual(state["label"], "↓ 10 Mbit/s · ↑ 2 Mbit/s (Kids)")

        # Ready on every interface, even before the device is seen.
        plan = rl.build_plan(s, ["wlan0", "eth0"], {})
        self.assertEqual(plan, {"wlan0": {PHONE: (10000, 2000)}, "eth0": {PHONE: (10000, 2000)}})

        groups = rl.public_groups(s)
        self.assertEqual([g["devices"] for g in groups["groups"]], [0, 1])
        self.assertTrue(groups["groups"][0]["builtin"])

    def test_rejected(self):
        k = self.kids()
        for bad in (
            {**k, "groups": [k["groups"][1]]},                                   # no Default
            {**k, "groups": k["groups"] + [{"id": "g2", "name": "kids"}]},        # name twice
            {**k, "groups": k["groups"] + [{"id": "x1", "name": "X"}]},           # bad id
            {**k, "groups": k["groups"] + [{"id": "g2", "name": ""}]},            # no name
            {**k, "devices": [{"mac": PHONE, "group": "g9"}]},                    # unknown group
            {**k, "devices": [{"mac": PHONE, "group": "default"}]},               # Default is automatic
            {**k, "guest_group": "g9"},
        ):
            self.assertFalse(rl.validate_settings(bad)[0], bad)

    def test_default_is_always_first_and_named_default(self):
        k = self.kids()
        k["groups"] = list(reversed(k["groups"]))
        k["groups"][1]["name"] = "Renamed"
        ok, s = rl.validate_settings(k)
        self.assertTrue(ok)
        self.assertEqual([g["name"] for g in s["groups"]], ["Default", "Kids"])


class PlanTests(unittest.TestCase):

    def test_default_applies_where_a_device_was_seen(self):
        seen = {PHONE: {"wlan0": 1}, GUEST: {"wlan0-guest": 1}}
        plan = rl.build_plan(settings(20000, 5000), ["eth0", "wlan0", "wlan0-guest"], seen)
        self.assertEqual(plan, {"wlan0": {PHONE: (20000, 5000)}, "wlan0-guest": {GUEST: (20000, 5000)}})

    def test_guest_default_and_own_limits(self):
        seen = {PHONE: {"wlan0": 1}, LAPTOP: {"eth0": 1}, GUEST: {"wlan0-guest": 1}}
        s = settings(20000, 5000, guest={"down": 2000, "up": 0},
                     devices=[{"mac": LAPTOP, "name": "", "down": 0, "up": 0},
                              {"mac": "AA:BB:CC:DD:EE:09", "name": "", "down": 1000, "up": 1000}])
        plan = rl.build_plan(s, ["eth0", "wlan0", "wlan0-guest"], seen)

        # No limit for the laptop; the own limit waits on every interface.
        self.assertNotIn(LAPTOP, plan.get("eth0", {}))
        for iface in ("eth0", "wlan0", "wlan0-guest"):
            self.assertEqual(plan[iface]["AA:BB:CC:DD:EE:09"], (1000, 1000))
        self.assertEqual(plan["wlan0-guest"][GUEST], (2000, 0))
        self.assertEqual(plan["wlan0"][PHONE], (20000, 5000))

    def test_nothing_to_limit(self):
        self.assertEqual(rl.build_plan(settings(), ["wlan0"], {PHONE: {"wlan0": 1}}), {})

    def test_ids_stay(self):
        ids = rl.assign_ids({"wlan0": {PHONE: (1, 1)}})
        more = rl.assign_ids({"wlan0": {PHONE: (1, 1), LAPTOP: (1, 1)}}, ids)
        self.assertEqual(more[("wlan0", PHONE)], ids[("wlan0", PHONE)])
        self.assertNotEqual(more[("wlan0", LAPTOP)], ids[("wlan0", PHONE)])

    def test_additions(self):
        before = {"wlan0": {PHONE: (1000, 0)}}
        self.assertEqual(rl.additions(before, {"wlan0": {PHONE: (1000, 0), LAPTOP: (1000, 0)}}),
                         [("wlan0", LAPTOP, (1000, 0))])
        # Changed, removed or a new interface: rebuild.
        self.assertIsNone(rl.additions(before, {"wlan0": {PHONE: (2000, 0)}}))
        self.assertIsNone(rl.additions(before, {}))
        self.assertIsNone(rl.additions(before, {"wlan0": {PHONE: (1000, 0)}, "eth0": {LAPTOP: (1, 1)}}))

    def test_forget_old(self):
        with mock.patch.object(rl, "_seen", {PHONE: {"wlan0": 0}, LAPTOP: {"wlan0": 100000}}):
            self.assertTrue(rl.forget_old(now=rl.FORGET_SECONDS + 10))
            self.assertEqual(list(rl._seen), [LAPTOP])


class LineTests(unittest.TestCase):

    def lines(self, rates=(20000, 5000)):
        plan = {"wlan0": {PHONE: rates}}
        return rl.build_lines(plan, LOCAL, rl.assign_ids(plan))

    def test_download_and_upload(self):
        text = "\n".join(self.lines())

        self.assertIn("qdisc replace dev wlan0 root handle 1: htb default 1", text)
        self.assertIn("flower dst_mac aa:bb:cc:dd:ee:01 classid 1:2", text)
        self.assertIn("class replace dev wlan0 parent 1: classid 1:2 htb rate 20000kbit ceil 20000kbit", text)
        self.assertIn("flower src_mac aa:bb:cc:dd:ee:01 action skbedit priority 1:2 action mirred egress redirect dev chardsoft-up", text)
        self.assertIn("class replace dev chardsoft-up parent 1: classid 1:2 htb rate 5000kbit", text)

    def test_lan_is_exempt(self):
        text = "\n".join(self.lines())

        self.assertIn("filter add dev wlan0 parent 1: prio 1 protocol ip flower src_ip 192.168.0.0/24 classid 1:1", text)
        self.assertIn("filter add dev wlan0 parent ffff: prio 1 protocol ip flower dst_ip 192.168.0.0/24 action pass", text)
        self.assertIn("protocol ipv6 flower dst_ip fe80::/10 action pass", text)

    def test_download_only_needs_no_ifb(self):
        text = "\n".join(self.lines((20000, 0)))

        self.assertNotIn("chardsoft-up", text)
        self.assertFalse(rl.needs_ifb({"wlan0": {PHONE: (20000, 0)}}))

    def test_burst_grows_with_the_rate(self):
        self.assertEqual(rl.burst(1000), 15140)
        self.assertEqual(rl.burst(800000), 100000)

    def test_every_line_passes_the_root_helper(self):
        plan = {"wlan0": {PHONE: (20000, 5000)}, "br0": {LAPTOP: (100, 10000000)}}
        lines = rl.build_lines(plan, LOCAL, rl.assign_ids(plan)) + rl.clear_lines(["wlan0", "br0"])
        for line in lines:
            helper.check_tc_line(line.split())


class FakeSystem:
    """tc and ip as far as rate_limit uses them."""

    def __init__(self, neighbours=()):
        self.roots, self.ingress, self.ifb = set(), set(), False
        self.batches = []
        self.neighbours = list(neighbours)

    def __call__(self, cmd, timeout=None, input=None):

        if cmd[:3] == ["tc", "qdisc", "show"]:
            dev, kind = cmd[4], cmd[5]
            if kind == "root":
                return True, f"qdisc htb 1: root refcnt 2" if dev in self.roots else "qdisc mq 0: root"
            return True, "qdisc ingress ffff: parent ffff:fff1" if dev in self.ingress else ""

        if "-batch" in cmd:
            lines = [line for line in input.splitlines() if line]
            self.batches.append(lines)
            for line in lines:
                words = line.split()
                dev = words[words.index("dev") + 1]
                if words[:2] == ["qdisc", "replace"] and "root" in words:
                    self.roots.add(dev)
                elif words[:2] == ["qdisc", "add"] and "ingress" in words:
                    self.ingress.add(dev)
                elif words[:2] == ["qdisc", "del"]:
                    (self.roots if words[-1] == "root" else self.ingress).discard(dev)
            return True, ""

        if cmd[:3] == ["ip", "link", "show"]:
            return self.ifb, ""

        if cmd[:3] == ["ip", "link", "add"]:
            self.ifb = True
            return True, ""

        if cmd[:3] == ["ip", "link", "del"]:
            self.ifb = False
            self.roots.discard(rl.IFB)
            return True, ""

        if cmd[:3] == ["ip", "link", "set"]:
            return True, ""

        if cmd[:2] == ["ip", "-j"]:
            return True, '[{"addr_info": [{"local": "192.168.0.1", "prefixlen": 24}, {"local": "fe80::1", "prefixlen": 64}]}]'

        raise AssertionError(f"unexpected command {cmd}")


class SyncTests(unittest.TestCase):

    def setUp(self):

        self.fake = FakeSystem([{"mac": PHONE.lower(), "interface": "wlan0"}])

        for patcher in (
            mock.patch.object(rl, "run_command", self.fake),
            mock.patch.object(rl, "privileged", lambda c: c),
            mock.patch.object(rl, "which", return_value="/usr/sbin/tc"),
            mock.patch.object(rl, "lan_interfaces", return_value=["wlan0", "eth0"]),
            mock.patch("services.network.get_clients", lambda: self.fake.neighbours),
            mock.patch.object(rl, "_applied", None),
            mock.patch.object(rl, "_seen", {}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        config.save_running(rl.SETTINGS, settings(20000, 5000))
        self.addCleanup(config.save_running, rl.SETTINGS, settings())

    def test_first_sync_builds(self):
        ok, message = rl.sync()
        self.assertTrue(ok, message)
        self.assertEqual(self.fake.roots, {"wlan0", "chardsoft-up"})
        self.assertEqual(self.fake.ingress, {"wlan0"})
        self.assertTrue(self.fake.ifb)
        self.assertIn("1 device", message)

    def test_nothing_changed_runs_no_batch(self):
        rl.sync()
        count = len(self.fake.batches)
        self.assertEqual(rl.sync(), (True, "OK"))
        self.assertEqual(len(self.fake.batches), count)

    def test_a_new_device_is_only_added(self):
        rl.sync()
        self.fake.batches.clear()
        self.fake.neighbours.append({"mac": LAPTOP.lower(), "interface": "wlan0"})

        self.assertEqual(rl.sync(), (True, "OK"))
        self.assertEqual(len(self.fake.batches), 1)
        self.assertFalse(any("root" in line for line in self.fake.batches[0]))
        self.assertTrue(any("aa:bb:cc:dd:ee:02" in line for line in self.fake.batches[0]))

    def test_lost_qdisc_rebuilds(self):
        rl.sync()
        self.fake.roots.discard("wlan0")
        ok, message = rl.sync()
        self.assertTrue(ok)
        self.assertIn("wlan0", self.fake.roots)
        self.assertIn("active", message)

    def test_no_limits_clears_everything(self):
        rl.sync()
        config.save_running(rl.SETTINGS, settings())
        ok, message = rl.apply()
        self.assertEqual((ok, message), (True, "No speed limits."))
        self.assertEqual(self.fake.roots, set())
        self.assertEqual(self.fake.ingress, set())
        self.assertFalse(self.fake.ifb)

    def test_pages_save_through_the_area(self):
        outcome = rl.set_device(PHONE, "own", "50", "")
        self.assertTrue(outcome["success"], outcome)
        self.assertEqual(outcome["message"], "Speed limit: ↓ 50 Mbit/s · ↑ no limit.")
        self.assertEqual(rl.get_settings()["devices"][0]["down"], 50000)

        self.assertFalse(rl.set_device(PHONE, "own", "", "")["success"])

        self.assertTrue(rl.set_device(PHONE, "default")["success"])
        self.assertEqual(rl.get_settings()["devices"], [])

        outcome = rl.set_groups([{"id": "default", "down": "", "up": ""},
                                 {"name": "Guests", "down": "2", "up": "1"}], "Guests")
        self.assertTrue(outcome["success"], outcome)
        saved = rl.get_settings()
        self.assertEqual(saved["groups"][1], {"id": "g1", "name": "Guests", "down": 2000, "up": 1000})
        self.assertEqual(saved["guest_group"], "g1")


class GroupSaveTests(SyncTests):

    def test_device_in_group_then_group_deleted(self):
        outcome = rl.set_groups([{"id": "default", "down": "20", "up": "5"},
                                 {"name": "Kids", "down": "10", "up": ""}], None)
        self.assertTrue(outcome["success"], outcome)

        outcome = rl.set_device(PHONE, "group", group="g1", name="Tablet")
        self.assertTrue(outcome["success"], outcome)
        self.assertEqual(outcome["message"], "In group Kids.")
        self.assertEqual(rl.rates_for(rl.get_settings(), PHONE), (10000, 0))

        self.assertFalse(rl.set_device(PHONE, "group", group="default")["success"])
        self.assertFalse(rl.set_device(PHONE, "group", group="g7")["success"])

        # Deleting Kids: the tablet goes back to Default.
        outcome = rl.set_groups([{"id": "default", "down": "20", "up": "5"}], None)
        self.assertTrue(outcome["success"], outcome)
        self.assertIn("1 device went back to Default", outcome["message"])
        self.assertEqual(rl.get_settings()["devices"], [])
        self.assertEqual(rl.rates_for(rl.get_settings(), PHONE), (20000, 5000))

    def test_default_cannot_be_deleted(self):
        self.assertFalse(rl.set_groups([{"name": "Kids", "down": "1"}], None)["success"])
        self.assertFalse(rl.set_groups([{"id": "default"}], "Nope")["success"])


class RootHelperTests(unittest.TestCase):

    def plan(self, *argv):
        return helper.plan(list(argv))

    def test_single_commands(self):
        self.assertEqual(self.plan("tc", "qdisc", "del", "dev", "wlan0", "root")[1:], ["qdisc", "del", "dev", "wlan0", "root"])
        self.assertEqual(self.plan("tc", "-j", "qdisc", "show", "dev", "wlan0")[1], "-j")

    def test_refused(self):
        for argv in (
            ["tc", "filter", "add", "dev", "wlan0", "parent", "1:", "bpf", "obj", "x.o"],
            ["tc", "filter", "add", "dev", "wlan0", "parent", "ffff:", "matchall", "action", "pedit", "ex"],
            ["tc", "exec", "bpf", "graft"],
            ["tc", "-batch", "/tmp/x"],
            ["tc", "-n", "other", "qdisc", "show"],
            ["tc", "qdisc", "add", "dev", "wlan0;reboot", "root", "htb"],
        ):
            with self.assertRaises(helper.Refused, msg=argv):
                self.plan(*argv)

    def test_batch_is_checked(self):
        with mock.patch.object(helper.sys, "stdin", io.StringIO("qdisc del dev wlan0 root\nfilter add dev x bpf obj y\n")):
            with self.assertRaises(helper.Refused):
                self.plan("tc", "-force", "-batch", "-")

        good = "\n".join(rl.clear_lines(["wlan0"])) + "\n"

        with mock.patch.object(helper.sys, "stdin", io.StringIO(good)), \
                mock.patch.object(helper.os, "dup2") as dup2:
            command = self.plan("tc", "-batch", "-")

        self.assertEqual(command[1:], ["-batch", "-"])
        dup2.assert_called_once()


if __name__ == "__main__":
    unittest.main()
