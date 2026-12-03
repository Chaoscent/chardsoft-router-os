import ipaddress
import os
import subprocess
import socket
import re
import time

from services.config import (
    load_running,
    load_settings
)

from services import transaction

# -------------------------------------------------------------------
# Configuration
# -------------------------------------------------------------------

DEVICE_ALIASES = "device_aliases"


# -------------------------------------------------------------------
# Offline OUI Database
# -------------------------------------------------------------------

OUI_DB = {
    "B8:27:EB": "Raspberry Pi",
    "DC:A6:32": "Raspberry Pi",
    "E4:5F:01": "Raspberry Pi",
    "3C:5A:B4": "Google",
    "F4:F5:D8": "Google",
    "28:CF:E9": "Apple",
    "A4:83:E7": "Apple",
    "F0:18:98": "Apple",
    "00:1A:11": "Google Nest",
    "44:65:0D": "Amazon",
    "18:74:2E": "Samsung",
    "AC:37:43": "Samsung",
    "B0:BE:76": "Intel",
    "D8:BB:2C": "Intel",
    "7C:10:C9": "Intel",
    "24:0A:C4": "Espressif",
    "84:F3:EB": "Espressif",
    "30:AE:A4": "Espressif",
    "00:15:5D": "Microsoft Hyper-V",
    "00:50:56": "VMware",
    "08:00:27": "VirtualBox",
    "52:54:00": "QEMU/KVM"
}


# -------------------------------------------------------------------
# Device Aliases
# -------------------------------------------------------------------

def load_device_aliases():
    return load_running(DEVICE_ALIASES, {})


def save_device_aliases(data):
    return transaction.change(DEVICE_ALIASES, data)


def lookup_alias(mac):
    return load_device_aliases().get(mac.upper())


def set_device_alias(mac, name):

    aliases = load_device_aliases()

    mac = mac.upper()

    if name:
        aliases[mac] = name.strip()
    else:
        aliases.pop(mac, None)

    return save_device_aliases(aliases)["success"]


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------

# Reading commands (ip, nmcli, mmcli) answer in well under a second;
# one that hangs (a modem resetting) must not block a request for ever.
READ_TIMEOUT = 30


def run(cmd):

    try:

        result = subprocess.run(
            cmd,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
            timeout=READ_TIMEOUT
        )

        return result.stdout.strip()

    except Exception:
        return None


# Installed root-owned by install.sh: checks every command before it
# runs as root (deploy/root-helper). Without it (development), plain
# passwordless sudo.
ROOT_HELPER = "/usr/local/libexec/chardsoft-router-os/root-helper"


def privileged(cmd):

    if os.geteuid() == 0:
        return cmd

    if os.path.isfile(ROOT_HELPER):
        return ["sudo", "-n", ROOT_HELPER, *cmd]

    return ["sudo", "-n"] + cmd


def run_command(cmd, timeout=None, input=None):
    """
    (ok, output). No timeout by default: installs and updates take
    minutes. Callers that talk to hardware pass one. `input` goes to
    the program's stdin (e.g. `tc -batch -`).
    """

    try:

        result = subprocess.run(
            cmd,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            input=input
        )

        stdout = result.stdout.strip()
        stderr = result.stderr.strip()

        if result.returncode != 0:

            return False, (
                stderr
                or stdout
                or f"Command failed with exit status {result.returncode}."
            )

        return True, stdout

    except FileNotFoundError:

        return False, f"Command not found: {cmd[0]}"

    except subprocess.TimeoutExpired:

        return False, f"{cmd[0]} did not answer within {timeout} seconds."

    except Exception as e:

        return False, str(e)


# -------------------------------------------------------------------
# NetworkManager
# -------------------------------------------------------------------

# Seconds a service must stay up after a restart to count as working.
SETTLE_SECONDS = float(os.getenv("CHARDSOFT_SETTLE_SECONDS", "2"))


def unit_stays_active(unit):
    """
    Verifies a restarted service did not crash right after starting
    (systemctl restart succeeds before e.g. hostapd gives up).
    """

    time.sleep(SETTLE_SECONDS)

    if run(["systemctl", "is-active", unit]) == "active":
        return True, "OK"

    return False, f"{unit} stopped right after starting."


def has_networkmanager():

    return run(["which", "nmcli"]) is not None


def require_networkmanager():

    if not has_networkmanager():

        return False, "NetworkManager is not available."

    return True, "OK"


# -------------------------------------------------------------------
# Interface helpers
# -------------------------------------------------------------------

