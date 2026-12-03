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

        speedDefaultsBtn.title = this.speedDefaults
            ? `Default: ${this.speedDefaults.label}`
            : "";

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
            default: return true;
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

    loadView() {

        try {
            const saved = JSON.parse(localStorage.getItem(this.VIEW_KEY) || "{}");
            if ([...clientFilterInput.options].some(o => o.value === saved.filter)) this.view.filter = saved.filter;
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
        speedDevice.textContent = speed.mode === "default" ? "Speed limit" : "Speed limit (own)";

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
            : "The DHCP server is off. The reservation takes effect once it is on.";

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
                   This is the device you are using right now. You will lose
                   access to this page. If you do not confirm within the
                   countdown, the block is undone automatically.
               </p>`
            : `<p class="modal-note">
                   It loses access to the internet and to the router until
                   you unblock it, whichever address it uses.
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
                    ? "This is your device: it loses the internet, but this page keeps working."
                    : "It keeps its address and can still reach the router."}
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
            scheduleList.insertAdjacentHTML("afterbegin", `<p class="schedule-empty">No offline times: the internet is always on.</p>`);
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

    showSpeedFields() {

        speedOwnFields.classList.toggle("hidden", this.speedMode() !== "own");

    },

    openSpeedModal() {

        const client = this.currentClient;
        const speed = client.speed_limit || { mode: "default", down: 0, up: 0 };
        const defaults = this.speedDefaults || {};
        const own = speed.mode === "own";

        // What "default" means for this device (guests may have their own).
        const fallback = client.guest && defaults.guest_label ? defaults.guest_label : defaults.label;

        speedTitle.textContent = `Speed limit for ${client.hostname}`;
        speedDefaultChoice.textContent = `Use the default${client.guest && defaults.guest_label ? " for guests" : ""} (${!fallback || fallback === "No limit" ? "no limit" : fallback})`;

        document.querySelector(`input[name="speedMode"][value="${speed.mode}"]`).checked = true;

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

    openSpeedDefaults() {

        const defaults = this.speedDefaults || { default: { down: 0, up: 0 }, guest: null };

        defaultDown.value = this.toMbit(defaults.default.down);
        defaultUp.value = this.toMbit(defaults.default.up);

        guestOwnLimit.checked = Boolean(defaults.guest);
        guestDown.value = defaults.guest ? this.toMbit(defaults.guest.down) : "";
        guestUp.value = defaults.guest ? this.toMbit(defaults.guest.up) : "";
        guestFields.classList.toggle("hidden", !guestOwnLimit.checked);

        speedDefaultsStatus.textContent = "";

        speedDefaultsModal.classList.remove("hidden");

    },

    closeSpeedDefaults() {

        speedDefaultsModal.classList.add("hidden");

    },

    async saveSpeedDefaults() {

        saveSpeedDefaultsBtn.disabled = true;
        speedDefaultsStatus.textContent = "Saving...";

        const data = await this.request("/api/clients/speed-defaults", {
            down: defaultDown.value.trim(),
            up: defaultUp.value.trim(),
            guest: guestOwnLimit.checked
                ? { down: guestDown.value.trim(), up: guestUp.value.trim() }
                : null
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
        closeSpeedModal.onclick = () => this.closeSpeedModal();
        cancelSpeedBtn.onclick = () => this.closeSpeedModal();
        saveSpeedBtn.onclick = () => this.saveSpeed();

        document.querySelectorAll('input[name="speedMode"]').forEach(radio => {
            radio.onchange = () => this.showSpeedFields();
        });

        speedModal.onclick = e => {
            if (e.target === speedModal) this.closeSpeedModal();
        };

        speedDefaultsBtn.onclick = () => this.openSpeedDefaults();
        closeSpeedDefaultsModal.onclick = () => this.closeSpeedDefaults();
        cancelSpeedDefaultsBtn.onclick = () => this.closeSpeedDefaults();
        saveSpeedDefaultsBtn.onclick = () => this.saveSpeedDefaults();
        guestOwnLimit.onchange = () => guestFields.classList.toggle("hidden", !guestOwnLimit.checked);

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
