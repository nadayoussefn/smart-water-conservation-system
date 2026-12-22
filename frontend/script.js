/* =========================================================
   WATER MONITOR — PAGE LOGIC (JavaScript)
   All numbers come from the backend (see README.md,
   FRONTEND_GUIDE.md and docs/API_CHANGES.md in the backend repo).
   Every page uses this file. Each page's <body> tag has
   data-page="..." so the code knows which page it is on.
   ========================================================= */


/* =========================================================
   SETTING: BACKEND ADDRESS
   - Backend on this computer:      "http://localhost:5000"
   - Backend on a teammate's PC:    "http://<their IP>:5000"
     (e.g. "http://192.168.1.25:5000"; same Wi-Fi network)
   - Backend on the internet:       the https address you are given
   ========================================================= */
const API = "https://smart-water-backend-0581.onrender.com";


/* =========================================================
   0) SAVED CHOICES, LANGUAGE AND DARK MODE
   ========================================================= */
function save(key, value) {
    try { localStorage.setItem(key, value); } catch (err) { /* storage blocked: ignore */ }
}
function load(key) {
    try { return localStorage.getItem(key); } catch (err) { return null; }
}
function remove(key) {
    try { localStorage.removeItem(key); } catch (err) { /* storage blocked: ignore */ }
}

if (load("theme") === "dark") {
    document.body.classList.add("dark");
}

const lang = load("lang") || "tr";
if (lang === "en") {
    document.documentElement.lang = "en";
    // Replace every text that has an English version in data-en="..."
    for (const el of document.querySelectorAll("[data-en]")) {
        el.textContent = el.dataset.en;
    }
}

// Which page is this? (data-page on the <body> tag)
const currentPage = document.body.dataset.page;


/* =========================================================
   1) HELPERS
   ========================================================= */

// Pick the text for the chosen language
function t(turkish, english) {
    return lang === "en" ? english : turkish;
}

const locale = t("tr-TR", "en-US");

// Format a number for the chosen language (TR: 4,2 / EN: 4.2). Missing → "–"
function formatNumber(value, decimals = 1) {
    if (value === null || value === undefined || isNaN(value)) return "–";
    return Number(value).toLocaleString(locale, {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals
    });
}

// Look up a field in a backend response, trying several possible names.
// Example: pick(response, "summary.today_liters", "today_liters")
// If none exist it returns null and logs a warning in the console (F12).
function pick(obj, ...paths) {
    for (const path of paths) {
        let value = obj;
        for (const part of path.split(".")) {
            if (value === null || value === undefined) break;
            value = value[part];
        }
        if (value !== null && value !== undefined) return value;
    }
    console.warn("Field not found in backend response:", paths.join(" / "), obj);
    return null;
}

// Turn a time like "2026-12-17T11:24:52Z" into "5 min ago"
function timeAgo(isoTime) {
    if (!isoTime) return "";
    const seconds = Math.round((Date.now() - new Date(isoTime).getTime()) / 1000);
    if (seconds < 60) return t("az önce", "just now");
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return t(minutes + " dk önce", minutes + " min ago");
    const hours = Math.round(minutes / 60);
    if (hours < 24) return t(hours + " saat önce", hours + " h ago");
    return new Date(isoTime).toLocaleDateString(locale);
}

// Readable names for the backend's alert types
const ALERT_NAMES = {
    BURST_HIGH_FLOW: ["Aşırı akış (boru patlaması?)", "Very high flow (burst pipe?)"],
    PRESSURE_DROP: ["Ani basınç düşüşü", "Sudden pressure drop"],
    LOW_PRESSURE: ["Düşük basınç", "Low pressure"],
    CONTINUOUS_FLOW: ["Kesintisiz akış (gizli sızıntı?)", "Non-stop flow (hidden leak?)"],
    NIGHT_FLOW: ["Gece su kullanımı", "Water use at night"],
    PUMP_NO_PRESSURE: ["Pompada basınç yok (susuz çalışma?)", "No pump pressure (running dry?)"],
    TANK_LOW: ["Depo neredeyse boş", "Tank almost empty"],
    PUMP_NOT_STOPPED: ["Pompa durmadı", "Pump did not stop"],
    PUMP_LOCAL_STOP: ["Pompa cihazda durduruldu", "Pump stopped on the device"],
    LOAD_CELL_FAULT: ["Tartı sensörü arızası", "Load cell fault"],
    TANK_LEVEL_MISMATCH: ["Depo seviyesi tutarsız", "Tank level mismatch"]
};
function alertName(type) {
    const names = ALERT_NAMES[type];
    return names ? t(names[0], names[1]) : (type || t("Uyarı", "Alert"));
}