def get_connection_for_interface(interface):

    if not has_networkmanager():
        return None

    output = run([
        "nmcli",
        "-t",
        "-f",
        "NAME,DEVICE",
        "connection",
        "show",
        "--active"
    ])

    if not output:
        return None

    for line in output.splitlines():

        if ":" not in line:
            continue

        name, device = line.split(":", 1)

        if device == interface:
            return name

    return None


def get_connection_mode(connection):

    if not connection or not has_networkmanager():
        return "Unknown"

    ok, output = run_command([
        "nmcli",
        "-g",
        "ipv4.method",
        "connection",
        "show",
        connection
    ])

    if not ok or not output:
        return "Unknown"

    method = output.strip().lower()

    if method == "auto":
        return "DHCP Client"

    if method == "manual":
        return "Static"

    return method


# -------------------------------------------------------------------
# Live interface information
# -------------------------------------------------------------------

def get_ip(interface):

    output = run([
        "ip",
        "-4",
        "-o",
        "addr",
        "show",
        interface
    ])

    if not output:
        return "Unknown"

    for line in output.splitlines():

        if "inet " in line:

            return (
                line
                .split("inet ", 1)[1]
                .split("/", 1)[0]
            )

    return "Unknown"


def get_subnet_mask(interface):

    output = run([
        "ip",
        "-4",
        "-o",
        "addr",
        "show",
        interface
    ])

    if not output:
        return "255.255.255.0"

    for line in output.splitlines():

        if "inet " not in line:
            continue

        try:

            cidr = int(
                line
                .split("inet ", 1)[1]
                .split("/", 1)[1]
                .split()[0]
            )

            mask = (
                (0xffffffff << (32 - cidr))
                & 0xffffffff
            )

            return socket.inet_ntoa(
                mask.to_bytes(4, "big")
            )

        except (ValueError, OSError):
            pass

    return "255.255.255.0"


def get_gateway(interface):

    output = run([
        "ip",
        "route",
        "show",
        "dev",
        interface
    ])

    if not output:
        return "Unknown"

    for line in output.splitlines():

        if line.startswith("default via"):

            parts = line.split()

            if len(parts) >= 3:
                return parts[2]

    return "Unknown"


def get_connection_dns_list(connection):
    """The connection's own IPv4 DNS servers, in order (may be empty)."""

    if not connection or not has_networkmanager():
        return []

    ok, output = run_command([
        "nmcli",
        "-g",
        "ipv4.dns",
        "connection",
        "show",
        connection
    ])

    if not ok or not output:
        return []

    return [value for value in output.replace(",", " ").split() if value]


def get_connection_dns(connection):

    servers = get_connection_dns_list(connection)

    return servers[0] if servers else "Unknown"


def get_dns():

    interface = get_default_interface()

    connection = get_connection_for_interface(interface)

    return get_connection_dns(connection)


def get_default_interface():

    output = run([
        "ip",
        "route",
        "show",
        "default"
    ])

    if not output:
        return "Unknown"

    for line in output.splitlines():

        parts = line.split()

        if "dev" in parts:

            try:

                return parts[
                    parts.index("dev") + 1
                ]

            except (ValueError, IndexError):
                pass

    return "Unknown"


def get_connection_type(interface):

    # LTE or 5G: the status bar shows which, from the modem itself.
    if interface.startswith(("wwan", "cdc", "usb")):
        return "Cellular"

    if interface.startswith("eth"):
        return "Ethernet"

    if interface.startswith("wl"):
        return "Wi-Fi"

    return "Unknown"


# -------------------------------------------------------------------
# Interface API
# -------------------------------------------------------------------

def get_interfaces():

    interfaces = []

    for interface in (modem_interface(), "eth0"):

        if run([
            "ip",
            "link",
            "show",
            interface
        ]) is None:

            continue

        connection = get_connection_for_interface(interface)

        # The modem's interface is controlled by the modem.
        if is_modem_interface(interface):

            mode = "Modem managed"

        else:

            mode = get_connection_mode(connection)

            if mode == "Unknown":
                mode = "DHCP Client"

        dns = get_connection_dns_list(connection)

        interfaces.append({

            "name": interface,

            "connection": connection,

            "type": get_connection_type(interface),

            "mode": mode,

            "ip": get_ip(interface),

            "subnet": get_subnet_mask(interface),

            "gateway": get_gateway(interface),

            "dns": dns[0] if dns else "Unknown",

            # Optional second server ("" if none).
            "dns2": dns[1] if len(dns) > 1 else ""

        })

    return interfaces


# -------------------------------------------------------------------
# Compatibility
# -------------------------------------------------------------------

def get_lan_config():

    for interface in get_interfaces():

        if interface["name"] == "eth0":

            return interface

    return {

        "interface": "eth0",

        "connection": None,

        "ip": "Unknown",

        "subnet": "255.255.255.0",

        "gateway": "Unknown",

        "dns": get_connection_dns(
            get_connection_for_interface("eth0")
        ),

        "dns2": ""

    }


