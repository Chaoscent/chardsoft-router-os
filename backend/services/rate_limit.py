"""
Speed limits per device (Clients page).

A default limit applies to every device on its own (each gets the full
amount, it is not shared), with an optional separate default for guest
Wi-Fi devices. A device can have its own limit or none at all instead.
Only internet traffic is limited: traffic to the router (dashboard, DNS,
apps) and between your own devices is not.

How (tc, nothing in iptables):

- Download: on each LAN interface that has a limited device, the root
  qdisc is HTB. Every limited device has a class (rate = ceil = its
  limit, fq_codel inside); a flower filter sends packets for its MAC
  there. Anything else goes to class 1:1, which is not limited. Packets
  that come from the LAN's own addresses (the router, other LAN
  devices) are sent to 1:1 first.
- Upload: the ingress of the same interfaces sends a limited device's
  packets (by source MAC) to the IFB "chardsoft-up", with skb priority
  set to that device's class there. HTB on the IFB picks the class from
  the priority, so it needs no filters of its own. Packets to the LAN's
  own addresses, link-local and multicast are passed first.

Classifying by MAC on the LAN side covers every WAN (modem, Ethernet,
VPN clients) and IPv4 through the CLAT, which are all routed through
the same LAN interfaces.

Devices are learned from the neighbour table: the watcher (every 10 s)
adds devices that turn up, so a new device runs unlimited for a few
seconds at most. Devices with their own limit get their classes on
every LAN interface from the start. Adding a device only adds its class
and filter. Any other change (settings, the LAN's addresses, an
interface that lost its qdisc) rebuilds the interfaces, which drops
the packets that were queued at that moment.

Settings (area "rate_limits", rates in kbit/s, 0 = no limit):

    default: {down, up}
    guest:   {down, up} or None (guests get the default)
    devices: [{mac, name, down, up}]     own limit; 0/0 = no limit
"""

import ipaddress
import json
import threading
import time
from shutil import which

from services import transaction
from services.config import load_settings
from services.logs import log_event
from services.network import run_command, privileged

SETTINGS = "rate_limits"

IFB = "chardsoft-up"

MIN_KBIT = 100
MAX_KBIT = 10_000_000

MAX_DEVICES = 128

# Class 1:1 is not limited; device classes count up from 2.
FIRST_ID = 2
LAST_ID = 0xFFF0

# Filter priorities: exemptions first, then the devices.
PRIO_V4, PRIO_V6, PRIO_DEVICES = 1, 2, 10

UNLIMITED = "10gbit"

WATCH_SECONDS = 10

# A device not seen for this long is forgotten at the next rebuild.
FORGET_SECONDS = 24 * 3600

ALWAYS_LOCAL_V4 = ("224.0.0.0/4", "255.255.255.255/32")
ALWAYS_LOCAL_V6 = ("fe80::/10", "ff00::/8")

EMPTY = {"default": {"down": 0, "up": 0}, "guest": None, "devices": []}

_lock = threading.Lock()

# What runs now: {"plan": {iface: {mac: (down, up)}}, "local": (v4, v6),
# "ids": {(iface, mac): id}}. None: unknown (rebuild).
_applied = None

# Devices seen on the LAN: {mac: {iface: last seen}}.
_seen = {}

_last_error = None

_watching = False


def normalize_mac(mac):

    from services.clients import normalize_mac as normal

    return normal(mac)


def is_guest_interface(name):

    return str(name or "").endswith("-guest")


# ------------------------------------------------------------------
# Settings
# ------------------------------------------------------------------

def _kbit(value):
    """A stored rate: 0, or MIN_KBIT..MAX_KBIT."""

    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError("Invalid speed limit.")

    if value != 0 and not MIN_KBIT <= value <= MAX_KBIT:
        raise ValueError("Speed limits go from 0.1 to 10000 Mbit/s.")

    return value


def _pair(data):

    if not isinstance(data, dict):
        raise ValueError("Invalid speed limit.")

    return {"down": _kbit(data.get("down", 0)), "up": _kbit(data.get("up", 0))}


