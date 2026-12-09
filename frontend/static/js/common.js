/*
 * Shared by the page scripts: JSON requests and number formats.
 * Loaded by base.html after csrf.js.
 */

window.Chardsoft = {

    // { ok, data } with the parsed answer; null after a lost session
    // (the login page opens).
    async request(url, options = {}) {

        const res = await fetch(url, options);

        if (res.status === 401) {
            location.href = "/login";
            return null;
        }

        try {
            return { ok: res.ok, data: await res.json() };
        } catch {
            return { ok: false, data: { success: false, message: "Unexpected server response." } };
        }
    },

    // A JSON body ({} when there is none), POST unless another method is given.
    send(url, body, method = "POST") {

        return this.request(url, {
            method,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body ?? {})
        });
    },

    // Loads a script once (vendor libraries on the pages that need them).
    loadScript(src) {

        return new Promise((resolve, reject) => {

            if ([...document.scripts].some(s => s.src.endsWith(src))) return resolve();

            const script = document.createElement("script");
            script.src = src;
            script.onload = resolve;
            script.onerror = () => reject(new Error(`Could not load ${src}`));
            document.head.appendChild(script);
        });
    },

    // 1 kB = 1000 bytes, as mobile plans count.
    formatBytes(bytes) {

        if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(bytes >= 1e11 ? 0 : 2)} GB`;
        if (bytes >= 1e6) return `${Math.round(bytes / 1e6)} MB`;
        if (bytes >= 1e3) return `${Math.round(bytes / 1e3)} kB`;

        return `${bytes} B`;
    },

    // 1 KB = 1024 bytes (interface and tunnel counters).
    formatBinaryBytes(bytes) {

        const units = ["B", "KB", "MB", "GB", "TB"];

        let value = bytes || 0;
        let i = 0;

        while (value >= 1024 && i < units.length - 1) {
            value /= 1024;
            i++;
        }

        return `${value.toFixed(i ? 1 : 0)} ${units[i]}`;
    }
};