# -------------------------------------------------------------------
# Validation
# -------------------------------------------------------------------

def _valid_ipv4(value):
    """Four dotted numbers only: inet_aton also took "8.8.8" (8.8.0.8)."""

    try:

        ipaddress.IPv4Address(str(value))

        return True

    except ValueError:

        return False


def validate_lan_config(config):

    interface = config.get(
        "interface",
        "eth0"
    )

    mode = config.get(
        "mode",
        "Static"
    )

    # The modem's interface is modem controlled.
    if is_modem_interface(interface):

        return (
            False,
            f"{interface} is modem-managed and cannot be configured here."
        )

    if interface != "eth0":

        return (
            False,
            "Unsupported network interface."
        )

    if mode not in (
        "DHCP Client",
        "Static"
    ):

        return (
            False,
            "Invalid network mode."
        )

    # DHCP gets everything automatically.
    if mode == "DHCP Client":

        return True, "OK"

    # Static requires all values.
    for field in (
        "ip",
        "subnet",
        "gateway",
        "dns"
    ):

        if not _valid_ipv4(
            config.get(field)
        ):

            return (
                False,
                f"Invalid {field}."
            )

    # Validate contiguous subnet mask.
    try:

        bits = "".join(
            bin(int(o))[2:].zfill(8)
            for o in config["subnet"].split(".")
        )

        if not re.match(
            r"^1*0*$",
            bits
        ):

            return (
                False,
                "Invalid subnet mask."
            )

    except Exception:

        return (
            False,
            "Invalid subnet mask."
        )

    # The secondary DNS server is optional.
    dns2 = str(config.get("dns2") or "").strip()

    if dns2 and not _valid_ipv4(dns2):
        return False, "Invalid secondary DNS."

    if dns2 and dns2 == config["dns"]:
        return False, "The secondary DNS server is the same as the primary."

    return True, "OK"


def dns_servers(config):
    """The value for ipv4.dns: "1.1.1.1" or "1.1.1.1,8.8.8.8"."""

    dns2 = str(config.get("dns2") or "").strip()

    return ",".join([config["dns"]] + ([dns2] if dns2 else []))


# -------------------------------------------------------------------
# Apply
# -------------------------------------------------------------------

def mask_to_cidr(mask):

    bits = "".join(
        bin(int(o))[2:].zfill(8)
        for o in mask.split(".")
    )

    return bits.count("1")


def apply_interface_config(
    config,
    dry_run=True,
    role="lan"
):

    valid, message = validate_lan_config(
        config
    )

    if not valid:
        return False, message

    ok, message = require_networkmanager()

    if not ok:
        return False, message

    interface = config["interface"]

    connection = get_connection_for_interface(
        interface
    )

    if not connection:

        return False, (
            f"No active NetworkManager connection "
            f"for {interface}."
        )

    mode = config.get(
        "mode",
        "DHCP Client"
    )

    # ---------------------------------------------------------------
    # DHCP
    # ---------------------------------------------------------------

    if mode == "DHCP Client":

        commands = [

            [
                "nmcli",
                "connection",
                "modify",
                connection,

                "ipv4.method",
                "auto",

                "ipv4.addresses",
                "",

                "ipv4.gateway",
                "",

                "ipv4.dns",
                "",

                "ipv4.ignore-auto-dns",
                "no"
            ]

        ]

    # ---------------------------------------------------------------
    # Static
    # ---------------------------------------------------------------

    else:

        cidr = mask_to_cidr(
            config["subnet"]
        )

        address = (
            f"{config['ip']}/{cidr}"
        )

        commands = [

            [
                "nmcli",
                "connection",
                "modify",
                connection,

                "ipv4.method",
                "manual",

                "ipv4.addresses",
                address,

                "ipv4.gateway",
                config["gateway"],

                "ipv4.dns",
                dns_servers(config),

                "ipv4.ignore-auto-dns",
                "yes"
            ]

        ]

    # Only the WAN may carry the default route. On the LAN a gateway
    # would otherwise pull the internet away from the modem.
    if role == "wan":
        commands[0] += [
            "ipv4.never-default", "no",
            "ipv4.route-metric", WAN_ROUTE_METRIC
        ]
    else:
        commands[0] += [
            "ipv4.never-default", "yes",
            "ipv4.route-metric", "-1"
        ]

    # Apply the connection.
    commands.append([
        "nmcli",
        "connection",
        "up",
        connection
    ])

    if dry_run:

        return True, {

            "mode": "dry-run",

            "interface": interface,

            "connection": connection,

            "commands": commands

        }

    # ---------------------------------------------------------------
    # Execute
    # ---------------------------------------------------------------

    for cmd in commands:

        # NetworkManager only lets root (or a local desktop session)
        # change connections: through the root helper.
        ok, result = run_command(privileged(cmd))

        if not ok:

            command_text = " ".join(
                f'"{x}"' if " " in x else x
                for x in cmd
            )

            return False, (
                f"{result}\n\n"
                f"Command: {command_text}"
            )

    return True, (
        "Network configuration applied."
    )


