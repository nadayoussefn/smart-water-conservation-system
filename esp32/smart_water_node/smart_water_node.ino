/*
  Smart Water Conservation System - ESP32 node, firmware 2.x (test rig)

  Rig: 10 L demijohn -> AW500S 24 V pump -> pressure sensor -> branch 1: flow sensor 1 + tap
       -> branch 2: leak tap (no sensor) -> flow sensor 2 on the always-open return line -> tank.
  Wiring, parts and calibration steps: docs/WIRING.md

  Pins (docs/WIRING.md explains why these):
    GPIO27  flow sensor 1 (tap)      YF-S201 signal THROUGH A 5V->3.3V LEVEL SHIFTER (its HIGH is ~4.5-4.7 V)
    GPIO26  flow sensor 2 (return)   same
    GPIO34  pressure sensor          0.5-4.5 V / 0-1.2 MPa, ADC1 (works together with WiFi), 10k series + 100nF
    GPIO25  pump driver input        MOSFET module (HIGH = pump ON unless PUMP_ACTIVE_HIGH is false);
                                     10k from IN to GND is required: the pin floats until setup() runs
    GPIO32  HX711 DT   (optional load cell under the tank, HAS_LOAD_CELL 1)
    GPIO33  HX711 SCK

  Libraries (Library Manager): ArduinoJson v7; "HX711" by Bogdan Necula only if HAS_LOAD_CELL is 1.
  WiFi, HTTPClient and Preferences come with the ESP32 Arduino core.

  Every REPORT_MS the board POSTs a reading to /api/device/readings. The server answers with
  {"command": {"id": 12, "action": "OFF"}} or {"command": null}; the board switches the pump
  and confirms with /api/device/commands/<id>/ack.
  Local protection, works without the server: if the pump is ON but there is no pressure and
  no flow for DRY_RUN_MS, the board stops the pump and reports local_stop_reason "DRY_RUN".
  The pump is never switched ON by the board itself (only by a command from the app).
*/
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <Preferences.h>

// ------------------------------------------------------------------ settings to edit
const char* WIFI_SSID = "YOUR_WIFI";
const char* WIFI_PASS = "YOUR_PASSWORD";
const char* SERVER    = "http://192.168.1.50:5000";   // your PC's IP, or the deployed URL
const char* API_KEY   = "swk_PASTE_THE_KEY_FROM_POST_/api/devices";

#ifndef HAS_LOAD_CELL
#define HAS_LOAD_CELL 0             // 1 = HX711 + load cell under the tank (scenario B)
#endif

const int FLOW1_PIN = 27, FLOW2_PIN = 26, PRESSURE_PIN = 34, PUMP_PIN = 25;
const int HX711_DT_PIN = 32, HX711_SCK_PIN = 33;

const bool PUMP_ACTIVE_HIGH = true;   // false if your driver switches the pump ON with LOW
const bool PUMP_ON_AT_BOOT  = false;  // safe default: start the pump from the app

// YF-S201: ~450 pulses per litre (F = 7.5 * Q). Calibrate each sensor separately (docs/WIRING.md).
float PULSES_PER_L_1 = 450.0;
float PULSES_PER_L_2 = 450.0;

// Pressure sensor 0.5-4.5 V = 0-1.2 MPa (0-12 bar). With this pump (max ~0.5 bar) the output
// stays below ~0.7 V, so it is read directly with 0 dB attenuation (range ~0-0.95 V).
// If you add a voltage divider, set its ratio here (e.g. 10k/20k divider -> 1.5).
const float PRESSURE_DIVIDER_RATIO = 1.0;
const float SENSOR_V_MIN = 0.5, SENSOR_V_MAX = 4.5, SENSOR_BAR_MAX = 12.0;
const int   ADC_SAMPLES = 64;

// Local dry-run protection (keep in step with the server settings dry_run_seconds etc.)
const unsigned long DRY_RUN_MS = 6000;
const float DRY_PRESSURE_BAR = 0.05;
const float NO_FLOW_LPM = 0.5;

const char* FIRMWARE = "2.0.0";
unsigned long REPORT_MS = 2000;       // the server can change it (next_report_in_s)

