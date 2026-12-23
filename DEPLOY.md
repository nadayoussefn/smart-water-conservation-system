# Put the backend online (free, with https)

The API runs on **Render** and the database on **TiDB Cloud**, which works like MySQL.
Neither should ask for a bank card. If one does, stop and check that the free plan is selected.
Never share the database password or put it in GitHub.

## 1. Create the database

1. Sign up at <https://tidbcloud.com> and open **My TiDB**.
2. Click **Create Resource**, then choose **Starter**, **MySQL Compatible**, **AWS** and **Frankfurt**.
   Leave the spending limit at 0 and click **Create**.
3. Open the new database, click **Connect** and keep **Public**. Click **Generate Password**.
   It is shown only once, so keep the window open or save the password somewhere private.
4. You need three values from this window: **host**, **username** (it looks like `abc123.root`, copy all of it) and **password**.

The backend creates its own database and tables the first time it starts.

## 2. Start the backend

1. Sign up at <https://dashboard.render.com> with the GitHub account that owns this repository.
2. Click **New > Blueprint** and connect `smart-water-conservation-system`.
3. Fill in `DB_HOST`, `DB_USER` and `DB_PASSWORD` with the values from step 1, then click **Deploy Blueprint**.
4. When the service is live, copy the `https://....onrender.com` address at the top of its page.
5. Open that address with `/api/health` at the end. `"status":"ok"` and `"database":true` mean it works.

If it fails, open **Logs** in Render. `Access denied` means the username or password is wrong;
fix it under **Environment** and save.

## 3. Use the address

- **Website:** `const API = "https://....onrender.com";` with no `/` at the end.
- **ESP32:** run `tools/register_device.py --server https://....onrender.com` on a PC. It asks for the
  e-mail and password of a website account, adds the device and writes the address and the device key to
  `esp32/smart_water_node/secrets.h`. Add the WiFi name and password there, then run `tools/flash_esp32.py`.
- Accounts and devices on your PC are not copied. Register again on the online version, then
  run the tool above.
- Firmware 2.2 or newer is needed: it checks the https certificate, keeps one connection open and talks to
  the server in a separate task, so a sleeping server does not delay the pump protection. While the server
  wakes up, the Serial Monitor shows a few `Server error` lines and the display "Sunucu yok".

## Limits of the free plans

- Render sleeps after 15 minutes without requests and takes about a minute to wake up.
  Open the `/api/health` link a few minutes before a demo. While a board is sending, it stays awake.
- Alert **emails do not work** on Render's free plan, because it blocks email (SMTP) ports.
  Alerts still appear on the website.
- The database has a monthly free allowance. Unplug the boards when you are not testing:
  if it runs out, the database refuses connections until the next month.