# -------------------------------------------------------------------
# Network settings (network.json)
# -------------------------------------------------------------------

NETWORK = "network"

INTERFACE_FIELDS = ("interface", "mode", "ip", "subnet", "gateway", "dns", "dns2")


# eth0 is the LAN port by default. In WAN mode it is the internet
# uplink instead of the modem.
ETH0 = "eth0"

ETH0_ROLES = ("lan", "wan")

MODEM_INTERFACE = "wwan0"

# Below the modem's route metric, so eth0 wins while it is the WAN.
WAN_ROUTE_METRIC = "50"

# eth0's LAN address when no earlier LAN config is known.
DEFAULT_LAN_CONFIG = {
    "interface": ETH0,
    "mode": "Static",
    "ip": "192.168.1.1",
    "subnet": "255.255.255.0",
    "gateway": "192.168.1.1",
    "dns": "192.168.1.1"
}


def get_network_settings():
    """
    {"interfaces": {"eth0": {...}}, "eth0_role": "lan" | "wan",
    "lan_config": {...}, "lan": {...}} from the running config.
    lan_config keeps eth0's LAN settings while it is the WAN; lan is
    the LAN bridge (see LAN bridge below).
    """

    settings = load_settings(NETWORK, {"interfaces": {}})

    role = settings.get("eth0_role")

    result = {
        "interfaces": dict(settings.get("interfaces") or {}),
        "eth0_role": role if role in ETH0_ROLES else "lan",
        "lan_config": settings.get("lan_config") or None
    }

    result["lan"] = _lan_settings(settings.get("lan"), result)

    return result


def _lan_settings(lan, settings):
    """
    The LAN bridge settings. Off until switched on from the Network
    page; the address is prefilled from eth0's LAN settings.
    """

    lan = lan if isinstance(lan, dict) else {}

    eth0 = settings["interfaces"].get(ETH0) or {}

    source = (
        settings["lan_config"]
        or (eth0 if settings["eth0_role"] == "lan" and eth0.get("mode") == "Static" else None)
        or DEFAULT_LAN_CONFIG
    )

    ports = lan.get("ports")

    return {
        "bridge": lan.get("bridge") is True,
        "ip": lan.get("ip") or source["ip"],
        "subnet": lan.get("subnet") or source["subnet"],
        # The interfaces that join br0, or None for every LAN port
        # (Ethernet in LAN mode and every access point).
        "ports": sorted(set(ports)) if isinstance(ports, list) else None,
        # br0's own DNS servers, optional ("" = none). Not prefilled:
        # eth0's LAN DNS is often the router itself.
        "dns": str(lan.get("dns") or ""),
        "dns2": str(lan.get("dns2") or "")
    }


def get_eth0_role():

    return get_network_settings()["eth0_role"]


def get_wan_interface():
    """
    The internet uplink: eth0 in WAN mode, otherwise the modem.
    """

    return ETH0 if get_eth0_role() == "wan" else modem_interface()


def modem_interface():
    """
    The network interface of the modem the router uses (wwan0, or wwan1
    with the second modem chosen); MODEM_INTERFACE without one.
    """

    try:
        from services import modem
        name, _ = modem.wwan_interface()
    except Exception:
        name = None

    return name or MODEM_INTERFACE


def is_modem_interface(name):

    return str(name or "").startswith("wwan")


def is_wan_interface(name):

    return name == get_wan_interface()


# Interfaces that can serve the LAN: Ethernet (eth0, enx... USB
# adapters), Wi-Fi (wlan0, wlan1, ...) and bridges. The modem (wwan*),
# VPN tunnels and loopback never do.
LAN_PREFIXES = ("eth", "en", "wlan", "wl", "br")

INTERFACE_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,15}$")


def is_lan_capable(name):
    """
    Whether this kind of interface can serve a LAN at all, by name
    (it does not have to exist right now, e.g. an unplugged USB Wi-Fi
    adapter). eth0 counts even while it is the WAN.
    """

    name = str(name or "")

    # Docker's networks (Apps Addon) are bridges too: br-<id>.
    if name.startswith("br-"):
        return False

    return bool(INTERFACE_NAME_RE.fullmatch(name)) and name.startswith(LAN_PREFIXES)


