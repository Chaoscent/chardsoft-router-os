# User guide

What each page of the dashboard does. For installing and the first setup, see [Setup](setup.md).

## How changes are applied (Safe Apply)

A bad setting never locks you out for good:

1. A change is applied and **checked**: the service has to start, stay up and (for DNS) answer.
2. If that fails, the previous settings come back at once and the page says why.
3. Changes that can cut you off (Network, Firewall, WiFi, DHCP, DNS, VPN servers, blocking a device) show a banner with a countdown: **Keep changes** or **Revert**. If you can no longer reach the dashboard, nobody confirms, and the router reverts by itself after **120 seconds**.

Only confirmed settings survive a reboot.

## Dashboard

Status at a glance: internet connection, CPU, RAM, temperature, clients, traffic graphs and mobile data used this billing period (and by which device).

- **Internet** widget: checks the uplink step by step (modem, SIM, data limit, IPv4/IPv6, DNS) and offers a one-click fix for the first problem.
- **Edit dashboard**: drag widgets by their handle, drag the right edge to resize, hide widgets, add traffic graphs per interface. RAM can show as % or as used of total.
- The **bell** in the header lists warnings and notable events: a new device, a modem restart, a new billing period.

## Modem

Carrier, network type and band, signal (RSRP, RSRQ, SINR), SIM state.

- **Mobile data**: on/off, APN (empty = automatic), roaming.
- **SIM PIN**: unlock, turn the PIN on or off, change it, unblock with the PUK. Every code is sent once per click, never retried.
- **Data limit**: allowance per billing period, warning level, optionally stop the internet for devices at the limit. Correct the count to match the carrier's.
- **GNSS**: position, satellites and the mobile cell from the modem's receiver; a map (built in, no internet needed) with an optional detailed map of one country and an optional track. The router can set its clock from GNSS when there is no internet time.
- With more than one modem: choose the **modem in use**.

## Network

- **Internet**: the WAN interface, gateway, DNS.
- **eth0 role**: LAN (default) or WAN, for an Ethernet uplink instead of the modem.
- **Interfaces**: DHCP client or static address per interface, with a primary and secondary DNS server.
- **LAN bridge (br0)**: puts the chosen Ethernet and Wi-Fi ports in one network (own address and DNS servers). Off by default.

Interface changes are staged first; **Apply** sends them through Safe Apply.

## WiFi

One network per radio (the built-in Wi-Fi, USB adapters), each with its own name, band, channel and subnet.

- **Band / channel / width**: only what the radio supports is offered (no 6 GHz on the Pi's built-in Wi-Fi).
- **Security**: WPA2, WPA2/WPA3, WPA3 or open. 6 GHz needs WPA3.
- **Guest network**: a second network on the same radio (if the radio can run two). Guests get the internet only: no access to the router's pages, your devices or each other.
- **Show QR code**: join by scanning.
- **USB adapters** can be plugged in and out while the router runs; a network saved for an adapter starts when it is plugged in.

## DHCP

One address range per interface, the lease time, gateway and DNS handed out. **Static leases** always give a device the same address. **Active leases** lists who has which address.

## DNS

- **Upstream**: the modem's/ISP's servers (default), a preset (Cloudflare, Quad9 with malware blocking, Google, AdGuard with ad blocking) or your own.
- **Local records**: names for addresses on your network (`nas.lan` → `192.168.1.20`).
- **Blocked domains**: answered with nothing, for every device.
- **DNS lookup**: test a name through the router.

## Routes

The routing tables and rules in plain words, and **static routes** of your own (to another network behind a device on your LAN). Use **Test** to see which way an address goes.

## Clients

Every device on your networks: name, IP, MAC, vendor, interface, data this period. Search, filter (online, offline, guests, limited, blocked or paused, a speed group) and sort.

Click a device for its sidebar:

- **Name**, **static lease** (fixed IP), **block**, **ping**, **Wake-on-LAN**.
- **Internet**: pause it (30 minutes up to "until I resume") and weekly **offline times**, e.g. school nights 21:00–07:00. A paused device still reaches the router.
- **Speed limit**: a group, its own limit, or no limit.
- **Website log**: see below.

**Speed limit groups** (Clients page): every device is in **Default** unless set otherwise. Add groups (e.g. "Kids", "Streaming") with their own download and upload limits; the limit applies to each device on its own, it is not shared. Guest Wi-Fi devices can get a group automatically. Traffic to the router and between your own devices is never limited.

## Website log

Records which domains chosen devices look up (domains only, no full addresses or content). **Off by default.**

Logging what people do online is regulated (in the EU: GDPR and national telecom law). The router only logs a device or group after you confirm one of these:

- **Family**: your own devices or your children's.
- **Informed**: the users were told and agreed.
- **Business**: employees were informed in writing (Art. 13 GDPR).

Built in: guest Wi-Fi is never logged; entries are deleted after 1–30 days (7 by default) or kept only as daily counts; reading the log needs your password again (unlocked for 10 minutes); unlocking, exports and deletions are logged. Devices with their own encrypted DNS or a VPN are not seen.

This is not legal advice: check what applies where you live.

## Firewall

- **Firewall** on/off, **essential rules** (SSH, the dashboard, DHCP and DNS for the LAN, internet sharing), **default policies** for incoming, outgoing and routed traffic, and your own **rules**.
- **Routing & NAT**: sharing the internet with the LAN, IPv6 for the LAN (off by default), IPv4 over IPv6-only plans (CLAT, automatic).

## VPN

- **WireGuard server** and **OpenVPN server**: reach your home network from outside. Add a device (peer/client) and download its config. Remote access needs a public address; most mobile plans have none (see the [FAQ](faq.md#can-i-reach-the-router-from-the-internet)).
- **VPN client**: import a WireGuard (`.conf`) or OpenVPN (`.ovpn`) profile from your provider. **Route all internet traffic** sends every device through it; the **kill switch** stops the internet if the tunnel drops. **Edit** changes an imported profile (password asked again).

## Logs

Router events (changes, warnings, sign-ins) and the system's service logs, filtered by source, level and text. The **website log** has its own tab.

## System

Hostname, password, two-step login, signed-in devices, session timeouts, SSH access and keys, the HTTPS certificate, updates (Stable or Development channel), backup & restore, web shell, reboot and shut down, factory reset, uninstall.

**Factory reset** (password needed): erases all settings and reboots into the setup Wi-Fi. eth0's own connection stays, so SSH keeps working.

## Tools

Ping, traceroute, name lookup, port check and "which way" (which route an address takes), each with a plain verdict. **Speed test from a device**: the router runs an iperf3 server for one test. **Packet capture**: record traffic into a `.pcap` file for Wireshark (password needed).

## Shell

A terminal on the router in the browser. Off by default (System → Web shell); only from the LAN, only over HTTPS, password for every session, desktop only.

## Apps

Optional: the **Apps Addon** installs Docker and an app catalog (Nextcloud, Uptime Kuma, Jellyfin, Vaultwarden, ...). Each app gets its own name, e.g. `https://nextcloud.chardsoft-router.local`, with no ports to remember. **Update addon** fetches a newer App Manager and catalog. **Add your own app** runs any image or compose file.
