// Copy this file to secrets.h (git-ignored) and fill it in. Never commit secrets.h.
#pragma once
#define WIFI_SSID "YOUR_WIFI"                    // 2.4 GHz network: the ESP32 cannot see 5 GHz
#define WIFI_PASS "YOUR_PASSWORD"
// tools/register_device.py fills in the next two lines.
#define SERVER    "https://smart-water-backend-0581.onrender.com"   // or "http://<PC address>:5000" on the same network
#define API_KEY   "swk_PASTE_THE_KEY_FROM_POST_/api/devices"