// Readable pump state (the backend sends ON, OFF or UNKNOWN)
function pumpText(state) {
    if (state === "ON") return t("Çalışıyor", "Running");
    if (state === "OFF") return t("Durdu", "Stopped");
    return t("Bilinmiyor", "Unknown");
}
function pumpClass(state) {
    if (state === "ON") return "text-green";
    if (state === "OFF") return "text-red";
    return "text-muted";
}

// Pressure limits (backend defaults: pump_min_pressure_bar, pump_off_max_pressure_bar)
const PUMP_MIN_PRESSURE = 0.05;   // pump on and below this = no pressure
const PUMP_OFF_MAX_PRESSURE = 0.08; // pump off and above this = pump did not stop
const PRESSURE_SCALE_MAX = 0.6;   // the pump gives at most about 0.5 bar

// Device id (the backend may call it "id" or "device_id")
function deviceId(device) {
    if (!device) return null;
    return device.id !== undefined ? device.id : device.device_id;
}

// Sort report buckets from oldest to newest (when they carry a date)
function sortByDate(buckets) {
    const dateOf = function (b) {
        const time = new Date(b.date || b.start || b.period_start || b.label).getTime();
        return isNaN(time) ? null : time;
    };
    if (buckets.every(function (b) { return dateOf(b) !== null; })) {
        return buckets.slice().sort(function (a, b) { return dateOf(a) - dateOf(b); });
    }
    return buckets; // no dates: keep the order they came in
}


/* =========================================================
   2) TALKING TO THE BACKEND
   (the example from FRONTEND_GUIDE.md)
   ========================================================= */
async function api(path, options = {}) {
    const response = await fetch(API + path, {
        ...options,
        headers: {
            "Content-Type": "application/json",
            Authorization: "Bearer " + load("token"), // the login token
            ...(options.headers || {})
        }
    });

    // 401 = token missing or expired → back to the login page
    if (response.status === 401) {
        remove("token");
        location.href = "login.html";
        throw new Error(t("Tekrar giriş yapmalısınız", "Please sign in again"));
    }

    const data = await response.json();
    if (!response.ok) {
        throw new Error(data.error || t("Bir hata oldu", "Something went wrong"));
    }
    return data;
}

// Not signed in? Go to the login page
if (currentPage !== "login" && !load("token")) {
    location.href = "login.html";
}


/* =========================================================
   3) SHARED PARTS ON EVERY PAGE
   ========================================================= */

// --- Red banner at the top when the server can't be reached ---
const banner = document.createElement("div");
banner.className = "connection-banner";
banner.hidden = true;
const pageBox = document.querySelector(".page");
pageBox.insertBefore(banner, pageBox.firstChild);

function showBanner(message) {
    banner.textContent = message || "";
    banner.hidden = !message;
}

// --- Pop-up box for new alerts (disappears after 6 seconds) ---
function showToast(message, severity) {
    const old = document.querySelector(".toast");
    if (old) old.remove(); // one message at a time
    const box = document.createElement("div");
    box.className = "toast" + (severity === "warning" || severity === "success" ? " " + severity : "");
    box.setAttribute("role", "alert");
    box.textContent = message;
    document.body.appendChild(box);
    setTimeout(function () { box.remove(); }, 6000);
}

// --- Red number above "Alerts" in the bottom menu ---
function setNavCount(count) {
    const link = document.querySelector('.bottom-nav a[href="alerts.html"]');
    if (!link) return;
    let badge = link.querySelector(".nav-count");
    if (!badge) {
        badge = document.createElement("span");
        badge.className = "nav-count";
        link.appendChild(badge);
    }
    badge.textContent = count;
    badge.hidden = !count;
}

// --- Show a switch as on or off ---
function setSwitch(button, on) {
    button.classList.toggle("on", !!on);
    button.setAttribute("aria-pressed", on ? "true" : "false");
}

// --- Language buttons (on the Login and Settings pages) ---
const langTr = document.getElementById("lang-tr");
const langEn = document.getElementById("lang-en");
if (langTr && langEn) {
    (lang === "en" ? langEn : langTr).classList.add("selected");
    langTr.addEventListener("click", function () { save("lang", "tr"); location.reload(); });
    langEn.addEventListener("click", function () { save("lang", "en"); location.reload(); });
}

