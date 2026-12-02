"""
VPN client profiles: connect the router (and its LAN) to a remote
WireGuard or OpenVPN server, e.g. a VPN provider.

Imported configs are sanitised: anything that could run commands
as root is removed, and NAT is added by our own hooks instead.

"full_tunnel" routes all internet traffic of the router and its LAN
through the VPN, whatever the profile itself says. It is applied when
the files are written; the stored config stays as imported.

"kill_switch" (with full_tunnel): while the profile is meant to be
connected, nothing is forwarded out of the WAN, so LAN devices lose the
internet instead of silently leaving the VPN when the tunnel drops.
"""

import os
import re
import shutil
import threading
import time

from services.config import load_running, load_system, save_system, get_boot_id

from services.network import get_wan_interface, privileged, run_command

from services import transaction

from services.vpn_common import (
    which,
    valid_name,
    write_root_file,
    remove_root_file,
    unit_active,
    systemctl,
    start_unit,
    stop_unit,
    get_lan_interfaces,
    firewall_rules_for,
    sync_firewall
)

from services.wireguard import valid_key, has_wireguard
from services.openvpn import has_openvpn, ensure_nat_script, NAT_SCRIPT

# -------------------------------------------------------------------
# Configuration
# -------------------------------------------------------------------

# vpn_profiles.json in /var/lib/chardsoft-router-os (holds keys and passwords).
PROFILES_SETTINGS = "vpn_profiles"

TYPES = ("wireguard", "openvpn")

MAX_CONFIG_SIZE = 64 * 1024

# WireGuard keys we keep, by section. Everything else is dropped,
# notably PreUp/PostUp/PreDown/PostDown (shell commands as root).
WIREGUARD_KEYS = {
    "interface": {
        k.lower(): k for k in (
            "PrivateKey", "Address", "DNS", "MTU",
            "ListenPort", "Table", "FwMark"
        )
    },
    "peer": {
        k.lower(): k for k in (
            "PublicKey", "PresharedKey", "AllowedIPs",
            "Endpoint", "PersistentKeepalive"
        )
    }
}

# OpenVPN directives that run programs, load code or write files.
# dev, dev-type and auth-user-pass are replaced by our own values.
OPENVPN_BLOCKED = {
    "up", "down", "route-up", "route-pre-down", "ipchange",
    "tls-verify", "auth-user-pass-verify", "client-connect",
    "client-disconnect", "learn-address", "plugin", "script-security",
    "config", "cd", "chroot", "writepid", "log", "log-append", "status",
    "daemon", "tmp-dir", "iproute", "askpass", "dev-node", "syslog",
    "machine-readable-output", "management", "management-client-user",
    "management-client-group", "client-crresponse", "tls-export-cert"
}

# Directives that point at files; only inline blocks are supported.
OPENVPN_FILE_DIRECTIVES = {
    "ca", "cert", "key", "tls-auth", "tls-crypt", "tls-crypt-v2",
    "pkcs12", "secret", "extra-certs", "dh", "crl-verify",
    "http-proxy-user-pass"
}

CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


# -------------------------------------------------------------------
# Storage
# -------------------------------------------------------------------

def load_profiles():

    return load_running(PROFILES_SETTINGS, {"profiles": []}).get("profiles", [])


def save_profiles(profiles):
    """
    Applies the profile list through safe apply. Profiles cannot cut
    off the router's LAN, so no confirmation is needed.
    """

    return transaction.change(
        PROFILES_SETTINGS,
        {"profiles": profiles},
        confirm=False
    )


# The profile the user connected (cleared on disconnect), with the boot
# it belongs to: after a reboot only the autostart profile counts.
ENGAGED = "vpn_client_engaged"

KILL_CHAIN = "CHARDSOFT-KILLSWITCH"


def find_profile(profiles, profile_id):

    return next((p for p in profiles if p["id"] == profile_id), None)


