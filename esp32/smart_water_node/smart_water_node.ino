/*
  Smart Water Conservation System - ESP32 node, firmware 2.x (test rig)

  Rig: 10 L demijohn -> AW500S 24 V pump -> pressure sensor -> branch 1: flow sensor 1 + tap
       -> branch 2: leak tap (no sensor) -> flow sensor 2 on the always-open return line -> tank.
  Wiring, parts and calibration steps: docs/WIRING.md

  Pins (docs/WIRING.md explains why these):
    GPIO27  flow sensor 1 (tap)      YF-S201 signal THROUGH A 10k/20k DIVIDER (its HIGH is ~4.5-4.7 V)
    GPIO26  flow sensor 2 (return)   same
    GPIO34  pressure sensor          0.5-4.5 V / 0-1.2 MPa, ADC1 (works together with WiFi), 10k series + 100nF
    GPIO25  pump relay IN            relay module, 5 V coil, pump on COM/NO. No resistor on IN. Find out whether
                                     it triggers on HIGH or LOW and set PUMP_RELAY before connecting it
    GPIO32  HX711 DT                 load cell under the tank, HX711 powered from 3.3 V
    GPIO33  HX711 SCK
    GPIO21  LCD SDA                  20x4 I2C display, 5 V, address 0x3F, 10k from each line to GND
    GPIO22  LCD SCL

  Arduino IDE: board "ESP32 Dev Module", Partition Scheme "Minimal SPIFFS" (the default one is too small).
  tools/flash_esp32.py builds and flashes with the right settings.
  Libraries (Library Manager): ArduinoJson v7 and "HX711" by Bogdan Necula. The display needs none.
  WiFi, HTTPClient and Preferences come with the ESP32 Arduino core.

  Every REPORT_MS the board POSTs a reading to /api/device/readings. The server answers with
  {"command": {"id": 12, "action": "OFF"}} or {"command": null}; the board switches the pump
  and confirms with /api/device/commands/<id>/ack.
  The server can be a PC on the same network (http://192.168.1.50:5000) or the online one
  (https://....onrender.com, certificate checked). Talking to it runs in its own task: a slow or sleeping
  server never delays the measurements, the display or the pump protection.
  Local protection, works without the server: if the pump is ON but there is no pressure and
  no flow for DRY_RUN_MS, the board stops the pump and reports local_stop_reason "DRY_RUN".
  The pump is never switched ON by the board itself (only by a command from the app).
  The display works without WiFi too; the last row alternates between warnings and pump/WiFi state.
*/
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <Wire.h>
#include <atomic>
#include "lcd20x4.h"
#include "display_text.h"

// ------------------------------------------------------------------ settings to edit
// WiFi, server address and device key live in secrets.h (git-ignored).
// Copy secrets.example.h to secrets.h and fill it in; without it the example values are used.
#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.example.h"
#endif

#ifndef HAS_LOAD_CELL
#define HAS_LOAD_CELL 1             // 0 = no load cell (the server then only estimates the tank level)
#endif
#ifndef HAS_LCD
#define HAS_LCD 1                   // 0 = no display
#endif

const int FLOW1_PIN = 27, FLOW2_PIN = 26, PRESSURE_PIN = 34, PUMP_PIN = 25;
const int HX711_DT_PIN = 32, HX711_SCK_PIN = 33;
const int LCD_SDA_PIN = 21, LCD_SCL_PIN = 22;

// Which level on IN switches the relay ON? Test it first (docs/WIRING.md 2.3). While it is UNKNOWN
// the board never drives the relay pin and refuses ON commands: a wrong value runs the pump at boot.
#define RELAY_UNKNOWN      0
#define RELAY_HIGH_TRIGGER 1
#define RELAY_LOW_TRIGGER  2
#ifndef PUMP_RELAY
#define PUMP_RELAY RELAY_UNKNOWN
#endif
const bool PUMP_CONFIGURED  = PUMP_RELAY != RELAY_UNKNOWN;
const bool PUMP_ACTIVE_HIGH = PUMP_RELAY != RELAY_LOW_TRIGGER;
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

