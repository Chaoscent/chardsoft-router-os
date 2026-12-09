# Chardsoft Router OS

> **Development in Progress**

> **Disclaimer:** This project relies heavily on AI-assisted development (Vibecoding). Every feature is tested on real hardware before it's considered done.

Networking-first router software for the Raspberry Pi 5.

Despite the name, Chardsoft Router OS is not an operating system of its own: it is installed on top of an existing Linux system (Raspberry Pi OS / Debian) and turns it into a router. Linux keeps doing the work underneath (the kernel, NetworkManager, ModemManager, hostapd, dnsmasq); Chardsoft Router OS sets them up and manages them from one web dashboard. You can remove it again, and the Linux system stays.

Built specifically for the Raspberry Pi 5, the Waveshare PCIe TO 4G/5G M.2 USB3.2 HAT+, and the Quectel RM520N-GL.

Chardsoft Router OS combines a UniFi-inspired interface with MikroTik-style navigation while keeping networking as the primary focus.

**License:** open source under the [Apache License 2.0](LICENSE) (see [License](#license)).

**Documentation:** [Setup](docs/setup.md) · [User guide](docs/guide.md) · [FAQ and troubleshooting](docs/faq.md)

---

## Why?

Chardsoft Router OS exists because of **Chardsoft Router**.

My TP-Link M850 got hot enough to warp my SIM card. Instead of accepting that I'd have to replace the SIM every few months,
or buying another 5G router with Wi-Fi 6E, hoping it wouldn't melt my SIM too,
I decided to build my own router.

The software became its own project along the way.

---

## Supported Hardware

Officially tested hardware for **Core v1**:

* Raspberry Pi 5
* Waveshare PCIe TO 4G/5G M.2 USB3.2 HAT+
* Quectel RM520N-GL

Only hardware that can be tested is officially supported.

**Recommended OS:** Raspberry Pi OS Lite (64-bit). This is what the test system runs. The desktop version isn't needed: everything is managed from the web dashboard.

**Wi-Fi 6E (6 GHz)** needs an extra adapter whose driver can run a 6 GHz access point. The Raspberry Pi 5's built-in Wi-Fi has no 6 GHz radio; the WiFi page detects this and only offers the bands the radio supports.

**One network per radio.** Every Wi-Fi radio (the built-in one, USB adapters) runs its own access point with its own name, band and subnet. A radio sends on one band at a time, so 2.4 and 5 GHz at once need two radios. USB adapters can be plugged in and out while the router runs: a new one is announced in the notifications and listed on the Wi-Fi page, and a network saved for an adapter starts by itself when it is plugged in (and stops when it is pulled out). Each network remembers its adapter, so when another adapter takes its name (wlan1, wlan2 follow the plug order) the network stays off until it is saved for that one.

---

## Editions

### Core

Networking-first installation.

**Included**

* Dashboard (internet check with one-click fixes, mobile data used this month and by which device, RAM in % or as used of total), arranged on the page itself: drag widgets to move them and their edge to resize them
* Modem (ModemManager: mobile data, APN, SIM PIN, data limit per billing period, GNSS position, map and clock)
* Network (LAN bridge with selectable ports; primary and secondary DNS per interface and for the bridge)
* WiFi (hostapd, 2.4 / 5 / 6 GHz, one network per radio, guest network with internet only, QR code to join)
* DHCP (dnsmasq, one range per interface)
* DNS (dnsmasq)
* Routes (routing tables and rules in plain words, your own static routes)
* Clients (search, filter and sort; names from DHCP and the router's own DNS; block, pause the internet, weekly offline times such as a bedtime, speed limits by group: Default, your own groups, one for guests, or per device; an opt-in website log per device or group, never for guests, with retention limits)
* Firewall (ufw)
* VPN (WireGuard and OpenVPN, servers and clients; imported client profiles can be edited)
* Logs (and a notification bell for warnings and notable events; the website log, behind a password)
* System
* Tools (ping, traceroute, name lookup, port check, "which way" and iperf3 speed tests from the router, explained; the router can be the iperf3 server for one test from a phone or laptop)
* Shell (web terminal; off by default, password per session, desktop only)
* Safe Apply (bad settings never brick the router)
* Setup Wizard (first-time setup at `/setup`)
* Caddy (dashboard on ports 80 and 443, HTTPS with the router's own certificate authority)
* MikroTik-style SPA navigation

Install on Raspberry Pi OS Lite (64-bit), logged in as your normal user:
```bash
curl -fsSL https://raw.githubusercontent.com/chaoscent/chardsoft-router-os/release/core/install.sh | sudo bash
```

The installer sets up the packages, the app, the default settings and the service, asks for your Wi-Fi country, and finishes with a QR code for the setup Wi-Fi. Scan it with your phone and the setup page opens. Running it again updates an existing install; your settings are kept. The country has no default: the installer lists every country with its code and you type yours. A Quectel modem in MBIM mode is switched to QMI mode (in MBIM mode Linux drops all received mobile data); set `CHARDSOFT_MODEM_MODE=keep` to leave it, and switch back with `sudo /opt/chardsoft-router-os/deploy/modem-usb-mode.sh mbim`. Options: `--country US`, `--dir PATH`, `--yes` (needs `--country` unless the system already has one).

Short form: `curl -fsSL https://chardsoft.com/router-os/core | sudo bash`.

To remove Chardsoft Router OS and everything it set up:

```bash
sudo /opt/chardsoft-router-os/uninstall.sh            # asks for confirmation
sudo /opt/chardsoft-router-os/uninstall.sh --dry-run  # only shows what it would do
```

Forgot the dashboard password? Set a new one on the router (settings stay, every device is signed out):

```bash
sudo -u "$(stat -c %U /var/lib/chardsoft-router-os)" /opt/chardsoft-router-os/.venv/bin/python /opt/chardsoft-router-os/backend/reset_password.py
```

Lost your phone and the recovery codes for two-step login? On the router, turn it off (the password stays):

```bash
sudo -u "$(stat -c %U /var/lib/chardsoft-router-os)" /opt/chardsoft-router-os/.venv/bin/python /opt/chardsoft-router-os/backend/reset_2fa.py
```

The uninstaller removes the Apps Addon with all apps (and Docker, if the addon installed it), switches off and deletes everything Chardsoft Router OS set up (Wi-Fi, DHCP, DNS, VPNs, firewall rules, NAT, LAN bridge, Caddy routes, mDNS names), purges the packages the installer installed, and deletes all its files. It keeps eth0's address settings (so SSH over eth0 stays), the hostname, the Wi-Fi country and the system journal. A dropped SSH connection doesn't stop it halfway (log: `/tmp/chardsoft-router-os-uninstall.log`). Options: `--yes`, `--keep-packages`, `--all-packages` (for installs made before the installer recorded its packages).

---

### Hardware Edition

**Core + Chardsoft Router hardware features.**

Compatible only with the Chardsoft Router hardware.

Adds:

* OLED integration
* Hardware switch integration
* RGB control
* GPS features
* Hardware-specific dashboard widgets
* GPIO services

Planned Install Command (not recommended if you´re not using Chardsoft Router Hardware):

```bash
curl -fsSL chardsoft.com/router-os/hardware-edition | sudo bash
```

---

## Apps Addon

Neither **Core** nor **Hardware Edition** ships with the Apps Addon.

The sidebar always contains an **Apps** page.

Before installation, it offers a one-click installer for the addon (`deploy/install-apps.sh`, which downloads the addon from this repository's `release/apps` branch and runs its installer). Once installed, the same page can remove it again (`deploy/remove-apps.sh`): all apps go, and optionally their data and Docker.

After installation, it becomes the App Store: install, open, start/stop, update, view logs and remove apps, with the install output shown live. "Update addon" runs the addon installer again for a newer App Manager and catalog; installed apps keep running.

The Apps Addon installs:

* Docker Engine
* Docker Compose
* App Manager (`chardsoft-apps`; only installs apps from its catalog)

Chardsoft Router OS does the integration when an app is installed:

* **Name:** `<app>.chardsoft-router.local`, e.g. `nextcloud.chardsoft-router.local` (the router itself: `chardsoft-router.local`)
* **Local DNS:** dnsmasq answers the name with the router's address (`/etc/dnsmasq.d/chardsoft-router-apps.conf`)
* **Caddy:** routes the name to the app over HTTP and HTTPS (`/etc/caddy/chardsoft-apps/<app>.caddy`)
* **HTTPS:** certificates for the app names from the router's local certificate authority

Apps publish their ports on 127.0.0.1 only: Caddy is the only way in.

Core networking functionality never depends on Docker or installed applications.

Apps in the catalog:

* Nextcloud
* Uptime Kuma
* Jellyfin
* Vaultwarden

Planned: Immich. Pi-hole and AdGuard need port 53, which the router's DNS uses.

---

## Networking Philosophy

The router owns ports **80** and **443**.

Applications never need to expose user-facing ports directly.

Example:

```text
nextcloud.chardsoft-router.local
        │
      Caddy
        │
127.0.0.1:9104
        │
Nextcloud container (80)
```

The router answers these names in two ways, because devices look up `.local` names differently:

* **DNS** (dnsmasq, `/etc/dnsmasq.d/chardsoft-router-apps.conf`): Windows, Android and everything else that asks the router's DNS.
* **mDNS** (Avahi, `chardsoft-router-mdns.service` running `deploy/mdns-publish.sh`): Apple devices and Linux with nss-mdns, which ask only over mDNS.

`chardsoft-router.local` (the dashboard) works without the Apps Addon too.

The user never has to remember `:9000`.

---

## Safe Apply

A bad setting must never brick the router.

Every change made in the dashboard goes through the same steps:

1. The new settings become the **running config**.
2. They are applied and **verified**: the service has to start, stay up, and (for DNS) actually answer.
3. Only verified settings are saved as the **persistent config**, which is what the router boots with.

If applying or verifying fails, the previous settings are restored immediately.

Changes that can cut you off (Network, Firewall, WiFi, DHCP, DNS, VPN servers, blocking a device) wait for confirmation. A banner on every page shows a countdown with **Keep changes** and **Revert**. If you can't reach the page any more, nobody confirms and the router reverts by itself after 120 seconds.

A reboot always comes back to the last verified config, because the running config is rebuilt from the persistent config at boot.

### Configuration Layout

Everything Chardsoft Router OS writes to these folders is JSON.

```text
/etc/chardsoft-router-os/        Defaults. Shipped with the OS, never written by the app.
                             Includes a firewall that is on: nothing comes in
                             from the internet, the LAN keeps working.
/var/lib/chardsoft-router-os/    Persistent config: only applied and verified settings.
  └── system/                Records of what is actually on the system
                             (firewall rules, OpenVPN certificate backup, event log).
/tmp/chardsoft-router-os/        Running config. Rebuilt from /var/lib at every boot.
```

Deleting a file in `/var/lib/chardsoft-router-os/` restores that area's defaults.

Services still read their own config files (`/etc/hostapd/chardsoft-<radio>.conf`, `/etc/dnsmasq.d/`, `/etc/wireguard/`, `/etc/openvpn/`). Those are generated from the JSON settings and re-applied at boot. Each Wi-Fi radio's access point is its own service, `chardsoft-hostapd@wlan0`, `chardsoft-hostapd@wlan1`, ...; the mobile data connection is the NetworkManager connection `chardsoft-modem`.

---

## Development

```bash
git clone https://github.com/chaoscent/chardsoft-router-os
cd chardsoft-router-os

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python backend/app.py
```

The dashboard runs on port `5000` (on the router, Caddy serves it on ports 80 and 443; see below). There is no default login: on first start every page leads to `/setup`, where you create the admin account.

While the router is not set up, the app also starts a setup Wi-Fi (WPA2, 10.42.0.1/24) with a captive portal. Show its name, password and QR code with `python backend/setup_wifi.py`. Set `CHARDSOFT_SETUP_WIFI=0` to keep it off during development.

Write the default settings to `/etc/chardsoft-router-os` (the installer will do this later):

```bash
sudo .venv/bin/python backend/install_defaults.py
```

For development and tests, the three config folders can be moved with `CHARDSOFT_DEFAULTS_DIR`, `CHARDSOFT_STATE_DIR` and `CHARDSOFT_RUNTIME_DIR`.

### Run as a service (starts at boot)

On the router, install the systemd service instead of starting `python backend/app.py` by hand. It runs the app with gunicorn (no debug mode) as your user, after NetworkManager is up, and restarts it if it crashes:

```bash
sudo deploy/install-service.sh            # install or update, then start
sudo deploy/install-service.sh --remove   # stop and remove (settings are kept)

journalctl -u chardsoft-router-os -f          # logs
sudo systemctl restart chardsoft-router-os    # after pulling new code
```

With the service, a reboot (including the one after a factory reset) brings the router back on its saved settings, or into the setup Wi-Fi when it is not set up.

### Caddy (ports 80 and 443)

When Caddy is installed (`sudo apt install caddy`; the installer does this), `install-service.sh` makes `deploy/Caddyfile` the system's `/etc/caddy/Caddyfile` (an existing one is kept as `Caddyfile.before-chardsoft` and put back by `--remove`). The app then only listens on `127.0.0.1:5000`, and Caddy serves the dashboard:

- `http://<router>/`: redirected to HTTPS once the router is set up. Before that it stays plain HTTP: the setup Wi-Fi's captive portal and the connectivity checks of phones need it. Apps always redirect to HTTPS.
- `https://<router>/`: HTTPS with a certificate from Caddy's own local certificate authority, made on the first visit for the address or name in the browser. Caddy asks the app first (`/caddy/tls-allowed`), which only allows the router's LAN addresses, its hostname, `<hostname>.local` and `<hostname>.<LAN domain>`. Browsers warn once per device, since they don't know this authority.

Install the authority's certificate on a device once (System page, "HTTPS Certificate", or `http://<router>/router-ca.crt`) and browsers trust the dashboard and every app without warnings. Over HTTPS the session cookie is marked Secure. No HSTS: with a router's own authority it would make the warning impossible to click through. The firewall keeps ports 80 and 443 closed on the internet side. The Caddyfile turns Caddy's admin API off, so apply changes with `sudo systemctl restart caddy` (not `reload`).

Without Caddy the service falls back to port 5000 on every address, as in development.

### System Requirements

The installer will set all of these up. For development, install them by hand:

```bash
sudo apt install dnsmasq hostapd modemmanager mobile-broadband-provider-info ufw iptables wireguard-tools openvpn easy-rsa openresolv iw rfkill qrencode caddy avahi-daemon avahi-utils
```

The app runs as a normal user and uses `sudo -n` for system changes, so that user needs passwordless sudo for:
`systemctl`, `journalctl`, `nmcli`, `mmcli`, `hostnamectl`, `sysctl`, `ip`, `ufw`, `iptables`, `ip6tables`, `iw`, `rfkill`, `wg`, `openvpn`, `easyrsa`, `install`, `mkdir`, `cp`, `rm`, `cat`, `test`, `find`.

A ready-made sudoers file will ship with the installer.

---

## Roadmap

✅ done (tested on real hardware) · 🧪 implemented, waiting for hardware testing · ⬜ planned

### Core v1

| | Feature |
|---|---|
| ✅ | Flask foundation |
| ✅ | Dashboard UI |
| ✅ | Dashboard widgets (traffic graphs per interface, editor for order, width and visibility) |
| ✅ | Live System API |
| ✅ | SPA routing (`#/dashboard`) |
| ✅ | Network page |
| ✅ | Modem page (`mmcli`), any modem ModemManager supports; with several, a chooser |
| ✅ | Mobile data (NetworkManager connection: APN with fallbacks, roaming, SIM PIN (unlock, on/off, change, PUK), Quectel QMI mode) |
| ✅ | System (reboot, shut down with password, factory reset) |
| ✅ | Safe Apply (verify, confirm or auto-revert, recover at boot) |
| ✅ | Config layout (`/etc` defaults, `/var/lib` persistent, `/tmp` running) |
| ✅ | WiFi page (hostapd, WPA2/WPA3, 2.4/5/6 GHz, channel width up to 160 MHz, connected clients) |
| ✅ | DHCP page (dnsmasq, one range per interface, follows the Wi-Fi, static leases, active leases) |
| ✅ | DNS page (dnsmasq, upstream providers, local records, blocklist, lookup) |
| ✅ | Clients page (reserve DHCP IP, block device, ping, Wake-on-LAN, search, filter, sort, names from the router's DNS) |
| ✅ | Speed limits (groups, guest group, per device) |
| ✅ | Website log (opt-in per device or group with a legal basis, never guests, retention 1-30 days, password to view) |
| ✅ | Firewall page (ufw, default policies, rules) |
| ✅ | Routing & NAT (IP forwarding, masquerading to the WAN, MSS clamping) |
| ✅ | IPv6 for the LAN (own prefix per LAN, router advertisements, NAT66; off by default) |
| ✅ | IPv4 over IPv6-only mobile plans (CLAT/464XLAT with tayga; automatic) |
| ✅ | eth0 LAN/WAN switch (Ethernet uplink instead of the modem) |
| ✅ | LAN bridge (br0: chosen Ethernet and Wi-Fi ports in one network, own DNS servers) |
| ✅ | Secondary DNS server per interface |
| ✅ | VPN page: WireGuard server |
| ✅ | VPN page: OpenVPN server with its own certificate authority |
| ✅ | VPN page: WireGuard and OpenVPN client profiles (all traffic, kill switch, edit after import, DNS left by a failed tunnel removed) |
| ✅ | Logs (router events and service logs) |
| ✅ | Web shell (xterm.js; off by default, password per session, LAN only) |
| ✅ | Start the app at boot (systemd service) |
| ✅ | Installer (root-owned code, one sudo rule for the root helper) |
| ✅ | Root helper (every system command checked before it runs as root) |
| ✅ | Encrypted backups (optional password, AES-256-GCM) |
| ✅ | Updates from the System page (backup first, automatic rollback) |
| ✅ | Setup Wizard (`/setup`: admin account, Wi-Fi, internet check; only until an account exists) |
| ✅ | Caddy (ports 80 and 443, HTTPS from a local certificate authority) |
| ✅ | Apps page: one-click Apps Addon install and update, app catalog (install, open, start/stop, update, logs, remove) |

### Apps Addon (released with v2)

* [x] Container Runtime installer (Apps Addon: Docker Engine + Compose)
* [x] App Manager
* [x] Caddy automation (and local DNS names)
* [x] First installable apps (Nextcloud, Uptime Kuma, Jellyfin, Vaultwarden)
* [ ] Test on the Pi 5 with real Docker

### Hardware Edition

* [ ] OLED integration
* [ ] Hardware buttons
* [ ] RGB control
* [ ] GPS
* [ ] Hardware widgets

---

## Design Principles

These are considered non-negotiable for Chardsoft Router OS.

* UniFi-inspired visual language (not a clone)
* MikroTik-style SPA navigation (`/#page`) with no full-page reloads
* Vanilla JavaScript frontend
* Flask backend
* Caddy as the reverse proxy
* No Docker dependency in Core
* Hardware Edition builds on Core, but hardware-exclusive features are never installable from Core
* A bad setting never bricks the router: changes are verified before they are saved

---

## License

Chardsoft Router OS is **open source** under the [Apache License 2.0](LICENSE): anyone may use, change and share it, at home or commercially, as long as the license and the [NOTICE](NOTICE) file (Copyright Chaoscent) stay with every copy and changed files say that they were changed.

| Part | License |
|---|---|
| Software and documentation (this repository, the Apps Addon) | [Apache License 2.0](LICENSE) |
| xterm.js (`frontend/static/vendor/xterm`) | MIT, its own license files |
| IBM Plex fonts (`frontend/static/chardsoft/fonts`) | SIL Open Font License 1.1 |
| Lucide icons (`frontend/static/chardsoft/icons`) | ISC |
| Names "Chardsoft", "Chardsoft Router OS", "Chardsoft Router" and the logos | Not licensed (Apache 2.0, section 6) |
| Chardsoft Router hardware (PCB, case) | Not public |

Contributions come under the same license, see [CONTRIBUTING.md](CONTRIBUTING.md).

---

## Status

**Version 1.0.0**, the first full release, in heavy daily use: the test router (Raspberry Pi 5, 5G) is its owner's day-to-day internet connection, moving about 300 GB per week. The installer installs the branch `release/core`; `dev/core` is development. The version is in the `VERSION` file; the dashboard shows it at the bottom of the sidebar, with the git commit on installs from a clone. Versions follow [semantic versioning](https://semver.org).

If something is broken, open an issue.

If something looks vibecoded, it probably is.

**Judge the router by the packets it routes, not by the prompts that helped build it.**
