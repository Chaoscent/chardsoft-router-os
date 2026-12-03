"""
Website log: which domains chosen devices look up (Logs page).

Privacy by design, because logging other people's browsing is regulated
(GDPR in businesses, the secrecy of telecommunications for anyone who
offers internet access to others, personality rights at home):

- Off by default. Only devices and speed-limit groups the admin turns on
  are recorded, each with the legal basis the admin confirmed and when.
- Guest Wi-Fi devices are never recorded, whatever is turned on.
- Domains only (from DNS), never URLs or content. Reverse lookups, local
  names and the router's own lookups are skipped.
- Kept 1-30 days (7 by default), then deleted. "Daily" keeps only a
  count per domain and day, no times.
- Reading needs the password again (unlocked for 10 minutes); unlocking,
  exports and deletions are written to the router's event log.
- Stays on the router (STATE_DIR/web_log.db; a factory reset deletes it).

How: while anything is turned on, dnsmasq logs queries (log-queries)
into a file in /run instead of the journal (log-facility, see
services/dns.py), so lookups of devices that are not logged are never
stored. Every few seconds the file is taken over by the root helper
("dns-query-log take": rename, dnsmasq reopens, read, delete). Query
lines of logged devices are stored; every other line (DHCP, dnsmasq's
own messages) goes back to the journal under dnsmasq's own name, so the
Logs page still shows it.

Devices that use their own encrypted DNS (DNS over HTTPS, Android's
Private DNS, iCloud Private Relay) or a VPN do not ask the router and
are not seen.

Settings (area "web_log"):

    devices:        [{mac, name, basis, since}]
    groups:         [{id, basis, since}]        speed-limit groups
    retention_days: 1-30
    mode:           "detailed" | "daily"

basis: "family" (own minor children), "informed" (the users know and
agree), "business" (employees informed under Art. 13 GDPR).
"""

import datetime
import re
import sqlite3
import syslog
import threading
import time

from services import transaction
from services.config import load_settings, STATE_DIR
from services.logs import log_event
from services.network import run_command, privileged

SETTINGS = "web_log"

DB_PATH = STATE_DIR / "web_log.db"

# Where dnsmasq writes while the log is on (dnsmasq's own folder).
QUERY_LOG = "/run/dnsmasq/chardsoft-dns.log"

BASES = {
    "family": "My own minor children use it, age-appropriately informed",
    "informed": "The people using it know about the log and agree",
    "business": "Employees were informed in writing (Art. 13 GDPR) and the works council agreed, if any"
}

MODES = ("detailed", "daily")

MAX_RETENTION = 30
DEFAULT_RETENTION = 7

MAX_ENTRIES = 256

# Lookups of the same domain by the same device within this many
# seconds are one entry (browsers ask several times per page).
MERGE_SECONDS = 60

UNLOCK_SECONDS = 600

READ_SECONDS = 3

QUERY_RE = re.compile(r"query\[(A|AAAA|HTTPS|SVCB)\] (\S+) from (\S+)$")
LINE_RE = re.compile(r"^(?:\w{3}\s+\d+ [\d:]+ )?(dnsmasq(?:-dhcp|-tftp)?)\[\d+\]: (.*)$")

EMPTY = {"devices": [], "groups": [], "retention_days": DEFAULT_RETENTION, "mode": "detailed"}

_lock = threading.Lock()
_db_lock = threading.Lock()

# (mac, domain) -> (row id, last time), for merging.
_recent = {}

_watching = False

# Whether the last look found the log on: after turning it off, the
# file is emptied once more (queries dropped, the rest forwarded).
_was_active = False


def normalize_mac(mac):

    from services.clients import normalize_mac as normal

    return normal(mac)


# ------------------------------------------------------------------
# Settings
# ------------------------------------------------------------------