// The device being shown (the first device on the account)
let device = null;


/* =========================================================
   4) LIVE REFRESH: /api/live every 3 seconds
   Runs on every page except login.
   ========================================================= */
let lastAlertId = 0;
let firstLoad = true;
const liveListeners = []; // each page adds a function here to get live updates

async function refreshLive() {
    try {
        const live = await api("/api/live?after_alert_id=" + lastAlertId);
        const devices = pick(live, "devices") || [];
        device = devices[0] || null;

        showBanner(device ? null : t(
            "Hesabınızda henüz cihaz yok. Back end ekibinden cihaz eklemesini isteyin.",
            "No device in your account yet. Ask the backend team to add one."));

        setNavCount(pick(live, "open_alerts") || 0);

        // Pop up only alerts that arrive after the page was opened
        if (!firstLoad) {
            for (const alert of (live.new_alerts || [])) {
                showToast(alertName(alert.type) + " — " + (alert.device_name || "") + ": " + alert.message, alert.severity);
            }
        }
        if (live.last_alert_id !== undefined) lastAlertId = live.last_alert_id;
        firstLoad = false;

        for (const listener of liveListeners) listener(device, live);
    } catch (err) {
        console.warn("Server unreachable", err);
        showBanner(t(
            "Sunucuya ulaşılamıyor. İnternet bağlantınızı ve back end'in çalıştığını kontrol edin.",
            "Server unreachable. Check your connection and that the backend is running."));
        for (const listener of liveListeners) listener(null, null);
    }
}

if (currentPage !== "login" && load("token")) {
    // Start after the page code below has added its listeners
    setTimeout(function () {
        refreshLive();
        setInterval(refreshLive, 3000);
    }, 0);
}


/* =========================================================
   5) LOGIN PAGE
   ========================================================= */
if (currentPage === "login") {
    const form = document.getElementById("login-form");
    const nameField = document.getElementById("name-field");
    const errorText = document.getElementById("login-error");
    const submitBtn = document.getElementById("submit-btn");
    const modeToggle = document.getElementById("mode-toggle");
    const formTitle = document.getElementById("form-title");
    let signUpMode = false; // false = sign in, true = sign up

    document.getElementById("server-address").textContent = API;

    // Switch between "Sign in" and "Sign up"
    modeToggle.addEventListener("click", function () {
        signUpMode = !signUpMode;
        nameField.hidden = !signUpMode;
        errorText.hidden = true;
        formTitle.textContent = signUpMode ? t("Kayıt ol", "Sign up") : t("Giriş yap", "Sign in");
        submitBtn.textContent = formTitle.textContent;
        modeToggle.textContent = signUpMode
            ? t("Hesabın var mı? Giriş yap", "Have an account? Sign in")
            : t("Hesabın yok mu? Kayıt ol", "No account yet? Sign up");
    });

    form.addEventListener("submit", async function (event) {
        event.preventDefault(); // don't reload the page
        errorText.hidden = true;
        submitBtn.disabled = true;

        const body = {
            email: document.getElementById("email").value.trim(),
            password: document.getElementById("password").value
        };
        if (signUpMode) body.name = document.getElementById("name").value.trim();

        try {
            const path = signUpMode ? "/api/auth/register" : "/api/auth/login";
            const response = await fetch(API + path, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body)
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error);

            save("token", data.access_token); // keep the login token
            location.href = "index.html";
        } catch (err) {
            errorText.textContent = err.message === "Failed to fetch"
                ? t("Sunucuya ulaşılamıyor: " + API, "Cannot reach the server: " + API)
                : err.message;
            errorText.hidden = false;
            submitBtn.disabled = false;
        }
    });
}


/* =========================================================
   6) HOME PAGE
   ========================================================= */