def interface_name(profile):

    prefix = "wgc" if profile["type"] == "wireguard" else "ovpnc"

    return f"{prefix}{profile['id']}"


def unit_name(profile):

    if profile["type"] == "wireguard":
        return f"wg-quick@{interface_name(profile)}"

    return f"openvpn-client@{interface_name(profile)}"


def config_path(profile):

    if profile["type"] == "wireguard":
        return f"/etc/wireguard/{interface_name(profile)}.conf"

    return f"/etc/openvpn/client/{interface_name(profile)}.conf"


def auth_path(profile):

    return f"/etc/openvpn/client/{interface_name(profile)}.auth"


# -------------------------------------------------------------------
# WireGuard import
# -------------------------------------------------------------------

def sanitize_wireguard(text):
    """
    Returns (True, sections, dropped) or (False, message, None).
    sections: [{"type": "interface"|"peer", "items": [(key, value)]}]
    """

    sections = []
    current = None
    dropped = []

    for raw in text.splitlines():

        line = raw.strip()

        if not line or line.startswith(("#", ";")):
            continue

        match = re.fullmatch(r"\[(\w+)\]", line)

        if match:

            kind = match.group(1).lower()

            if kind not in WIREGUARD_KEYS:
                return False, f"Unknown section [{match.group(1)}].", None

            current = {"type": kind, "items": []}
            sections.append(current)
            continue

        if current is None or "=" not in line:
            return False, f"Unrecognised line: {line[:40]}", None

        key, value = [x.strip() for x in line.split("=", 1)]

        canonical = WIREGUARD_KEYS[current["type"]].get(key.lower())

        if not canonical:
            dropped.append(key)
            continue

        if CONTROL_RE.search(value):
            return False, f"Invalid value for {canonical}.", None

        if canonical in ("PrivateKey", "PublicKey", "PresharedKey") \
                and not valid_key(value):
            return False, f"Invalid {canonical}.", None

        current["items"].append((canonical, value))

    interfaces = [s for s in sections if s["type"] == "interface"]
    peers = [s for s in sections if s["type"] == "peer"]

    if len(interfaces) != 1:
        return False, "Config must have exactly one [Interface] section.", None

    keys = dict(interfaces[0]["items"])

    if "PrivateKey" not in keys or "Address" not in keys:
        return False, "[Interface] needs PrivateKey and Address.", None

    if not peers:
        return False, "Config needs at least one [Peer] section.", None

    for peer in peers:

        keys = dict(peer["items"])

        if "PublicKey" not in keys or "AllowedIPs" not in keys:
            return False, "Every [Peer] needs PublicKey and AllowedIPs.", None

    if not any("Endpoint" in dict(p["items"]) for p in peers):
        return False, "No [Peer] has an Endpoint to connect to.", None

    return True, sections, dropped


def render_wireguard(sections):

    lines = [
        "# Imported by Chardsoft Router OS. Do not edit by hand.",
        ""
    ]

    # wg-quick needs resolvconf to apply DNS; without it, it fails.
    has_resolvconf = which("resolvconf") is not None

    for section in sections:

        lines.append(f"[{section['type'].capitalize()}]")

        for key, value in section["items"]:

            if key == "DNS" and not has_resolvconf:
                continue

            lines.append(f"{key} = {value}")

        if section["type"] == "interface":

            # LAN devices reach the tunnel through the router.
            nat = "iptables -t nat %s POSTROUTING -o %%i -j MASQUERADE"

            lines.append(f"PostUp = {nat % '-A'}")
            lines.append(f"PostDown = {nat % '-D'}")

        lines.append("")

    return "\n".join(lines)


# -------------------------------------------------------------------
# OpenVPN import
# -------------------------------------------------------------------