def validate_settings(data):
    """(True, clean settings) or (False, message)."""

    if not isinstance(data, dict):
        return False, "Invalid settings."

    try:

        default = _pair(data.get("default", EMPTY["default"]))
        guest = None if data.get("guest") is None else _pair(data["guest"])

        devices = data.get("devices", [])

        if not isinstance(devices, list):
            return False, "Invalid settings."

        if len(devices) > MAX_DEVICES:
            return False, f"At most {MAX_DEVICES} devices with their own limit."

        clean, seen = [], set()

        for device in devices:

            if not isinstance(device, dict):
                return False, "Invalid device."

            mac = normalize_mac(device.get("mac"))

            if not mac:
                return False, "Invalid MAC address."

            if mac in seen:
                return False, f"{mac} is there twice."

            name = str(device.get("name") or "").strip()

            if len(name) > 64 or any(ord(c) < 0x20 for c in name):
                return False, "Invalid device name."

            seen.add(mac)
            clean.append({"mac": mac, "name": name, **_pair(device)})

    except ValueError as e:
        return False, str(e)

    return True, {"default": default, "guest": guest, "devices": clean}


def get_settings():

    ok, clean = validate_settings(load_settings(SETTINGS, EMPTY))

    if not ok:
        return {"default": dict(EMPTY["default"]), "guest": None, "devices": []}

    return clean


def mbit_to_kbit(value):
    """What the page sends (Mbit/s, empty = no limit) as kbit/s."""

    if value is None or value == "":
        return 0

    if isinstance(value, bool):
        raise ValueError("Invalid speed limit.")

    try:
        mbit = float(value)
    except (TypeError, ValueError):
        raise ValueError("Speed limits are numbers in Mbit/s.")

    if mbit != mbit or mbit < 0 or mbit > MAX_KBIT / 1000:
        raise ValueError("Speed limits go from 0.1 to 10000 Mbit/s.")

    kbit = int(round(mbit * 1000))

    if kbit and kbit < MIN_KBIT:
        raise ValueError("Speed limits go from 0.1 to 10000 Mbit/s.")

    return kbit


def format_rate(kbit):

    if kbit >= 1000:
        return f"{round(kbit / 1000, 1):g} Mbit/s"

    return f"{kbit} kbit/s"


def describe(pair):

    if not pair["down"] and not pair["up"]:
        return "No limit"

    def part(arrow, kbit):
        return f"{arrow} {format_rate(kbit) if kbit else 'no limit'}"

    return f"{part('↓', pair['down'])} · {part('↑', pair['up'])}"


def limits_set(settings):

    pairs = [settings["default"], settings["guest"] or {}, *settings["devices"]]

    return any(p.get("down") or p.get("up") for p in pairs)


def default_for(settings, guest):

    if guest and settings["guest"] is not None:
        return settings["guest"]

    return settings["default"]


def device_state(settings, mac, guest=False):
    """
    {mode: "default"/"own"/"none", down, up (what applies, kbit/s),
    label} for the Clients page.
    """

    own = next((d for d in settings["devices"] if d["mac"] == mac), None)

    if own:
        pair = {"down": own["down"], "up": own["up"]}
        mode = "own" if pair["down"] or pair["up"] else "none"
        label = describe(pair) if mode == "own" else "No limit (this device)"
        return {"mode": mode, **pair, "label": label}

    pair = dict(default_for(settings, guest))

    label = describe(pair)

    if pair["down"] or pair["up"]:
        label = f"{label} ({'guest ' if guest and settings['guest'] is not None else ''}default)"

    return {"mode": "default", **pair, "label": label}


def public_defaults(settings=None):

    settings = settings or get_settings()

    return {
        "default": settings["default"],
        "guest": settings["guest"],
        "label": describe(settings["default"]),
        "guest_label": None if settings["guest"] is None else describe(settings["guest"])
    }


# ------------------------------------------------------------------
# What the Clients page calls
# ------------------------------------------------------------------

def _save(settings):

    ok, clean = validate_settings(settings)

    if not ok:
        return transaction.result(False, clean)

    return transaction.change(SETTINGS, clean)


def set_defaults(down, up, guest=None):
    """Rates in Mbit/s from the page. guest: None or {"down", "up"}."""

    try:
        default = {"down": mbit_to_kbit(down), "up": mbit_to_kbit(up)}
        guest = None if guest is None else {
            "down": mbit_to_kbit(guest.get("down")),
            "up": mbit_to_kbit(guest.get("up"))
        } if isinstance(guest, dict) else False
    except ValueError as e:
        return transaction.result(False, str(e))

    if guest is False:
        return transaction.result(False, "Invalid guest limit.")

    settings = get_settings()
    settings["default"], settings["guest"] = default, guest

    outcome = _save(settings)

    if outcome["success"]:
        outcome["message"] = (
            f"Default speed limit: {describe(default)}." if default["down"] or default["up"]
            else "No default speed limit."
        )

    return outcome


