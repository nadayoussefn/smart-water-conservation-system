// What the 20x4 display shows. Plain C++ without Arduino calls, so it can be tested on a PC.
// ASCII only, at most 20 characters: the LCD has no other letters and no more room.
#pragma once
#include <stdio.h>
#include <string.h>

const int LCD_COLS = 20;
enum TankState { TANK_OK, TANK_NOT_CALIBRATED, TANK_NO_SENSOR, TANK_NOT_USED };

inline float limitTo(float v, float hi) { return v > 0 ? (v < hi ? v : hi) : 0; }

inline void rowPressure(char* out, float bar, bool sensorOk = true) {
  if (sensorOk) snprintf(out, LCD_COLS + 1, "Pressure: %.2f bar", limitTo(bar, 99.0f));
  else snprintf(out, LCD_COLS + 1, "Pressure: no sensor");
}

inline void rowFlows(char* out, float tapLpm, float returnLpm) {
  snprintf(out, LCD_COLS + 1, "Tap %4.1f Return %4.1f", limitTo(tapLpm, 99.0f), limitTo(returnLpm, 99.0f));
}

inline void rowTank(char* out, TankState state, float litres) {
  if (state == TANK_OK) snprintf(out, LCD_COLS + 1, "Tank: %.1f L", limitTo(litres, 99.0f));
  else snprintf(out, LCD_COLS + 1, "%s", state == TANK_NOT_CALIBRATED ? "Tank: not calibrated" : state == TANK_NO_SENSOR ? "Tank: no reading" : "Tank: -");
}

inline void rowStatus(char* out, bool relayConfigured, bool pumpOn, bool wifi) {
  snprintf(out, LCD_COLS + 1, "%-12s %s", !relayConfigured ? "Relay unset" : pumpOn ? "Pump:ON" : "Pump:OFF", wifi ? "WiFi:OK" : "WiFi:--");
}

// Text for a finding type sent by the server (app/services/leak_detection.py, pump_safety.py).
inline const char* alarmText(const char* type) {
  static const char* const T[][2] = {
    {"LEAK_DETECTED", "! LEAK"},
    {"LEAK_SUSPECTED", "! Possible leak"},
    {"TANK_LOW", "! Tank low"},
    {"PUMP_NO_PRESSURE", "! No pressure"},
    {"PUMP_NOT_STOPPED", "! Pump not stopped"},
    {"PUMP_LOCAL_STOP", "! Dry, pump stopped"},
    {"LOAD_CELL_FAULT", "! Scale not reading"},
    {"PRESSURE_SENSOR_FAULT", "! Pressure sensor"},
    {"TANK_LEVEL_MISMATCH", "! Tank level differs"},
    {"BURST_HIGH_FLOW", "! Very high flow"},
    {"PRESSURE_DROP", "! Pressure dropped"},
    {"LOW_PRESSURE", "! Low pressure"},
    {"CONTINUOUS_FLOW", "! Non-stop flow"},
    {"NIGHT_FLOW", "! Night flow"},
  };
  for (auto& t : T) if (strcmp(type, t[0]) == 0) return t[1];
  return "! Warning";
}

// Why the board itself stopped the pump (local_stop_reason).
inline const char* localStopText(const char* reason) {
  return strcmp(reason, "NO_SERVER") == 0 ? "! No link, pump off" : "! Dry, pump stopped";
}

// Serial monitor: what the WiFi disconnect reason means (numbers from esp_wifi_types).
inline const char* wifiReasonText(int reason) {
  switch (reason) {
    case 0:   return "still trying";
    case 201: return "network not found: check the name, the hotspot must be on and use 2.4 GHz";
    case 2: case 15: case 202: case 204: return "network found, but the login failed: check the password, or the signal is weak";
    case 210: case 211: return "network found, but its security type does not fit: use WPA2";
    case 200: return "signal lost";
    default:  return "connection failed";
  }
}

// The same with the estimated amount, when the server knows it.
inline void alarmRow(char* out, const char* type, float leakLpm) {
  if (leakLpm > 0 && strcmp(type, "LEAK_DETECTED") == 0) snprintf(out, LCD_COLS + 1, "! LEAK %.1f L/min", limitTo(leakLpm, 99.0f));
  else snprintf(out, LCD_COLS + 1, "%s", alarmText(type));
}
