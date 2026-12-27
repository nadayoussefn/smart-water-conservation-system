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

// Printing (Print / save as PDF, or Ctrl+P): print in light colours,
// because dark text colours on white paper are hard to read
window.addEventListener("beforeprint", function() {
    if (document.body.classList.contains("dark")) {
        document.body.classList.remove("dark");
        document.body.dataset.printedDark = "yes";
    }
});
window.addEventListener("afterprint", function() {
    if (document.body.dataset.printedDark === "yes") {
        document.body.classList.add("dark");
        delete document.body.dataset.printedDark;
    }
});

// English is the default; Turkish can be chosen on Login or in Settings
const lang = load("lang") || "en";
document.documentElement.lang = lang;
if (lang === "en") {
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

// Litres with one decimal (0,4) so small amounts don't round to 0.
// Big numbers (100 and up) without decimals, so the labels stay short.
function litresText(value) {
    if (value === null || value === undefined || isNaN(value)) return "–";
    return formatNumber(value, Math.abs(value) < 100 ? 1 : 0);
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
    TANK_LEVEL_MISMATCH: ["Depo seviyesi tutarsız", "Tank level mismatch"],
    LEAK_DETECTED: ["Kaçak var", "Leak detected"],
    LEAK_SUSPECTED: ["Kaçak olabilir", "Possible leak"],
    PRESSURE_SENSOR_FAULT: ["Basınç sensörü arızası", "Pressure sensor fault"]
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

// Our tank (a bottle) holds 5 L. Used until the server sends its own size.
const TANK_LITRES = 5;

// Daily water goal when none is saved yet: one full tank
const DEFAULT_GOAL = TANK_LITRES;

// Pressure limits (backend defaults: pump_min_pressure_bar, pump_off_max_pressure_bar)
const PUMP_MIN_PRESSURE = 0.05;   // pump on and below this = no pressure
const PUMP_OFF_MAX_PRESSURE = 0.08; // pump off and above this = pump did not stop
const PRESSURE_SCALE_MAX = 0.6;   // the pump gives at most about 0.5 bar

// Estimated leak (backend defaults: leak_warn_lpm, leak_alarm_lpm)
const LEAK_WARN = 0.6;  // L/min: possible leak
const LEAK_ALARM = 1.4; // L/min: leak, the pump stops

// The leak amount is an estimate: null = unknown (not calibrated, pump off
// or just started). Unknown is shown as "–", never as 0.
function leakKnown(d) {
    return d && d.leak_flow_est_lpm !== null && d.leak_flow_est_lpm !== undefined;
}
function leakClass(d) {
    if (!leakKnown(d)) return "text-muted";
    if (d.leak_flow_est_lpm >= LEAK_ALARM) return "text-red";
    if (d.leak_flow_est_lpm >= LEAK_WARN) return "text-orange";
    return "text-green";
}
// Short line that explains an empty leak value
function leakNote(d) {
    if (!d) return "";
    if (d.leak_calibrated === false) {
        return t("Kaçak ayarı yapılmadı, bu yüzden miktar hesaplanamıyor.",
            "Leak calibration has not been done, so the amount can't be worked out.");
    }
    if (d.leak_calibrated === true && !leakKnown(d)) {
        return t("Miktar pompa çalışırken hesaplanır.", "The amount is worked out while the pump is running.");
    }
    if (leakKnown(d)) {
        return t("Su dengesinden hesaplanan tahmini değer.", "An estimate worked out from the water balance.");
    }
    return ""; // older server without these fields
}

// Device id (the backend may call it "id" or "device_id")
function deviceId(device) {
    if (!device) return null;
    return device.id !== undefined ? device.id : device.device_id;
}

// Sort report buckets from oldest to newest (when they carry a date)
function sortByDate(buckets) {
    const dateOf = function(b) {
        const time = new Date(b.date || b.start || b.period_start || b.label).getTime();
        return isNaN(time) ? null : time;
    };
    if (buckets.every(function(b) { return dateOf(b) !== null; })) {
        return buckets.slice().sort(function(a, b) { return dateOf(a) - dateOf(b); });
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
    setTimeout(function() { box.remove(); }, 6000);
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
    langTr.addEventListener("click", function() { save("lang", "tr"); location.reload(); });
    langEn.addEventListener("click", function() { save("lang", "en"); location.reload(); });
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
    setTimeout(function() {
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
    modeToggle.addEventListener("click", function() {
        signUpMode = !signUpMode;
        nameField.hidden = !signUpMode;
        errorText.hidden = true;
        formTitle.textContent = signUpMode ? t("Kayıt ol", "Sign up") : t("Giriş yap", "Sign in");
        submitBtn.textContent = formTitle.textContent;
        modeToggle.textContent = signUpMode
            ? t("Hesabın var mı? Giriş yap", "Have an account? Sign in")
            : t("Hesabın yok mu? Kayıt ol", "No account yet? Sign up");
    });

    form.addEventListener("submit", async function(event) {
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
    const goal = Number(load("goal")) || DEFAULT_GOAL;
    document.getElementById("goal").textContent = goal;

    // --- Every 3 s: flow, pressure, pump and the status box ---
    liveListeners.push(function(d, live) {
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

        // Estimated leak: "–" when unknown, never 0
        const leak = document.getElementById("home-leak");
        leak.textContent = leakKnown(d) ? formatNumber(d.leak_flow_est_lpm) + " " + t("L/dk", "L/min") : "–";
        leak.className = leakClass(d);
        document.getElementById("home-leak-note").textContent = leakNote(d);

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
            document.getElementById("today-liters").textContent = litresText(today);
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
                const saved = lastWeek - thisWeek;
                const percent = Math.round(Math.abs(saved) / lastWeek * 100);
                const amount = litresText(Math.abs(saved));
                const title = document.getElementById("week-title");
                const text = document.getElementById("week-text");
                if (!lastWeek) {
                    // Nothing used last week: there is nothing to compare with
                    title.textContent = t("Bu haftaki tüketim: " + litresText(thisWeek) + " litre",
                        "This week: " + litresText(thisWeek) + " litres");
                    text.textContent = t("Karşılaştırma için geçen haftaya ait veri yok.",
                        "No data from last week to compare with.");
                } else if (saved >= 0) {
                    title.textContent = t("Bu hafta %" + percent + " daha az su", percent + "% less water this week");
                    text.textContent = t("Geçen haftaya göre yaklaşık " + amount + " litre tasarruf ettiniz.",
                        "You saved about " + amount + " litres compared to last week.");
                } else {
                    title.textContent = t("Bu hafta %" + percent + " daha fazla su", percent + "% more water this week");
                    text.textContent = t("Geçen haftadan yaklaşık " + amount + " litre fazla.",
                        "About " + amount + " litres more than last week.");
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
        values.forEach(function(value, i) {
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
                .map(function(p) { return p.avg_flow_lpm === null ? 0 : p.avg_flow_lpm; })
                .slice(-20);
            drawChart();
        } catch (err) {
            console.warn(err);
        }
    }
    let historyLoaded = false;

    liveListeners.push(function(d) {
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

        // Return line: water flowing back to the tank ("–" if not sent)
        document.getElementById("return-flow").textContent =
            d.return_flow_lpm === null || d.return_flow_lpm === undefined
                ? "–" : formatNumber(d.return_flow_lpm) + " " + t("L/dk", "L/min");

        // Estimated leak and a word for its level
        document.getElementById("leak-flow").textContent = leakKnown(d) ? formatNumber(d.leak_flow_est_lpm) : "–";
        const leakLevel = document.getElementById("leak-level");
        leakLevel.className = leakClass(d);
        if (!leakKnown(d)) leakLevel.textContent = "";
        else if (d.leak_flow_est_lpm >= LEAK_ALARM) leakLevel.textContent = t("Kaçak var", "Leak");
        else if (d.leak_flow_est_lpm >= LEAK_WARN) leakLevel.textContent = t("Kaçak olabilir", "Possible leak");
        else leakLevel.textContent = t("Normal", "Normal");
        document.getElementById("leak-note").textContent = leakNote(d);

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

    // --- Last 24 hours: uptime, leaked water, pump running time and energy ---
    // GET /api/devices/<id>/status, every 30 s. Missing values stay "–".
    function show(id, text) { document.getElementById(id).textContent = text; }
    function numberOrDash(value, decimals, unit) {
        return value === null || value === undefined ? "–" : formatNumber(value, decimals) + unit;
    }
    async function refreshStatus() {
        if (!device) return;
        try {
            const status = await api("/api/devices/" + deviceId(device) + "/status");
            const get = function(path) { // like pick, without console warnings
                let v = status;
                for (const part of path.split(".")) v = v === null || v === undefined ? v : v[part];
                return v;
            };

            const uptime = get("uptime.uptime_percent");
            const uptimeBox = document.getElementById("uptime");
            uptimeBox.textContent = uptime === null || uptime === undefined ? "–"
                : t("%" + formatNumber(uptime), formatNumber(uptime) + "%");
            uptimeBox.className = "tile-value" + (uptime === null || uptime === undefined ? "" : (uptime >= 95 ? " text-green" : " text-orange"));

            show("leak-24h", numberOrDash(get("leak.volume_24h_l"), 1, " L"));

            const minutes = get("pump_runtime.runtime_minutes");
            show("pump-runtime", numberOrDash(minutes, minutes < 10 ? 1 : 0, " " + t("dk", "min")));
            const energy = get("pump_runtime.energy_wh");
            show("pump-energy", numberOrDash(energy, energy < 10 ? 1 : 0, " Wh"));
        } catch (err) {
            console.warn("Status not available", err);
        }
    }
    let statusStarted = false;
    liveListeners.push(function(d) {
        if (!d || statusStarted) return;
        statusStarted = true;
        refreshStatus();
        setInterval(refreshStatus, 30000);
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

            buckets.forEach(function(b, i) {
                const column = document.createElement("div");
                column.className = "bar-column";

                const value = document.createElement("span");
                value.className = "bar-label";
                value.textContent = litresText(b.liters || 0);
                if (b.cost !== undefined && b.cost !== null) {
                    column.title = formatNumber(b.cost, 2) + " TL"; // shown when the mouse is over the bar
                }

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

            document.getElementById("total").textContent = litresText(total);
            document.getElementById("daily-average").textContent = litresText(total / (period === "daily" ? 7 : 28)) + " L";

            // Water cost (TL) for the period shown
            const summary = report.summary || {};
            let cost = summary.total_cost;
            if ((cost === undefined || cost === null) && buckets.length && buckets.every(function(b) { return typeof b.cost === "number"; })) {
                cost = buckets.reduce(function(sum, b) { return sum + b.cost; }, 0);
            }
            document.getElementById("total-cost").textContent =
                cost === undefined || cost === null ? "–" : formatNumber(cost, 2) + " TL";

            // Savings compared with the usage before the system (only when it is set)
            const savedBox = document.getElementById("saved");
            const savedNote = document.getElementById("saved-note");
            const savedLitres = summary.total_saved_liters;
            if (savedLitres === undefined || savedLitres === null) {
                savedBox.textContent = "–";
                savedBox.className = "tile-value";
                savedNote.textContent = t("Ayarlar'dan önceki tüketimi girin", "Set the earlier usage in Settings");
            } else {
                savedBox.textContent = litresText(savedLitres) + " L";
                savedBox.className = "tile-value " + (savedLitres >= 0 ? "text-green" : "text-red");
                const savedCost = summary.total_saved_cost;
                savedNote.textContent = savedCost === undefined || savedCost === null ? "" : "≈ " + formatNumber(savedCost, 2) + " TL";
            }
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

    dailyBtn.addEventListener("click", function() {
        dailyBtn.classList.add("selected");
        weeklyBtn.classList.remove("selected");
        drawUsage("daily");
    });
    weeklyBtn.addEventListener("click", function() {
        weeklyBtn.classList.add("selected");
        dailyBtn.classList.remove("selected");
        drawUsage("weekly");
    });
    document.getElementById("print-btn").addEventListener("click", function() {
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
            featured = alerts.find(function(a) { return !a.acknowledged; }) || null;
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
    document.getElementById("alert-stop-pump").addEventListener("click", async function() {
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
    document.getElementById("alert-ack").addEventListener("click", async function() {
        if (!featured) return;
        try {
            await api("/api/alerts/" + featured.id + "/acknowledge", { method: "POST" });
            loadAlerts();
        } catch (err) {
            showToast(err.message);
        }
    });

    // "Mark all as handled"
    document.getElementById("ack-all").addEventListener("click", async function() {
        try {
            await api("/api/alerts/acknowledge-all", { method: "POST" });
            loadAlerts();
        } catch (err) {
            showToast(err.message);
        }
    });

    // Reload the list when a new alert arrives
    let seenAlertId = null;
    liveListeners.push(function(d, live) {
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
    liveListeners.push(function(d) {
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

    pumpBtn.addEventListener("click", async function() {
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
    liveListeners.push(async function(d) {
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
        s.button.addEventListener("click", async function() {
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
    (async function() {
        try {
            const me = await api("/api/auth/me");
            setSwitch(emailSwitch, pick(me, "notify_email", "user.notify_email"));
            document.getElementById("account-email").textContent = pick(me, "email", "user.email") || "";
        } catch (err) {
            console.warn(err);
        }
    })();
    emailSwitch.addEventListener("click", async function() {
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
    document.getElementById("logout-btn").addEventListener("click", function() {
        remove("token");
        location.href = "login.html";
    });

    // --- Daily goal (saved on this device only) ---
    // Steps of 1 L up to 20 L (our tank holds 5 L), then steps of 10 L. Lowest: 1 L.
    let goal = Number(load("goal")) || DEFAULT_GOAL;
    const goalText = document.getElementById("goal");
    goalText.textContent = goal;
    document.getElementById("goal-down").addEventListener("click", function() {
        goal = Math.max(1, goal <= 20 ? goal - 1 : goal - 10);
        goalText.textContent = goal;
        save("goal", goal);
    });
    document.getElementById("goal-up").addEventListener("click", function() {
        goal = goal < 20 ? goal + 1 : goal + 10;
        goalText.textContent = goal;
        save("goal", goal);
    });

    // --- Usage before the system (device setting baseline_daily_liters) ---
    // The backend compares usage with it to work out the savings.
    const baselineInput = document.getElementById("baseline-input");
    const baselineSave = document.getElementById("baseline-save");
    let baselineLoaded = false;
    liveListeners.push(async function(d) {
        if (!d || baselineLoaded) return;
        baselineLoaded = true;
        try {
            const details = await api("/api/devices/" + deviceId(d));
            const value = details.settings ? details.settings.baseline_daily_liters : null;
            baselineInput.value = value === null || value === undefined ? "" : formatNumber(value, value % 1 === 0 ? 0 : 1);
        } catch (err) {
            console.warn(err);
        }
    });
    baselineSave.addEventListener("click", async function() {
        if (!device) return;
        const text = String(baselineInput.value).trim();
        const litres = text === "" ? null : Number(text.replace(",", ".")); // empty = no savings report
        if (litres !== null && (isNaN(litres) || litres <= 0)) {
            showToast(t("0'dan büyük bir sayı yazın ya da kutuyu boş bırakın.",
                "Enter a number above 0, or leave the box empty."), "warning");
            return;
        }
        baselineSave.disabled = true;
        try {
            await api("/api/devices/" + deviceId(device), {
                method: "PATCH",
                body: JSON.stringify({ settings: { baseline_daily_liters: litres } })
            });
            showToast(litres === null
                ? t("Kaydedildi: tasarruf gösterilmeyecek.", "Saved: savings will not be shown.")
                : t("Kaydedildi: günde " + formatNumber(litres, litres % 1 === 0 ? 0 : 1) + " litre.",
                    "Saved: " + formatNumber(litres, litres % 1 === 0 ? 0 : 1) + " litres a day."), "success");
        } catch (err) {
            showToast(err.message);
        }
        baselineSave.disabled = false;
    });

    // --- Tank size (device setting tank_capacity_l) ---
    // The server uses it for the tank estimate and the "Filled the tank?" box.
    const tankSizeInput = document.getElementById("tank-size-input");
    const tankSizeSave = document.getElementById("tank-size-save");
    let tankSizeLoaded = false;
    liveListeners.push(async function(d) {
        if (!d || tankSizeLoaded) return;
        tankSizeLoaded = true;
        try {
            const details = await api("/api/devices/" + deviceId(d));
            const value = details.settings ? details.settings.tank_capacity_l : null;
            if (value !== null && value !== undefined) {
                tankSizeInput.value = formatNumber(value, value % 1 === 0 ? 0 : 1);
            }
        } catch (err) {
            console.warn(err);
        }
    });
    tankSizeSave.addEventListener("click", async function() {
        if (!device) return;
        const litres = Number(String(tankSizeInput.value).trim().replace(",", "."));
        if (String(tankSizeInput.value).trim() === "" || isNaN(litres) || litres < 0.1 || litres > 1000) {
            showToast(t("0,1 ile 1000 arasında bir litre değeri yazın.",
                "Enter a number of litres between 0.1 and 1000."), "warning");
            return;
        }
        tankSizeSave.disabled = true;
        try {
            await api("/api/devices/" + deviceId(device), {
                method: "PATCH",
                body: JSON.stringify({ settings: { tank_capacity_l: litres } })
            });
            showToast(t("Kaydedildi: depo " + formatNumber(litres, litres % 1 === 0 ? 0 : 1) + " litre.",
                "Saved: the tank holds " + formatNumber(litres, litres % 1 === 0 ? 0 : 1) + " litres."), "success");
        } catch (err) {
            showToast(err.message);
        }
        tankSizeSave.disabled = false;
    });

    // --- Dark mode ---
    const darkSwitch = document.getElementById("dark-switch");
    setSwitch(darkSwitch, document.body.classList.contains("dark"));
    darkSwitch.addEventListener("click", function() {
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
   POST /api/devices/<id>/tank  {"volume_l": 5}
   ========================================================= */
if (currentPage === "live") {
    const tankCard = document.getElementById("tank-card");
    const tankInput = document.getElementById("tank-input");
    const tankSave = document.getElementById("tank-save");
    let capacity = TANK_LITRES; // tank size in litres (backend setting: tank_capacity_l)
    let tankSettingsLoaded = false;

    // Litres without a needless ",0" (5 → "5", 4.5 → "4,5")
    function tankLitres(value) {
        return formatNumber(value, value % 1 === 0 ? 0 : 1);
    }

    // Once the device is known, read its tank settings
    liveListeners.push(async function(d) {
        if (!d || tankSettingsLoaded) return;
        tankSettingsLoaded = true;
        try {
            const details = await api("/api/devices/" + deviceId(d));
            capacity = pick(details, "settings.tank_capacity_l") || TANK_LITRES;
            const source = pick(details, "settings.tank_level_source");
            document.getElementById("tank-capacity").textContent = tankLitres(capacity);
            tankInput.value = tankLitres(capacity); // most refills fill it to the top
            tankCard.hidden = source === "load_cell"; // a scale weighs the tank: no box needed
        } catch (err) {
            console.warn(err);
        }
    });

    tankSave.addEventListener("click", async function() {
        if (!device) return;
        const litres = Number(String(tankInput.value).trim().replace(",", ".")); // accept 9,5 and 9.5
        if (tankInput.value === "" || isNaN(litres) || litres < 0 || litres > capacity) {
            showToast(t("0 ile " + tankLitres(capacity) + " litre arasında bir sayı yazın.",
                "Enter a number between 0 and " + tankLitres(capacity) + " litres."), "warning");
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
            showToast(t("Kaydedildi: depoda " + tankLitres(litres) + " litre su var.",
                "Saved: " + tankLitres(litres) + " litres in the tank."), "success");
        } catch (err) {
            showToast(err.message);
        }
        tankSave.disabled = false;
    });
}