def set_device(mac, mode, down=None, up=None, name=""):
    """mode: "default" (no own limit), "own" (down/up in Mbit/s) or "none"."""

    mac = normalize_mac(mac)

    if not mac:
        return transaction.result(False, "Invalid MAC address.")

    if mode not in ("default", "own", "none"):
        return transaction.result(False, "Choose a speed limit.")

    pair = {"down": 0, "up": 0}

    if mode == "own":

        try:
            pair = {"down": mbit_to_kbit(down), "up": mbit_to_kbit(up)}
        except ValueError as e:
            return transaction.result(False, str(e))

        if not pair["down"] and not pair["up"]:
            return transaction.result(False, "Enter a download or upload limit, or choose No limit.")

    settings = get_settings()
    devices = [d for d in settings["devices"] if d["mac"] != mac]

    if mode != "default":
        devices.append({"mac": mac, "name": str(name or "").strip()[:64], **pair})

    settings["devices"] = devices

    outcome = _save(settings)

    if outcome["success"]:
        outcome["message"] = {
            "default": "The default speed limit applies.",
            "none": "No speed limit for this device.",
            "own": f"Speed limit: {describe(pair)}."
        }[mode]

    return outcome


def named_devices():
    """{mac: name} of devices with their own limit (listed even when offline)."""

    return {d["mac"]: d["name"] for d in get_settings()["devices"]}


# ------------------------------------------------------------------
# The plan
# ------------------------------------------------------------------

def lan_interfaces():

    from services.network import get_lan_interface_names

    try:
        return [n for n in get_lan_interface_names() if n != IFB]
    except Exception:
        return []


def local_networks(interfaces):
    """(IPv4 networks, IPv6 networks) of the LAN: never limited."""

    v4, v6 = set(ALWAYS_LOCAL_V4), set(ALWAYS_LOCAL_V6)

    for name in interfaces:

        ok, output = run_command(["ip", "-j", "addr", "show", "dev", name])

        if not ok:
            continue

        try:
            links = json.loads(output or "[]")
        except ValueError:
            continue

        for link in links:
            for addr in link.get("addr_info", []):

                try:
                    net = ipaddress.ip_interface(f"{addr['local']}/{addr['prefixlen']}").network
                except (KeyError, ValueError):
                    continue

                if net.is_link_local:
                    continue

                (v4 if net.version == 4 else v6).add(str(net))

    return tuple(sorted(v4)), tuple(sorted(v6))


def see_devices(interfaces, now=None):
    """Adds the devices in the neighbour table to _seen."""

    from services.network import get_clients

    now = time.time() if now is None else now
    lan = set(interfaces)

    for client in get_clients():

        mac = normalize_mac(client.get("mac"))
        iface = client.get("interface")

        if mac and iface in lan:
            _seen.setdefault(mac, {})[iface] = now


def forget_old(now=None):
    """Drops devices not seen for a day. True if any were dropped."""

    now = time.time() if now is None else now
    dropped = False

    for mac in list(_seen):

        _seen[mac] = {i: t for i, t in _seen[mac].items() if now - t < FORGET_SECONDS}

        if not _seen[mac]:
            del _seen[mac]
            dropped = True

    return dropped


def build_plan(settings, interfaces, seen):
    """{iface: {mac: (down, up)}} for every limited device and interface."""

    plan = {}
    own = {d["mac"]: (d["down"], d["up"]) for d in settings["devices"]}

    for iface in interfaces:

        entries = {}
        guest = is_guest_interface(iface)
        pair = default_for(settings, guest)

        for mac, places in seen.items():
            if iface in places and mac not in own and (pair["down"] or pair["up"]):
                entries[mac] = (pair["down"], pair["up"])

        # Own limits are ready on every interface before the device shows up.
        for mac, rates in own.items():
            if rates != (0, 0):
                entries[mac] = rates

        if entries:
            plan[iface] = entries

    return plan


def assign_ids(plan, ids=None):
    """
    {(iface, mac): id}, keeping the ids in `ids`. None if they run out
    (a rebuild numbers them afresh).
    """

    ids = dict(ids or {})
    used = set(ids.values())
    next_id = max(used, default=FIRST_ID - 1) + 1

    for iface in sorted(plan):
        for mac in sorted(plan[iface]):

            if (iface, mac) in ids:
                continue

            if next_id > LAST_ID:
                return None

            ids[(iface, mac)] = next_id
            used.add(next_id)
            next_id += 1

    return ids


# ------------------------------------------------------------------
# tc commands (lines for `tc -batch`)
# ------------------------------------------------------------------