if (currentPage === "home") {
    const goal = Number(load("goal")) || 180;
    document.getElementById("goal").textContent = goal;

    // --- Every 3 s: flow, pressure, pump and the status box ---
    liveListeners.push(function (d, live) {
        const box = document.getElementById("status-box");
        const title = document.getElementById("status-title");
        const text = document.getElementById("status-text");
        const pump = document.getElementById("home-pump");

        if (!d) {
            box.className = "status-box inactive";
            title.textContent = t("Veri yok", "No data");
            text.textContent = "";
            return;
        }

        document.getElementById("home-flow").textContent = formatNumber(d.flow_rate);
        document.getElementById("home-pressure").textContent = formatNumber(d.pressure, 2);
        pump.textContent = pumpText(d.pump_state);
        pump.className = "tile-value " + pumpClass(d.pump_state);
        document.getElementById("home-online").textContent = d.online ? t("çevrimiçi", "online") : t("çevrim dışı", "offline");

        const openAlerts = pick(live, "open_alerts") || 0;
        if (!d.online) {
            box.className = "status-box inactive";
            title.textContent = t("Cihaz çevrim dışı", "Device offline");
            text.textContent = t("Sayılar son bilinen değerlerdir.", "Numbers are the last known values.");
        } else if (d.leak_detected || openAlerts > 0) {
            box.className = "status-box danger";
            title.textContent = d.leak_detected ? t("Sızıntı algılandı!", "Leak detected!") : t("Dikkat", "Attention");
            text.textContent = t(openAlerts + " açık uyarı var. Uyarılar sayfasına bakın.",
                openAlerts + " open alert(s). See the Alerts page.");
        } else if (d.pump_state === "OFF") {
            box.className = "status-box inactive";
            title.textContent = t("Pompa durdu", "Pump stopped");
            text.textContent = t("Su akışı durduruldu. Ayarlar'dan yeniden çalıştırabilirsiniz.",
                "Water flow is stopped. You can start it again in Settings.");
        } else {
            box.className = "status-box";
            title.textContent = t("Her şey yolunda", "All good");
            text.textContent = t("Sızıntı yok, pompa çalışıyor", "No leaks, pump running");
        }
    });

    // --- Every 30 s: today's litres and this week vs. last week ---
    async function refreshSummary() {
        try {
            const dashboard = await api("/api/dashboard");
            const today = pick(dashboard, "summary.today_liters", "summary.liters_today", "summary.today", "today_liters");
            document.getElementById("today-liters").textContent = today === null ? "–" : Math.round(today);
            if (today !== null) {
                const percent = Math.round(today / goal * 100);
                document.getElementById("goal-percent").textContent = t("%" + percent, percent + "%");
                document.getElementById("goal-bar").style.width = Math.min(100, percent) + "%";
            }

            const report = await api("/api/reports?period=weekly&count=2");
            const weeks = sortByDate(pick(report, "buckets") || []);
            if (weeks.length >= 2) {
                const lastWeek = weeks[weeks.length - 2].liters;
                const thisWeek = weeks[weeks.length - 1].liters;
                const saved = Math.round(lastWeek - thisWeek);
                const percent = lastWeek > 0 ? Math.round(Math.abs(saved) / lastWeek * 100) : 0;
                const title = document.getElementById("week-title");
                const text = document.getElementById("week-text");
                if (saved >= 0) {
                    title.textContent = t("Bu hafta %" + percent + " daha az su", percent + "% less water this week");
                    text.textContent = t("Geçen haftaya göre yaklaşık " + saved + " litre tasarruf ettiniz.",
                        "You saved about " + saved + " litres compared to last week.");
                } else {
                    title.textContent = t("Bu hafta %" + percent + " daha fazla su", percent + "% more water this week");
                    text.textContent = t("Geçen haftadan yaklaşık " + (-saved) + " litre fazla.",
                        "About " + (-saved) + " litres more than last week.");
                }
            }
        } catch (err) {
            console.warn(err);
        }
    }
    refreshSummary();
    setInterval(refreshSummary, 30000);
}


/* =========================================================
   7) LIVE DATA PAGE
   ========================================================= */
