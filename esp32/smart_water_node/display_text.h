// What the 20x4 display shows. Plain C++ without Arduino calls, so it can be tested on a PC.
// The LCD has no Turkish letters: texts are written with plain ASCII letters.
#pragma once
#include <stdio.h>
#include <string.h>

const int LCD_COLS = 20;
enum TankState { TANK_OK, TANK_NOT_CALIBRATED, TANK_NO_SENSOR, TANK_NOT_USED };

inline float limitTo(float v, float hi) { return v > 0 ? (v < hi ? v : hi) : 0; }

inline void rowPressure(char* out, float bar) { snprintf(out, LCD_COLS + 1, "Basinc: %.2f bar", limitTo(bar, 99.0f)); }

inline void rowFlows(char* out, float tapLpm, float returnLpm) {
  snprintf(out, LCD_COLS + 1, "Musluk%4.1f Donus%4.1f", limitTo(tapLpm, 99.0f), limitTo(returnLpm, 99.0f));
}

inline void rowTank(char* out, TankState state, float litres) {
  if (state == TANK_OK) snprintf(out, LCD_COLS + 1, "Depo: %.1f L", limitTo(litres, 99.0f));
  else snprintf(out, LCD_COLS + 1, "%s", state == TANK_NOT_CALIBRATED ? "Depo: kalibrasyonsuz" : state == TANK_NO_SENSOR ? "Depo: okunamiyor" : "Depo: -");
}

inline void rowStatus(char* out, bool relayConfigured, bool pumpOn, bool wifi) {
  snprintf(out, LCD_COLS + 1, "%-12s %s", !relayConfigured ? "Role ayarsiz" : pumpOn ? "Pompa:ACIK" : "Pompa:KAPALI", wifi ? "WiFi:OK" : "WiFi:--");
}

// Text for a finding type sent by the server (app/services/leak_detection.py, pump_safety.py).
inline const char* alarmText(const char* type) {
  static const char* const T[][2] = {
    {"LEAK_DETECTED", "! KACAK VAR"},
    {"LEAK_SUSPECTED", "! Kacak olabilir"},
    {"TANK_LOW", "! Depo az"},
    {"PUMP_NO_PRESSURE", "! Basinc yok"},
    {"PUMP_NOT_STOPPED", "! Pompa durmadi"},
    {"PUMP_LOCAL_STOP", "! Susuz, pompa durdu"},
    {"LOAD_CELL_FAULT", "! Agirlik okunmuyor"},
    {"TANK_LEVEL_MISMATCH", "! Depo tutarsiz"},
    {"BURST_HIGH_FLOW", "! Asiri akis"},
    {"PRESSURE_DROP", "! Basinc dustu"},
    {"LOW_PRESSURE", "! Basinc dusuk"},
    {"CONTINUOUS_FLOW", "! Surekli akis"},
    {"NIGHT_FLOW", "! Gece akisi"},
  };
  for (auto& t : T) if (strcmp(type, t[0]) == 0) return t[1];
  return "! Uyari var";
}

// The same with the estimated amount, when the server knows it.
inline void alarmRow(char* out, const char* type, float leakLpm) {
  if (leakLpm > 0 && strcmp(type, "LEAK_DETECTED") == 0) snprintf(out, LCD_COLS + 1, "! KACAK %.1f L/dk", limitTo(leakLpm, 99.0f));
  else snprintf(out, LCD_COLS + 1, "%s", alarmText(type));
}