def validate_settings(data):
    """(True, clean settings) or (False, message)."""

    if not isinstance(data, dict):
        return False, "Invalid settings."

    retention = data.get("retention_days", DEFAULT_RETENTION)

    if not isinstance(retention, int) or isinstance(retention, bool) or not 1 <= retention <= MAX_RETENTION:
        return False, f"Retention must be 1 to {MAX_RETENTION} days."

    mode = data.get("mode", "detailed")

    if mode not in MODES:
        return False, "Invalid mode."

    devices, groups, seen = [], [], set()

    for entry in data.get("devices") or []:

        if not isinstance(entry, dict):
            return False, "Invalid device."

        mac = normalize_mac(entry.get("mac"))

        if not mac or mac in seen:
            return False, "Invalid or duplicate MAC address."

        if entry.get("basis") not in BASES:
            return False, "Confirm the legal basis for every logged device."

        name = str(entry.get("name") or "").strip()

        if len(name) > 64 or any(ord(c) < 0x20 for c in name):
            return False, "Invalid device name."

        since = entry.get("since", 0)

        if not isinstance(since, int) or isinstance(since, bool) or since < 0:
            return False, "Invalid date."

        seen.add(mac)
        devices.append({"mac": mac, "name": name, "basis": entry["basis"], "since": since})

    for entry in data.get("groups") or []:

        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) \
                or not re.fullmatch(r"default|g[0-9]{1,4}", entry["id"]):
            return False, "Invalid group."

        if entry.get("basis") not in BASES:
            return False, "Confirm the legal basis for every logged group."

        if any(g["id"] == entry["id"] for g in groups):
            return False, "A group is there twice."

        since = entry.get("since", 0)

        if not isinstance(since, int) or isinstance(since, bool) or since < 0:
            return False, "Invalid date."

        groups.append({"id": entry["id"], "basis": entry["basis"], "since": since})

    if len(devices) + len(groups) > MAX_ENTRIES:
        return False, "Too many entries."

    return True, {"devices": devices, "groups": groups, "retention_days": retention, "mode": mode}


def get_settings():

    ok, clean = validate_settings(load_settings(SETTINGS, EMPTY))

    return clean if ok else dict(EMPTY, devices=[], groups=[])


def is_active(settings=None):
    """Whether anything is logged (dnsmasq then writes to the file)."""

    settings = settings or get_settings()

    return bool(settings["devices"] or settings["groups"])


def is_guest_interface(name):

    return str(name or "").endswith("-guest")


def logged(settings, mac, interface, limits=None):
    """Whether lookups of this device on this interface are recorded."""

    if not mac or is_guest_interface(interface):
        return False

    if any(d["mac"] == mac for d in settings["devices"]):
        return True

    if not settings["groups"]:
        return False

    from services import rate_limit

    limits = limits or rate_limit.get_settings()
    state = rate_limit.device_state(limits, mac, False)

    # Own limit or none: in no group.
    if state["mode"] in ("own", "none"):
        return False

    return any(g["id"] == state["group"] for g in settings["groups"])


# ------------------------------------------------------------------
# What the pages call
# ------------------------------------------------------------------

def _save(settings, message):

    ok, clean = validate_settings(settings)

    if not ok:
        return transaction.result(False, clean)

    outcome = transaction.change(SETTINGS, clean)

    if outcome["success"]:
        outcome["message"] = message

    return outcome


def set_device(mac, enabled, basis=None, name="", user=""):

    mac = normalize_mac(mac)

    if not mac:
        return transaction.result(False, "Invalid MAC address.")

    settings = get_settings()
    devices = [d for d in settings["devices"] if d["mac"] != mac]

    if enabled:

        if basis not in BASES:
            return transaction.result(False, "Confirm the legal basis first.")

        devices.append({"mac": mac, "name": str(name or "").strip()[:64], "basis": basis, "since": int(time.time())})

    settings["devices"] = devices

    outcome = _save(settings, f"Website log {'enabled' if enabled else 'disabled'} for {name or mac}.")

    if outcome["success"]:
        log_event("privacy", f"Website log {'enabled' if enabled else 'disabled'} for {name or mac} by {user or 'admin'}"
                  + (f" (basis: {basis})." if enabled else "."))

    return outcome


def set_options(groups, retention_days, mode, user=""):
    """groups: [{id, basis}] (the groups to log), retention, mode."""

    if not isinstance(groups, list):
        return transaction.result(False, "Invalid groups.")

    settings = get_settings()
    before = {g["id"]: g for g in settings["groups"]}
    clean = []

    for group in groups:

        if not isinstance(group, dict):
            return transaction.result(False, "Invalid group.")

        old = before.get(group.get("id"))

        # A group logged before keeps its date; a new one needs a basis.
        basis = group.get("basis") or (old["basis"] if old else None)

        if basis not in BASES:
            return transaction.result(False, "Confirm the legal basis for every logged group.")

        clean.append({"id": group.get("id"), "basis": basis,
                      "since": old["since"] if old and old["basis"] == basis else int(time.time())})

    try:
        retention_days = int(retention_days)
    except (TypeError, ValueError):
        return transaction.result(False, f"Retention must be 1 to {MAX_RETENTION} days.")

    settings.update(groups=clean, retention_days=retention_days, mode=mode)

    outcome = _save(settings, "Website log settings saved.")

    if outcome["success"]:
        prune()
        log_event("privacy", f"Website log settings changed by {user or 'admin'}: "
                  f"{len(clean)} group{'s' if len(clean) != 1 else ''}, {retention_days} days, {mode}.")

    return outcome


def public_settings(settings=None):

    settings = settings or get_settings()

    return {**settings, "bases": BASES, "active": is_active(settings), "max_retention": MAX_RETENTION}