// The server finds leaks and sends the stop command. Without it nobody watches the rig, so the pump stops.
const unsigned long NO_SERVER_STOP_MS = 30000;

// The sensor gives 0.5 V at 0 bar. Far below that its cable is off or it has no 5 V; near the top of the
// ADC range (0 dB: ~0.95 V) the pin is not driven properly. This pump cannot reach that pressure.
const float PRESSURE_V_OK_MIN = 0.30, PRESSURE_V_OK_MAX = 0.93 * PRESSURE_DIVIDER_RATIO;
const int   PRESSURE_BAD_READINGS = 3;   // in a row, before a fault is reported

const char* FIRMWARE = "2.4.0";
std::atomic<unsigned long> REPORT_MS{2000};       // measuring and reporting interval; the server can change it

// ------------------------------------------------------------------ state
// Everything below that the network task also uses is read and written while holding stateLock.
SemaphoreHandle_t stateLock;
struct Locked { Locked() { xSemaphoreTake(stateLock, portMAX_DELAY); } ~Locked() { xSemaphoreGive(stateLock); } };
TaskHandle_t networkTaskHandle = nullptr;

struct Snapshot {                      // the last measurement, copied by the network task
  float tapLpm = 0, returnLpm = 0, pressure = 0, grams = 0;
  bool hasWeight = false, pressureFault = false;
} latest;

volatile uint32_t pulses1 = 0, pulses2 = 0;
portMUX_TYPE pulseMux = portMUX_INITIALIZER_UNLOCKED;
bool pumpOn = false;
float pressureZeroV = SENSOR_V_MIN;   // measured at boot with the pump off
unsigned long lastReport = 0, noPressureSince = 0;
unsigned long lastServerOk = 0, pumpStartedAt = 0;
std::atomic<int> wifiReason{0};       // why the last WiFi attempt failed
const char* localStopReason = nullptr;
float unsentTapL = 0, unsentReturnL = 0;  // kept until the server has received them
Preferences prefs;
const char* SETTINGS_FULL = "NOT SAVED: the settings memory is full (data of an older project?). "
                            "Flash once with: tools/flash_esp32.py --clear-settings";

#if HAS_LCD
Lcd20x4 lcd;
#endif
char serverAlarm[LCD_COLS + 1] = "";   // most important warning in the last server reply
bool serverAlarmCritical = false, serverReachable = true;
const char* stoppedBy = nullptr;       // local stop reason; stays on the display until the pump is started again
int  lastCommandId = 0;                // a command whose ack got lost comes again: never run it twice
bool lastCommandDone = false, firstReply = true;

#if HAS_LOAD_CELL
#include <HX711.h>
HX711 scale;
long  lcOffset = 0;
float lcScale = 1.0;                   // raw counts per gram, set with the 'c' command
bool  lcReady = false;                 // tared and calibrated; before that no weight is sent
#endif

void IRAM_ATTR onPulse1() { portENTER_CRITICAL_ISR(&pulseMux); pulses1 = pulses1 + 1; portEXIT_CRITICAL_ISR(&pulseMux); }
void IRAM_ATTR onPulse2() { portENTER_CRITICAL_ISR(&pulseMux); pulses2 = pulses2 + 1; portEXIT_CRITICAL_ISR(&pulseMux); }

bool setPump(bool on) {   // false = refused
  if (!PUMP_CONFIGURED) {
    pumpOn = false;
    if (on) Serial.println("Pump ON refused: set PUMP_RELAY first");
    return !on;
  }
  pumpOn = on;
  if (on) {
    stoppedBy = nullptr;
    pumpStartedAt = millis();
  }
  digitalWrite(PUMP_PIN, (on == PUMP_ACTIVE_HIGH) ? HIGH : LOW);
  noPressureSince = 0;
  Serial.printf("Pump %s\n", on ? "ON" : "OFF");
  return true;
}