def is_lan_name(name):
    """
    Whether this interface serves the LAN right now: LAN-capable and
    not the WAN.
    """

    return is_lan_capable(name) and not is_wan_interface(name)


def get_lan_interface_names():
    """
    LAN interfaces that exist now, e.g. ["eth0", "wlan0", "wlan1"].
    eth0 drops out while it is the WAN.
    """

    try:
        names = sorted(os.listdir("/sys/class/net"))
    except OSError:
        return []

    # Bridge ports are served through their bridge (br0).
    return [
        name for name in names
        if is_lan_name(name) and not get_bridge_master(name)
    ]


WIRED_PREFIXES = ("eth", "en")


def get_wired_interfaces():
    """
    Ethernet interfaces that exist now: eth0 and USB adapters.
    """

    try:
        names = sorted(os.listdir("/sys/class/net"))
    except OSError:
        return []

    return [
        name for name in names
        if is_lan_capable(name)
        and name.startswith(WIRED_PREFIXES)
        and not os.path.exists(f"/sys/class/net/{name}/wireless")
    ]


def bridges_interface(name, settings=None):
    """
    Whether this interface is (to be) a port of the LAN bridge: the
    bridge is on, the interface is chosen as a port (all are by
    default) and it is not the WAN.
    """

    settings = settings or get_network_settings()

    lan = settings["lan"]

    if not lan["bridge"]:
        return False

    if name == ETH0 and settings["eth0_role"] == "wan":
        return False

    return lan["ports"] is None or name in lan["ports"]


def get_network_baseline():
    """
    The interface config NetworkManager runs now, before the first
    change made from the dashboard.
    """

    interfaces = {}

    for iface in get_interfaces():

        if is_modem_interface(iface["name"]):
            continue

        config = {
            "interface": iface["name"],
            "mode": "Static" if iface["mode"] == "Static" else "DHCP Client"
        }

        if config["mode"] == "Static":
            config.update({
                "ip": iface["ip"],
                "subnet": iface["subnet"],
                "gateway": iface["gateway"],
                "dns": iface["dns"],
                "dns2": iface.get("dns2", "")
            })

        interfaces[iface["name"]] = config

    return {"interfaces": interfaces, "eth0_role": "lan"}


def apply_network_settings():

    settings = get_network_settings()

    bridged = settings["lan"]["bridge"]

    if bridged:

        ok, result = apply_lan_bridge(settings["lan"])

        if not ok:
            return False, f"LAN bridge: {result}"

    # Wired ports join br0 while the bridge is on and they are chosen
    # as its ports (eth0 only in LAN mode); then they have no address
    # of their own. Wi-Fi access points join through hostapd.
    in_bridge = set()

    for name in get_wired_interfaces():

        if bridges_interface(name, settings):

            in_bridge.add(name)

            ok, result = add_bridge_port(name)

        else:

            # Back to the interface's own connection.
            ok, result = remove_bridge_port(name)

        if not ok:
            return False, f"{name}: {result}"

    if not bridged:

        ok, result = remove_lan_bridge()

        if not ok:
            return False, f"LAN bridge: {result}"

    for name, config in settings["interfaces"].items():

        if name in in_bridge:
            continue

        role = settings["eth0_role"] if name == ETH0 else "lan"

        ok, result = apply_interface_config(config, dry_run=False, role=role)

        if not ok:
            return False, f"{name}: {result}"

    return True, "Network configuration applied."


# -------------------------------------------------------------------
# LAN bridge (br0)
#
# One LAN for all ports: br0 holds the router's LAN address; eth0 (in
# LAN mode) is a port through NetworkManager, Wi-Fi access points
# join through hostapd (bridge=br0). DHCP, DNS and the firewall then
# serve br0. Off by default: switching it on moves eth0's address.
# -------------------------------------------------------------------

BRIDGE = "br0"

BRIDGE_CONNECTION = "chardsoft-lan"

PORT_CONNECTION_PREFIX = "chardsoft-lan-"


def _connection_names():

    output = run(["nmcli", "-t", "-f", "NAME", "connection", "show"])

    return set((output or "").splitlines())


def _nmcli(*args):

    # Changing connections needs root (see apply_interface).
    return run_command(privileged(["nmcli", *args]))