def sanitize_openvpn(text, interface, has_credentials, auth_file):
    """
    Returns (True, config, dropped) or (False, message, None).
    """

    output = []
    dropped = []

    block = None
    dev_type = "tun"
    needs_auth = False
    has_remote = False
    is_client = False

    for raw in text.splitlines():

        line = raw.strip()

        # Inline blocks (<ca> ... </ca>) are copied verbatim.
        if block:

            output.append(line)

            if line.lower() == f"</{block}>":
                block = None

            continue

        match = re.fullmatch(r"<([A-Za-z0-9-]+)>", line)

        if match:
            block = match.group(1).lower()
            output.append(line)
            continue

        if not line or line.startswith(("#", ";")):
            continue

        if CONTROL_RE.search(line):
            return False, "Profile contains invalid characters.", None

        parts = line.split()
        directive = parts[0].lower().lstrip("-")
        args = parts[1:]

        if directive == "dev" and args:
            if args[0].startswith("tap"):
                dev_type = "tap"
            continue

        if directive == "dev-type" and args:
            if args[0] in ("tun", "tap"):
                dev_type = args[0]
            continue

        if directive == "auth-user-pass":
            needs_auth = True
            continue

        if directive.startswith("management") or directive in OPENVPN_BLOCKED:
            dropped.append(directive)
            continue

        if directive in OPENVPN_FILE_DIRECTIVES and args \
                and args[0] != "[inline]" and not args[0].isdigit():
            return False, (
                f"The profile loads {directive} from a file. "
                f"Use a profile with inline certificates (<{directive}> blocks)."
            ), None

        if directive == "remote":
            has_remote = True

        if directive in ("client", "tls-client", "pull"):
            is_client = True

        output.append(line)

    if block:
        return False, f"Unclosed <{block}> block.", None

    if not is_client:
        return False, "This is not a client profile (missing 'client').", None

    if not has_remote:
        return False, "The profile has no 'remote' server.", None

    if needs_auth and not has_credentials:
        return False, "This profile needs a username and password.", None

    header = [
        "# Imported by Chardsoft Router OS. Do not edit by hand.",
        f"dev {interface}",
        f"dev-type {dev_type}"
    ]

    if has_credentials:
        header.append(f"auth-user-pass {auth_file}")

    footer = [
        "",
        "# NAT for LAN devices using the tunnel.",
        "script-security 2",
        f"up {NAT_SCRIPT}",
        f"down {NAT_SCRIPT}"
    ]

    return True, "\n".join(header + output + footer) + "\n", dropped


# -------------------------------------------------------------------
# Import / delete
# -------------------------------------------------------------------

def import_profile(data):
    """
    Returns (ok, message, profile_view).
    """

    name = str(data.get("name") or "").strip()
    kind = data.get("type")
    text = str(data.get("config") or "")
    username = str(data.get("username") or "")
    password = str(data.get("password") or "")

    if not valid_name(name):
        return False, "Name must be 1-32 letters, numbers, - or _.", None

    if kind not in TYPES:
        return False, "Type must be WireGuard or OpenVPN.", None

    if not text.strip():
        return False, "Paste or upload a config file.", None

    if len(text) > MAX_CONFIG_SIZE:
        return False, "Config file is too large.", None

    if bool(username) != bool(password):
        return False, "Enter both username and password, or neither.", None

    if "\n" in username or "\n" in password:
        return False, "Username and password must be a single line.", None

    profiles = load_profiles()

    if any(p["name"] == name for p in profiles):
        return False, f"A profile named {name} already exists.", None

    profile = {
        "id": max([p["id"] for p in profiles] + [0]) + 1,
        "name": name,
        "type": kind,
        "autostart": False,
        "full_tunnel": data.get("full_tunnel") is True,
        "kill_switch": False,
        "created": int(time.time()),
        "username": username,
        "password": password
    }

    ok, result, remarks = build_config(profile, text)

    if not ok:
        return False, result, None

    profile["config"] = result

    profiles.append(profile)

    outcome = save_profiles(profiles)

    if not outcome["success"]:
        return False, outcome["message"], None

    return True, "Profile imported." + remarks, profile_view(profile)


