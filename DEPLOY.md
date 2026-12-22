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
- **ESP32:** `SERVER = "https://....onrender.com"` in `smart_water_node.ino`.
- Accounts and devices on your PC are not copied. Register again on the online version and
  put the new device key on the ESP32.
- The ESP32 opens a new https connection for every report. If the Serial Monitor shows timeouts
  (`-11`), raise `http.setTimeout(3000)` to `8000` in the two places it is used.

## Limits of the free plans

- Render sleeps after 15 minutes without requests and takes about a minute to wake up.
  Open the `/api/health` link a few minutes before a demo. While a board is sending, it stays awake.
- Alert **emails do not work** on Render's free plan, because it blocks email (SMTP) ports.
  Alerts still appear on the website.
- The database has a monthly free allowance. Unplug the boards when you are not testing:
  if it runs out, the database refuses connections until the next month.