// ------------------------------------------------------------------ state
volatile uint32_t pulses1 = 0, pulses2 = 0;
portMUX_TYPE pulseMux = portMUX_INITIALIZER_UNLOCKED;
bool pumpOn = false;
float pressureZeroV = SENSOR_V_MIN;   // measured at boot with the pump off
unsigned long lastReport = 0, noPressureSince = 0;
const char* localStopReason = nullptr;
float unsentTapL = 0, unsentReturnL = 0;  // kept until the server has received them
Preferences prefs;

#if HAS_LOAD_CELL
#include <HX711.h>
HX711 scale;
long  lcOffset = 0;
float lcScale = 1.0;                   // raw counts per gram, set with the 'c' command
#endif

void IRAM_ATTR onPulse1() { portENTER_CRITICAL_ISR(&pulseMux); pulses1 = pulses1 + 1; portEXIT_CRITICAL_ISR(&pulseMux); }
void IRAM_ATTR onPulse2() { portENTER_CRITICAL_ISR(&pulseMux); pulses2 = pulses2 + 1; portEXIT_CRITICAL_ISR(&pulseMux); }

void setPump(bool on) {
  pumpOn = on;
  digitalWrite(PUMP_PIN, (on == PUMP_ACTIVE_HIGH) ? HIGH : LOW);
  noPressureSince = 0;
  Serial.printf("Pump %s\n", on ? "ON" : "OFF");
}

float readSensorVolts() {
  uint32_t sum = 0;
  for (int i = 0; i < ADC_SAMPLES; i++) sum += analogReadMilliVolts(PRESSURE_PIN);
  return sum / (float)ADC_SAMPLES / 1000.0 * PRESSURE_DIVIDER_RATIO;
}

float readPressureBar() {
  float bar = (readSensorVolts() - pressureZeroV) * SENSOR_BAR_MAX / (SENSOR_V_MAX - SENSOR_V_MIN);
  return bar < 0 ? 0 : bar;
}

void calibratePressureZero() {
  // The pump is off at boot, so the line is at ~0 bar. Accept only a plausible value.
  delay(500);
  float v = readSensorVolts();
  if (v > 0.40 && v < 0.60) pressureZeroV = v;
  Serial.printf("Pressure zero: %.3f V (measured %.3f V)\n", pressureZeroV, v);
}

#if HAS_LOAD_CELL
bool readTankWeight(float& grams) {
  if (!scale.wait_ready_timeout(200)) return false;
  long raw = scale.read_average(5);
  grams = (raw - lcOffset) / lcScale;
  return true;
}

void loadCellCommands() {
  // Serial monitor (115200): t = tare (nothing / empty demijohn on the scale),
  // c 2000 = calibrate with a known 2000 g weight on the scale, p = print weight.
  if (!Serial.available()) return;
  String line = Serial.readStringUntil('\n');
  line.trim();
  if (line == "t") {
    lcOffset = scale.read_average(20);
    prefs.putLong("lc_off", lcOffset);
    Serial.printf("Tare done, offset %ld\n", lcOffset);
  } else if (line.startsWith("c ")) {
    float known = line.substring(2).toFloat();
    long raw = scale.read_average(20);
    if (known > 0 && raw != lcOffset) {
      lcScale = (raw - lcOffset) / known;
      prefs.putFloat("lc_scale", lcScale);
      Serial.printf("Scale set: %.4f counts per gram\n", lcScale);
    } else {
      Serial.println("Calibration failed: put the known weight on and send e.g. 'c 2000'");
    }
  } else if (line == "p") {
    float g;
    if (readTankWeight(g)) Serial.printf("Weight %.1f g\n", g); else Serial.println("HX711 not ready");
  }
}
#endif

void ackCommand(int id, bool ok) {
  HTTPClient http;
  http.begin(String(SERVER) + "/api/device/commands/" + id + "/ack");
  http.setTimeout(3000);
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-API-Key", API_KEY);
  String body = String("{\"success\":") + (ok ? "true" : "false") +
                ",\"pump_state\":\"" + (pumpOn ? "ON" : "OFF") + "\"}";
  http.POST(body);
  http.end();
}

