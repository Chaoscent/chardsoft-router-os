# Setup

From a blank SD card to a working router.

## What you need

| | |
|---|---|
| Board | Raspberry Pi 5 (1 GB is enough for Core; 4 GB or more for apps) |
| Storage | microSD card or NVMe SSD, 16 GB or more |
| Modem (optional) | Quectel RM520N-GL on the Waveshare PCIe TO 4G/5G M.2 USB3.2 HAT+ (tested). Other modems that ModemManager supports usually work. |
| SIM card | With mobile data. IPv6-only plans work (see the [FAQ](faq.md#my-plan-is-ipv6-only-do-ipv4-sites-work)). |
| Power | The official 27 W USB-C supply. A 5G modem draws a lot; weak supplies cause modem dropouts. |
| Wi-Fi 6E (optional) | A USB adapter whose driver can run a 6 GHz access point. The Pi's built-in Wi-Fi does 2.4 and 5 GHz. |

Without a modem, the router can use Ethernet (`eth0`) as its internet connection instead.

## 1. Install Raspberry Pi OS

1. Flash **Raspberry Pi OS Lite (64-bit)** with Raspberry Pi Imager.
2. In the Imager's settings: set a user name and password, and turn on SSH.
   Skip the Wi-Fi settings; the router's Wi-Fi is set up later.
3. Boot the Pi with an Ethernet cable to your current network and find its address
   (your current router's device list, or `ping raspberrypi.local`).
4. Connect: `ssh <user>@<address>`.

## 2. Install Chardsoft Router OS

Logged in as your normal user:

```bash
curl -fsSL https://chardsoft.com/router-os/core | sudo bash
```

The installer:

- installs the packages (dnsmasq, hostapd, ModemManager, ufw, WireGuard, OpenVPN, Caddy, ...),
- asks for your **Wi-Fi country** (a list of codes is shown; there is no default, because it decides which channels and power are legal),
- switches a Quectel modem from MBIM to QMI mode (in MBIM mode Linux loses all received mobile data),
- starts the dashboard as a service,
- ends with the **setup Wi-Fi's name, password and QR code**.

Options: `--country DE` (no question), `--yes` (no questions; needs `--country` unless the system has one), `--dir PATH` (install folder, default `/opt/chardsoft-router-os`).
`CHARDSOFT_MODEM_MODE=keep` leaves the modem's USB mode alone.

Running the same command again later updates an existing install and keeps all settings.

## 3. First setup

While the router has no admin account, it opens a **setup Wi-Fi**:

- Name `Chardsoft-Setup-XXXX`, WPA2, 2.4 GHz, with a random password.
- Scan the QR code from the installer with your phone, or type the password.
- The setup page opens by itself (captive portal). If not, open `http://10.42.0.1`.

Lost the QR code? Show it again on the Pi:

```bash
/opt/chardsoft-router-os/.venv/bin/python /opt/chardsoft-router-os/backend/setup_wifi.py
```

No Wi-Fi radio? Open `http://chardsoft-router.local/setup` (or `http://<address>/setup`) from a computer on the Ethernet port.

The setup has four steps:

1. **Account.** Username (letters, digits, `.`, `_`, `-`) and a password of at least 8 characters. There is no default login.
2. **Wi-Fi.** Your network's name and password, and the country. Optional: skip it and set up Wi-Fi later on the WiFi page.
   The new network replaces the setup Wi-Fi on the same radio and subnet (the router is `10.42.0.1`, devices get `10.42.0.100`–`200`).
3. **Internet.** Checks the modem or Ethernet uplink and says what is missing (no SIM, SIM PIN, mobile data off). It never blocks the setup; fix it later on the Modem or Network page.
4. **Finish.** Your phone drops off the setup Wi-Fi. Join your new network and open the dashboard.

## 4. Sign in

Open **`https://chardsoft-router.local`** (or `https://10.42.0.1` on the Wi-Fi).

The browser warns about the certificate the first time: the router makes its own, because no public authority can issue one for a local name. To get rid of the warning for good, install the router's certificate on your devices: **System → HTTPS certificate → Download certificate**, then trust it (on iOS: Settings → General → About → Certificate Trust Settings).

Sign-in rules:

- 5 wrong passwords lock that address for 1 minute, doubling with every further lockout, up to 15 minutes.
- You are signed out after 5 minutes without activity and after 1 hour at the latest (System → Sessions changes both).
- Turn on **two-step login** under System → Two-step login (any authenticator app; keep the recovery codes).

## 5. Mobile data

On the **Modem** page:

1. If the SIM asks for a PIN, enter it. Tick "Unlock at every start" so the router unlocks it after reboots. Three wrong PINs block the SIM; the router never retries a PIN by itself.
2. **Mobile data**: switch it on. Leave the APN empty: the router tries the carrier database, then the APN the network suggests. Enter one only if your carrier gives you one.
3. Optional: **Data limit** with the day your billing period starts. Choose when to warn, and whether to only warn or stop the internet for your devices at the limit.

The dashboard's **Internet** widget checks the connection step by step and offers the fix for the first problem it finds.

## 6. Next steps

- **WiFi**: a second radio (a USB adapter) for 5 or 6 GHz, a guest network, a QR code to join.
- **Firewall**: on by default. Nothing comes in from the internet; the LAN works.
- **System → Backup & restore**: download a backup (with a password, it is encrypted).
- **System → Updates**: Stable (`release/core`) or Development (`dev/core`).

See the [user guide](guide.md) for every page.

## Updating

**System → Updates → Check for updates**, then **Update now** (your password is asked again).
Before every update the settings are backed up to `/var/backups/chardsoft-router-os`; if the new version does not start, the router goes back to the previous one by itself.

From the command line, the install command does the same.

## Uninstalling

```bash
sudo /opt/chardsoft-router-os/uninstall.sh            # asks first
sudo /opt/chardsoft-router-os/uninstall.sh --dry-run  # only shows what it would do
```

Removes everything Chardsoft Router OS set up (Wi-Fi, DHCP, DNS, VPNs, firewall rules, NAT, the LAN bridge, Caddy routes, the Apps Addon and its apps) and the packages it installed. eth0's settings, the hostname, the Wi-Fi country and the system journal stay, so SSH over Ethernet keeps working.