def burst(kbit):
    """About 1 ms at the rate, at least 10 full frames: the default (one
    frame) stays below fast limits."""

    return max(15140, kbit // 8)


def _class(dev, cid, kbit):

    b = burst(kbit)

    return [
        f"class replace dev {dev} parent 1: classid 1:{cid:x} htb rate {kbit}kbit ceil {kbit}kbit "
        f"burst {b}b cburst {b}b quantum 1514",
        f"qdisc replace dev {dev} parent 1:{cid:x} fq_codel"
    ]


def root_lines(dev):
    """HTB with class 1:1 for everything that is not limited."""

    return [
        f"qdisc replace dev {dev} root handle 1: htb default 1",
        f"class replace dev {dev} parent 1: classid 1:1 htb rate {UNLIMITED} quantum 60000",
        f"qdisc replace dev {dev} parent 1:1 fq_codel"
    ]


def interface_lines(iface, local):
    """The qdiscs and exemptions of one LAN interface (no devices yet)."""

    v4, v6 = local
    lines = root_lines(iface)

    # Download: from the router or the LAN itself, not limited.
    lines += [f"filter add dev {iface} parent 1: prio {PRIO_V4} protocol ip flower src_ip {net} classid 1:1" for net in v4]
    lines += [f"filter add dev {iface} parent 1: prio {PRIO_V6} protocol ipv6 flower src_ip {net} classid 1:1" for net in v6]

    # Upload: to the router or the LAN itself, not limited.
    lines.append(f"qdisc add dev {iface} handle ffff: ingress")
    lines += [f"filter add dev {iface} parent ffff: prio {PRIO_V4} protocol ip flower dst_ip {net} action pass" for net in v4]
    lines += [f"filter add dev {iface} parent ffff: prio {PRIO_V6} protocol ipv6 flower dst_ip {net} action pass" for net in v6]

    return lines


def device_lines(iface, mac, rates, cid):

    down, up = rates
    lines = []
    mac = mac.lower()

    if down:
        lines += _class(iface, cid, down)
        lines.append(
            f"filter add dev {iface} parent 1: prio {PRIO_DEVICES} handle 0x{cid:x} "
            f"protocol all flower dst_mac {mac} classid 1:{cid:x}"
        )

    if up:
        lines += _class(IFB, cid, up)
        lines.append(
            f"filter add dev {iface} parent ffff: prio {PRIO_DEVICES} handle 0x{cid:x} "
            f"protocol all flower src_mac {mac} action skbedit priority 1:{cid:x} "
            f"action mirred egress redirect dev {IFB}"
        )

    return lines


def build_lines(plan, local, ids):
    """Everything for a plan, on interfaces that were cleared before."""

    lines = []

    if any(up for entries in plan.values() for _down, up in entries.values()):
        lines += root_lines(IFB)

    for iface in sorted(plan):

        lines += interface_lines(iface, local)

        for mac in sorted(plan[iface]):
            lines += device_lines(iface, mac, plan[iface][mac], ids[(iface, mac)])

    return lines


def clear_lines(interfaces):

    lines = []

    for iface in interfaces:
        lines += [f"qdisc del dev {iface} root", f"qdisc del dev {iface} ingress"]

    return lines


# ------------------------------------------------------------------
# Running tc
# ------------------------------------------------------------------

def tc_batch(lines, force=False):

    if not lines:
        return True, ""

    cmd = ["tc", *(["-force"] if force else []), "-batch", "-"]

    return run_command(privileged(cmd), input="\n".join(lines) + "\n")


def ours(iface):
    """Whether our HTB is the root qdisc of the interface."""

    ok, output = run_command(["tc", "qdisc", "show", "dev", iface, "root"])

    return ok and "htb 1: root" in output


def has_ingress(iface):

    ok, output = run_command(["tc", "qdisc", "show", "dev", iface, "ingress"])

    return ok and "ingress ffff:" in output


def ifb_exists():

    ok, _ = run_command(["ip", "link", "show", "dev", IFB])

    return ok


def ensure_ifb():

    if not ifb_exists():

        ok, out = run_command(privileged(["ip", "link", "add", IFB, "type", "ifb"]))

        if not ok:
            return False, f"Could not create {IFB} (ifb kernel module?): {out}"

    ok, out = run_command(privileged(["ip", "link", "set", "dev", IFB, "up"]))

    return ok, out


def remove_ifb():

    if ifb_exists():
        run_command(privileged(["ip", "link", "del", "dev", IFB]))


def clear(interfaces):
    """Takes our qdiscs off these interfaces (theirs stay)."""

    lines = []

    for iface in interfaces:

        if ours(iface):
            lines.append(f"qdisc del dev {iface} root")

        if has_ingress(iface):
            lines.append(f"qdisc del dev {iface} ingress")

    tc_batch(lines, force=True)


def needs_ifb(plan):

    return any(up for entries in plan.values() for _down, up in entries.values())


def rebuild(plan, local, interfaces):

    global _applied

    _applied = None

    clear(sorted(set(interfaces) | set(plan)))

    if not needs_ifb(plan):
        remove_ifb()

    if not plan:
        _applied = {"plan": {}, "local": local, "ids": {}}
        return True, "No speed limits."

    if not which("tc"):
        return False, "tc is not available (package iproute2)."

    if needs_ifb(plan):

        # A fresh IFB: no classes left from before.
        remove_ifb()

        ok, out = ensure_ifb()

        if not ok:
            return False, out

    ids = assign_ids(plan)

    if ids is None:
        return False, "Too many devices to limit."

    ok, out = tc_batch(build_lines(plan, local, ids))

    if not ok:
        clear(sorted(plan))
        remove_ifb()
        return False, f"Could not set the speed limits: {out}"

    _applied = {"plan": plan, "local": local, "ids": ids}

    count = len({mac for entries in plan.values() for mac in entries})

    return True, f"Speed limits active for {count} device{'s' if count != 1 else ''}."


def additions(before, plan):
    """
    The (iface, mac, rates) that are new in `plan`, or None if anything
    else changed (a rebuild is needed). New interfaces count as changes.
    """

    added = []

    for iface, entries in before.items():

        now = plan.get(iface)

        if now is None:
            return None

        for mac, rates in entries.items():
            if now.get(mac) != rates:
                return None

    for iface, entries in plan.items():

        if iface not in before:
            return None

        for mac, rates in entries.items():
            if mac not in before[iface]:
                added.append((iface, mac, rates))

    return added


def intact(plan):
    """Whether the qdiscs of the applied plan are still there."""

    for iface in plan:
        if not ours(iface) or not has_ingress(iface):
            return False

    return not needs_ifb(plan) or ifb_exists()


def add_devices(added):

    global _applied

    ids = assign_ids({iface: {mac: rates} for iface, mac, rates in added}, _applied["ids"])

    if ids is None:
        return False, "Too many devices to limit."

    # The first upload limit: the IFB is not set up yet.
    if any(rates[1] for _i, _m, rates in added) and not needs_ifb(_applied["plan"]):
        return False, "rebuild"

    lines = []

    for iface, mac, rates in added:
        lines += device_lines(iface, mac, rates, ids[(iface, mac)])

    ok, out = tc_batch(lines)

    if not ok:
        return False, out

    plan = {iface: dict(entries) for iface, entries in _applied["plan"].items()}

    for iface, mac, rates in added:
        plan[iface][mac] = rates

    _applied = {**_applied, "plan": plan, "ids": ids}

    return True, "OK"


def sync(force=False):
    """Brings tc in line with the settings and the devices seen."""

    with _lock:

        settings = get_settings()

        # Nothing set and nothing installed: no need to look at devices.
        if not force and _applied is not None and not _applied["plan"] and not limits_set(settings):
            return True, "No speed limits."

        interfaces = lan_interfaces()

        see_devices(interfaces)
        dropped = forget_old()

        plan = build_plan(settings, interfaces, _seen)

        if _applied is not None and not plan and not _applied["plan"] and not force:
            return True, "No speed limits."

        local = local_networks(interfaces) if plan else ((), ())

        if not force and not dropped and _applied is not None and _applied["local"] == local:

            if _applied["plan"] == plan and intact(plan):
                return True, "OK"

            added = additions(_applied["plan"], plan)

            if added and intact(_applied["plan"]):

                ok, message = add_devices(added)

                if ok:
                    return True, message

        return rebuild(plan, local, interfaces)


def apply():
    """The area's apply: rebuilds from the saved settings."""

    return sync(force=True)


def verify():

    with _lock:

        if _applied is None:
            return False, "The speed limits are not active."

        return (True, "OK") if intact(_applied["plan"]) else (False, "The speed limits are not active.")


def remove():
    """Takes everything out (uninstall)."""

    global _applied

    with _lock:

        clear(lan_interfaces())
        remove_ifb()
        _applied = None


# ------------------------------------------------------------------
# The watcher
# ------------------------------------------------------------------

def check():

    global _last_error

    ok, message = sync()

    if ok:
        _last_error = None
        return

    if message != _last_error:
        log_event("clients", f"Speed limits: {message}", "error")

    _last_error = message


def watch():

    global _watching

    if _watching:
        return

    _watching = True

    def loop():

        while True:

            try:
                check()
            except Exception as e:
                print(f"[speed limits] {e}")

            time.sleep(WATCH_SECONDS)

    threading.Thread(target=loop, daemon=True, name="speed-limits").start()