void stopLocally(const char* reason) {   // call it while holding stateLock
  setPump(false);
  localStopReason = stoppedBy = reason;
}

float readSensorVolts() {
  uint32_t sum = 0;
  for (int i = 0; i < ADC_SAMPLES; i++) sum += analogReadMilliVolts(PRESSURE_PIN);
  return sum / (float)ADC_SAMPLES / 1000.0 * PRESSURE_DIVIDER_RATIO;
}

float readPressureBar(bool& fault) {   // 0 bar when the sensor gives no valid signal
  static int bad = 0;
  float v = readSensorVolts();
  bool ok = v >= PRESSURE_V_OK_MIN && v <= PRESSURE_V_OK_MAX;
  bad = ok ? 0 : bad + 1;
  fault = bad >= PRESSURE_BAD_READINGS;
  if (!ok) return 0;
  float bar = (v - pressureZeroV) * SENSOR_BAR_MAX / (SENSOR_V_MAX - SENSOR_V_MIN);
  return bar < 0 ? 0 : bar;
}

void calibratePressureZero() {
  // The pump is off at boot, so the line is at ~0 bar. Accept only a plausible value.
  delay(500);
  float v = readSensorVolts();
  if (v > 0.40 && v < 0.60) pressureZeroV = v;
  Serial.printf("Pressure zero: %.3f V (measured %.3f V)%s\n", pressureZeroV, v,
                v < PRESSURE_V_OK_MIN ? " - sensor not connected?" : "");
}

#if HAS_LOAD_CELL
// Average of n samples. Gives up when the HX711 does not answer, so a broken cable cannot stall the
// board (the library's own read() waits forever). 0, -1 and full scale mean a wiring fault.
bool readRaw(int n, long& raw) {
  int64_t sum = 0;
  for (int i = 0; i < n; i++) {
    if (!scale.wait_ready_timeout(200)) return false;
    long v = scale.read();
    if (v == 0 || v == -1 || v >= 8388607L || v <= -8388608L) return false;
    sum += v;
  }
  raw = (long)(sum / n);
  return true;
}

bool readTankWeight(float& grams) {
  long raw;
  if (!readRaw(5, raw)) return false;
  grams = (raw - lcOffset) / lcScale;
  return true;
}

void loadCellCommands() {
  // Serial monitor (115200), in this order:
  //   t       tare with the EMPTY demijohn on the scale (then grams = water, server tank_empty_weight_g = 0)
  //   c 2000  add a known weight, here 2000 g, next to it and calibrate
  //   p       print the weight
  if (!Serial.available()) return;
  String line = Serial.readStringUntil('\n');
  line.trim();
  long raw;
  if (line == "t") {
    if (!readRaw(20, raw)) { Serial.println("HX711 not answering, check the wiring"); return; }
    lcOffset = raw;
    if (prefs.putLong("lc_off", lcOffset)) Serial.printf("Tare done, offset %ld\n", lcOffset);
    else Serial.println(SETTINGS_FULL);
  } else if (line.startsWith("c ")) {
    float known = line.substring(2).toFloat();
    if (known > 0 && readRaw(20, raw) && raw != lcOffset) {
      lcScale = (raw - lcOffset) / known;
      if (prefs.putFloat("lc_scale", lcScale)) Serial.printf("Scale set: %.4f counts per gram\n", lcScale);
      else Serial.println(SETTINGS_FULL);
    } else {
      Serial.println("Calibration failed: put the known weight on and send e.g. 'c 2000'");
    }
  } else if (line == "p") {
    float g;
    if (readTankWeight(g)) Serial.printf("Weight %.1f g%s\n", g, lcReady ? "" : " (not calibrated)"); else Serial.println("HX711 not answering");
  }
  lcReady = prefs.isKey("lc_off") && prefs.isKey("lc_scale");
}
#endif

