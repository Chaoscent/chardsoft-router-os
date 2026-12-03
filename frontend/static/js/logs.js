window.Page = window.Page || {};

window.Page.logs = {

    timer: null,
    searchTimer: null,
    live: false,
    entries: [],
    loading: false,

    selects: [
        "logSourceInput",
        "logLevelInput",
        "logLimitInput"
    ],

    PREFS_KEY: "chardsoft-log-filters",

    LEVEL_BADGES: {
        error: "blocked",
        warning: "warning",
        info: "",
        debug: "muted"
    },


    escape(value) {

        return ChardsoftSelect.escape(value);

    },


    // Remember filters per viewer (convenience only).
    loadPrefs() {

        try {
            return JSON.parse(localStorage.getItem(this.PREFS_KEY)) || {};
        } catch {
            return {};
        }

    },


    savePrefs() {

        try {
            localStorage.setItem(this.PREFS_KEY, JSON.stringify({
                source: logSourceInput.value,
                level: logLevelInput.value,
                limit: logLimitInput.value
            }));
        } catch {}

    },


    async loadSources() {

        const res = await fetch("/api/logs/sources");

        if (res.status === 401) {
            location.href = "/login";
            return;
        }

        const sources = await res.json();

        logSourceInput.innerHTML = "";

        sources.forEach(source => {

            const option = document.createElement("option");
            option.value = source.id;
            option.textContent = source.label;
            logSourceInput.appendChild(option);

        });

    },


    async load() {

        // Skip a poll while the previous request is still running.
        if (this.loading) return;

        this.loading = true;

        const params = new URLSearchParams({
            source: logSourceInput.value,
            level: logLevelInput.value,
            limit: logLimitInput.value,
            search: logSearchInput.value.trim()
        });

        try {

            const res = await fetch(`/api/logs?${params}`);

            if (res.status === 401) {
                location.href = "/login";
                return;
            }

            const data = await res.json();

            this.entries = data.entries;

            this.render();

            logStatus.textContent = data.error
                ? data.error
                : `${data.entries.length} entries` +
                  (this.live ? " · updating live" : "");

        } catch {

            logStatus.textContent = "Could not load logs.";

        } finally {

            this.loading = false;

        }

    },


    formatTime(seconds) {

        const date = new Date(seconds * 1000);

        const sameDay = date.toDateString() === new Date().toDateString();

        return sameDay
            ? date.toLocaleTimeString()
            : date.toLocaleString();

    },


    render() {

        logTable.innerHTML = "";

        if (!this.entries.length) {

            logTable.innerHTML = `
                <tr class="empty-row">
                    <td colspan="4">No log entries.</td>
                </tr>
            `;

            return;
        }

        const fragment = document.createDocumentFragment();

        this.entries.forEach(entry => {

            const row = document.createElement("tr");

            row.className = `log-${entry.level}`;

            row.innerHTML = `
                <td class="log-time">${this.escape(this.formatTime(entry.time))}</td>
                <td>
                    <span class="status ${this.LEVEL_BADGES[entry.level] || ""}">
                        ${this.escape(entry.level)}
                    </span>
                </td>
                <td class="log-source">${this.escape(entry.source)}</td>
                <td class="log-message">${this.escape(entry.message)}</td>
            `;

            fragment.appendChild(row);

        });

        logTable.appendChild(fragment);

    },


    updateClearButton() {

        // Only the router's own event log can be cleared.
        logClear.classList.toggle("hidden", logSourceInput.value !== "app");

    },


    toggleLive() {

        this.live = !this.live;

        logLive.textContent = this.live ? "Live: On" : "Live: Off";
        logLive.setAttribute("aria-pressed", String(this.live));
        logLive.classList.toggle("active", this.live);

        Poll.stop(this.timer);
        this.timer = null;

        if (this.live) {
            this.timer = Poll.every(3000, () => this.load());
        }

        this.load();

    },


    download() {

        const source = logSourceInput.value;
        const stamp = new Date().toISOString().replace(/[:.]/g, "-");

        const blob = new Blob(
            [JSON.stringify(this.entries, null, 2)],
            { type: "application/json" }
        );

        const link = document.createElement("a");

        link.href = URL.createObjectURL(blob);
        link.download = `chardsoft-router-${source}-logs-${stamp}.json`;
        link.click();

        URL.revokeObjectURL(link.href);

    },


    async clear() {

        const confirmed = await ChardsoftModal.confirm({
            title: "Clear router events",
            subtitle: "All router events are deleted. System logs are not affected.",
            confirmText: "Clear"
        });

        if (!confirmed) return;

        await fetch("/api/logs/clear", { method: "POST" });

        this.load();

    },


    onFilterChange() {

        this.savePrefs();
        this.updateClearButton();
        this.load();

    },


    async init() {

        await this.loadSources();

        const prefs = this.loadPrefs();

        [
            [logSourceInput, prefs.source],
            [logLevelInput, prefs.level],
            [logLimitInput, prefs.limit]
        ].forEach(([select, value]) => {

            if (value && [...select.options].some(o => o.value === value)) {
                select.value = value;
            }

        });

        if (!prefs.limit) logLimitInput.value = "200";

        this.selects.forEach(id => {
            ChardsoftSelect.enhance(document.getElementById(id));
        });

        logSourceInput.onchange = () => this.onFilterChange();
        logLevelInput.onchange = () => this.onFilterChange();
        logLimitInput.onchange = () => this.onFilterChange();

        logSearchInput.oninput = () => {
            clearTimeout(this.searchTimer);
            this.searchTimer = setTimeout(() => this.load(), 300);
        };

        logRefresh.onclick = () => this.load();
        logLive.onclick = () => this.toggleLive();
        logDownload.onclick = () => this.download();
        logClear.onclick = () => this.clear();

        this.updateClearButton();

        this.load();

        this.initWebLog();

    },


    // ------------------------------------------------------------
    // Website log (services/weblog.py)
    // ------------------------------------------------------------

    web: null,
    webTimer: null,
    webSearchTimer: null,

    async webRequest(url, body) {

        const res = await fetch(url, body === undefined ? {} : {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body)
        });

        if (res.status === 401) {
            location.href = "/login";
            return null;
        }

        try {
            return { ok: res.ok, data: await res.json() };
        } catch {
            return { ok: false, data: { message: "Unexpected server response." } };
        }

    },

    /** The legal basis for logging, confirmed by the admin; null if cancelled. */
    async askBasis(bases, title) {

        const body = document.createElement("div");

        body.className = "pause-choices";

        body.innerHTML = Object.entries(bases).map(([key, label], i) => `
            <label class="pause-choice">
                <input type="radio" name="webLogBasis" value="${key}" ${i === 0 ? "checked" : ""}>
                <span>${this.escape(label)}</span>
            </label>`).join("") + `
            <label class="check-item">
                <input type="checkbox" class="weblog-confirm">
                <span>I confirm that this applies. The confirmation is stored with the date.</span>
            </label>`;

        const confirmed = await ChardsoftModal.confirm({
            title,
            subtitle: "Choose what applies to the people using it.",
            body,
            confirmText: "Enable"
        });

        if (!confirmed) return null;

        if (!body.querySelector(".weblog-confirm").checked) {
            await ChardsoftModal.notice({ title: "Not enabled", subtitle: "Tick the confirmation to enable the website log." });
            return null;
        }

        return body.querySelector('input[name="webLogBasis"]:checked').value;

    },

    async loadWebLog() {

        const res = await this.webRequest("/api/weblog");

        if (!res || !res.ok) return;

        this.web = res.data;

        const w = this.web;
        const groups = w.groups.length;
        const devices = w.devices.length;

        webLogStatus.textContent = w.active
            ? `On: ${devices} device${devices === 1 ? "" : "s"}, ${groups} group${groups === 1 ? "" : "s"} · kept ${w.retention_days} day${w.retention_days === 1 ? "" : "s"} · ${w.mode === "daily" ? "daily summary" : "domain and time"}`
            : "Off. Enable it per device in the Clients sidebar, or per group below.";

        webLogLocked.classList.toggle("hidden", w.unlocked);
        webLogViewer.classList.toggle("hidden", !w.unlocked);

        if (w.unlocked) {
            this.fillWebDevices();
            this.loadWebEntries();
        }

    },

    renderWebOptions() {

        const w = this.web;

        webLogRetention.value = String(w.retention_days);
        if (![...webLogRetention.options].some(o => o.value === webLogRetention.value)) webLogRetention.value = "7";
        webLogMode.value = w.mode;

        ChardsoftSelect.refresh(webLogRetention);
        ChardsoftSelect.refresh(webLogMode);

        const logged = new Map(w.groups.map(g => [g.id, g]));

        webLogGroups.replaceChildren(...w.groups_available.map(group => {

            const label = document.createElement("label");
            label.className = "check-item";

            const input = document.createElement("input");
            input.type = "checkbox";
            input.value = group.id;
            input.checked = logged.has(group.id);
            input.dataset.basis = logged.get(group.id)?.basis || "";

            // A newly ticked group needs its basis confirmed.
            input.onchange = async () => {
                if (!input.checked) return;
                const basis = await this.askBasis(w.bases, `Log the group ${group.name}?`);
                if (basis) input.dataset.basis = basis;
                else input.checked = false;
            };

            const name = document.createElement("span");
            name.textContent = group.name;

            const note = document.createElement("small");
            note.textContent = group.builtin ? "every device not in a group" : `${group.devices} device${group.devices === 1 ? "" : "s"}`;

            label.append(input, name, note);

            return label;

        }));

    },

    async saveWebOptions() {

        const groups = [...webLogGroups.querySelectorAll("input:checked")]
            .map(input => ({ id: input.value, basis: input.dataset.basis || null }));

        webLogSave.disabled = true;
        webLogSaveStatus.textContent = "Saving...";

        const res = await this.webRequest("/api/weblog/options", {
            groups,
            retention_days: Number(webLogRetention.value),
            mode: webLogMode.value
        });

        webLogSave.disabled = false;

        if (!res) return;

        webLogSaveStatus.textContent = res.data.success ? `✓ ${res.data.message}` : res.data.message;

        await this.loadWebLog();
        this.renderWebOptions();

    },

    fillWebDevices() {

        const before = webLogDevice.value;

        webLogDevice.replaceChildren(
            new Option("All devices", ""),
            ...this.web.history.map(d => new Option(`${d.name} (${d.entries})`, d.mac))
        );

        webLogDevice.value = [...webLogDevice.options].some(o => o.value === before) ? before : "";
        ChardsoftSelect.refresh(webLogDevice);

    },

    async loadWebEntries() {

        const params = new URLSearchParams({ mac: webLogDevice.value, search: webLogSearch.value.trim(), limit: "500" });
        const res = await this.webRequest(`/api/weblog/entries?${params}`);

        if (!res) return;

        if (!res.ok) {
            // Locked again (10 minutes are over).
            await this.loadWebLog();
            return;
        }

        const rows = res.data.entries;

        webLogTable.replaceChildren(...rows.map(row => {

            const tr = document.createElement("tr");
            const when = row.ts ? new Date(row.ts * 1000).toLocaleString() : row.day;

            tr.innerHTML = `
                <td>${this.escape(when)}</td>
                <td>${this.escape(row.name)}</td>
                <td>${this.escape(row.domain)}</td>
                <td class="num">${row.count}</td>`;

            return tr;

        }));

        if (!rows.length) {
            const tr = document.createElement("tr");
            tr.className = "empty-row";
            tr.innerHTML = `<td colspan="4">No entries.</td>`;
            webLogTable.appendChild(tr);
        }

        const left = Math.ceil((this.web.unlocked_for || 0) / 60);

        webLogViewStatus.textContent = `${rows.length} entr${rows.length === 1 ? "y" : "ies"} · locks automatically in about ${left} min`;

    },

    async unlockWebLog() {

        const body = document.createElement("div");

        body.innerHTML = `
            <p class="modal-note">Opening the log is recorded in the router's event log.</p>
            <label class="modal-field">
                <span>Your password</span>
                <input class="setting-input" type="password" autocomplete="current-password">
            </label>`;

        const confirmed = await ChardsoftModal.confirm({
            title: "Show website log",
            subtitle: "Unlocked for 10 minutes",
            body,
            confirmText: "Unlock"
        });

        if (!confirmed) return;

        const res = await this.webRequest("/api/weblog/unlock", {
            password: body.querySelector('input[type="password"]').value
        });

        if (!res) return;

        if (!res.data.success) {
            await ChardsoftModal.notice({ title: "Not unlocked", subtitle: res.data.message });
            return;
        }

        await this.loadWebLog();

    },

    async exportWebLog() {

        const params = new URLSearchParams({ mac: webLogDevice.value });
        const res = await fetch(`/api/weblog/export?${params}`);

        if (!res.ok) {
            webLogViewStatus.textContent = "Export failed. Unlock the log again.";
            return;
        }

        const link = document.createElement("a");

        link.href = URL.createObjectURL(await res.blob());
        link.download = "website-log.csv";
        link.click();

        URL.revokeObjectURL(link.href);

    },

    async deleteWebLog() {

        const device = webLogDevice.value;
        const label = device ? webLogDevice.selectedOptions[0].textContent : "all devices";

        const confirmed = await ChardsoftModal.confirm({
            title: `Delete the history of ${label}?`,
            subtitle: "This cannot be undone.",
            confirmText: "Delete"
        });

        if (!confirmed) return;

        const res = await this.webRequest("/api/weblog/delete", { mac: device || null });

        if (res) webLogViewStatus.textContent = res.data.message;

        await this.loadWebLog();

    },

    async initWebLog() {

        ChardsoftSelect.enhance(webLogRetention);
        ChardsoftSelect.enhance(webLogMode);
        ChardsoftSelect.enhance(webLogDevice);

        webLogSave.onclick = () => this.saveWebOptions();
        webLogUnlock.onclick = () => this.unlockWebLog();
        webLogExport.onclick = () => this.exportWebLog();
        webLogDelete.onclick = () => this.deleteWebLog();
        webLogDevice.onchange = () => this.loadWebEntries();

        webLogLock.onclick = async () => {
            await this.webRequest("/api/weblog/lock", {});
            await this.loadWebLog();
        };

        webLogSearch.oninput = () => {
            clearTimeout(this.webSearchTimer);
            this.webSearchTimer = setTimeout(() => this.loadWebEntries(), 300);
        };

        await this.loadWebLog();

        if (this.web) this.renderWebOptions();

        // The viewer follows new entries and the 10-minute lock.
        this.webTimer = Poll.every(15000, () => this.loadWebLog());

    },


    destroy() {

        Poll.stop(this.timer);
        Poll.stop(this.webTimer);
        clearTimeout(this.searchTimer);
        clearTimeout(this.webSearchTimer);

        this.timer = null;
        this.live = false;

        ChardsoftModal.close();

    }

};