def apply_lan_bridge(lan):
    """
    Creates or updates the br0 connection with the LAN address and
    brings it up.
    """

    ok, message = require_networkmanager()

    if not ok:
        return False, message

    address = f"{lan['ip']}/{mask_to_cidr(lan['subnet'])}"

    properties = [
        "ipv4.method", "manual",
        "ipv4.addresses", address,
        "ipv4.gateway", "",
        # Optional servers of its own ("" clears them).
        "ipv4.dns", ",".join(s for s in (lan.get("dns"), lan.get("dns2")) if s),
        "ipv4.ignore-auto-dns", "yes",
        # The LAN never carries the internet route.
        "ipv4.never-default", "yes",
        "ipv6.method", "link-local",
        "bridge.stp", "no",
        "connection.autoconnect", "yes"
    ]

    if BRIDGE_CONNECTION in _connection_names():
        ok, result = _nmcli("connection", "modify", BRIDGE_CONNECTION, *properties)
    else:
        ok, result = _nmcli(
            "connection", "add", "type", "bridge",
            "ifname", BRIDGE, "con-name", BRIDGE_CONNECTION, *properties
        )

    if not ok:
        return False, result

    return _nmcli("connection", "up", BRIDGE_CONNECTION)


def remove_lan_bridge():

    if not has_networkmanager() or BRIDGE_CONNECTION not in _connection_names():
        return True, "OK"

    return _nmcli("connection", "delete", BRIDGE_CONNECTION)


def add_bridge_port(interface):
    """
    Makes an Ethernet interface a port of br0. Activating the port
    connection takes the interface's own connection down.
    """

    name = PORT_CONNECTION_PREFIX + interface

    if name not in _connection_names():

        ok, result = _nmcli(
            "connection", "add", "type", "ethernet",
            "ifname", interface, "con-name", name,
            "master", BRIDGE, "slave-type", "bridge",
            "connection.autoconnect", "yes",
            # Preferred over the interface's own connection at boot.
            "connection.autoconnect-priority", "50"
        )

        if not ok:
            return False, result

    return _nmcli("connection", "up", name)


def remove_bridge_port(interface):
    """
    Takes an interface out of br0 and brings its own connection back.
    """

    name = PORT_CONNECTION_PREFIX + interface

    if not has_networkmanager() or name not in _connection_names():
        return True, "OK"

    ok, result = _nmcli("connection", "delete", name)

    if not ok:
        return False, result

    # NetworkManager picks the interface's own connection again.
    return _nmcli("device", "connect", interface)


def get_bridge_master(interface):
    """
    The bridge an interface is a port of (e.g. "br0"), or None.
    """

    try:
        return os.path.basename(os.readlink(f"/sys/class/net/{interface}/master"))
    except OSError:
        return None


def effective_interface(interface):
    """
    Where an interface's traffic is actually seen: a bridge port's
    traffic arrives on the bridge, so DHCP and DNS must serve that.
    """

    return get_bridge_master(interface) or interface


def get_bridge_ports(bridge=BRIDGE):

    try:
        return sorted(os.listdir(f"/sys/class/net/{bridge}/brif"))
    except OSError:
        return []


def validate_lan_bridge(data):
    """
    Returns (True, lan settings) or (False, message).
    """

    lan = dict(get_network_settings()["lan"])
    lan.update(data or {})

    if not isinstance(lan.get("bridge"), bool):
        return False, "Invalid bridge setting."

    if not _valid_ipv4(lan.get("ip")):
        return False, "Invalid IP address."

    if not _valid_ipv4(lan.get("subnet")):
        return False, "Invalid subnet mask."

    try:

        bits = "".join(bin(int(o))[2:].zfill(8) for o in lan["subnet"].split("."))

        if not re.match(r"^1*0*$", bits):
            raise ValueError

        prefix = bits.count("1")

    except ValueError:
        return False, "Invalid subnet mask."

    if not 8 <= prefix <= 30:
        return False, "Subnet mask must be between /8 and /30."

    network = ipaddress.IPv4Interface(f"{lan['ip']}/{prefix}").network

    if lan["ip"] in (str(network.network_address), str(network.broadcast_address)):
        return False, f"{lan['ip']} is the network or broadcast address of {network}."

    dns = str(lan.get("dns") or "").strip()
    dns2 = str(lan.get("dns2") or "").strip()

    if dns and not _valid_ipv4(dns):
        return False, "Invalid primary DNS."

    if dns2 and not _valid_ipv4(dns2):
        return False, "Invalid secondary DNS."

    if dns2 and not dns:
        return False, "Enter a primary DNS server before the secondary."

    if dns2 and dns2 == dns:
        return False, "The secondary DNS server is the same as the primary."

    ports = lan.get("ports")

    if ports is not None:

        if not isinstance(ports, list) or not all(
            is_lan_capable(p) and not str(p).startswith("br") for p in ports
        ):
            return False, "Invalid bridge ports."

        ports = sorted(set(ports))

        if lan["bridge"] and not ports:
            return False, "Choose at least one port for the LAN bridge."

    if lan["bridge"]:

        # A port gives up its own address. One that got it from another
        # router (DHCP) would cut every connection over it, often the
        # one used to reach this page or SSH.
        for name in (ports if ports is not None else get_wired_interfaces()):

            if get_bridge_master(name) == BRIDGE:
                continue

            address = dhcp_client_address(name)

            if address:
                return False, (
                    f"{name} gets its address {address} from another router (DHCP). "
                    f"As a bridge port it would lose it, and every connection over it "
                    f"with it. Leave {name} out of the bridge, or switch it to WAN."
                )

    return True, {
        "bridge": lan["bridge"], "ip": lan["ip"], "subnet": lan["subnet"], "ports": ports,
        "dns": dns, "dns2": dns2
    }