if (currentPage === "live") {
    const chart = document.getElementById("flow-chart");
    let values = []; // last 20 flow readings

    function drawChart() {
        chart.innerHTML = "";
        const max = Math.max(1, ...values);
        values.forEach(function (value, i) {
            const bar = document.createElement("div");
            bar.className = "bar" + (i === values.length - 1 ? " latest" : "");
            bar.style.height = Math.max(2, Math.round(value / max * 100)) + "%";
            chart.appendChild(bar);
        });
    }

    // On first load, take the last 20 points of the past hour
    async function loadHistory() {
        if (!device) return;
        try {
            const data = await api("/api/devices/" + deviceId(device) + "/chart?range=1h");
            values = (data.points || [])
                .map(function (p) { return p.avg_flow_lpm === null ? 0 : p.avg_flow_lpm; })
                .slice(-20);
            drawChart();
        } catch (err) {
            console.warn(err);
        }
    }
    let historyLoaded = false;

    liveListeners.push(function (d) {
        const badge = document.getElementById("live-badge");
        const lastUpdate = document.getElementById("last-update");

        if (!d) {
            badge.className = "badge inactive";
            badge.textContent = t("● Bağlantı yok", "● No connection");
            lastUpdate.textContent = t("Sunucudan veri alınamıyor.", "No data from the server.");
            return;
        }

        if (!historyLoaded) { historyLoaded = true; loadHistory(); }

        // Flow and chart
        document.getElementById("flow").textContent = formatNumber(d.flow_rate);
        values.push(d.flow_rate || 0);
        values = values.slice(-20);
        drawChart();

        // Pressure: marker position (0–0.6 bar) and status word
        const pressure = d.pressure;
        document.getElementById("pressure").textContent = formatNumber(pressure, 2);
        document.getElementById("pressure-marker").style.left =
            Math.min(98, Math.max(0, (pressure || 0) / PRESSURE_SCALE_MAX * 100)) + "%";
        const status = document.getElementById("pressure-status");
        if (d.pump_state === "ON" && pressure < PUMP_MIN_PRESSURE) {
            status.textContent = t("Basınç yok", "No pressure");
            status.className = "text-red";
        } else if (d.pump_state === "OFF" && pressure > PUMP_OFF_MAX_PRESSURE) {
            status.textContent = t("Pompa durmadı?", "Pump still running?");
            status.className = "text-orange";
        } else {
            status.textContent = t("Normal", "Normal");
            status.className = "text-green";
        }

        // Pump, tank and device status
        const pump = document.getElementById("live-pump");
        pump.textContent = pumpText(d.pump_state);
        pump.className = "tile-value " + pumpClass(d.pump_state);

        document.getElementById("live-tank").textContent =
            d.tank_volume_l === null || d.tank_volume_l === undefined ? "–" : formatNumber(d.tank_volume_l) + " L";

        const online = document.getElementById("live-online");
        online.textContent = d.online ? t("Çevrimiçi", "Online") : t("Çevrim dışı", "Offline");
        online.className = "tile-value " + (d.online ? "text-green" : "text-muted");

        badge.className = "badge" + (d.online ? "" : " inactive");
        badge.textContent = d.online ? t("● Canlı", "● Live") : t("● Çevrim dışı", "● Offline");

        const clock = new Date().toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
        lastUpdate.textContent = t("Son güncelleme: " + clock, "Last update: " + clock);

        document.getElementById("device-name").textContent =
            (d.name || "") + (d.location ? " · " + d.location : "");
    });
}


/* =========================================================
   8) HISTORY PAGE
   ========================================================= */
if (currentPage === "history") {
    const dailyBtn = document.getElementById("daily-btn");
    const weeklyBtn = document.getElementById("weekly-btn");
    const DAYS_TR = ["Paz", "Pzt", "Sal", "Çar", "Per", "Cum", "Cmt"];
    const DAYS_EN = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

    async function drawUsage(period) { // period: "daily" or "weekly"
        const count = period === "daily" ? 7 : 4;
        const chart = document.getElementById("usage-chart");
        try {
            const report = await api("/api/reports?period=" + period + "&count=" + count);
            const buckets = sortByDate(pick(report, "buckets") || []);
            chart.innerHTML = "";

            let total = 0;
            let max = 1;
            for (const b of buckets) {
                total += b.liters || 0;
                max = Math.max(max, b.liters || 0);
            }

            buckets.forEach(function (b, i) {
                const column = document.createElement("div");
                column.className = "bar-column";

                const value = document.createElement("span");
                value.className = "bar-label";
                value.textContent = Math.round(b.liters || 0);

                const bar = document.createElement("div");
                bar.className = "bar" + (i === buckets.length - 1 ? " latest" : "");
                bar.style.height = Math.max(2, Math.round((b.liters || 0) / max * 140)) + "px";

                // Label under the bar: day name (daily) or "Wk 1" (weekly)
                const label = document.createElement("span");
                label.className = "bar-label";
                const date = new Date(b.date || b.start || b.period_start || b.label);
                if (period === "daily" && !isNaN(date.getTime())) {
                    label.textContent = t(DAYS_TR[date.getDay()], DAYS_EN[date.getDay()]);
                } else {
                    label.textContent = t((i + 1) + ". hf", "Wk " + (i + 1));
                }

                column.appendChild(value);
                column.appendChild(bar);
                column.appendChild(label);
                chart.appendChild(column);
            });

            document.getElementById("total").textContent = Math.round(total).toLocaleString(locale);
            document.getElementById("daily-average").textContent = Math.round(total / (period === "daily" ? 7 : 28)) + " L";
        } catch (err) {
            chart.innerHTML = "";
            chart.textContent = err.message;
        }
    }

    // "Compared to last week" tile
    async function showWeekChange() {
        try {
            const report = await api("/api/reports?period=weekly&count=2");
            const weeks = sortByDate(pick(report, "buckets") || []);
            if (weeks.length < 2) return;
            const lastWeek = weeks[weeks.length - 2].liters;
            const thisWeek = weeks[weeks.length - 1].liters;
            if (!lastWeek) return;
            const percent = Math.round((lastWeek - thisWeek) / lastWeek * 100);
            document.getElementById("week-change").textContent = percent >= 0
                ? t("%" + percent + " daha az", percent + "% less")
                : t("%" + (-percent) + " daha fazla", (-percent) + "% more");
        } catch (err) {
            console.warn(err);
        }
    }

    dailyBtn.addEventListener("click", function () {
        dailyBtn.classList.add("selected");
        weeklyBtn.classList.remove("selected");
        drawUsage("daily");
    });
    weeklyBtn.addEventListener("click", function () {
        weeklyBtn.classList.add("selected");
        dailyBtn.classList.remove("selected");
        drawUsage("weekly");
    });
    document.getElementById("print-btn").addEventListener("click", function () {
        window.print();
    });

    drawUsage("daily");
    showWeekChange();
}


