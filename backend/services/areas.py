"""
Every settings area that goes through safe apply (transaction.py).

The order is the order areas are applied at boot: the network first,
then the firewall, then the services that depend on both.
"""

from dataclasses import dataclass
from typing import Callable, Optional, Tuple

from services import (
    modem,
    network,
    firewall,
    routing,
    routes,
    clients,
    rate_limit,
    weblog,
    internet_time,
    gnss,
    dhcp,
    dns,
    wifi,
    wireguard,
    openvpn,
    vpn_profiles
)


@dataclass
class Area:

    name: str
    label: str

    # Applies the running config to the system: () -> (ok, message).
    # None for settings only the app itself reads.
    apply: Optional[Callable] = None

    # Checks the system after applying: () -> (ok, message).
    verify: Optional[Callable] = None

    # What runs now, recorded before the first change: () -> data.
    baseline: Optional[Callable] = None

    # Changes that can cut the user off wait for confirmation.
    confirm: bool = False

    # Holds passwords or keys (files get mode 600).
    secret: bool = False

    # Applied at boot from /etc/chardsoft-router-os even before the first
    # change, once the installer has written its defaults there.
    boot_defaults: bool = False

    # Areas that read this one's settings (e.g. which interface is the
    # WAN) and are re-applied whenever it changes or is reverted.
    dependents: Tuple[str, ...] = ()


AREAS = {area.name: area for area in (

    # eth0's LAN/WAN mode decides the WAN, and the LAN bridge where
    # the LAN is served, for everything below.
    Area(
        "network", "Network",
        apply=network.apply_network_settings,
        baseline=network.get_network_baseline,
        confirm=True,
        dependents=(
            "wifi", "firewall", "routing", "static_routes", "dhcp", "dns",
            "wireguard", "openvpn", "vpn_profiles"
        )
    ),

    # Mobile data: the modem's NetworkManager connection (APN, PIN).
    # Not confirmed: it can cut the internet, not the dashboard.
    Area(
        "modem", "Mobile data",
        apply=modem.apply_modem_settings,
        baseline=lambda: dict(modem.DEFAULT_SETTINGS),
        secret=True
    ),

    # Ships on (see firewall.DEFAULT_SETTINGS): applied at boot from
    # the installed defaults before the first change.
    Area(
        "firewall", "Firewall",
        apply=firewall.apply_firewall,
        verify=firewall.verify_firewall,
        baseline=firewall.get_firewall_settings,
        confirm=True,
        boot_defaults=True
    ),

    # Not confirmed: turning NAT off cuts the internet, not the
    # dashboard. Before the first change it runs on the defaults.
    Area(
        "routing", "Routing & NAT",
        apply=routing.apply_routing,
        verify=routing.verify_routing,
        baseline=routing.get_routing_baseline,
        boot_defaults=True,
        # IPv6 on or off changes the router advertisements.
        dependents=("dhcp",)
    ),

    # Your own routes (Routes page). A wrong one can cut the browser
    # off, so it waits for confirmation. Routes that cannot be added yet
    # wait without failing the change (see routes.sync).
    Area(
        "static_routes", "Static routes",
        apply=routes.sync,
        baseline=lambda: {"routes": []},
        confirm=True
    ),

    # Blocking your own device locks you out: confirm like the firewall.
    Area(
        "blocked_devices", "Blocked devices",
        apply=clients.apply_blocked,
        verify=clients.verify_blocked,
        baseline=lambda: {"devices": []},
        confirm=True
    ),

    # Pauses and offline times only stop a device's forwarded traffic,
    # never the dashboard: no confirmation. The watcher follows the clock.
    Area(
        "internet_time", "Internet time",
        apply=internet_time.apply,
        baseline=lambda: {"devices": []}
    ),

    # Speed limits only slow a device's internet, never the dashboard:
    # no confirmation. The watcher adds devices as they turn up.
    Area(
        "rate_limits", "Speed limits",
        apply=rate_limit.apply,
        verify=rate_limit.verify,
        baseline=lambda: {"default": {"down": 0, "up": 0}, "guest": None, "devices": []}
    ),

    # Which devices' lookups are kept: dnsmasq logs queries only while
    # any are, so DNS is written again with every change.
    Area(
        "web_log", "Website log",
        apply=weblog.apply,
        baseline=lambda: {"devices": [], "groups": [], "retention_days": 7, "mode": "detailed"},
        dependents=("dns",)
    ),

    # The DNS config answers the local domain set here, so DNS is
    # written again when DHCP changes.
    Area(
        "dhcp", "DHCP",
        apply=dhcp.apply_dhcp_settings,
        verify=dhcp.verify_dhcp_settings,
        baseline=dhcp.get_dhcp_settings,
        confirm=True,
        dependents=("dns",)
    ),

    # Applied after DHCP: both restart the same dnsmasq.
    # No baseline: before the first change dnsmasq runs on its own
    # defaults, and reverting there removes our DNS file.
    Area(
        "dns", "DNS",
        apply=dns.apply_dns_settings,
        verify=dns.verify_dns_settings,
        confirm=True
    ),

    Area(
        "wifi", "WiFi",
        apply=wifi.apply_wifi_settings,
        verify=wifi.verify_wifi_settings,
        baseline=wifi.get_wifi_settings,
        confirm=True,
        secret=True
    ),

    Area(
        "wireguard", "WireGuard server",
        apply=wireguard.apply_server,
        verify=wireguard.verify_server,
        baseline=wireguard.load_wireguard,
        confirm=True,
        secret=True
    ),

    Area(
        "openvpn", "OpenVPN server",
        apply=openvpn.apply_server,
        verify=openvpn.verify_server,
        baseline=openvpn.load_openvpn,
        confirm=True,
        secret=True
    ),

    Area(
        "vpn_profiles", "VPN client profiles",
        apply=vpn_profiles.apply_profiles,
        baseline=lambda: {"profiles": vpn_profiles.load_profiles()},
        secret=True
    ),

    # The modem's satellite receiver; after "modem" so the modem is set up.
    Area(
        "gnss", "GNSS",
        apply=gnss.apply,
        baseline=lambda: dict(gnss.DEFAULT_SETTINGS)
    ),

    # Read only by the app: verified by validation, committed at once.
    Area("device_aliases", "Device names"),
    Area("dashboard", "Dashboard"),
    # The data limit is enforced by data_usage's own watcher.
    Area("data_usage", "Data limit"),
    # Where the detailed map is downloaded from (services/maps.py).
    Area("maps", "Map source"),
    Area("security", "Session timeouts"),
    Area("shell", "Web shell"),
    Area("users", "Login", secret=True)

)}
