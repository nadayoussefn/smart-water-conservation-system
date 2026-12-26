# Water Monitor – Front End

**Live app:** https://nadayoussefn.github.io/smart-water-conservation-system/frontend/login.html

<img src="qr-code.png" alt="QR code that opens the app" width="220">

The web app of the Smart Water Conservation System (P04). It shows water use live, estimates leaks, lists alerts, shows water cost and savings, and lets you start and stop the pump remotely. It works on phones and computers, with nothing to install.

## Pages

| File | Page | What it shows |
| --- | --- | --- |
| `login.html` | Login | Sign in, sign up, EN/TR switch |
| `index.html` | Home | Today's usage and daily goal, status box, flow, pressure, pump, estimated leak, this week vs. last week |
| `live.html` | Live Data | Flow chart refreshed every 3 seconds, return line flow, pressure gauge, estimated leak, pump, tank, device status, last 24 hours (uptime, water leaked, pump running time and energy), "Filled the tank?" box |
| `history.html` | Usage History | Last 7 days and last 4 weeks charts, change from last week, water cost (TL), savings, print/PDF |
| `alerts.html` | Alerts | Newest open alert, stop pump, mark alerts as handled, all alerts |
| `settings.html` | Settings | Start/stop pump, automatic protection, e-mail alerts, daily goal, usage before the system (for savings), tank size, dark mode, language, sign out |
| `twin.html` | Simulation | 3D water twin of the Engineering Building: create faults, leak detective, lab. No account needed, not connected to the real device |
| `building.html` | Whole building | Simulation with 8 flats and the night race game. No account needed |

Other files:

- `style.css`: Colours and layout of every page, dark mode included.
- `script.js`: The logic of every page and all communication with the backend.
- `qr-code.png`: QR code that opens the app.

## How it works

- Plain HTML, CSS and JavaScript. No build step and nothing to install.
- Live data is fetched every 3 seconds (`/api/live`), summary figures and the last 24 hours every 30 seconds (`/api/dashboard`, `/api/devices/<id>/status`).
- The app opens in English. Turkish can be chosen on the Login page or in Settings.
- Usage is shown with one decimal (0.4 L), so small amounts on the test rig don't round to 0.
- A value the server doesn't send, or sends as `null`, is shown as "–", never as 0.
- The login token, language, dark mode and daily goal are kept in the browser.
- The first device on the account is shown.

## Backend address

The address is this line at the top of `script.js`:

```javascript
const API = "https://smart-water-backend-0581.onrender.com";
```

- Backend on your own computer: `"http://localhost:5000"`
- Backend on another computer on the same Wi-Fi: `"http://<that computer's IP>:5000"`

No slash (`/`) at the end of the address.

## Running it locally

Double-click `login.html`. If the browser shows a CORS error, run `python -m http.server 8080` in this folder and open `http://localhost:8080/login.html`.

## Known limitations

- **The server sleeps:** On Render's free plan the backend sleeps after 15 minutes without requests and takes about a minute to wake up. If the first visit says "Server unreachable", try again a minute later.
- **No e-mails:** Render's free plan blocks e-mail, so alert e-mails are off on this server. The switch in Settings changes the setting, but no e-mail arrives.
- **Tank size:** The tank holds 5 L. The size the site uses comes from the server (device setting `tank_capacity_l`, which defaults to 10 L on the server); set it to 5 under Settings → Tank size.
- **Tank estimate:** When the tank level is estimated, enter the litres after each refill in the "Filled the tank?" box on the Live page. When a load cell weighs the tank, the box is hidden.
- **The daily goal** is kept only in the browser used, because the backend has no such setting. It starts at 5 L (the tank, a bottle, holds 5 L) and goes down to 1 L.
- **Estimated leak:** The leak tap has no sensor. The backend estimates the amount from the water balance, so the app always calls it an estimate and shows no accuracy figure. Until the leak calibration is done the amount is "–" with a note saying so.
- **Savings** appear only after "Usage before the system" (litres per day) is entered in Settings (device setting `baseline_daily_liters`).
- **Adding a device** is not possible from the app. The backend team adds devices.
- Alert titles are shown in Turkish or English. The alert's detail text comes from the backend in English.

## Backend endpoints used

| Action | Endpoint |
| --- | --- |
| Sign in / sign up | `POST /api/auth/login`, `POST /api/auth/register` |
| Account, e-mail alerts | `GET` / `PATCH /api/auth/me` |
| Live data, new alerts | `GET /api/live` |
| Summary (today's litres) | `GET /api/dashboard` |
| Reports (daily, weekly, cost, savings) | `GET /api/reports` |
| Flow chart | `GET /api/devices/<id>/chart` |
| Device settings | `GET` / `PATCH /api/devices/<id>` |
| Last 24 hours (uptime, leak, pump runtime) | `GET /api/devices/<id>/status` |
| Pump | `POST /api/devices/<id>/pump` |
| Tank level | `POST /api/devices/<id>/tank` |
| Alerts | `GET /api/alerts`, `POST /api/alerts/<id>/acknowledge`, `POST /api/alerts/acknowledge-all` |

Details: the backend's `README.md`, `FRONTEND_GUIDE.md` and `docs/API_CHANGES.md`.
