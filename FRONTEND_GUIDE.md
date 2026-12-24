# Frontend guide (website)

Send this to the frontend team. The backend is a REST API that returns JSON.
It works with any website stack (plain HTML/JS, React, Vue...). CORS is enabled.

**Base URL:** `http://<backend-PC-IP>:5000` during development.
All endpoint details are in `README.md`, sections 5 to 7, and `docs/API_CHANGES.md`.
The finished website is in `frontend/`.

## 1. Login and keep the token

```js
const API = "http://localhost:5000";

async function login(email, password) {
  const r = await fetch(`${API}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  const data = await r.json();
  if (!r.ok) throw new Error(data.error);      // e.g. "Wrong email or password"
  localStorage.setItem("token", data.access_token);
  return data.user;
}

// Use this for every other call
async function api(path, options = {}) {
  const r = await fetch(`${API}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${localStorage.getItem("token")}`,
      ...(options.headers || {}),
    },
  });
  if (r.status === 401) { localStorage.removeItem("token"); location.href = "/login.html"; return; }
  const data = await r.json();
  if (!r.ok) throw new Error(data.error);
  return data;
}
```

Register is the same with `POST /api/auth/register` and `{name, email, password}`.

## 2. Live updates by refreshing every 3 seconds

`GET /api/live` is small and fast, built for this. Pass the last alert id you
have seen, and you get back only alerts that are new, so you can show a popup once.

```js
let lastAlertId = 0;
let firstLoad = true;

async function refresh() {
  try {
    const live = await api(`/api/live?after_alert_id=${lastAlertId}`);
    for (const d of live.devices) {
      // update the device card: d.flow_rate, d.pressure, d.pump_state, d.tank_volume_l, d.online, d.leak_detected
    }
    document.querySelector("#alert-badge").textContent = live.open_alerts;
    if (!firstLoad) {
      for (const a of live.new_alerts) showPopup(`${a.device_name}: ${a.message}`, a.severity);
    }
    lastAlertId = live.last_alert_id;
    firstLoad = false;
  } catch (e) {
    console.warn("Server unreachable", e);     // show an "offline" banner
  }
}

refresh();
setInterval(refresh, 3000);
```

Use `GET /api/dashboard` for the bigger numbers (litres today / this week / this
month, recent alerts). Refreshing that one every 30 seconds is enough.

## 3. Charts

`GET /api/devices/<id>/chart?range=1h|6h|24h|7d|30d` returns points that are ready to plot.
Empty time slots have `null` values, so the line shows a gap when the device was offline.

| range | one point per |
|---|---|
| 1h | 1 minute |
| 6h | 5 minutes |
| 24h | 15 minutes |
| 7d | 1 hour |
| 30d | 6 hours |

Example with [Chart.js](https://www.chartjs.org/):

```html
<canvas id="flowChart"></canvas>
<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<script>
async function drawChart(deviceId, range = "24h") {
  const c = await api(`/api/devices/${deviceId}/chart?range=${range}`);
  new Chart(document.getElementById("flowChart"), {
    type: "line",
    data: {
      labels: c.points.map(p => new Date(p.time).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})),
      datasets: [
        { label: "Flow (L/min)", data: c.points.map(p => p.avg_flow_lpm), yAxisID: "y" },
        { label: "Pressure (bar)", data: c.points.map(p => p.avg_pressure_bar), yAxisID: "y1" },
      ],
    },
    options: { spanGaps: false, scales: { y: { position: "left" }, y1: { position: "right" } } },
  });
}
</script>
```

For usage bar charts (litres per day/week/month and savings), use
`GET /api/devices/<id>/reports?period=daily&count=7` and plot `buckets[].liters`
(and `saved_liters` if a baseline is set). `GET /api/reports` is the same for all devices together.

## 4. Pump buttons

```js
async function setPump(deviceId, action) {        // "ON" or "OFF"
  await api(`/api/devices/${deviceId}/pump`, { method: "POST", body: JSON.stringify({ action }) });
  // The ESP32 runs it on its next report (about 2 s). The next refresh() shows the new pump_state.
}
```

Show "Stopping..." until `pump_state` changes, and give up after about 20 s: the board can refuse a
command (relay not configured, or an ON that was sent while the board was switched off).
`GET /api/devices/<id>/status` shows a `pending_command` while it is waiting. An `ON` is dropped after 30 s.

## 5. Alerts page

- List: `GET /api/alerts?limit=50` (filters: `acknowledged=false`, `severity=critical`, `device_id=1`)
- Acknowledge button: `POST /api/alerts/<id>/acknowledge`
- "Mark all as read": `POST /api/alerts/acknowledge-all`
- Colour by `severity`: `critical` = red, `warning` = orange.

## 6. Suggested pages and the endpoints they use

| Page | Endpoints |
|---|---|
| Login / Register | `POST /api/auth/login`, `POST /api/auth/register` |
| Dashboard | `GET /api/live` (every 3 s), `GET /api/dashboard` (every 30 s) |
| Device detail | `GET /api/devices/<id>`, `/chart`, `/status`, pump buttons |
| Readings table | `GET /api/devices/<id>/readings?limit=50&offset=0` |
| Alerts | `GET /api/alerts`, acknowledge |
| Reports | `GET /api/reports?period=daily|weekly|monthly` or per device |
| Device settings | `PATCH /api/devices/<id>` with `{"settings": {...}}` |
| Add device | `POST /api/devices` (show the `api_key` once, so it can be put on the ESP32) |
| Profile | `GET/PATCH /api/auth/me` (name, email notifications on/off, password) |

## 7. Notes

- Times are UTC with `Z`; `new Date(value)` converts them to the browser's local time.
  Chart `time` values already include the Istanbul offset.
- Every error is `{"error": "message"}`, so you can show `data.error` directly.
- Units: flow L/min, pressure bar, volume litres, cost TRY.