/* =========================================================
   9) ALERTS PAGE
   ========================================================= */
if (currentPage === "alerts") {
    const card = document.getElementById("alert-card");
    const noAlerts = document.getElementById("no-alerts");
    const list = document.getElementById("alert-list");
    let featured = null; // the alert shown in the red card

    async function loadAlerts() {
        try {
            const response = await api("/api/alerts?limit=50");
            const alerts = Array.isArray(response) ? response : (pick(response, "alerts", "items", "data") || []);

            // Red card: first alert that has not been handled
            featured = alerts.find(function (a) { return !a.acknowledged; }) || null;
            card.hidden = !featured;
            noAlerts.hidden = !!featured;
            if (featured) {
                card.className = "alert-card" + (featured.severity === "warning" ? " warning" : "");
                document.getElementById("alert-title").textContent = "⚠ " + alertName(featured.type);
                document.getElementById("alert-message").textContent =
                    (featured.device_name ? featured.device_name + ": " : "") + featured.message;
                document.getElementById("alert-time").textContent = timeAgo(featured.created_at);
            }

            // Full list
            list.innerHTML = "";
            if (alerts.length === 0) {
                const empty = document.createElement("p");
                empty.className = "muted";
                empty.style.marginTop = "10px";
                empty.textContent = t("Henüz hiç uyarı yok.", "No alerts yet.");
                list.appendChild(empty);
            }
            for (const a of alerts) {
                const row = document.createElement("div");
                row.className = "list-row";

                const dot = document.createElement("span");
                dot.className = "dot" + (a.acknowledged ? "" : " " + a.severity);

                const textBox = document.createElement("div");
                textBox.className = "list-text";
                const title = document.createElement("strong");
                title.textContent = alertName(a.type);
                const detail = document.createElement("p");
                detail.className = "muted";
                detail.textContent = (a.device_name ? a.device_name + ": " : "") + a.message +
                    (a.acknowledged ? t(" · ilgilenildi", " · handled") : "");
                textBox.appendChild(title);
                textBox.appendChild(detail);

                const time = document.createElement("span");
                time.className = "time";
                time.textContent = timeAgo(a.created_at);

                row.appendChild(dot);
                row.appendChild(textBox);
                row.appendChild(time);
                list.appendChild(row);
            }
        } catch (err) {
            list.textContent = err.message;
        }
    }

    // "Stop pump": send OFF to the device the alert came from
    document.getElementById("alert-stop-pump").addEventListener("click", async function () {
        const button = this;
        const id = (featured && featured.device_id) || deviceId(device);
        if (!id) return;
        button.disabled = true;
        try {
            await api("/api/devices/" + id + "/pump", { method: "POST", body: JSON.stringify({ action: "OFF" }) });
            button.textContent = t("Durdurma komutu gönderildi", "Stop command sent");
        } catch (err) {
            showToast(err.message);
            button.disabled = false;
        }
    });

    // "Mark as handled"
    document.getElementById("alert-ack").addEventListener("click", async function () {
        if (!featured) return;
        try {
            await api("/api/alerts/" + featured.id + "/acknowledge", { method: "POST" });
            loadAlerts();
        } catch (err) {
            showToast(err.message);
        }
    });

    // "Mark all as handled"
    document.getElementById("ack-all").addEventListener("click", async function () {
        try {
            await api("/api/alerts/acknowledge-all", { method: "POST" });
            loadAlerts();
        } catch (err) {
            showToast(err.message);
        }
    });

    // Reload the list when a new alert arrives
    let seenAlertId = null;
    liveListeners.push(function (d, live) {
        if (live && live.last_alert_id !== seenAlertId) {
            seenAlertId = live.last_alert_id;
            loadAlerts();
        }
    });

    loadAlerts();
}