// Fills the four rows; loop() sends them to the display after releasing stateLock.
void prepareDisplay(float pressure, bool pressureOk, float tapLpm, float returnLpm, TankState tank, float litres, bool wifi) {
#if HAS_LCD
  char row[LCD_COLS + 1];
  rowPressure(row, pressure, pressureOk); lcd.setRow(0, row);
  rowFlows(row, tapLpm, returnLpm);    lcd.setRow(1, row);
  rowTank(row, tank, litres);          lcd.setRow(2, row);
  const char* alarm = nullptr;
  if (stoppedBy) alarm = localStopText(stoppedBy);
  else if (wifi && serverAlarm[0] && serverAlarmCritical) alarm = serverAlarm;
  else if (wifi && !serverReachable) alarm = "! No server";
  else if (wifi && serverAlarm[0]) alarm = serverAlarm;
  static uint8_t turn = 0;             // warning twice, then pump/WiFi state once
  if (alarm && ++turn % 3 != 0) snprintf(row, sizeof(row), "%s", alarm);
  else rowStatus(row, PUMP_CONFIGURED, pumpOn, wifi);
  lcd.setRow(3, row);
#endif
}

void rememberAlarms(JsonVariant findings, float leakLpm) {
  serverAlarm[0] = 0;
  serverAlarmCritical = false;
  for (JsonVariant f : findings.as<JsonArray>()) {
    bool critical = strcmp(f["severity"] | "", "critical") == 0;
    if (serverAlarm[0] && !(critical && !serverAlarmCritical)) continue;   // keep the first, critical wins
    alarmRow(serverAlarm, f["type"] | "", leakLpm);
    serverAlarmCritical = critical;
  }
}

// One connection is kept open to an https server: a new one costs a second or more of encryption work.
int postJson(HTTPClient& http, const String& path, const String& body, String* answer) {
  const String url = String(SERVER) + path;
  const bool secure = url.startsWith("https:");
  int code = 0;
  for (int attempt = 0; attempt < 2; attempt++) {
    http.setReuse(secure);
    http.setConnectTimeout(secure ? 10000 : 3000);
    http.setTimeout(secure ? 10000 : 4000);
    http.begin(url);
    if (secure) http.useBuiltinCACertBundle();
    http.addHeader("Content-Type", "application/json");
    http.addHeader("X-API-Key", API_KEY);
    code = http.POST(body);
    if (code > 0 && answer) *answer = http.getString();
    if (code <= 0) http.setReuse(false);       // drop a broken connection
    http.end();
    // The server closed the idle connection before anything was sent: safe to try once more.
    if (code != HTTPC_ERROR_SEND_HEADER_FAILED && code != HTTPC_ERROR_NOT_CONNECTED) break;
  }
  return code;
}

// Runs a pump command from the server and returns whether it was done. Call it while holding stateLock.
bool runCommand(int id, const char* action, bool queuedBeforeBoot) {
  bool on = strcmp(action, "ON") == 0, off = strcmp(action, "OFF") == 0;
  if (id == lastCommandId) return lastCommandDone;      // only the ack was lost: never run it twice
  lastCommandId = id;
  if (on && queuedBeforeBoot) lastCommandDone = false;  // old request: nobody may be watching the rig now
  else lastCommandDone = (on || off) && setPump(on);
  return lastCommandDone;
}