def dhcp_client_address(interface):
    """
    The IPv4 address an interface got by DHCP (ip shows it as
    "dynamic"), or None.
    """

    output = run(["ip", "-o", "-4", "addr", "show", "dev", interface]) or ""

    for line in output.splitlines():

        if " dynamic" in line:

            match = re.search(r"inet (\S+)", line)

            if match:
                return match.group(1).split("/")[0]

    return None


def set_lan_bridge(data):

    ok, result = validate_lan_bridge(data)

    if not ok:
        return transaction.result(False, result)

    settings = get_network_settings()
    settings["lan"] = result

    return transaction.change(
        NETWORK, settings,
        hint=f"If this page stops responding, open http://{result['ip']}/ to confirm."
    )


def _wireless_names():

    try:
        return [
            n for n in os.listdir("/sys/class/net")
            if os.path.exists(f"/sys/class/net/{n}/wireless")
        ]
    except OSError:
        return []


def get_lan_bridge_status():

    settings = get_network_settings()

    wireless = set(_wireless_names())

    return {
        "settings": settings["lan"],
        "eth0_role": settings["eth0_role"],
        "active": os.path.exists(f"/sys/class/net/{BRIDGE}"),
        "ports": get_bridge_ports(),
        # Interfaces that can be chosen as ports: Ethernet and Wi-Fi.
        "candidates": [
            {"name": name, "wireless": name in wireless}
            for name in sorted(set(get_wired_interfaces()) | wireless)
        ],
        "address": get_ip(BRIDGE),
        "eth0_address": get_ip(ETH0)
    }


def change_interface(config):
    """
    Applies one interface's settings through safe apply.
    """

    ok, message = validate_lan_config(config)

    if not ok:
        return transaction.result(False, message)

    config = {k: config[k] for k in INTERFACE_FIELDS if k in config}

    settings = get_network_settings()
    settings["interfaces"][config["interface"]] = config

    hint = None

    if config.get("mode") == "Static":
        hint = f"If this page stops responding, open http://{config['ip']}/ to confirm."

    return transaction.change(NETWORK, settings, hint=hint)


def set_eth0_role(role):
    """
    Switches eth0 between LAN port and internet uplink. WAN mode makes
    it a DHCP client with the default route; LAN mode restores its
    previous LAN settings.
    """

    if role not in ETH0_ROLES:
        return transaction.result(False, "Invalid mode.")

    settings = get_network_settings()

    if settings["eth0_role"] == role:
        return transaction.result(False, f"eth0 is already in {role.upper()} mode.")

    current = (
        settings["interfaces"].get(ETH0)
        or get_network_baseline()["interfaces"].get(ETH0)
    )

    if not current:
        return transaction.result(False, "eth0 was not found.")

    if role == "wan":

        # Kept for switching back.
        if current.get("mode") == "Static":
            settings["lan_config"] = current

        settings["interfaces"][ETH0] = {
            "interface": ETH0,
            "mode": "DHCP Client"
        }

        hint = (
            "If you are connected through eth0, reconnect over Wi-Fi "
            "to confirm."
        )

    else:

        lan = settings["lan_config"] or DEFAULT_LAN_CONFIG

        settings["interfaces"][ETH0] = dict(lan)

        hint = f"If this page stops responding, open http://{lan['ip']}/ to confirm."

    settings["eth0_role"] = role

    return transaction.change(NETWORK, settings, hint=hint)


# -------------------------------------------------------------------
# Compatibility wrapper
# -------------------------------------------------------------------

def apply_lan_config(
    config,
    dry_run=True
):

    return apply_interface_config(
        config,
        dry_run
    )


# -------------------------------------------------------------------
# Client intelligence
# -------------------------------------------------------------------

# Names dnsmasq knows for addresses without a lease name: {ip: (name, time)}.
_ptr_cache = {}

PTR_CACHE_SECONDS = 300