/* =========================================================
   10) SETTINGS PAGE
   ========================================================= */
if (currentPage === "settings") {
    const pumpBtn = document.getElementById("pump-btn");
    const pumpStatus = document.getElementById("pump-status");
    let pending = null; // { target: "OFF", since: time } while waiting for the device

    // --- Pump: show the real state every 3 s ---
    liveListeners.push(function (d) {
        if (!d) {
            pumpBtn.disabled = true;
            return;
        }
        pumpStatus.textContent = pumpText(d.pump_state);
        pumpStatus.className = pumpClass(d.pump_state);

        // Still waiting for a command?
        if (pending) {
            if (d.pump_state === pending.target) {
                pending = null; // the device did it
            } else if (Date.now() - pending.since > 20000) {
                pending = null; // nothing after 20 seconds
                showToast(t("Cihaz komutu uygulamadı. Cihazın açık ve bağlı olduğunu kontrol edin.",
                    "The device did not carry out the command. Check that it is on and connected."), "warning");
            } else {
                pumpBtn.disabled = true;
                pumpBtn.textContent = pending.target === "OFF" ? t("Durduruluyor…", "Stopping…") : t("Çalıştırılıyor…", "Starting…");
                return;
            }
        }

        pumpBtn.disabled = !d.online;
        if (d.pump_state === "ON") {
            pumpBtn.textContent = t("Pompayı durdur", "Stop pump");
            pumpBtn.className = "btn-red";
        } else {
            pumpBtn.textContent = t("Pompayı çalıştır", "Start pump");
            pumpBtn.className = "btn-green";
        }
        if (!d.online) pumpBtn.textContent = t("Cihaz çevrim dışı", "Device offline");
    });

    pumpBtn.addEventListener("click", async function () {
        if (!device) return;
        const action = device.pump_state === "ON" ? "OFF" : "ON";
        pumpBtn.disabled = true;
        try {
            await api("/api/devices/" + deviceId(device) + "/pump", { method: "POST", body: JSON.stringify({ action: action }) });
            pending = { target: action, since: Date.now() };
            pumpBtn.textContent = action === "OFF" ? t("Durduruluyor…", "Stopping…") : t("Çalıştırılıyor…", "Starting…");
        } catch (err) {
            showToast(err.message);
            pumpBtn.disabled = false;
        }
    });

    // --- Device settings switches (saved on the backend) ---
    // Each switch is linked to one setting name in the backend.
    const deviceSwitches = [
        { button: document.getElementById("auto-stop-switch"), setting: "auto_pump_stop" },
        { button: document.getElementById("dry-run-switch"), setting: "dry_run_protection" }
    ];
    let deviceSettingsLoaded = false;
    liveListeners.push(async function (d) {
        if (!d || deviceSettingsLoaded) return;
        deviceSettingsLoaded = true;
        try {
            const details = await api("/api/devices/" + deviceId(d));
            for (const s of deviceSwitches) {
                const value = pick(details, "settings." + s.setting);
                setSwitch(s.button, value === null ? true : value); // both default to on
            }
        } catch (err) {
            console.warn(err);
        }
    });
    for (const s of deviceSwitches) {
        s.button.addEventListener("click", async function () {
            if (!device) return;
            const on = !s.button.classList.contains("on");
            setSwitch(s.button, on);
            const settings = {};
            settings[s.setting] = on;
            try {
                await api("/api/devices/" + deviceId(device), { method: "PATCH", body: JSON.stringify({ settings: settings }) });
            } catch (err) {
                setSwitch(s.button, !on); // failed: put it back
                showToast(err.message);
            }
        });
    }

    // --- E-mail alerts and account (/api/auth/me) ---
    const emailSwitch = document.getElementById("email-switch");
    (async function () {
        try {
            const me = await api("/api/auth/me");
            setSwitch(emailSwitch, pick(me, "notify_email", "user.notify_email"));
            document.getElementById("account-email").textContent = pick(me, "email", "user.email") || "";
        } catch (err) {
            console.warn(err);
        }
    })();
    emailSwitch.addEventListener("click", async function () {
        const on = !emailSwitch.classList.contains("on");
        setSwitch(emailSwitch, on);
        try {
            await api("/api/auth/me", { method: "PATCH", body: JSON.stringify({ notify_email: on }) });
        } catch (err) {
            setSwitch(emailSwitch, !on);
            showToast(err.message);
        }
    });

    // --- Sign out ---
    document.getElementById("logout-btn").addEventListener("click", function () {
        remove("token");
        location.href = "login.html";
    });

    // --- Daily goal (saved on this device only) ---
    let goal = Number(load("goal")) || 180;
    const goalText = document.getElementById("goal");
    goalText.textContent = goal;
    document.getElementById("goal-down").addEventListener("click", function () {
        goal = Math.max(50, goal - 10);
        goalText.textContent = goal;
        save("goal", goal);
    });
    document.getElementById("goal-up").addEventListener("click", function () {
        goal = goal + 10;
        goalText.textContent = goal;
        save("goal", goal);
    });

    // --- Dark mode ---
    const darkSwitch = document.getElementById("dark-switch");
    setSwitch(darkSwitch, document.body.classList.contains("dark"));
    darkSwitch.addEventListener("click", function () {
        const on = !darkSwitch.classList.contains("on");
        setSwitch(darkSwitch, on);
        document.body.classList.toggle("dark", on);
        save("theme", on ? "dark" : "light");
    });
}