def build_config(profile, text):
    """
    Sanitises a pasted config for this profile (type, id, credentials).
    Returns (True, config, remarks) or (False, message, None); remarks
    name what was removed for safety (" Removed for safety: ...").
    """

    notes = []

    if profile["type"] == "wireguard":

        ok, result, dropped = sanitize_wireguard(text)

        if not ok:
            return False, result, None

        config = render_wireguard(result)

        if "DNS" in [k for sec in result for k, _ in sec["items"]] \
                and "DNS =" not in config:
            notes.append(
                "DNS was skipped because resolvconf is not available."
            )

    else:

        ok, config, dropped = sanitize_openvpn(
            text,
            interface_name(profile),
            bool(profile.get("username")),
            auth_path(profile)
        )

        if not ok:
            return False, config, None

    remarks = ""

    if dropped:
        remarks += (
            " Removed for safety: "
            + ", ".join(sorted(set(dropped))) + "."
        )

    if notes:
        remarks += " " + " ".join(notes)

    return True, config, remarks


# -------------------------------------------------------------------
# Editing
# -------------------------------------------------------------------

def editable_config(profile):
    """
    The stored config without the lines the router adds itself (the
    header, the interface name, the credentials file and the NAT hooks),
    so it can be edited and checked again like a pasted one.
    """

    ours = {"# Imported by Chardsoft Router OS. Do not edit by hand."}

    if profile["type"] == "wireguard":

        nat = "iptables -t nat %s POSTROUTING -o %%i -j MASQUERADE"
        ours |= {f"PostUp = {nat % '-A'}", f"PostDown = {nat % '-D'}"}

    else:

        ours |= {
            f"dev {interface_name(profile)}",
            "dev-type tun",
            "# NAT for LAN devices using the tunnel.",
            "script-security 2",
            f"up {NAT_SCRIPT}",
            f"down {NAT_SCRIPT}"
        }

    lines = []

    for line in profile["config"].splitlines():

        if line.strip() in ours:
            continue

        # The credentials come from the username and password fields.
        if profile["type"] == "openvpn" and line.strip() == f"auth-user-pass {auth_path(profile)}":
            lines.append("auth-user-pass")
            continue

        lines.append(line)

    # No blank lines left over at the start or the end.
    return "\n".join(lines).strip("\n") + "\n"


def get_profile_for_edit(profile_id):
    """Returns (ok, message, data) with the config to edit."""

    profile = find_profile(load_profiles(), profile_id)

    if not profile:
        return False, "Profile not found.", None

    return True, "OK", {
        "id": profile["id"],
        "name": profile["name"],
        "type": profile["type"],
        "config": editable_config(profile),
        "username": profile.get("username", ""),
        "has_password": bool(profile.get("password"))
    }


def update_profile(profile_id, data):
    """
    Changes a profile's name, config and credentials. An empty password
    keeps the saved one. A connected profile reconnects.
    Returns (ok, message, profile_view).
    """

    profiles = load_profiles()
    profile = find_profile(profiles, profile_id)

    if not profile:
        return False, "Profile not found.", None

    name = str(data.get("name") or "").strip()
    text = str(data.get("config") or "")
    username = str(data.get("username") or "") if profile["type"] == "openvpn" else ""
    password = str(data.get("password") or "") if profile["type"] == "openvpn" else ""

    if not valid_name(name):
        return False, "Name must be 1-32 letters, numbers, - or _.", None

    if any(p["name"] == name and p["id"] != profile_id for p in profiles):
        return False, f"A profile named {name} already exists.", None

    if not text.strip():
        return False, "The config is empty.", None

    if len(text) > MAX_CONFIG_SIZE:
        return False, "Config file is too large.", None

    if "\n" in username or "\n" in password:
        return False, "Username and password must be a single line.", None

    if username and not password:
        password = profile.get("password", "")

    if bool(username) != bool(password):
        return False, "Enter both username and password, or neither.", None

    changed = dict(profile, name=name, username=username, password=password)

    ok, result, remarks = build_config(changed, text)

    if not ok:
        return False, result, None

    changed["config"] = result

    if changed == profile:
        return True, "Nothing changed.", profile_view(profile)

    connected = unit_active(unit_name(profile))

    outcome = save_profiles([changed if p["id"] == profile_id else p for p in profiles])

    if not outcome["success"]:
        return False, outcome["message"], None

    # Without credentials the old file is not needed any more.
    if profile["type"] == "openvpn" and profile.get("username") and not username:
        remove_root_file(auth_path(profile))

    message = f"{name} saved."

    if connected:

        ok, result = start_unit(unit_name(changed), enable=changed["autostart"])

        if not ok:
            clear_stale_dns()
            return False, f"Saved, but reconnecting failed: {result}", profile_view(changed)

        message += " Reconnected."

    return True, message + remarks, profile_view(changed)