def local_names():
    """
    ({MAC: name}, {IP: name}) from the router's own DHCP: the names
    devices sent with their lease, and the reservations' hostnames.
    """

    from services import dhcp

    by_mac, by_ip = {}, {}

    try:
        for reservation in dhcp.get_dhcp_settings()["reservations"]:
            if reservation.get("hostname"):
                by_mac[reservation["mac"].upper()] = reservation["hostname"]
                by_ip[reservation["ip"]] = reservation["hostname"]
    except Exception:
        pass

    # A name the device sends itself comes first.
    try:
        for lease in dhcp.get_dhcp_leases():
            if lease["hostname"]:
                by_mac[lease["mac"]] = lease["hostname"]
                by_ip[lease["ip"]] = lease["hostname"]
    except Exception:
        pass

    return by_mac, by_ip


def lookup_hostname(ip, names=None, mac=""):
    """
    A device's name: its DHCP lease or reservation, else what the
    router's own dnsmasq answers for its address (static devices in
    /etc/hosts or DNS records). Not the system resolver: that asks the
    modem or ISP, which know nothing of the LAN (every device showed
    "Unknown", one slow lookup each).
    """

    by_mac, by_ip = names if names is not None else local_names()

    name = by_mac.get(str(mac).upper()) or by_ip.get(ip)

    if name:
        return name

    cached = _ptr_cache.get(ip)

    if cached and time.time() - cached[1] < PTR_CACHE_SECONDS:
        return cached[0]

    name = "Unknown"

    try:

        from services.dns import dns_query

        reverse = ipaddress.ip_address(ip).reverse_pointer
        result = dns_query(reverse, "PTR", timeout=0.3)

        for answer in result.get("answers", []):
            if answer.get("type") == "PTR" and answer.get("value"):
                name = str(answer["value"]).rstrip(".").split(".")[0] or "Unknown"
                break

    except Exception:
        pass

    _ptr_cache[ip] = (name, time.time())

    return name


def lookup_vendor(mac):

    return OUI_DB.get(
        mac.upper()[:8],
        "Unknown"
    )


# -------------------------------------------------------------------
# Clients
# -------------------------------------------------------------------

def get_clients():

    clients = []

    output = run([
        "ip",
        "neigh"
    ])

    if not output:
        return clients

    # Read once for all devices, not once per device.
    names = local_names()

    for line in output.splitlines():

        parts = line.split()

        if len(parts) < 5:
            continue

        ip = parts[0]

        try:

            socket.inet_aton(ip)

        except Exception:

            continue

        interface = parts[2]
        mac = parts[4]
        state = parts[-1]

        if state == "REACHABLE":

            status = "Online"

        elif state == "STALE":

            status = "Idle"

        else:

            status = state.title()

        alias = lookup_alias(mac)

        clients.append({

            "hostname":
                alias or lookup_hostname(ip, names, mac),

            "ip":
                ip,

            "interface":
                interface,

            "mac":
                mac,

            "state":
                status,

            "vendor":
                lookup_vendor(mac),

            "traffic":
                "--"

        })

    clients.sort(
        key=lambda c: (
            c["state"] != "Online",
            c["hostname"] == "Unknown",
            c["ip"]
        )
    )

    return clients


def get_lan_client_counts():
    """
    (connected, active) LAN devices for the dashboard. Neighbours on the
    WAN side (the upstream router, the modem) don't count, nor entries
    that never answered. Active: exchanged packets with the router in
    the last half minute or so (the kernel's REACHABLE, or being
    re-checked right now: DELAY, PROBE).
    """

    wan = get_wan_interface()

    lan = [
        c for c in get_clients()
        if c["interface"] != wan
        and not c["interface"].startswith("wwan")
        and c["state"] not in ("Failed", "Incomplete")
    ]

    active = sum(c["state"] in ("Online", "Delay", "Probe") for c in lan)

    return len(lan), active


def get_connected_clients():

    return get_lan_client_counts()[0]


# Flags of IPv6 addresses not to show as "the" address: privacy
# addresses change every few hours, deprecated ones are on their way out.
UNSTABLE_IPV6_FLAGS = {"temporary", "deprecated", "tentative", "dadfailed"}


def pick_ipv6(lines):
    """
    The address to show from `ip -o addr` lines (newest first): the first
    stable global one, else the first global one. None without any.
    """

    stable = fallback = None

    for line in lines:

        parts = line.split()

        if "inet6" not in parts:
            continue

        address = parts[parts.index("inet6") + 1].split("/")[0]

        fallback = fallback or address

        if not UNSTABLE_IPV6_FLAGS & set(parts):
            stable = address
            break

    return stable or fallback
