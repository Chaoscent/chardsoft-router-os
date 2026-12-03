window.Page = window.Page || {};

window.Page.clients = {

    timer: null,
    selected: null,
    currentClient: null,
    dhcpEnabled: false,
    speedDefaults: null,

    // The last list from the router, and how it is shown.
    clients: [],
    view: { search: "", filter: "all", sort: "status" },
    VIEW_KEY: "chardsoft-clients-view",

    // Online first, then idle, ..., blocked last.
    STATE_ORDER: { Online: 0, Idle: 1, Delay: 2, Probe: 2, Paused: 3, Offline: 5, Failed: 5, Incomplete: 5, Blocked: 6 },

    escape(value) {

        return ChardsoftSelect.escape(value);

    },

    formatBytes(bytes) {

        if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(bytes >= 1e11 ? 0 : 2)} GB`;
        if (bytes >= 1e6) return `${Math.round(bytes / 1e6)} MB`;
        if (bytes >= 1e3) return `${Math.round(bytes / 1e3)} kB`;

        return `${bytes} B`;

    },

    async request(url, body) {

        const res = await fetch(url, {

            method: "POST",

            headers: {
                "Content-Type": "application/json"
            },

            body: JSON.stringify(body)

        });

        if (res.status === 401) {
            location.href = "/login";
            return null;
        }

        try {
            return await res.json();
        } catch {
            return { success: false, message: "Unexpected server response." };
        }

    },

    async update() {

        const res = await fetch("/api/clients");

        if (res.status === 401) {
            location.href = "/login";
            return;
        }

        const data = await res.json();

        this.dhcpEnabled = data.dhcp_enabled;
        this.speedDefaults = data.speed_limits || null;
        this.webLogBases = data.web_log?.bases || {};

        const defaultGroup = this.groups().find(g => g.builtin);

        speedDefaultsBtn.title = defaultGroup ? `Default: ${defaultGroup.label}` : "";

        this.fillGroupFilter();

        this.clients = data.clients;

        // The open device keeps its live data, even when filtered out.
        if (this.selected) {
            this.currentClient = this.clients.find(c => c.mac === this.selected) || this.currentClient;
        }

        this.renderTable();

        // Keep the open inspector in sync with live data.
        if (this.currentClient) {
            this.renderInspector();
        }

    },

    // ------------------------------------------------------------
    // Filter and sort
    // ------------------------------------------------------------

    isOnline(client) {

        return ["Online", "Idle", "Delay", "Probe"].includes(client.state);

    },

    matches(client) {

        const { search, filter } = this.view;

        if (search) {

            const text = [client.hostname, client.ip, client.mac, client.vendor, client.interface]
                .join(" ").toLowerCase();

            if (!search.toLowerCase().split(/\s+/).every(word => text.includes(word))) return false;

        }

        const speed = client.speed_limit || {};

        switch (filter) {
            case "online": return this.isOnline(client) && !client.blocked;
            case "offline": return !this.isOnline(client) && !client.blocked;
            case "guest": return client.guest;
            case "limited": return speed.mode !== "none" && Boolean(speed.down || speed.up);
            case "restricted": return client.blocked || Boolean(client.internet_time?.paused);
            default:
                // "group:<id>": the devices in that group, put there or automatically.
                if (filter.startsWith("group:")) return speed.mode !== "own" && speed.mode !== "none"
                    && speed.group === filter.slice("group:".length);
                return true;
        }

    },

    ipNumber(ip) {

        const parts = String(ip || "").split(".").map(Number);

        return parts.length === 4 && parts.every(n => n >= 0 && n <= 255)
            ? ((parts[0] * 256 + parts[1]) * 256 + parts[2]) * 256 + parts[3]
            : Infinity;

    },

    compare(a, b) {

        const name = (x, y) => {
            // Unknown devices after the named ones.
            const ux = x.hostname === "Unknown", uy = y.hostname === "Unknown";
            if (ux !== uy) return ux ? 1 : -1;
            return x.hostname.localeCompare(y.hostname, undefined, { sensitivity: "base", numeric: true });
        };

        const ip = (x, y) => this.ipNumber(x.ip) - this.ipNumber(y.ip) || 0;

        switch (this.view.sort) {
            case "name": return name(a, b) || ip(a, b);
            case "ip": return ip(a, b) || name(a, b);
            case "usage": return (b.usage || 0) - (a.usage || 0) || name(a, b);
            case "interface": return String(a.interface || "~").localeCompare(String(b.interface || "~")) || name(a, b);
            default: return (this.STATE_ORDER[a.state] ?? 4) - (this.STATE_ORDER[b.state] ?? 4) || name(a, b);
        }

    },

    renderTable() {

        const shown = this.clients.filter(client => this.matches(client)).sort((a, b) => this.compare(a, b));

        clientTable.innerHTML = "";

        shown.forEach(client => {

            const row = document.createElement("tr");

            // Blocked devices may have no IP; select by MAC.
            if (this.selected === client.mac) {
                row.classList.add("selected");
            }

            const badge = client.blocked
                ? "blocked"
                : client.state === "Paused" ? "warning"
                : client.state === "Online" ? "online" : "";

            const tags = [
                client.guest ? "Guest" : "",
                client.speed_limit?.mode === "group" ? client.speed_limit.group_name : "",
                client.reservation ? "Reserved IP" : "",
                client.is_you ? "This device" : ""
            ].filter(Boolean).join(" · ");

            row.innerHTML = `
                <td>
                    <strong>${this.escape(client.hostname)}</strong><br>
                    <small>${this.escape(client.mac)}${tags ? ` · ${tags}` : ""}</small>
                </td>

                <td>${this.escape(client.ip) || "—"}</td>
                <td>${this.escape(client.interface) || "—"}</td>
                <td class="num">${client.usage ? this.formatBytes(client.usage) : "—"}</td>

                <td>
                    <span class="status ${badge}">${this.escape(client.state)}</span>
                </td>
            `;

            row.onclick = () => this.select(client);

            clientTable.appendChild(row);

        });

        if (!shown.length) {

            const row = document.createElement("tr");

            row.className = "empty-row";
            row.innerHTML = `<td colspan="5">${this.clients.length ? "No devices match." : "No devices yet."}</td>`;

            clientTable.appendChild(row);

        }

        const filtered = this.view.search || this.view.filter !== "all";

        clientCount.textContent = filtered
            ? `Showing ${shown.length} of ${this.clients.length} device${this.clients.length === 1 ? "" : "s"}.`
            : `${this.clients.length} device${this.clients.length === 1 ? "" : "s"}.`;

    },

    // "Show" gets one choice per group; rebuilt only when the groups change
    // (rebuilding would close the list while it is open).
    groupFilterKey: "",

    fillGroupFilter() {

        const groups = this.groups();
        const key = groups.map(g => `${g.id}:${g.name}`).join("|");

        if (key === this.groupFilterKey) return;

        this.groupFilterKey = key;

        [...clientFilterInput.options].filter(o => o.value.startsWith("group:")).forEach(o => o.remove());

        // Only worth it with groups besides Default.
        if (groups.length > 1) {
            groups.forEach(group => {
                const option = document.createElement("option");
                option.value = `group:${group.id}`;
                option.textContent = `Group: ${group.name}`;
                clientFilterInput.appendChild(option);
            });
        }

        // A saved group filter waits for the groups to arrive.
        const wanted = this.savedGroupFilter || this.view.filter;

        if ([...clientFilterInput.options].some(o => o.value === wanted)) {
            this.view.filter = wanted;
        } else if (this.view.filter.startsWith("group:")) {
            this.view.filter = "all";
        }

        this.savedGroupFilter = null;

        clientFilterInput.value = this.view.filter;
        ChardsoftSelect.refresh(clientFilterInput);

    },

    loadView() {

        try {
            const saved = JSON.parse(localStorage.getItem(this.VIEW_KEY) || "{}");
            if ([...clientFilterInput.options].some(o => o.value === saved.filter)) this.view.filter = saved.filter;
            if (String(saved.filter || "").startsWith("group:")) this.savedGroupFilter = saved.filter;
            if ([...clientSortInput.options].some(o => o.value === saved.sort)) this.view.sort = saved.sort;
        } catch {}

        clientFilterInput.value = this.view.filter;
        clientSortInput.value = this.view.sort;

    },

    saveView() {

        // The search is not kept: an old search hiding devices confuses.
        try {
            localStorage.setItem(this.VIEW_KEY, JSON.stringify({ filter: this.view.filter, sort: this.view.sort }));
        } catch {}

    },

    initView() {

        this.loadView();

        ChardsoftSelect.enhance(clientFilterInput);
        ChardsoftSelect.enhance(clientSortInput);

        clientSearchInput.addEventListener("input", () => {
            this.view.search = clientSearchInput.value.trim();
            this.renderTable();
        });

        clientFilterInput.onchange = () => {
            this.view.filter = clientFilterInput.value;
            this.saveView();
            this.renderTable();
        };

        clientSortInput.onchange = () => {
            this.view.sort = clientSortInput.value;
            this.saveView();
            this.renderTable();
        };

    },

    select(client) {

        this.selected = client.mac;
        this.currentClient = client;

        inspectorResult.classList.add("hidden");

        this.renderInspector();

        clientInspector.classList.add("open");

        this.update();

    },

    renderInspector() {

        const client = this.currentClient;

        inspectorName.textContent = client.hostname;
        inspectorIP.textContent = client.ip || "No address";
        inspectorMAC.textContent = client.mac;
        inspectorVendor.textContent = client.vendor;
        inspectorInterface.textContent = client.interface || "—";
        inspectorStatus.textContent = client.state;

        inspectorAssignment.textContent = this.describeAssignment(client);
        inspectorAccess.textContent = client.blocked ? "Blocked" : "Allowed";

        inspectorYou.classList.toggle("hidden", !client.is_you);

        inspectorUsage.textContent = client.usage ? this.formatBytes(client.usage) : "Nothing yet";

        const time = client.internet_time || {};

        inspectorInternet.textContent = client.blocked ? "Blocked" : time.label || "Allowed";
        inspectorInternetNext.textContent = time.next_label || "";
        inspectorInternetNext.classList.toggle("hidden", !time.next_label || client.blocked);

        pauseDevice.textContent = time.paused
            ? time.kind === "schedule" ? "Allow until it ends" : "Resume internet"
            : "Pause internet";

        pauseDevice.disabled = client.blocked;
        scheduleDevice.disabled = client.blocked;

        const count = (time.schedules || []).length;

        scheduleDevice.textContent = count ? `Offline times (${count})` : "Offline times";

        const speed = client.speed_limit || {};

        inspectorSpeed.textContent = speed.label || "No limit";
        speedDevice.textContent = {
            group: `Speed limit (${speed.group_name})`,
            own: "Speed limit (own)",
            none: "Speed limit (none)"
        }[speed.mode] || "Speed limit";

        const web = client.web_log || {};

        inspectorWebLog.textContent = web.guest ? "Never (guest Wi-Fi)"
            : web.own ? `On since ${new Date(web.since * 1000).toLocaleDateString()}`
            : web.logged ? "On (via its group)"
            : "Off";

        webLogButton.textContent = web.own ? "Stop website log" : "Website log";
        webLogButton.disabled = Boolean(web.guest || (web.logged && !web.own));
        webLogButton.title = web.guest ? "Guest Wi-Fi devices are never logged"
            : web.logged && !web.own ? "Logged through its speed-limit group (Logs page)" : "";

        reserveDevice.textContent = client.reservation
            ? `Edit Reservation (${client.reservation.ip})`
            : "Reserve DHCP IP";

        blockDevice.textContent = client.blocked ? "Unblock device" : "Block device";
        blockDevice.classList.toggle("danger", !client.blocked);

        // Actions that need the device online with an address.
        const reachable = Boolean(client.ip) && !client.blocked;

        pingDevice.disabled = !reachable;
        openDevice.disabled = !reachable;
        wakeDevice.disabled = !client.interface || client.blocked;

    },

    describeAssignment(client) {

        if (client.reservation) {
            return `Reserved (${client.reservation.ip})`;
        }

        if (client.lease_expires_in === null || client.lease_expires_in === undefined) {
            return client.dhcp ? "DHCP" : "Static or unknown";
        }

        const hours = Math.floor(client.lease_expires_in / 3600);
        const minutes = Math.floor(client.lease_expires_in % 3600 / 60);

        return `DHCP, lease ${hours ? `${hours}h ` : ""}${minutes}m left`;

    },

    close() {

        this.selected = null;
        this.currentClient = null;

        clientInspector.classList.remove("open");

        this.update();

    },

    showResult(message, ok = true) {

        inspectorResult.textContent = message;
        inspectorResult.classList.toggle("error", !ok);
        inspectorResult.classList.remove("hidden");

    },

    // ------------------------------------------------------------
    // Quick tools
    // ------------------------------------------------------------

    async ping() {

        pingDevice.disabled = true;

        this.showResult(`Pinging ${this.currentClient.ip}...`);

        const data = await this.request("/api/clients/ping", {
            ip: this.currentClient.ip
        });

        pingDevice.disabled = false;

        if (data) this.showResult(data.message, data.success);

    },

    async wake() {

        const data = await this.request("/api/clients/wake", {
            mac: this.currentClient.mac,
            interface: this.currentClient.interface
        });

        if (data) this.showResult(data.message, data.success);

    },

    openWebPage() {

        window.open(`http://${this.currentClient.ip}/`, "_blank", "noopener");

    },

    async copyMac() {

        try {
            await navigator.clipboard.writeText(this.currentClient.mac);
            this.showResult("MAC address copied.");
        } catch {
            this.showResult(this.currentClient.mac);
        }

    },

    // ------------------------------------------------------------
    // Rename
    // ------------------------------------------------------------

    openRenameModal() {

        if (!this.currentClient) return;

        renameInput.value =
            this.currentClient.hostname === "Unknown"
                ? ""
                : this.currentClient.hostname;

        renameModal.classList.remove("hidden");

        setTimeout(() => renameInput.focus(), 50);

    },

    closeRenameModal() {

        renameModal.classList.add("hidden");

    },

    async saveRename() {

        const alias = renameInput.value.trim();

        if (!alias) return;

        saveRenameBtn.disabled = true;
        saveRenameBtn.textContent = "Saving...";

        const res = await fetch("/api/clients/alias", {

            method: "POST",

            headers: {
                "Content-Type": "application/json"
            },

            body: JSON.stringify({
                mac: this.currentClient.mac,
                alias
            })

        });

        saveRenameBtn.disabled = false;
        saveRenameBtn.textContent = "Save";

        if (!res.ok) {
            await ChardsoftModal.notice({ title: "Name not saved", subtitle: "The device name could not be saved." });
            return;
        }

        this.closeRenameModal();
        this.update();

    },

    // ------------------------------------------------------------
    // DHCP reservation
    // ------------------------------------------------------------

    // DHCP hostnames allow letters, numbers and hyphens only.
    suggestHostname(name) {

        if (!name || name === "Unknown") return "";

        return name
            .replace(/[^A-Za-z0-9-]+/g, "-")
            .replace(/^-+|-+$/g, "")
            .slice(0, 63);

    },

    openReserveModal() {

        const client = this.currentClient;
        const reservation = client.reservation;

        reserveTitle.textContent = reservation ? "Edit reservation" : "Reserve DHCP IP";

        reserveSubtitle.textContent = this.dhcpEnabled
            ? `${client.hostname} always gets this address.`
            : "The DHCP server is off; the reservation applies once it is enabled.";

        reserveIpField.value = reservation ? reservation.ip : client.ip;
        reserveNameField.value = reservation
            ? reservation.hostname
            : this.suggestHostname(client.hostname);

        reserveStatus.textContent = "";

        removeReserveBtn.classList.toggle("hidden", !reservation);
        saveReserveBtn.textContent = reservation ? "Save" : "Reserve";

        reserveModal.classList.remove("hidden");

        setTimeout(() => reserveIpField.focus(), 50);

    },

    closeReserveModal() {

        reserveModal.classList.add("hidden");

    },

    async saveReservation() {

        saveReserveBtn.disabled = true;
        reserveStatus.textContent = "Saving...";

        // Re-reserving a MAC replaces its previous reservation.
        const data = await this.request("/api/dhcp/reservations", {
            mac: this.currentClient.mac,
            ip: reserveIpField.value.trim(),
            hostname: reserveNameField.value.trim()
        });

        saveReserveBtn.disabled = false;

        if (!data) return;

        if (!data.success) {
            reserveStatus.textContent = data.message;
            return;
        }

        this.closeReserveModal();
        this.showResult(`Reserved ${reserveIpField.value.trim()}.`);
        this.update();

    },

    async removeReservation() {

        const res = await fetch(
            `/api/dhcp/reservations/${encodeURIComponent(this.currentClient.mac)}`,
            { method: "DELETE" }
        );

        const data = await res.json();

        if (!data.success) {
            reserveStatus.textContent = data.message;
            return;
        }

        this.closeReserveModal();
        this.showResult("Reservation removed.");
        this.update();

    },

    // ------------------------------------------------------------
    // Block
    // ------------------------------------------------------------

    async toggleBlock() {

        const client = this.currentClient;

        if (client.blocked) {

            const data = await this.request("/api/clients/unblock", {
                mac: client.mac
            });

            if (data) this.showResult(data.message, data.success);

            this.update();

            return;
        }

        const body = document.createElement("div");

        body.innerHTML = client.is_you
            ? `<p class="modal-warning">
                   This is your current device and you will lose access to the dashboard. Without confirmation before the countdown ends, the block is reverted automatically.
               </p>`
            : `<p class="modal-note">
                   The device loses access to the internet and the router until unblocked, regardless of its IP address.
               </p>`;

        const confirmed = await ChardsoftModal.confirm({
            title: `Block ${client.hostname}?`,
            subtitle: client.mac,
            body: body,
            confirmText: "Block"
        });

        if (!confirmed) return;

        const data = await this.request("/api/clients/block", {
            mac: client.mac,
            name: client.hostname === "Unknown" ? "" : client.hostname
        });

        if (data) this.showResult(data.message, data.success);

        this.update();

    },

    // ------------------------------------------------------------
    // Internet time: pause and offline times
    // ------------------------------------------------------------

    PAUSES: [
        [30, "30 minutes"],
        [60, "1 hour"],
        [120, "2 hours"],
        ["morning", "Until 07:00"],
        ["resume", "Until I resume it"]
    ],

    DAYS: ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"],

    deviceName(client) {

        return client.hostname === "Unknown" ? "" : client.hostname;

    },

    async togglePause() {

        const client = this.currentClient;
        const time = client.internet_time || {};

        if (time.paused) {

            const data = await this.request("/api/clients/resume", { mac: client.mac });

            if (data) this.showResult(data.message, data.success);

            this.update();

            return;
        }

        const body = document.createElement("div");

        body.className = "pause-choices";

        body.innerHTML = this.PAUSES.map(([value, label], i) => `
            <label class="pause-choice">
                <input type="radio" name="pauseFor" value="${value}" ${i === 1 ? "checked" : ""}>
                <span>${label}</span>
            </label>
        `).join("") + `
            <p class="modal-note">
                ${client.is_you
                    ? "This is your current device: it loses internet access, but the dashboard stays reachable."
                    : "The device keeps its address and can still reach the router."}
            </p>`;

        const confirmed = await ChardsoftModal.confirm({
            title: `Pause the internet for ${client.hostname}?`,
            subtitle: client.mac,
            body,
            confirmText: "Pause"
        });

        if (!confirmed) return;

        const value = body.querySelector("input:checked").value;
        const until = /^\d+$/.test(value) ? Number(value) : value;

        const data = await this.request("/api/clients/pause", {
            mac: client.mac,
            until,
            name: this.deviceName(client)
        });

        if (data) this.showResult(data.message, data.success);

        this.update();

    },

    scheduleRow(rule = { days: [0, 1, 2, 3, 4], start: "22:00", end: "07:00" }) {

        const row = document.createElement("div");

        row.className = "schedule-row";

        row.innerHTML = `
            <div class="schedule-top">
                <div class="schedule-days" role="group" aria-label="Days">
                    ${this.DAYS.map((day, i) => `
                        <button type="button" class="day-chip" data-day="${i}"
                            aria-pressed="${rule.days.includes(i)}">${day}</button>`).join("")}
                </div>
                <button type="button" class="icon-btn schedule-remove" aria-label="Remove this offline time" title="Remove">×</button>
            </div>
            <div class="schedule-times">
                <input class="setting-input" type="time" value="${rule.start}" aria-label="From">
                <span>to</span>
                <input class="setting-input" type="time" value="${rule.end}" aria-label="To">
            </div>
        `;

        row.querySelectorAll(".day-chip").forEach(chip => {
            chip.onclick = () => chip.setAttribute("aria-pressed", String(chip.getAttribute("aria-pressed") !== "true"));
        });

        row.querySelector(".schedule-remove").onclick = () => {
            row.remove();
            this.scheduleEmpty();
        };

        scheduleList.appendChild(row);
        this.scheduleEmpty();

    },

    scheduleEmpty() {

        const empty = scheduleList.querySelector(".schedule-empty");
        const rows = scheduleList.querySelectorAll(".schedule-row").length;

        if (!rows && !empty) {
            scheduleList.insertAdjacentHTML("afterbegin", `<p class="schedule-empty">No offline times set.</p>`);
        } else if (rows && empty) {
            empty.remove();
        }

    },

    openScheduleModal() {

        const client = this.currentClient;

        scheduleTitle.textContent = `Offline times for ${client.hostname}`;
        scheduleList.replaceChildren();
        scheduleStatus.textContent = "";

        (client.internet_time?.schedules || []).forEach(rule => this.scheduleRow(rule));

        this.scheduleEmpty();

        scheduleModal.classList.remove("hidden");

    },

    closeScheduleModal() {

        scheduleModal.classList.add("hidden");

    },

    async saveSchedule() {

        const schedules = [...scheduleList.querySelectorAll(".schedule-row")].map(row => {

            const [start, end] = row.querySelectorAll("input[type=time]");

            return {
                days: [...row.querySelectorAll('.day-chip[aria-pressed="true"]')].map(c => Number(c.dataset.day)),
                start: start.value,
                end: end.value
            };

        });

        saveScheduleBtn.disabled = true;
        scheduleStatus.textContent = "Saving...";

        const data = await this.request("/api/clients/schedule", {
            mac: this.currentClient.mac,
            schedules,
            name: this.deviceName(this.currentClient)
        });

        saveScheduleBtn.disabled = false;

        if (!data) return;

        if (!data.success) {
            scheduleStatus.textContent = data.message;
            return;
        }

        this.closeScheduleModal();
        this.showResult(schedules.length ? "Offline times saved." : "Offline times removed.");
        this.update();

    },

    // ------------------------------------------------------------
    // Speed limits (kbit/s from the server, Mbit/s on the page)
    // ------------------------------------------------------------

    toMbit(kbit) {

        return kbit ? String(Math.round(kbit / 100) / 10) : "";

    },

    speedMode() {

        return document.querySelector('input[name="speedMode"]:checked')?.value || "default";

    },

    groups() {

        return this.speedDefaults?.groups || [];

    },

    groupName(id) {

        return this.groups().find(g => g.id === id)?.name || "Default";

    },

    showSpeedFields() {

        const mode = this.speedMode();

        speedOwnFields.classList.toggle("hidden", mode !== "own");
        speedGroupField.classList.toggle("hidden", mode !== "group");

    },

    openSpeedModal() {

        const client = this.currentClient;
        const speed = client.speed_limit || { mode: "default", down: 0, up: 0 };
        const own = speed.mode === "own";

        // The group the device is in automatically (guests may have one).
        const guestGroup = this.speedDefaults?.guest_group;
        const auto = this.groups().find(g => g.id === (client.guest && guestGroup ? guestGroup : "default"));

        speedTitle.textContent = `Speed limit for ${client.hostname}`;
        speedDefaultChoice.textContent = auto
            ? `Automatic: ${auto.name} (${auto.label === "No limit" ? "no limit" : auto.label})`
            : "Automatic";

        // Groups other than Default to choose from.
        const extra = this.groups().filter(g => !g.builtin);

        speedGroupChoice.classList.toggle("hidden", !extra.length);

        speedGroupInput.replaceChildren(...extra.map(group => {
            const option = document.createElement("option");
            option.value = group.id;
            option.textContent = `${group.name} (${group.label === "No limit" ? "no limit" : group.label})`;
            return option;
        }));

        speedGroupInput.value = speed.mode === "group" ? speed.group : extra[0]?.id || "";
        ChardsoftSelect.refresh(speedGroupInput);

        const mode = speed.mode === "group" && !extra.length ? "default" : speed.mode;

        document.querySelector(`input[name="speedMode"][value="${mode}"]`).checked = true;

        speedDown.value = own ? this.toMbit(speed.down) : "";
        speedUp.value = own ? this.toMbit(speed.up) : "";
        speedStatus.textContent = "";

        this.showSpeedFields();

        speedModal.classList.remove("hidden");

    },

    closeSpeedModal() {

        speedModal.classList.add("hidden");

    },

    async saveSpeed() {

        const mode = this.speedMode();

        saveSpeedBtn.disabled = true;
        speedStatus.textContent = "Saving...";

        const data = await this.request("/api/clients/speed-limit", {
            mac: this.currentClient.mac,
            mode,
            group: speedGroupInput.value,
            down: speedDown.value.trim(),
            up: speedUp.value.trim(),
            name: this.deviceName(this.currentClient)
        });

        saveSpeedBtn.disabled = false;

        if (!data) return;

        if (!data.success) {
            speedStatus.textContent = data.message;
            return;
        }

        this.closeSpeedModal();
        this.showResult(data.message);
        this.update();

    },

    // ------------------------------------------------------------
    // Website log (services/weblog.py)
    // ------------------------------------------------------------

    async toggleWebLog() {

        const client = this.currentClient;
        const web = client.web_log || {};

        if (web.own) {

            const confirmed = await ChardsoftModal.confirm({
                title: `Stop the website log for ${client.hostname}?`,
                subtitle: "Recorded history stays until it expires; delete it on the Logs page.",
                confirmText: "Stop"
            });

            if (!confirmed) return;

            const data = await this.request("/api/clients/weblog", { mac: client.mac, enabled: false, name: this.deviceName(client) });

            if (data) this.showResult(data.message, data.success);
            this.update();

            return;
        }

        const body = document.createElement("div");

        body.className = "pause-choices";

        body.innerHTML = `
            <p class="modal-note">
                Records the domains this device looks up (no URLs or content), kept as set on
                the Logs page. Inform the people using it; logging other adults without their
                knowledge can violate their rights.
            </p>` + Object.entries(this.webLogBases).map(([key, label], i) => `
            <label class="pause-choice">
                <input type="radio" name="webLogBasis" value="${key}" ${i === 0 ? "checked" : ""}>
                <span>${this.escape(label)}</span>
            </label>`).join("") + `
            <label class="check-item">
                <input type="checkbox" class="weblog-confirm">
                <span>I confirm that this applies. The confirmation is stored with the date.</span>
            </label>`;

        const confirmed = await ChardsoftModal.confirm({
            title: `Enable the website log for ${client.hostname}?`,
            subtitle: client.mac,
            body,
            confirmText: "Enable"
        });

        if (!confirmed) return;

        if (!body.querySelector(".weblog-confirm").checked) {
            await ChardsoftModal.notice({ title: "Not enabled", subtitle: "Tick the confirmation to enable the website log." });
            return;
        }

        const data = await this.request("/api/clients/weblog", {
            mac: client.mac,
            enabled: true,
            basis: body.querySelector('input[name="webLogBasis"]:checked').value,
            name: this.deviceName(client)
        });

        if (data) this.showResult(data.message, data.success);
        this.update();

    },

    // ------------------------------------------------------------
    // Groups (the "Speed limits" button)
    // ------------------------------------------------------------

    groupRow(group = { id: "", name: "", down: 0, up: 0, devices: 0, builtin: false }) {

        const row = document.createElement("div");

        row.className = "speed-group-row";
        row.dataset.id = group.id;

        const field = (cls, label, value) => `
            <div class="speed-input ${cls}">
                <input class="setting-input" type="number" min="0" step="any" inputmode="decimal"
                    placeholder="No limit" autocomplete="off" aria-label="${label}" value="${value}">
                <span>Mbit/s</span>
            </div>`;

        row.innerHTML = `
            <div class="speed-group-name">
                ${group.builtin
                    ? `<strong>Default</strong>`
                    : `<input class="setting-input" type="text" maxlength="32" placeholder="e.g. Kids"
                           autocomplete="off" aria-label="Group name" value="${this.escape(group.name)}">`}
                <small>${group.builtin ? "Every device not in a group" : group.devices
                    ? `${group.devices} device${group.devices === 1 ? "" : "s"}` : "No devices yet"}</small>
            </div>
            ${field("speed-group-down", "Download", this.toMbit(group.down))}
            ${field("speed-group-up", "Upload", this.toMbit(group.up))}
            ${group.builtin ? `<span class="speed-group-spacer"></span>`
                : `<button type="button" class="icon-btn speed-group-remove" title="Delete group" aria-label="Delete group">×</button>`}
        `;

        row.querySelector(".speed-group-remove")?.addEventListener("click", () => {
            row.remove();
            this.fillGuestGroups();
        });

        row.querySelector(".speed-group-name input")?.addEventListener("input", () => this.fillGuestGroups());

        speedGroupList.appendChild(row);

        return row;

    },

    readGroups() {

        return [...speedGroupList.querySelectorAll(".speed-group-row")].map(row => ({
            id: row.dataset.id || null,
            name: row.dataset.id === "default"
                ? "Default"
                : row.querySelector(".speed-group-name input").value.trim(),
            down: row.querySelector(".speed-group-down input").value.trim(),
            up: row.querySelector(".speed-group-up input").value.trim()
        }));

    },

    // Choices for guest Wi-Fi: the groups as they are in the dialog now.
    // New groups have no id yet: they go by name.
    fillGuestGroups() {

        const before = guestGroupInput.value;

        const options = this.readGroups()
            .filter(g => g.id !== "default" && g.name)
            .map(g => ({ value: g.id || g.name, label: g.name }));

        guestGroupInput.replaceChildren(
            ...[{ value: "", label: "Default, like every device" }, ...options].map(o => {
                const option = document.createElement("option");
                option.value = o.value;
                option.textContent = o.label;
                return option;
            })
        );

        guestGroupInput.value = options.some(o => o.value === before) ? before : "";
        ChardsoftSelect.refresh(guestGroupInput);

    },

    openSpeedDefaults() {

        speedGroupList.replaceChildren();

        const groups = this.groups().length
            ? this.groups()
            : [{ id: "default", name: "Default", down: 0, up: 0, devices: 0, builtin: true }];

        groups.forEach(group => this.groupRow(group));

        this.fillGuestGroups();
        guestGroupInput.value = this.speedDefaults?.guest_group || "";
        ChardsoftSelect.refresh(guestGroupInput);

        speedDefaultsStatus.textContent = "";

        speedDefaultsModal.classList.remove("hidden");

    },

    closeSpeedDefaults() {

        speedDefaultsModal.classList.add("hidden");

    },

    async saveSpeedDefaults() {

        const groups = this.readGroups();
        const removed = this.groups().filter(g => !g.builtin && g.devices && !groups.some(n => n.id === g.id));

        if (removed.length) {

            const confirmed = await ChardsoftModal.confirm({
                title: `Delete ${removed.map(g => g.name).join(", ")}?`,
                subtitle: "Their devices are moved to Default.",
                confirmText: "Delete"
            });

            if (!confirmed) return;

        }

        saveSpeedDefaultsBtn.disabled = true;
        speedDefaultsStatus.textContent = "Saving...";

        const data = await this.request("/api/clients/speed-groups", {
            groups,
            guest_group: guestGroupInput.value || null
        });

        saveSpeedDefaultsBtn.disabled = false;

        if (!data) return;

        if (!data.success) {
            speedDefaultsStatus.textContent = data.message;
            return;
        }

        this.closeSpeedDefaults();
        await ChardsoftModal.notice({ title: "Speed limits saved", subtitle: data.message });
        this.update();

    },

    init() {

        this.initView();

        speedDevice.onclick = () => this.openSpeedModal();
        webLogButton.onclick = () => this.toggleWebLog();
        closeSpeedModal.onclick = () => this.closeSpeedModal();
        cancelSpeedBtn.onclick = () => this.closeSpeedModal();
        saveSpeedBtn.onclick = () => this.saveSpeed();

        document.querySelectorAll('input[name="speedMode"]').forEach(radio => {
            radio.onchange = () => this.showSpeedFields();
        });

        speedModal.onclick = e => {
            if (e.target === speedModal) this.closeSpeedModal();
        };

        ChardsoftSelect.enhance(speedGroupInput);
        ChardsoftSelect.enhance(guestGroupInput);

        speedDefaultsBtn.onclick = () => this.openSpeedDefaults();
        closeSpeedDefaultsModal.onclick = () => this.closeSpeedDefaults();
        cancelSpeedDefaultsBtn.onclick = () => this.closeSpeedDefaults();
        saveSpeedDefaultsBtn.onclick = () => this.saveSpeedDefaults();
        speedGroupAdd.onclick = () => {
            this.groupRow().querySelector(".speed-group-name input").focus();
            this.fillGuestGroups();
        };

        speedDefaultsModal.onclick = e => {
            if (e.target === speedDefaultsModal) this.closeSpeedDefaults();
        };

        pauseDevice.onclick = () => this.togglePause();
        scheduleDevice.onclick = () => this.openScheduleModal();
        closeScheduleModal.onclick = () => this.closeScheduleModal();
        cancelScheduleBtn.onclick = () => this.closeScheduleModal();
        saveScheduleBtn.onclick = () => this.saveSchedule();
        scheduleAdd.onclick = () => this.scheduleRow();
        scheduleBedtime.onclick = () => this.scheduleRow({ days: [6, 0, 1, 2, 3], start: "21:00", end: "07:00" });

        scheduleModal.onclick = e => {
            if (e.target === scheduleModal) this.closeScheduleModal();
        };

        closeInspector.onclick = () => this.close();

        renameDevice.onclick = () => this.openRenameModal();

        closeRenameModal.onclick = () => this.closeRenameModal();
        cancelRenameBtn.onclick = () => this.closeRenameModal();
        saveRenameBtn.onclick = () => this.saveRename();

        renameInput.addEventListener("keydown", e => {

            if (e.key === "Escape")
                this.closeRenameModal();

        });

        renameModal.onclick = e => {

            if (e.target === renameModal)
                this.closeRenameModal();

        };

        reserveDevice.onclick = () => this.openReserveModal();
        closeReserveModal.onclick = () => this.closeReserveModal();
        cancelReserveBtn.onclick = () => this.closeReserveModal();
        saveReserveBtn.onclick = () => this.saveReservation();
        removeReserveBtn.onclick = () => this.removeReservation();

        reserveModal.onclick = e => {

            if (e.target === reserveModal)
                this.closeReserveModal();

        };

        blockDevice.onclick = () => this.toggleBlock();
        pingDevice.onclick = () => this.ping();
        wakeDevice.onclick = () => this.wake();
        openDevice.onclick = () => this.openWebPage();
        copyMac.onclick = () => this.copyMac();

        this.update();

        this.timer = Poll.every(2000, () => this.update());

    },

    destroy() {

        Poll.stop(this.timer);

    }

};