# -------------------------------------------------------------------
# All traffic through the VPN
# -------------------------------------------------------------------

def _wireguard_sections(config):
    """
    [(type, [line indexes])] of a rendered WireGuard config.
    """

    sections = []

    for index, line in enumerate(config.splitlines()):

        match = re.fullmatch(r"\[(\w+)\]", line.strip())

        if match:
            sections.append((match.group(1).lower(), [index]))
        elif sections:
            sections[-1][1].append(index)

    return sections


def _key_value(line):

    key, _, value = line.partition("=")

    return key.strip(), value.strip()


def wireguard_full_tunnel(config):
    """
    AllowedIPs of the peer(s) with an Endpoint become 0.0.0.0/0 (and
    ::/0 when the tunnel has an IPv6 address), so wg-quick routes all
    traffic through it.
    """

    lines = config.splitlines()
    sections = _wireguard_sections(config)

    ipv6 = any(
        key == "Address" and ":" in value
        for kind, indexes in sections if kind == "interface"
        for key, value in (_key_value(lines[i]) for i in indexes)
    )

    everything = "0.0.0.0/0, ::/0" if ipv6 else "0.0.0.0/0"

    for kind, indexes in sections:

        keys = [_key_value(lines[i])[0] for i in indexes]

        if kind != "peer" or "Endpoint" not in keys:
            continue

        for i in indexes:
            if _key_value(lines[i])[0] == "AllowedIPs":
                lines[i] = f"AllowedIPs = {everything}"

    return "\n".join(lines) + "\n"


def routes_all_by_profile(profile):
    """
    Whether the imported profile itself already sends all traffic
    through the tunnel (an OpenVPN server may also push this).
    """

    config = profile["config"]

    if profile["type"] == "wireguard":
        return bool(re.search(r"^AllowedIPs\s*=.*\b0\.0\.0\.0/0", config, re.MULTILINE))

    return bool(re.search(r"^redirect-gateway\b", config, re.MULTILINE))


def effective_config(profile):

    config = profile["config"]

    if not profile.get("full_tunnel"):
        return config

    if profile["type"] == "wireguard":
        return wireguard_full_tunnel(config)

    return config.rstrip("\n") + (
        "\n\n# All traffic through the VPN (Chardsoft Router OS).\n"
        "redirect-gateway def1\n"
    )


def write_profile_files(profile):

    ok, result = write_root_file(config_path(profile), effective_config(profile))

    if not ok:
        return False, result

    if profile["type"] == "openvpn":

        ok, result = ensure_nat_script()

        if not ok:
            return False, result

        if profile.get("username"):

            ok, result = write_root_file(
                auth_path(profile),
                f"{profile['username']}\n{profile['password']}\n"
            )

            if not ok:
                return False, result

    return True, "OK"