void reportOnce(HTTPClient& http) {
  JsonDocument doc;
  float sentTapL, sentReturnL;
  const char* sentStop;
  {
    Locked lock;
    sentTapL = unsentTapL;
    sentReturnL = unsentReturnL;
    sentStop = localStopReason;
    doc["tap_flow_lpm"] = latest.tapLpm;
    doc["return_flow_lpm"] = latest.returnLpm;
    doc["pressure"] = latest.pressure;
    doc["pump_state"] = pumpOn ? "ON" : "OFF";
    if (latest.hasWeight) doc["tank_weight_g"] = latest.grams;   // missing -> server raises LOAD_CELL_FAULT
    if (latest.pressureFault) doc["pressure_fault"] = true;
    if (sentStop) doc["local_stop_reason"] = sentStop;
  }
  doc["tap_volume_l"] = sentTapL;
  doc["return_volume_l"] = sentReturnL;
  doc["rssi"] = WiFi.RSSI();
  doc["firmware"] = FIRMWARE;
  String body, answer;
  serializeJson(doc, body);

  int code = postJson(http, "/api/device/readings", body, &answer);
  JsonDocument reply;
  bool valid = code == 201 && !deserializeJson(reply, answer);
  int commandId = 0;
  bool done = false, on = false;
  {
    Locked lock;
    serverReachable = code == 201;
    if (code == 201) {
      unsentTapL -= sentTapL;          // water measured while sending stays for the next report
      unsentReturnL -= sentReturnL;
      if (localStopReason == sentStop) localStopReason = nullptr;   // a stop that came meanwhile is sent next time
      lastServerOk = millis();
    }
    if (valid) {
      unsigned long seconds = reply["next_report_in_s"] | 0UL;
      if (seconds >= 1 && seconds <= 60) REPORT_MS = seconds * 1000;
      rememberAlarms(reply["findings"], reply["leak_flow_lpm"] | 0.0f);
      JsonVariant cmd = reply["command"];
      if (!cmd.isNull()) {
        commandId = cmd["id"].as<int>();
        const char* action = cmd["action"] | "";
        done = runCommand(commandId, action, firstReply);
        Serial.printf("Pump command %s %s\n", action, done ? "executed" : "refused");
      }
      firstReply = false;
    }
    on = pumpOn;
  }
  if (code != 201) Serial.printf("Server error %d\n", code);
  if (commandId) {
    String ack = String("{\"success\":") + (done ? "true" : "false") + ",\"pump_state\":\"" + (on ? "ON" : "OFF") + "\"}";
    postJson(http, String("/api/device/commands/") + commandId + "/ack", ack, nullptr);
  }
}

void networkTask(void*) {
  static HTTPClient http;
  for (;;) {
    ulTaskNotifyTake(pdTRUE, portMAX_DELAY);   // a new measurement is ready; missed ones are not queued
    if (WiFi.status() == WL_CONNECTED) reportOnce(http);
  }
}

