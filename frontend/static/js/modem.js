window.Page = window.Page || {};

window.Page.modem = {

    timer: null,

    // Mobile data settings as saved (the PIN and password stay on the router).
    mobile: null,

    async update() {

        const res = await fetch("/api/modem");

        if (res.status === 401) {
            location.href = "/login";
            return;
        }

        const d = await res.json();

        // Unknown values are null: show "--", never invented numbers.
        const show = (value, unit = "") => value === null || value === undefined ? "--" : `${value}${unit}`;

        modemNotice.classList.toggle("hidden", d.state === "ready");

        modemNotice.textContent =
            d.state === "absent"
                ? "No modem found. Connect a modem; this page updates automatically."
                : d.state === "no_modemmanager"
                ? `${d.model || "The modem"} detected, but ModemManager is not installed (sudo apt install modemmanager).`
                : `${d.model || "The modem"} detected but not responding yet. This can take up to a minute after startup.`;

        carrier.textContent = show(d.carrier);
        network.textContent = d.state === "absent" ? "No modem" : show(d.network);
        signal.textContent = show(d.signal, "%");

        rsrp.textContent = show(d.rsrp, " dBm");
        rsrq.textContent = show(d.rsrq, " dB");
        sinr.textContent = show(d.sinr, " dB");

        band.textContent = show(d.band);
        sim.textContent = d.lock === "sim-pin" ? "Waiting for PIN" : d.lock === "sim-puk" ? "Blocked (PUK)" : show(d.sim);
        imei.textContent = show(d.imei);
        modemName.textContent = [d.vendor, d.model].filter(Boolean).join(" ") || "--";

        this.renderChoice(d.modems || []);
        this.renderSim(d);
        this.renderSimLock(d);
        this.renderDataLink(d);

        const onlyV6 = d.connection === "activated" && d.ipv6 && !d.ipv4;

        mobileConnection.textContent = onlyV6 ? "Connected (IPv6 only)" : {
            activated: "Connected",
            activating: "Connecting...",
            deactivating: "Disconnecting...",
            deactivated: "Not connected"
        }[d.connection] || (this.mobile?.enabled ? "Not connected" : "Off");
    },

    // More than one modem: the chooser (left alone while the admin picks).
    renderChoice(modems) {

        modemChoiceCard.classList.toggle("hidden", modems.length < 2);

        const state = m => m.lock === "sim-pin" ? "SIM PIN needed" : m.lock === "sim-puk" ? "SIM blocked" : (m.state || "unknown");
        const label = m => `${m.name}${m.imei_end ? ` (IMEI …${m.imei_end})` : ""} · ${state(m)}${m.selected ? " · in use" : ""}`;

        const key = modems.map(m => label(m)).join("|");

        if (key === this.choiceKey || document.activeElement === modemChoiceInput) return;

        const picked = this.choiceKey ? modemChoiceInput.value : null;

        this.choiceKey = key;
        modemChoiceInput.innerHTML = "";

        for (const m of modems) modemChoiceInput.add(new Option(label(m), m.id));

        const current = modems.find(m => m.selected);
        modemChoiceInput.value = picked && modems.some(m => m.id === picked) ? picked : (current ? current.id : "");

        ChardsoftSelect.refresh(modemChoiceInput);
    },

    async chooseModem() {

        const id = modemChoiceInput.value;
        const name = modemChoiceInput.selectedOptions[0]?.textContent.split(" · ")[0] || "this modem";

        if (!id) return;

        if (!await ChardsoftModal.confirm({
            title: `Use ${name}?`,
            subtitle: "If mobile data is on, it switches to this modem, interrupting mobile internet for up to a minute. If the SIM requires a PIN, enter it on this page afterwards.",
            confirmText: "Use this modem"
        })) return;

        modemChoiceSave.disabled = true;
        modemChoiceStatus.textContent = "Switching …";

        try {
            const res = await fetch("/api/modem/choose", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ id })
            });
            const data = await res.json().catch(() => ({}));
            modemChoiceStatus.textContent = data.message || (res.ok ? "Done." : "The modem could not be changed.");
        } catch {
            modemChoiceStatus.textContent = "Could not reach the router.";
        }

        modemChoiceSave.disabled = false;
        this.choiceKey = null;
        this.update();
    },

    renderDataLink(d) {

        usbMode.textContent = d.usb_mode ? d.usb_mode.toUpperCase() : "--";

        mobileAddresses.textContent = [d.ipv4, d.ipv6].filter(Boolean).join(" · ") || "--";

        const sw = d.usb_switch || {};

        // Restarted by the watchdog in the last 15 minutes.
        const restarted = d.auto_restart && Date.now() / 1000 - d.auto_restart < 900
            ? `The data link stalled; the modem was restarted automatically at ${new Date(d.auto_restart * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}.`
            : "";

        const show = d.data_dropped || sw.running || (sw.message && sw.success === false) || restarted;

        modemDataCard.classList.toggle("hidden", !show);

        if (!show) return;

        modemDataInfo.textContent = d.quectel && d.usb_mode === "mbim"
            ? `Mobile data is connected, but ${d.rx_errors} received packets were dropped as errors. Quectel modems show this in MBIM mode on Linux; switching to QMI fixes it (one modem restart, about a minute without mobile data).`
            : d.data_dropped
                ? `Mobile data is connected, but ${d.rx_errors} received packets were dropped as errors. The modem is restarted automatically if this continues.`
                : restarted;

        modemSwitchQmi.classList.toggle("hidden", !(d.quectel && d.usb_mode === "mbim"));
        modemSwitchQmi.disabled = !!sw.running;

        modemDataStatus.textContent = sw.running
            ? "Switching... the modem restarts and this page updates automatically."
            : sw.message || "";
    },

    async switchQmi() {

        modemSwitchQmi.disabled = true;
        modemDataStatus.textContent = "Starting...";

        const res = await fetch("/api/modem/usb-mode", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ mode: "qmi" })
        });

        const data = await res.json().catch(() => ({ message: "Unexpected server response." }));

        modemDataStatus.textContent = data.message;

        await this.update();
    },

    renderSim(d) {

        const locked = d.lock === "sim-pin" || d.lock === "sim-puk";

        simPinCard.classList.toggle("hidden", !locked);

        if (!locked) return;

        const puk = d.lock === "sim-puk";

        simPinTitle.textContent = puk ? "SIM blocked" : "SIM PIN";

        simPinInfo.textContent = puk
            ? `The SIM is blocked after three incorrect PINs. Enter the PUK (8 digits, from the SIM card documents or your carrier) and a new PIN.${d.puk_retries ? ` ${d.puk_retries} PUK attempts left;` : ""} After ten incorrect PUKs the SIM is permanently disabled.`
            : `The SIM is locked. Enter its PIN to use mobile data${d.pin_retries ? ` (${d.pin_retries} attempts left)` : ""}. It is sent once per click and never retried automatically.`;

        simPinFields.classList.toggle("hidden", puk);
        simPukFields.classList.toggle("hidden", !puk);
        simPinUnlock.classList.toggle("hidden", puk);
        simPukUnblock.classList.toggle("hidden", !puk);
    },

    renderSimLock(d) {

        const shown = d.state === "ready" && typeof d.pin_enabled === "boolean"
            && !["sim-pin", "sim-puk", "ph-sim-pin", "ph-net-pin"].includes(d.lock);

        simLockCard.classList.toggle("hidden", !shown);

        if (!shown) return;

        const on = d.pin_enabled;

        simLockInfo.textContent = (on
            ? "The PIN is on: the SIM asks for it at every start. With \"Unlock at every start\" the router enters it automatically, once; a rejected PIN is discarded, and the last attempt is always left to you."
            : "The PIN is disabled: anyone can use the SIM in another device. Enabling it requires the current PIN (often 0000, or see the SIM card documents).")
            + (d.pin_retries ? ` ${d.pin_retries} attempts left.` : "");

        simLockToggle.textContent = on ? "Turn PIN off" : "Turn PIN on";
        simLockChange.classList.toggle("hidden", !on);
        simLockNewField.classList.toggle("hidden", !on);

        this.pinEnabled = on;
    },

    // Sends a PIN/PUK request; asks first when it uses a last attempt.
    async simRequest(url, body, status, buttons) {

        const send = async extra => {
            const res = await fetch(url, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ ...body, ...extra })
            });
            return res.json().catch(() => ({ success: false, message: "Unexpected server response." }));
        };

        buttons.forEach(b => b.disabled = true);
        status.textContent = "Sending...";

        try {
            let data = await send({});

            if (data.confirm) {

                const confirmed = await ChardsoftModal.confirm({
                    title: "Use the last attempt?",
                    subtitle: data.message,
                    confirmText: "Send it"
                });

                if (!confirmed) {
                    status.textContent = "Not sent.";
                    return data;
                }

                data = await send({ confirm: true });
            }

            status.textContent = data.success ? `✓ ${data.message}` : data.message;

            return data;
        } finally {
            buttons.forEach(b => b.disabled = false);

            await this.loadMobile();
            await this.update();
        }
    },

    async unlock() {

        const pin = simPinInput.value.trim();

        if (!/^\d{4,8}$/.test(pin)) {
            simPinStatus.textContent = "The PIN has 4 to 8 digits.";
            return;
        }

        simPinInput.value = "";

        await this.simRequest("/api/modem/unlock", { pin, remember: simPinRemember.checked }, simPinStatus, [simPinUnlock]);
    },

    async unblock() {

        const puk = simPukInput.value.trim();
        const newPin = simPukNewPin.value.trim();

        if (!/^\d{8}$/.test(puk)) {
            simPinStatus.textContent = "The PUK has 8 digits.";
            return;
        }

        if (!/^\d{4,8}$/.test(newPin)) {
            simPinStatus.textContent = "The new PIN has 4 to 8 digits.";
            return;
        }

        if (newPin !== simPukRepeat.value.trim()) {
            simPinStatus.textContent = "The new PINs do not match.";
            return;
        }

        const data = await this.simRequest("/api/modem/unblock",
            { puk, new_pin: newPin, remember: simPukRemember.checked }, simPinStatus, [simPukUnblock]);

        simPukInput.value = "";

        if (data.success) simPukNewPin.value = simPukRepeat.value = "";
    },

    async togglePinLock() {

        const pin = simLockPin.value.trim();

        if (!/^\d{4,8}$/.test(pin)) {
            simLockStatus.textContent = "Enter the current PIN (4 to 8 digits).";
            return;
        }

        const enable = !this.pinEnabled;

        if (!enable) {

            const confirmed = await ChardsoftModal.confirm({
                title: "Turn the SIM PIN off?",
                subtitle: "Anyone can then use the SIM in another device.",
                confirmText: "Turn off"
            });

            if (!confirmed) return;
        }

        simLockPin.value = "";

        await this.simRequest("/api/modem/pin-lock",
            { enabled: enable, pin, remember: simLockRemember.checked }, simLockStatus, [simLockToggle, simLockChange]);
    },

    async changePin() {

        const pin = simLockPin.value.trim();
        const newPin = simLockNew.value.trim();

        if (!/^\d{4,8}$/.test(pin) || !/^\d{4,8}$/.test(newPin)) {
            simLockStatus.textContent = "Enter the current and the new PIN (4 to 8 digits each).";
            return;
        }

        simLockPin.value = "";

        const data = await this.simRequest("/api/modem/change-pin",
            { pin, new_pin: newPin, remember: simLockRemember.checked }, simLockStatus, [simLockToggle, simLockChange]);

        if (data.success) simLockNew.value = "";
    },

    async loadMobile() {

        const res = await fetch("/api/modem/settings");

        if (!res.ok) return;

        this.mobile = await res.json();

        mobileEnabledInput.value = String(this.mobile.enabled);
        mobileRoamingInput.value = String(this.mobile.roaming);
        mobileApnInput.value = this.mobile.apn || "";
        mobileUsernameInput.value = this.mobile.username || "";
        mobilePasswordInput.value = "";
        mobilePasswordInput.placeholder = this.mobile.password_saved ? "Saved (leave empty to keep)" : "Usually not needed";

        mobilePinNote.textContent = this.mobile.pin_saved
            ? "The SIM PIN is saved and entered automatically at startup."
            : this.mobile.pin_rejected
            ? "The SIM rejected the saved PIN, so it was discarded. Enter the PIN again."
            : "";

        mobileForgetPin.classList.toggle("hidden", !this.mobile.pin_saved);

        ["mobileEnabledInput", "mobileRoamingInput"].forEach(id => ChardsoftSelect.refresh(document.getElementById(id)));
    },

    async saveMobile(extra = {}) {

        mobileSave.disabled = true;
        mobileStatus.textContent = "Applying...";

        const res = await fetch("/api/modem/settings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                enabled: mobileEnabledInput.value === "true",
                roaming: mobileRoamingInput.value === "true",
                apn: mobileApnInput.value.trim(),
                username: mobileUsernameInput.value,
                password: mobilePasswordInput.value,
                ...extra
            })
        });

        const data = await res.json().catch(() => ({ message: "Unexpected server response." }));

        mobileSave.disabled = false;
        mobileStatus.textContent = data.success ? `✓ ${data.message}` : data.message || "Failed to save.";

        await this.loadMobile();
        await this.update();
    },

    // ------------------------------------------------------------
    // Data limit
    // ------------------------------------------------------------

    formatGb(bytes) {

        return `${(bytes / 1e9).toFixed(2)} GB`;
    },

    renderUsage(data) {

        this.usage = data;

        dataUsedNow.textContent = data.limit
            ? `${this.formatGb(data.used)} of ${this.formatGb(data.limit)} (${data.percent}%)`
            : this.formatGb(data.used);
    },

    async loadUsage() {

        const res = await fetch("/api/data-usage");

        if (!res.ok) return;

        const data = await res.json();
        const s = data.settings;

        dataLimitInput.value = s.limit_gb ? String(s.limit_gb) : "";
        dataDayInput.value = String(s.billing_day);
        dataWarnInput.value = String(s.warn_percent);
        dataBlockInput.value = String(s.block_at_limit);

        // A value saved earlier that is not in the list stays selectable.
        if (dataWarnInput.value !== String(s.warn_percent)) {
            dataWarnInput.add(new Option(`${s.warn_percent}%`, String(s.warn_percent)));
            dataWarnInput.value = String(s.warn_percent);
        }

        ["dataDayInput", "dataWarnInput", "dataBlockInput"].forEach(id => ChardsoftSelect.refresh(document.getElementById(id)));

        this.renderUsage(data);
    },

    async saveUsage() {

        const limit = dataLimitInput.value.trim();

        if (limit && !(Number(limit) >= 0)) {
            dataLimitStatus.textContent = "Enter the data per period in GB, or leave it empty for no limit.";
            return;
        }

        dataLimitSave.disabled = true;
        dataLimitStatus.textContent = "Saving...";

        const res = await fetch("/api/data-usage/settings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                limit_gb: limit ? Number(limit) : 0,
                billing_day: Number(dataDayInput.value),
                warn_percent: Number(dataWarnInput.value),
                block_at_limit: dataBlockInput.value === "true"
            })
        });

        const data = await res.json().catch(() => ({ message: "Unexpected server response." }));

        dataLimitSave.disabled = false;
        dataLimitStatus.textContent = data.success ? "✓ Saved." : data.message || "Failed to save.";

        if (data.status) this.renderUsage(data.status);
    },

    async correctUsage(reset) {

        const value = dataUsedInput.value.trim();

        if (!reset && !(value !== "" && Number(value) >= 0)) {
            dataUsedStatus.textContent = "Enter the data used in GB, as shown by your carrier.";
            return;
        }

        if (reset && !await ChardsoftModal.confirm({
            title: "Set the count to zero?",
            subtitle: "The data counted so far in this period is reset.",
            confirmText: "Set to zero"
        })) return;

        dataUsedSave.disabled = dataUsedReset.disabled = true;

        const res = await fetch("/api/data-usage/used", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(reset ? { reset: true } : { used_gb: Number(value) })
        });

        const data = await res.json().catch(() => ({ message: "Unexpected server response." }));

        dataUsedSave.disabled = dataUsedReset.disabled = false;
        dataUsedStatus.textContent = data.success ? `✓ ${data.message}` : data.message;

        if (data.success) dataUsedInput.value = "";
        if (data.status) this.renderUsage(data.status);
    },

    // ------------------------------------------------------------
    // GNSS
    // ------------------------------------------------------------

    GNSS_LEVELS: {
        fix: ["online", "Position"],
        searching: ["warning", "Searching"],
        starting: ["warning", "Starting"],
        off: ["muted", "Off"],
        unsupported: ["muted", "Not available"],
        no_modem: ["muted", "No modem"]
    },

    async loadGnss(first = false) {

        const res = await fetch("/api/gnss");

        if (!res.ok) return;

        const data = await res.json();

        if (first) {
            gnssEnabledInput.value = String(data.enabled);
            gnssClockInput.value = String(data.set_clock);
            gnssTrackInput.value = String(data.track_days);
            ["gnssEnabledInput", "gnssClockInput", "gnssTrackInput"].forEach(id => ChardsoftSelect.refresh(document.getElementById(id)));
        }

        this.lastGnss = data;

        this.renderGnss(data);
    },

    renderGnss(data) {

        const[badge, label] = this.GNSS_LEVELS[data.level] || ["muted", data.level];

        gnssPill.className = `status ${badge}`;
        gnssPill.textContent = label;
        gnssMessage.textContent = data.message;

        const p = data.position;

        gnssPosition.textContent = p ? `${p.latitude.toFixed(6)}, ${p.longitude.toFixed(6)}` : "—";
        gnssMapRow.classList.toggle("hidden", !p);

        this.mapView?.setPosition(p || null);
        gnssCenter.classList.toggle("hidden", !p || !this.mapView);

        if (p) {
            gnssOsm.href = `https://www.openstreetmap.org/?mlat=${p.latitude}&mlon=${p.longitude}#map=16/${p.latitude}/${p.longitude}`;
            gnssCopy.onclick = async() => {
                try {
                    await navigator.clipboard.writeText(`${p.latitude.toFixed(6)}, ${p.longitude.toFixed(6)}`);
                    gnssStatus.textContent = "Position copied.";
                } catch {
                    gnssStatus.textContent = `${p.latitude.toFixed(6)}, ${p.longitude.toFixed(6)}`;
                }
            };
        }

        gnssAccuracy.textContent = p?.accuracy_m ? `about ${p.accuracy_m} m (${p.fix_type})` : p ? p.fix_type : "—";
        gnssAltitude.textContent = p?.altitude != null ? `${Math.round(p.altitude)} m` : "—";
        gnssSpeed.textContent = p?.speed_kmh != null
            ? `${p.speed_kmh < 1 ? "standing" : `${Math.round(p.speed_kmh)} km/h`}${p.course != null && p.speed_kmh >= 1 ? `, heading ${Math.round(p.course)}°` : ""}`
            : "—";

        if (data.constellations.length) {
            const parts = data.constellations.map(c => `${c.name} ${c.heard}/${c.in_view}`);
            gnssSatellites.textContent = `${data.used != null ? `${data.used} used · ` : ""}heard/in view: ${parts.join(", ")}`;
        } else {
            gnssSatellites.textContent = "—";
        }

        const cell = data.cell;

        gnssCell.textContent = cell && cell.mcc
            ? `${cell.mcc}-${cell.mnc}${cell.tac ? ` · area ${cell.tac}` : cell.lac ? ` · area ${cell.lac}` : ""}${cell.cid ? ` · cell ${cell.cid}` : ""}`
            : "—";

        gnssClock.textContent = data.clock_synchronized === true
            ? "Synchronised over the internet"
            : data.clock_synchronized === false
                ? "Not synchronized yet; set with the next GNSS fix"
                : data.set_clock ? "—" : "Internet time only";
    },

    async saveGnss() {

        gnssSave.disabled = true;
        gnssStatus.textContent = "Saving...";

        const res = await fetch("/api/gnss/settings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                enabled: gnssEnabledInput.value === "true",
                set_clock: gnssClockInput.value === "true",
                track_days: Number(gnssTrackInput.value)
            })
        });

        const data = await res.json().catch(() => ({ message: "Unexpected server response." }));

        gnssSave.disabled = false;
        gnssStatus.textContent = data.success ? `✓ ${data.message}` : data.message || "Failed to save.";

        if (data.status) this.renderGnss(data.status);

        this.loadTrack();
    },

    // ------------------------------------------------------------
    // Map
    // ------------------------------------------------------------

    /** MapLibre only once the card is on screen: it is a big download. */
    watchMap() {

        const start = () => this.openMap();

        if (!("IntersectionObserver" in window)) return start();

        this.mapObserver = new IntersectionObserver(entries => {
            if (entries.some(e => e.isIntersecting)) {
                this.mapObserver.disconnect();
                start();
            }
        }, { rootMargin: "200px" });

        this.mapObserver.observe(gnssMap);
    },

    async openMap() {

        const region = this.maps?.state === "ready" ? this.maps.region : null;

        try {

            if (!window.ChardsoftMap) await Chardsoft.loadScript("/static/js/map.js");

            this.mapView?.destroy();
            this.mapView = await ChardsoftMap.create(gnssMap, { region });

            if (this.lastGnss) this.renderGnss(this.lastGnss);

            this.loadTrack();
        } catch (error) {
            gnssMap.textContent = `The map could not load: ${error.message}`;
        }
    },

    async loadTrack() {

        if (!this.mapView) return;

        const res = await fetch("/api/gnss/track");

        if (res.ok) this.mapView.setTrack((await res.json()).points);
    },

    async clearTrack() {

        if (!await ChardsoftModal.confirm({
            title: "Clear the track?",
            subtitle: "All recorded positions are deleted.",
            confirmText: "Clear"
        })) return;

        const res = await fetch("/api/gnss/track/clear", { method: "POST" });
        const data = await res.json().catch(() => ({ message: "Unexpected server response." }));

        gnssStatus.textContent = data.success ? `✓ ${data.message}` : data.message;

        this.loadTrack();
    },

    // ------------------------------------------------------------
    // Detailed map download
    // ------------------------------------------------------------

    formatSize(bytes) {

        if (bytes == null) return "--";
        if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;

        return `${Math.round(bytes / 1e6)} MB`;
    },

    async loadMaps() {

        const res = await fetch("/api/maps");

        if (!res.ok) return;

        const data = await res.json();
        const before = this.maps?.state;

        this.maps = data;

        // The list once (again when the router's country becomes known),
        // that country first, unless a choice was made already.
        if (!mapsCountry.options.length || (data.here && data.here !== this.mapsHere && !this.mapsChosen)) {
            this.mapsHere = data.here;

            const here = data.countries.find(c => c.code === data.here);
            const list = here ? [here, ...data.countries.filter(c => c !== here)] : data.countries;

            mapsCountry.replaceChildren(...list.map(c => new Option(c === here ? `${c.name} (where the router is)` : c.name, c.code)));

            const chosen = data.region?.code || data.here;

            if (chosen) mapsCountry.value = chosen;

            ChardsoftSelect.refresh(mapsCountry);
        }

        this.renderMaps(data);

        if (before === "downloading" && data.state === "ready") mapsStatus.textContent = "✓ Map downloaded. The map now shows it.";

        // Finished or deleted: the map switches its data.
        if (before && before !== data.state && (data.state === "ready" || before === "ready") && this.mapView) this.openMap();
    },

    renderMaps(data) {

        const downloading = data.state === "downloading";

        mapsDownload.classList.toggle("hidden", downloading);
        mapsCancel.classList.toggle("hidden", !downloading);
        mapsDelete.classList.toggle("hidden", data.state !== "ready");
        mapsChoice.classList.toggle("hidden", downloading);

        mapsDownload.textContent = data.state === "ready" ? "Download another country" : "Download map";

        const free = data.free != null ? ` ${this.formatSize(data.free)} free on the router.` : "";

        if (data.state === "ready") {
            const r = data.region;
            mapsInfo.textContent = `${r.name}, ${data.details[r.maxzoom]?.toLowerCase() || `zoom ${r.maxzoom}`}: ${this.formatSize(data.size)}, OpenStreetMap of ${r.build.replace(".pmtiles", "")}.${free}`;
        } else if (downloading) {
            mapsInfo.textContent = data.stage === "tool"
                ? `Preparing the download of ${data.country} (fetching the pmtiles tool and build list)...`
                : data.downloaded
                    ? `Downloading ${data.country}: ${this.formatSize(data.downloaded)} so far, ${Math.floor(data.seconds / 60)} min.${free}`
                    : `Downloading ${data.country}, ${Math.floor(data.seconds / 60)} min so far (progress below).${free}`;
        } else {
            mapsInfo.textContent = `None yet: the map shows country borders only.${free}`;
        }

        // A failed download keeps the map there was: the error shows either way.
        if (data.error && !downloading) mapsStatus.textContent = `The last download failed: ${data.error}`;

        mapsLog.textContent = data.log || "";
        mapsLog.classList.toggle("hidden", !(downloading || data.state === "failed") || !data.log);
    },

    async mapsAction(url, body) {

        const res = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body || {})
        });

        const data = await res.json().catch(() => ({ message: "Unexpected server response." }));

        mapsStatus.textContent = data.success ? `✓ ${data.message}` : data.message;

        await this.loadMaps();
    },

    async downloadMap() {

        const name = mapsCountry.selectedOptions[0]?.textContent || "this country";

        if (!await ChardsoftModal.confirm({
            title: `Download the map of ${name.replace(" (where the router is)", "")}?`,
            subtitle: "This can take a while and uses the router's internet connection (counts towards the mobile data limit). An existing detailed map is replaced once the download completes.",
            confirmText: "Download"
        })) return;

        this.mapsAction("/api/maps/download", { country: mapsCountry.value, maxzoom: Number(mapsDetail.value) });
    },

    init() {

        ChardsoftSelect.enhance(modemChoiceInput);
        modemChoiceSave.onclick = () => this.chooseModem();

        ["mapsCountry", "mapsDetail", "gnssTrackInput"].forEach(id => ChardsoftSelect.enhance(document.getElementById(id)));

        mapsDownload.onclick = () => this.downloadMap();
        mapsCountry.addEventListener("change", () => { this.mapsChosen = true; });
        mapsCancel.onclick = () => this.mapsAction("/api/maps/cancel");
        mapsDelete.onclick = async() => {
            if (await ChardsoftModal.confirm({ title: "Delete the detailed map?", subtitle: "The map now shows country borders only.", confirmText: "Delete" }))
                this.mapsAction("/api/maps/delete");
        };

        gnssTrackClear.onclick = () => this.clearTrack();
        gnssCenter.onclick = () => this.mapView?.center();

        this.loadMaps().then(() => this.watchMap());
        this.mapsTimer = Poll.every(5000, () => this.loadMaps());
        this.trackTimer = Poll.every(60000, () => this.loadTrack());

        ["gnssEnabledInput", "gnssClockInput"].forEach(id => ChardsoftSelect.enhance(document.getElementById(id)));

        gnssSave.onclick = () => this.saveGnss();

        this.loadGnss(true).then(() => {
            if (window.routeParam?.("show") === "gnss") gnssCard.scrollIntoView({ block: "start", behavior: "smooth" });
        });

        this.gnssTimer = Poll.every(5000, () => this.loadGnss());

        ["mobileEnabledInput", "mobileRoamingInput"].forEach(id => ChardsoftSelect.enhance(document.getElementById(id)));

        for (let day = 1; day <= 28; day++) {
            dataDayInput.add(new Option(day === 1 ? "1 (start of the month)" : String(day), String(day)));
        }

        ["dataDayInput", "dataWarnInput", "dataBlockInput"].forEach(id => ChardsoftSelect.enhance(document.getElementById(id)));

        dataLimitSave.onclick = () => this.saveUsage();
        dataUsedSave.onclick = () => this.correctUsage(false);
        dataUsedReset.onclick = () => this.correctUsage(true);

        this.loadUsage().then(() => {
            // From the dashboard's "Data limit" link.
            if (window.routeParam?.("show") === "data-limit") {
                dataLimitCard.scrollIntoView({ block: "start", behavior: "smooth" });
                dataLimitInput.focus({ preventScroll: true });
            }
        });

        this.usageTimer = Poll.every(30000, async() => {
            const res = await fetch("/api/data-usage");
            if (res.ok) this.renderUsage(await res.json());
        });

        modemSwitchQmi.onclick = () => this.switchQmi();

        simPinUnlock.onclick = () => this.unlock();
        simPukUnblock.onclick = () => this.unblock();
        simLockToggle.onclick = () => this.togglePinLock();
        simLockChange.onclick = () => this.changePin();

        mobileSave.onclick = () => this.saveMobile();
        mobileForgetPin.onclick = () => this.saveMobile({ forget_pin: true });

        this.loadMobile();
        this.update();
        this.timer = Poll.every(3000, () => this.update());
    },

    destroy() {

        Poll.stop(this.timer);
        Poll.stop(this.usageTimer);
        Poll.stop(this.gnssTimer);
        Poll.stop(this.mapsTimer);
        Poll.stop(this.trackTimer);

        this.mapObserver?.disconnect();
        this.mapView?.destroy();
        this.mapView = null;
        this.maps = null;
        this.mapsHere = null;
        this.mapsChosen = false;
    }
};