def delete_profile(profile_id):

    profiles = load_profiles()
    profile = find_profile(profiles, profile_id)

    if not profile:
        return False, "Profile not found."

    outcome = save_profiles([p for p in profiles if p["id"] != profile_id])

    if not outcome["success"]:
        return False, outcome["message"]

    stop_unit(unit_name(profile))
    sync_firewall(firewall_owner(profile), [])

    remove_root_file(config_path(profile))

    if profile["type"] == "openvpn":
        remove_root_file(auth_path(profile))

    clear_stale_dns()

    return True, "Profile deleted."


# -------------------------------------------------------------------
# Apply
# -------------------------------------------------------------------

def firewall_owner(profile):

    return f"vpn-profile-{profile['id']}"


def profile_firewall_rules(profile):

    return firewall_rules_for(f"VPN client {profile['name']}", [
        ["route", "allow", "in", "on", lan,
         "out", "on", interface_name(profile)]
        for lan in get_lan_interfaces()
    ])


def apply_profiles():
    """
    Writes every running profile to disk, its firewall rules to ufw,
    and enables only the autostart profile at boot.
    """

    warnings = []

    for profile in load_profiles():

        ok, result = write_profile_files(profile)

        if not ok:
            return False, f"Could not write profile {profile['name']}: {result}"

        warning = sync_firewall(
            firewall_owner(profile),
            profile_firewall_rules(profile)
        )

        if warning:
            warnings.append(warning)

        if tool_missing(profile):
            continue

        ok, result = systemctl(
            "enable" if profile["autostart"] else "disable",
            unit_name(profile)
        )

        if not ok:
            return False, result

    ok, result = apply_kill_switch()

    if not ok:
        return False, result

    return True, warnings[0] if warnings else "VPN profiles applied."


# -------------------------------------------------------------------
# DNS left behind by a tunnel
# -------------------------------------------------------------------

# wg-quick hands a profile's DNS to resolvconf as the only servers
# ("-x") and takes it back on a clean stop. When bringing the tunnel up
# fails half way, its cleanup removes the interface but not the DNS:
# the router then asks a server only reachable through a tunnel that is
# gone, and has no name resolution at all (no updates). Entries of our
# tunnels (wgcN) whose interface does not exist are removed here.

TUNNEL_DNS_RE = re.compile(r"^# resolv\.conf from ((?:tun\.)?wgc\d{1,4})$", re.M)

DNS_WATCH_SECONDS = 15

_dns_watching = False


def stale_tunnel_dns(listing, interface_exists=None):
    """The resolvconf entries (from `resolvconf -l`) of tunnels that are gone."""

    exists = interface_exists or (lambda name: os.path.exists(f"/sys/class/net/{name}"))

    return [
        entry for entry in TUNNEL_DNS_RE.findall(listing or "")
        if not exists(entry.removeprefix("tun."))
    ]


def clear_stale_dns():
    """Removes leftover tunnel DNS. Returns the entries removed."""

    if not which("resolvconf"):
        return []

    ok, listing = run_command(privileged(["resolvconf", "-l"]))

    if not ok:
        return []

    removed = []

    for entry in stale_tunnel_dns(listing):

        ok, _ = run_command(privileged(["resolvconf", "-d", entry, "-f"]))

        if ok:
            removed.append(entry)

    if removed:
        from services.logs import log_event
        log_event("vpn", f"Removed the DNS servers of a VPN tunnel that is no longer up ({', '.join(removed)}): the router's own DNS works again.", "warning")

    return removed


def watch_dns():

    global _dns_watching

    if _dns_watching:
        return

    _dns_watching = True

    def loop():

        while True:

            try:
                clear_stale_dns()
            except Exception as e:
                print(f"[vpn] tunnel DNS: {e}")

            time.sleep(DNS_WATCH_SECONDS)

    threading.Thread(target=loop, daemon=True, name="vpn-tunnel-dns").start()


# -------------------------------------------------------------------
# Kill switch
# -------------------------------------------------------------------

def set_engaged(profile_id):

    save_system(ENGAGED, {"profile": profile_id, "boot_id": get_boot_id()})