void setup() {
  stateLock = xSemaphoreCreateMutex();
  // Pump pin first, so the pump never starts by accident while booting.
  if (PUMP_CONFIGURED) {
    gpio_set_level((gpio_num_t)PUMP_PIN, PUMP_ACTIVE_HIGH ? 0 : 1);  // OFF level before it is an output
    pinMode(PUMP_PIN, OUTPUT);
    digitalWrite(PUMP_PIN, PUMP_ACTIVE_HIGH ? LOW : HIGH);
  } else {
    pinMode(PUMP_PIN, INPUT);   // floating = relay released
  }
  Serial.begin(115200);

#if HAS_LCD
  Wire.begin(LCD_SDA_PIN, LCD_SCL_PIN, 100000);
  Wire.setTimeOut(20);                 // ms; a stuck display bus must not hold up the board
  lcd.begin(Wire);
  if (lcd.present()) Serial.printf("LCD found at 0x%02X\n", lcd.address()); else Serial.println("LCD not found (0x3F, 0x27)");
  lcd.setRow(0, "Smart Water System");
  lcd.setRow(1, "Starting...");
  lcd.refresh();
#endif

  pinMode(FLOW1_PIN, INPUT_PULLUP);
  pinMode(FLOW2_PIN, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(FLOW1_PIN), onPulse1, FALLING);
  attachInterrupt(digitalPinToInterrupt(FLOW2_PIN), onPulse2, FALLING);

  analogReadResolution(12);
  // Not analogSetPinAttenuation(): core 3+ ignores it before the first read, and it would keep the
  // millivolt calibration of the 11 dB range. The global call sets both; this is the only analog pin.
  analogSetAttenuation(ADC_0db);
  calibratePressureZero();

  if (!prefs.begin("swcs", false) || !prefs.putUChar("ok", 1)) Serial.println(SETTINGS_FULL);
#if HAS_LOAD_CELL
  scale.begin(HX711_DT_PIN, HX711_SCK_PIN);
  lcOffset = prefs.getLong("lc_off", 0);
  lcScale = prefs.getFloat("lc_scale", 1.0);
  lcReady = prefs.isKey("lc_off") && prefs.isKey("lc_scale");
  Serial.printf("Load cell: %s (commands: t, c <grams>, p)\n", lcReady ? "calibrated" : "NOT calibrated, no weight is sent");
#endif

  setPump(PUMP_ON_AT_BOOT);            // the network task does not run yet
  Serial.printf("Firmware %s, relay %s, server %s\n", FIRMWARE,
                PUMP_CONFIGURED ? (PUMP_ACTIVE_HIGH ? "HIGH trigger" : "LOW trigger") : "NOT SET", SERVER);
  WiFi.persistent(false);              // name and password are in the program; a full settings memory must not stop WiFi
  WiFi.onEvent([](WiFiEvent_t, WiFiEventInfo_t info) { wifiReason = info.wifi_sta_disconnected.reason; },
               ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);   // not waited for: the pump protection runs without WiFi
  xTaskCreatePinnedToCore(networkTask, "network", 12288, nullptr, 1, &networkTaskHandle, 0);   // loop() runs on core 1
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
  bool pressureFault;
  float pressure = readPressureBar(pressureFault);

  {
    Locked lock;
    unsentTapL += tapL;
    unsentReturnL += returnL;
    // Local dry-run protection (no server needed).
    if (pumpOn && pressure < DRY_PRESSURE_BAR && tapLpm < NO_FLOW_LPM && returnLpm < NO_FLOW_LPM) {
      if (noPressureSince == 0) noPressureSince = now;
      if (now - noPressureSince >= DRY_RUN_MS) {
        stopLocally("DRY_RUN");
      }
    } else {
      noPressureSince = 0;
    }
    unsigned long t = millis();        // not `now`: the network task may have set the times after it
    if (pumpOn && t - lastServerOk >= NO_SERVER_STOP_MS && t - pumpStartedAt >= NO_SERVER_STOP_MS) stopLocally("NO_SERVER");
  }

  static bool wasConnected = false;
  bool connected = WiFi.status() == WL_CONNECTED;
  if (connected && !wasConnected) Serial.printf("WiFi connected, IP %s, RSSI %d dBm\n", WiFi.localIP().toString().c_str(), WiFi.RSSI());
  if (!connected) Serial.printf("WiFi not connected: %s (reason %d)\n", wifiReasonText(wifiReason), (int)wifiReason);
  wasConnected = connected;

  TankState tank = TANK_NOT_USED;
  float grams = 0;
#if HAS_LOAD_CELL
  bool weightOk = readTankWeight(grams);   // up to a second, so outside the lock
  tank = !weightOk ? TANK_NO_SENSOR : lcReady ? TANK_OK : TANK_NOT_CALIBRATED;
#endif

  {
    Locked lock;
    latest.tapLpm = tapLpm;
    latest.returnLpm = returnLpm;
    latest.pressure = pressure;
    latest.grams = grams;
    latest.hasWeight = tank == TANK_OK;
    latest.pressureFault = pressureFault;
    prepareDisplay(pressure, !pressureFault, tapLpm, returnLpm, tank, grams / 1000.0, connected);
    Serial.printf("P=%.3f bar tap=%.2f ret=%.2f L/min pump=%s\n", pressure, tapLpm, returnLpm, pumpOn ? "ON" : "OFF");
  }
#if HAS_LCD
  lcd.refresh();
#endif
  xTaskNotifyGive(networkTaskHandle);
}