/* =========================================================
   11) LIVE DATA PAGE: "FILLED THE TANK?" BOX
   The backend estimates the water in the tank. After each
   refill we tell it how many litres are in it:
   POST /api/devices/<id>/tank  {"volume_l": 10}
   ========================================================= */
if (currentPage === "live") {
    const tankCard = document.getElementById("tank-card");
    const tankInput = document.getElementById("tank-input");
    const tankSave = document.getElementById("tank-save");
    let capacity = 10; // tank size in litres (backend setting: tank_capacity_l)
    let tankSettingsLoaded = false;

    // Litres without a needless ",0" (10 → "10", 9.5 → "9,5")
    function litresText(value) {
        return formatNumber(value, value % 1 === 0 ? 0 : 1);
    }

    // Once the device is known, read its tank settings
    liveListeners.push(async function (d) {
        if (!d || tankSettingsLoaded) return;
        tankSettingsLoaded = true;
        try {
            const details = await api("/api/devices/" + deviceId(d));
            capacity = pick(details, "settings.tank_capacity_l") || 10;
            const source = pick(details, "settings.tank_level_source");
            document.getElementById("tank-capacity").textContent = litresText(capacity);
            tankInput.value = litresText(capacity); // most refills fill it to the top
            tankCard.hidden = source === "load_cell"; // a scale weighs the tank: no box needed
        } catch (err) {
            console.warn(err);
        }
    });

    tankSave.addEventListener("click", async function () {
        if (!device) return;
        const litres = Number(String(tankInput.value).trim().replace(",", ".")); // accept 9,5 and 9.5
        if (tankInput.value === "" || isNaN(litres) || litres < 0 || litres > capacity) {
            showToast(t("0 ile " + litresText(capacity) + " litre arasında bir sayı yazın.",
                "Enter a number between 0 and " + litresText(capacity) + " litres."), "warning");
            return;
        }
        tankSave.disabled = true;
        try {
            const answer = await api("/api/devices/" + deviceId(device) + "/tank", {
                method: "POST",
                body: JSON.stringify({ volume_l: litres })
            });
            const saved = pick(answer, "tank_volume_est_l");
            document.getElementById("live-tank").textContent = formatNumber(saved === null ? litres : saved) + " L";
            showToast(t("Kaydedildi: depoda " + litresText(litres) + " litre su var.",
                "Saved: " + litresText(litres) + " litres in the tank."), "success");
        } catch (err) {
            showToast(err.message);
        }
        tankSave.disabled = false;
    });
}