def engaged_profile(profiles=None):
    """The profile meant to be connected right now, or None."""

    profiles = load_profiles() if profiles is None else profiles
    marker = load_system(ENGAGED, {}) or {}

    if marker.get("boot_id") == get_boot_id():
        return find_profile(profiles, marker.get("profile"))

    # Fresh boot: the autostart profile connects by itself.
    return next((p for p in profiles if p["autostart"]), None)


def kill_switch_profile(profiles=None):
    """The engaged profile when its kill switch applies, else None."""

    profile = engaged_profile(profiles)

    if profile and profile.get("full_tunnel") and profile.get("kill_switch"):
        return profile

    return None


def apply_kill_switch(profiles=None):
    """
    The kill switch for the engaged profile, and the LAN's routing: a
    full tunnel takes the LAN's traffic from the WAN table (see
    services/wan_routing.py), so both follow every engage/disengage.
    """

    result = _apply_kill_switch(profiles)

    try:
        from services import wan_routing
        wan_routing.sync()
    except Exception as e:
        print(f"[vpn] LAN routing: {e}")

    return result


def _apply_kill_switch(profiles=None):
    """
    Rebuilds the kill switch chain: forwarded traffic out of the WAN (and
    any modem) is rejected while it applies. With the tunnel up, LAN
    traffic leaves through the tunnel and never matches.
    """

    profile = kill_switch_profile(profiles)
    tools = [t for t in (shutil.which("iptables"), shutil.which("ip6tables")) if t]

    # IPv6 is never sent into the tunnel (its NAT is IPv4 only), so
    # with any full-tunnel profile the LAN's IPv6 must not leave
    # through the WAN either: it would go around the VPN. Rejected
    # quickly, devices fall back to IPv4.
    engaged = engaged_profile(profiles)
    guard6 = engaged if engaged and engaged.get("full_tunnel") else None

    if not tools:
        return (False, "iptables is not available.") if profile else (True, "OK")

    # The CLAT (IPv4 over an IPv6-only WAN) is a way out too.
    outs = sorted({get_wan_interface(), "wwan+", "clat"} - {None, ""})

    for tool in tools:

        def ipt(*args):
            return run_command(privileged([tool, *args]))

        ipt("-N", KILL_CHAIN)

        ok, result = ipt("-F", KILL_CHAIN)

        if not ok:
            return False, f"Could not reset the kill switch: {result}"

        if profile or (guard6 and tool.endswith("ip6tables")):
            for out in outs:
                ok, result = ipt("-A", KILL_CHAIN, "-o", out, "-j", "REJECT")
                if not ok:
                    return False, f"Could not turn on the kill switch: {result}"

        exists, _ = ipt("-C", "FORWARD", "-j", KILL_CHAIN)

        if not exists:

            ok, result = ipt("-I", "FORWARD", "1", "-j", KILL_CHAIN)

            if not ok:
                return False, f"Could not activate the kill switch: {result}"

    return True, f"Kill switch on for {profile['name']}." if profile else "OK"


def set_kill_switch(profile_id, enabled):

    profiles = load_profiles()
    profile = find_profile(profiles, profile_id)

    if not profile:
        return False, "Profile not found."

    if enabled and not profile.get("full_tunnel"):
        return False, "Turn on All traffic first: the kill switch only works with it."

    profile["kill_switch"] = enabled

    outcome = save_profiles(profiles)

    if not outcome["success"]:
        return False, outcome["message"]

    return True, (
        f"Kill switch on: while {profile['name']} is connected, the internet "
        f"stops when the tunnel drops instead of bypassing the VPN."
        if enabled else "Kill switch off."
    )


# -------------------------------------------------------------------
# Connect / disconnect
# -------------------------------------------------------------------

def tool_missing(profile):

    if profile["type"] == "wireguard" and not has_wireguard():
        return "WireGuard is not available."

    if profile["type"] == "openvpn" and not has_openvpn():
        return "OpenVPN is not available."

    return None