def device_state(settings, mac, interface="", limits=None):
    """For the Clients sidebar: {logged, own (turned on for the device), guest}."""

    own = next((d for d in settings["devices"] if d["mac"] == mac), None)

    return {
        "logged": logged(settings, mac, interface, limits),
        "own": bool(own),
        "basis": own["basis"] if own else None,
        "since": own["since"] if own else None,
        "guest": is_guest_interface(interface)
    }


# ------------------------------------------------------------------
# Storage
# ------------------------------------------------------------------

def _connect():

    db = sqlite3.connect(str(DB_PATH), timeout=10)

    db.execute("""CREATE TABLE IF NOT EXISTS lookups (
        id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, mac TEXT NOT NULL,
        domain TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 1)""")
    db.execute("""CREATE TABLE IF NOT EXISTS daily (
        day TEXT NOT NULL, mac TEXT NOT NULL, domain TEXT NOT NULL,
        count INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (day, mac, domain))""")
    db.execute("CREATE INDEX IF NOT EXISTS lookups_ts ON lookups (ts)")
    db.execute("CREATE INDEX IF NOT EXISTS lookups_mac ON lookups (mac, ts)")

    return db


def wanted_domain(domain, local_domain=""):
    """The domain to record, or None for lookups that say nothing."""

    domain = domain.lower().rstrip(".")

    if "." not in domain or domain.endswith((".arpa", ".local", ".lan", ".home.arpa")):
        return None

    if local_domain and (domain == local_domain or domain.endswith("." + local_domain)):
        return None

    # Service discovery and resolver checks, not websites.
    if domain.startswith(("_", "wpad.")) or domain == "use-application-dns.net":
        return None

    return domain


def record(entries, mode, now=None):
    """entries: [(mac, domain)]. Stores them, merging repeats."""

    now = int(time.time()) if now is None else now

    if not entries:
        return

    with _db_lock:

        db = _connect()

        try:

            if mode == "daily":

                day = datetime.date.fromtimestamp(now).isoformat()

                for mac, domain in entries:
                    db.execute("""INSERT INTO daily (day, mac, domain, count) VALUES (?, ?, ?, 1)
                        ON CONFLICT (day, mac, domain) DO UPDATE SET count = count + 1""", (day, mac, domain))

            else:

                for mac, domain in entries:

                    recent = _recent.get((mac, domain))

                    if recent and now - recent[1] < MERGE_SECONDS:
                        db.execute("UPDATE lookups SET count = count + 1 WHERE id = ?", (recent[0],))
                        continue

                    cursor = db.execute("INSERT INTO lookups (ts, mac, domain) VALUES (?, ?, ?)", (now, mac, domain))
                    _recent[(mac, domain)] = (cursor.lastrowid, now)

            db.commit()

        finally:
            db.close()

    # The merge memory only needs the last minute.
    for key in [k for k, (_, ts) in _recent.items() if now - ts >= MERGE_SECONDS]:
        del _recent[key]


def prune(now=None):
    """Deletes everything older than the retention."""

    now = int(time.time()) if now is None else now
    days = get_settings()["retention_days"]
    cutoff = now - days * 86400
    first_day = datetime.date.fromtimestamp(cutoff).isoformat()

    if not DB_PATH.exists():
        return

    with _db_lock:

        db = _connect()

        try:
            db.execute("DELETE FROM lookups WHERE ts < ?", (cutoff,))
            db.execute("DELETE FROM daily WHERE day < ?", (first_day,))
            db.commit()
        finally:
            db.close()


def delete(mac=None, user=""):
    """Deletes the history of one device, or everything."""

    mac = normalize_mac(mac) if mac else None

    if DB_PATH.exists():

        with _db_lock:

            db = _connect()

            try:
                if mac:
                    db.execute("DELETE FROM lookups WHERE mac = ?", (mac,))
                    db.execute("DELETE FROM daily WHERE mac = ?", (mac,))
                else:
                    db.execute("DELETE FROM lookups")
                    db.execute("DELETE FROM daily")
                db.commit()
                db.execute("VACUUM")
            finally:
                db.close()

    _recent.clear()

    what = f"Website log of {mac}" if mac else "Website log"
    log_event("privacy", f"{what} deleted by {user or 'admin'}.")

    return True, "History of this device deleted." if mac else "Website log deleted."