void setup() {
  // Pump pin first, so the pump never starts by accident while booting.
  pinMode(PUMP_PIN, OUTPUT);
  digitalWrite(PUMP_PIN, PUMP_ACTIVE_HIGH ? LOW : HIGH);
  Serial.begin(115200);

  pinMode(FLOW1_PIN, INPUT_PULLUP);
  pinMode(FLOW2_PIN, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(FLOW1_PIN), onPulse1, FALLING);
  attachInterrupt(digitalPinToInterrupt(FLOW2_PIN), onPulse2, FALLING);

  analogReadResolution(12);
  analogSetPinAttenuation(PRESSURE_PIN, ADC_0db);
  calibratePressureZero();

  prefs.begin("swcs", false);
#if HAS_LOAD_CELL
  scale.begin(HX711_DT_PIN, HX711_SCK_PIN);
  lcOffset = prefs.getLong("lc_off", 0);
  lcScale = prefs.getFloat("lc_scale", 1.0);
  Serial.printf("Load cell: offset %ld, scale %.4f (commands: t, c <grams>, p)\n", lcOffset, lcScale);
#endif

  setPump(PUMP_ON_AT_BOOT);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);   // not waited for: the pump protection runs without WiFi
  lastReport = millis();
}

void loop() {
#if HAS_LOAD_CELL
  loadCellCommands();
#endif
  unsigned long now = millis();
  if (now - lastReport < REPORT_MS) return;
  float elapsedMin = (now - lastReport) / 60000.0;
  lastReport = now;

  portENTER_CRITICAL(&pulseMux);
  uint32_t c1 = pulses1, c2 = pulses2;
  pulses1 = 0;
  pulses2 = 0;
  portEXIT_CRITICAL(&pulseMux);

  float tapL = c1 / PULSES_PER_L_1, returnL = c2 / PULSES_PER_L_2;
  float tapLpm = tapL / elapsedMin, returnLpm = returnL / elapsedMin;
  float pressure = readPressureBar();
  unsentTapL += tapL;
  unsentReturnL += returnL;

  // Local dry-run protection (no server needed).
  if (pumpOn && pressure < DRY_PRESSURE_BAR && tapLpm < NO_FLOW_LPM && returnLpm < NO_FLOW_LPM) {
    if (noPressureSince == 0) noPressureSince = now;
    if (now - noPressureSince >= DRY_RUN_MS) {
      setPump(false);
      localStopReason = "DRY_RUN";
    }
  } else {
    noPressureSince = 0;
  }

  Serial.printf("P=%.3f bar tap=%.2f ret=%.2f L/min pump=%s\n", pressure, tapLpm, returnLpm, pumpOn ? "ON" : "OFF");
  if (WiFi.status() != WL_CONNECTED) return;

  JsonDocument doc;
  doc["tap_flow_lpm"] = tapLpm;
  doc["return_flow_lpm"] = returnLpm;
  doc["pressure"] = pressure;
  doc["tap_volume_l"] = unsentTapL;
  doc["return_volume_l"] = unsentReturnL;
  doc["pump_state"] = pumpOn ? "ON" : "OFF";
#if HAS_LOAD_CELL
  float grams;
  if (readTankWeight(grams)) doc["tank_weight_g"] = grams;   // missing -> server raises LOAD_CELL_FAULT
#endif
  if (localStopReason) doc["local_stop_reason"] = localStopReason;
  doc["rssi"] = WiFi.RSSI();
  doc["firmware"] = FIRMWARE;
  String body;
  serializeJson(doc, body);

  HTTPClient http;
  http.begin(String(SERVER) + "/api/device/readings");
  http.setTimeout(3000);
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-API-Key", API_KEY);
  int code = http.POST(body);
  if (code == 201) {
    unsentTapL = unsentReturnL = 0;
    localStopReason = nullptr;
    JsonDocument reply;
    if (!deserializeJson(reply, http.getString())) {
      if (!reply["next_report_in_s"].isNull()) REPORT_MS = reply["next_report_in_s"].as<unsigned long>() * 1000;
      JsonVariant cmd = reply["command"];
      if (!cmd.isNull()) {
        const char* action = cmd["action"] | "";
        bool known = strcmp(action, "ON") == 0 || strcmp(action, "OFF") == 0;
        if (known) setPump(strcmp(action, "ON") == 0);
        http.end();
        ackCommand(cmd["id"].as<int>(), known);
        Serial.printf("Pump command %s %s\n", action, known ? "executed" : "unknown");
        return;
      }
    }
  } else {
    Serial.printf("Server error %d\n", code);
  }
  http.end();
}
