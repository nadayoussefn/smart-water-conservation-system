/*
  LEGACY firmware 1.x (valve + wetness sensor), kept for reference. The rig uses
  esp32/smart_water_node/smart_water_node.ino (2.x). Decision in Faz 8.

  Smart Water Conservation System - ESP32 node (example firmware for the backend)

  Hardware (change the pins to match your board):
    - YF-S201 style hall flow sensor  -> FLOW_PIN (interrupt)
    - Analog pressure transducer 0.5-4.5 V, 0-12 bar -> PRESSURE_PIN (use a voltage divider to 3.3 V!)
    - Leak / moisture sensor (digital) -> LEAK_PIN
    - Valve relay / motor driver       -> VALVE_PIN (HIGH = open)

  Libraries: ArduinoJson (v7) from the Library Manager. WiFi and HTTPClient come with the ESP32 core.

  Every REPORT_MS the board POSTs a reading to /api/device/readings. The server
  answers with {"command": {"id": 12, "action": "CLOSE"}} or {"command": null}.
  The board runs the command and confirms it with /api/device/commands/<id>/ack.
  If the server is unreachable, the board still closes the valve by itself when
  the leak sensor is wet (local fail-safe).
*/
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>

const char* WIFI_SSID = "YOUR_WIFI";
const char* WIFI_PASS = "YOUR_PASSWORD";
const char* SERVER    = "http://192.168.1.50:5000";   // your PC's IP, or the deployed URL
const char* API_KEY   = "swk_PASTE_THE_KEY_FROM_POST_/api/devices";

const int FLOW_PIN = 27, PRESSURE_PIN = 34, LEAK_PIN = 26, VALVE_PIN = 25;
const float PULSES_PER_LITER = 450.0;     // YF-S201: ~450 pulses per litre (calibrate!)
unsigned long REPORT_MS = 2000;

volatile unsigned long pulses = 0;
bool valveOpen = true;
unsigned long lastReport = 0;

void IRAM_ATTR onPulse() { pulses++; }

void setValve(bool open) {
  valveOpen = open;
  digitalWrite(VALVE_PIN, open ? HIGH : LOW);
}

float readPressureBar() {
  float volts = analogReadMilliVolts(PRESSURE_PIN) / 1000.0 * (5.0 / 3.3); // undo the divider
  float bar = (volts - 0.5) * 12.0 / 4.0;
  return bar < 0 ? 0 : bar;
}

void connectWiFi() {
  if (WiFi.status() == WL_CONNECTED) return;
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  for (int i = 0; i < 40 && WiFi.status() != WL_CONNECTED; i++) delay(250);
}

void ackCommand(int id, bool ok) {
  HTTPClient http;
  http.begin(String(SERVER) + "/api/device/commands/" + id + "/ack");
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-API-Key", API_KEY);
  String body = String("{\"success\":") + (ok ? "true" : "false") +
                ",\"valve_state\":\"" + (valveOpen ? "OPEN" : "CLOSED") + "\"}";
  http.POST(body);
  http.end();
}

void setup() {
  Serial.begin(115200);
  pinMode(FLOW_PIN, INPUT_PULLUP);
  pinMode(LEAK_PIN, INPUT_PULLUP);
  pinMode(VALVE_PIN, OUTPUT);
  setValve(true);
  attachInterrupt(digitalPinToInterrupt(FLOW_PIN), onPulse, FALLING);
  connectWiFi();
}

void loop() {
  if (millis() - lastReport < REPORT_MS) return;
  unsigned long elapsed = millis() - lastReport;
  lastReport = millis();

  noInterrupts();
  unsigned long count = pulses;
  pulses = 0;
  interrupts();

  float liters = count / PULSES_PER_LITER;
  float flowLpm = liters / (elapsed / 60000.0);
  float pressure = readPressureBar();
  bool leak = digitalRead(LEAK_PIN) == LOW;   // LOW = wet on most modules

  if (leak && valveOpen) setValve(false);      // local fail-safe, works offline

  connectWiFi();
  if (WiFi.status() != WL_CONNECTED) return;

  JsonDocument doc;
  doc["flow_rate"] = flowLpm;
  doc["pressure"] = pressure;
  doc["leak_sensor"] = leak;
  doc["volume_liters"] = liters;
  doc["valve_state"] = valveOpen ? "OPEN" : "CLOSED";
  doc["rssi"] = WiFi.RSSI();
  doc["firmware"] = "1.0.0";
  String body;
  serializeJson(doc, body);

  HTTPClient http;
  http.begin(String(SERVER) + "/api/device/readings");
  http.setTimeout(3000);
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-API-Key", API_KEY);
  int code = http.POST(body);
  if (code == 201) {
    JsonDocument reply;
    if (!deserializeJson(reply, http.getString())) {
      if (!reply["next_report_in_s"].isNull()) REPORT_MS = reply["next_report_in_s"].as<unsigned long>() * 1000;
      JsonVariant cmd = reply["command"];
      if (!cmd.isNull()) {
        const char* action = cmd["action"];
        setValve(strcmp(action, "OPEN") == 0);
        ackCommand(cmd["id"].as<int>(), true);
        Serial.printf("Valve command %s executed\n", action);
      }
    }
  } else {
    Serial.printf("Server error %d\n", code);
  }
  http.end();
}