def connect_profile(profile_id):

    profiles = load_profiles()
    profile = find_profile(profiles, profile_id)

    if not profile:
        return False, "Profile not found."

    missing = tool_missing(profile)

    if missing:
        return False, missing

    # Two tunnels fighting over the default route breaks both.
    for other in profiles:

        if other["id"] != profile_id and unit_active(unit_name(other)):
            systemctl("stop", unit_name(other))

    ok, result = write_profile_files(profile)

    if not ok:
        return False, f"Could not write the profile: {result}"

    warning = sync_firewall(
        firewall_owner(profile),
        profile_firewall_rules(profile)
    )

    # Before the tunnel starts: no gap in which traffic takes the WAN.
    set_engaged(profile_id)
    apply_kill_switch(profiles)

    ok, result = start_unit(unit_name(profile), enable=profile["autostart"])

    if not ok:
        # A tunnel that failed half way may leave its DNS behind.
        clear_stale_dns()
        return False, f"Could not connect: {result}"

    return True, warning or f"Connected to {profile['name']}."


def disconnect_profile(profile_id):

    profile = find_profile(load_profiles(), profile_id)

    if not profile:
        return False, "Profile not found."

    ok, result = systemctl("stop", unit_name(profile))

    clear_stale_dns()

    if not ok:
        return False, result

    set_engaged(None)
    apply_kill_switch()

    return True, f"Disconnected from {profile['name']}."


def set_full_tunnel(profile_id, enabled):
    """
    Routes all internet traffic through this profile (or back to the
    profile's own routing). A connected profile reconnects.
    """

    profiles = load_profiles()
    profile = find_profile(profiles, profile_id)

    if not profile:
        return False, "Profile not found."

    profile["full_tunnel"] = enabled

    # The kill switch only makes sense with all traffic in the tunnel.
    if not enabled:
        profile["kill_switch"] = False

    outcome = save_profiles(profiles)

    if not outcome["success"]:
        return False, outcome["message"]

    message = (
        f"All traffic now goes through {profile['name']}."
        if enabled else f"{profile['name']} uses its own routing."
    )

    if unit_active(unit_name(profile)):

        ok, result = start_unit(unit_name(profile), enable=profile["autostart"])

        if not ok:
            clear_stale_dns()
            return False, f"Saved, but reconnecting failed: {result}"

        message += " Reconnected."

    return True, message


def set_autostart(profile_id, enabled):
    """
    Only one profile may connect at boot.
    """

    profiles = load_profiles()
    profile = find_profile(profiles, profile_id)

    if not profile:
        return False, "Profile not found."

    for other in profiles:
        other["autostart"] = enabled and other["id"] == profile_id

    outcome = save_profiles(profiles)

    if not outcome["success"]:
        return False, outcome["message"]

    return True, (
        f"{profile['name']} connects at boot."
        if enabled else "Autostart turned off."
    )


# -------------------------------------------------------------------
# Status
# -------------------------------------------------------------------

def profile_view(profile):

    return {
        "id": profile["id"],
        "name": profile["name"],
        "type": profile["type"],
        "autostart": profile["autostart"],
        "full_tunnel": profile.get("full_tunnel") is True,
        "kill_switch": profile.get("kill_switch") is True,
        "routes_all_by_profile": routes_all_by_profile(profile),
        "created": profile.get("created"),
        "interface": interface_name(profile),
        "has_credentials": bool(profile.get("username"))
    }


def get_profiles_status():

    views = []

    profiles = load_profiles()
    blocking = kill_switch_profile(profiles)

    for profile in profiles:

        view = profile_view(profile)
        view["connected"] = unit_active(unit_name(profile))

        # Engaged, but the tunnel is down: LAN devices have no internet.
        view["kill_switch_blocking"] = bool(
            blocking and blocking["id"] == profile["id"] and not view["connected"]
        )

        views.append(view)

    return views
