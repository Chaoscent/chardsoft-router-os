# FAQ and troubleshooting

## General

### Is Chardsoft Router OS an operating system?

No. It installs on top of Raspberry Pi OS (Debian) and turns it into a router. Linux does the work underneath (NetworkManager, ModemManager, hostapd, dnsmasq, ufw); Chardsoft Router OS sets these up and manages them from one dashboard. Uninstall it, and the Linux system stays.

### Which hardware is supported?

Tested: Raspberry Pi 5, the Waveshare PCIe TO 4G/5G M.2 USB3.2 HAT+ and the Quectel RM520N-GL. Other modems that ModemManager supports usually work; the Modem page shows what it finds. A Raspberry Pi 4 should work, but is not tested.

### Do I need a modem?

No. Switch eth0 to **WAN** (Network page) and the router uses an Ethernet connection to the internet instead.

### Does it cost anything?

No. It is open source under the Apache License 2.0.

### Does the router send data anywhere?

No telemetry. To work, the router pings Cloudflare's 1.1.1.1 every 30 seconds (the internet check) and asks the DNS servers you chose. Everything else only happens when you start it: checking for updates, the Apps Addon, a detailed GNSS map download.

## Access

### I forgot my dashboard password.

Set a new one on the router (SSH or a keyboard); your settings stay:

```bash
sudo -u "$(stat -c %U /var/lib/chardsoft-router-os)" /opt/chardsoft-router-os/.venv/bin/python /opt/chardsoft-router-os/backend/reset_password.py
```

It asks for the new password twice (at least 8 characters) and signs out every device. With more than one account, add the username at the end. Two-step login stays on; see the next question to turn it off.

### I lost my phone and the recovery codes for two-step login.

Turn two-step login off on the router (your password stays):

```bash
sudo -u "$(stat -c %U /var/lib/chardsoft-router-os)" /opt/chardsoft-router-os/.venv/bin/python /opt/chardsoft-router-os/backend/reset_2fa.py
```

### The browser warns about the certificate.

The router makes its own certificate, because no public authority issues certificates for local names. Install the router's certificate on your devices once (**System → HTTPS certificate → Download certificate**) and the warning is gone, also for the apps.

### `chardsoft-router.local` does not open.

Use the router's address instead: `https://10.42.0.1` on the Wi-Fi set up during setup, or the address shown for your network on the Network page. Some devices only resolve `.local` names over mDNS or only over DNS; the router answers both, but a device using its own DNS (a VPN, "private DNS" on Android) does not ask the router.

### "Too many failed attempts."

5 wrong passwords lock your address for 1 minute, longer with every further lockout (up to 15 minutes). Wait, then try again.

### I changed a setting and lost the connection.

Wait 2 minutes. Changes that can cut you off must be confirmed with **Keep changes**; without that, the router goes back to the previous settings by itself after 120 seconds. A reboot also brings back the last confirmed settings.

## Internet and mobile data

### Devices are connected, but nothing loads.

Open the dashboard: the **Internet** widget checks the connection step by step and names the first problem (no SIM, SIM PIN, mobile data off, data limit reached, DNS) with its fix.

Also check the device's sidebar on the **Clients** page: it may be paused, in its offline time, or blocked.

### Mobile data is connected, but receives nothing.

Usually the modem's USB mode: in MBIM mode Linux drops every received packet. The Modem page then shows **Mobile data receives nothing** with a button to switch to QMI. The installer does this for Quectel modems. If the link stalls anyway, the router restarts the modem by itself (at most every 5 minutes) and says so under the bell.

### My plan is IPv6-only. Do IPv4 sites work?

Yes. The router notices that the mobile network gives it no IPv4 address and translates for your devices (CLAT/464XLAT), automatically. Firewall → Routing & NAT shows its state.

### The data counter differs from my carrier's.

Carriers count slightly differently. Correct the count on the Modem page (Data limit) to match the carrier's app.

### Can I reach the router from the internet?

Only with a public IP address, and most mobile plans give you none (carrier-grade NAT). The WireGuard and OpenVPN servers then only work from inside your network or with a plan that has a public address. With the firewall on (the default), the dashboard is not reachable from the internet side; the web shell never is.

### The router has no DNS after using a VPN.

When a WireGuard tunnel fails halfway, it can leave its DNS server behind. The router removes such entries by itself within 15 seconds. To fix it by hand: `sudo resolvconf -d wgc1 -f` (the tunnel's name, `wgc1`, `wgc2`, ...).

## Wi-Fi

### Why only one network per radio?

A radio sends on one channel at a time. For 2.4 and 5 GHz at once, add a USB Wi-Fi adapter. Each radio can also carry a guest network if its driver supports two access points.

### Why is 6 GHz missing?

The Raspberry Pi's built-in Wi-Fi has no 6 GHz radio. Use a USB adapter whose driver can run a 6 GHz access point; the WiFi page only offers what the radio supports.

### Can guests see my devices?

No. Guest networks only reach the internet: not the dashboard, not your devices, not each other.

## Features

### Is a speed limit shared by a group?

No. Each device in a group gets the group's limit on its own. Traffic to the router and between your own devices is never limited.

### Is the website log legal?

It depends on where you live and whom you log. The router helps: it is off by default, needs a confirmed reason per device or group (your family, informed users, informed employees), never logs guests, deletes old entries automatically and logs every access. It records domains only. This is not legal advice.

### How do I update?

**System → Updates.** Stable follows the releases (`release/core`), Development the newest code (`dev/core`). Settings are backed up before every update, and a failed update rolls back by itself. Stable never installs an older version than the one running.

### Where are backups?

Download one under **System → Backup & restore** (encrypt it: it contains passwords and VPN keys). The router also keeps a settings backup from before every update in `/var/backups/chardsoft-router-os`.

### Where are the logs on the Pi?

The **Logs** page shows them. Over SSH: `journalctl -u chardsoft-router-os` for the dashboard, `journalctl -u dnsmasq`, `-u chardsoft-hostapd@wlan0` (one per radio) or `-u ModemManager` for the services.

### How do I remove it?

`sudo /opt/chardsoft-router-os/uninstall.sh`. See [Setup → Uninstalling](setup.md#uninstalling).