def entries(mac=None, search="", limit=500):
    """
    Rows, newest first: {ts, day, mac, domain, count}. Detailed rows have
    a time, daily rows a day.
    """

    if not DB_PATH.exists():
        return []

    mac = normalize_mac(mac) if mac else None
    like = f"%{search.strip().lower()}%" if search else "%"
    limit = max(1, min(int(limit), 5000))

    with _db_lock:

        db = _connect()

        try:

            where, args = "domain LIKE ?", [like]

            if mac:
                where += " AND mac = ?"
                args.append(mac)

            rows = [
                {"ts": ts, "day": None, "mac": m, "domain": d, "count": c}
                for ts, m, d, c in db.execute(
                    f"SELECT ts, mac, domain, count FROM lookups WHERE {where} ORDER BY ts DESC LIMIT ?", (*args, limit))
            ]

            rows += [
                {"ts": None, "day": day, "mac": m, "domain": d, "count": c}
                for day, m, d, c in db.execute(
                    f"SELECT day, mac, domain, count FROM daily WHERE {where} ORDER BY day DESC, count DESC LIMIT ?",
                    (*args, limit))
            ]

        finally:
            db.close()

    rows.sort(key=lambda r: r["ts"] or datetime.datetime.fromisoformat(r["day"]).timestamp() + 86399, reverse=True)

    return rows[:limit]


def summary():
    """Per device: number of entries and the newest, for the overview."""

    if not DB_PATH.exists():
        return {}

    with _db_lock:

        db = _connect()

        try:

            found = {}

            for mac, count, last in db.execute("SELECT mac, COUNT(*), MAX(ts) FROM lookups GROUP BY mac"):
                found[mac] = {"entries": count, "last": last}

            for mac, count in db.execute("SELECT mac, COUNT(*) FROM daily GROUP BY mac"):
                found.setdefault(mac, {"entries": 0, "last": None})["entries"] += count

        finally:
            db.close()

    return found


# ------------------------------------------------------------------
# Reading dnsmasq's lines
# ------------------------------------------------------------------

def address_map():
    """{IP: (MAC, interface)} from the neighbour table, IPv4 and IPv6."""

    found = {}

    ok, output = run_command(["ip", "neigh", "show"])

    if not ok:
        return found

    for line in output.splitlines():

        parts = line.split()

        if "lladdr" not in parts or "dev" not in parts:
            continue

        mac = normalize_mac(parts[parts.index("lladdr") + 1])

        if mac:
            found[parts[0]] = (mac, parts[parts.index("dev") + 1])

    return found


def forward(ident, message):
    """A line that is not a lookup back to the journal, as dnsmasq's."""

    try:
        syslog.openlog(ident, 0, syslog.LOG_DAEMON)
        syslog.syslog(syslog.LOG_INFO, message)
    finally:
        syslog.closelog()


def process(text, settings, addresses=None, local_domain="", limits=None):
    """
    Splits dnsmasq's lines: returns [(mac, domain)] to record and the
    other lines [(ident, message)] for the journal.
    """

    addresses = addresses if addresses is not None else address_map()
    lookups, other = [], []

    for line in (text or "").splitlines():

        match = LINE_RE.match(line.strip())

        if not match:
            continue

        ident, message = match.groups()
        query = QUERY_RE.search(message)

        if not query:
            # Answers, forwards and cache lines of log-queries say the same again.
            if not re.match(r"^(\d+ )?(reply|forwarded|cached|config|validation|dnssec|/etc/hosts|query)\b", message):
                other.append((ident, message))
            continue

        _qtype, domain, client = query.groups()

        if client in ("127.0.0.1", "::1"):
            continue

        mac, interface = addresses.get(client, (None, None))

        if not logged(settings, mac, interface, limits):
            continue

        domain = wanted_domain(domain, local_domain)

        if domain:
            lookups.append((mac, domain))

    return lookups, other


def take_lines():
    """dnsmasq's lines since the last call (the root helper empties the file)."""

    ok, output = run_command(privileged(["dns-query-log", "take"]))

    return output if ok else ""


def read_once():

    global _was_active

    settings = get_settings()
    active = is_active(settings)

    if not active and not _was_active:
        return

    _was_active = active

    text = take_lines()

    if not text:
        return

    try:
        from services.dhcp import get_dhcp_settings
        local_domain = get_dhcp_settings().get("domain") or ""
    except Exception:
        local_domain = ""

    lookups, other = process(text, settings, local_domain=local_domain)

    record(lookups, settings["mode"])

    for ident, message in other:
        forward(ident, message)


def watch():

    global _watching

    if _watching:
        return

    _watching = True

    def loop():

        last_prune = 0

        while True:

            try:
                read_once()

                if time.time() - last_prune > 3600:
                    prune()
                    last_prune = time.time()

            except Exception as e:
                print(f"[web log] {e}")

            time.sleep(READ_SECONDS)

    threading.Thread(target=loop, daemon=True, name="web-log").start()


def apply():
    """The area's apply: dnsmasq follows through the "dns" dependent."""

    prune()

    return True, "Website log on." if is_active() else "Website log off."
