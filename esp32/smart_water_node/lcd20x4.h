// Small driver for a 20x4 HD44780 LCD behind a PCF8574 I2C backpack (P0=RS P1=RW P2=EN P3=light P4-7=D4-7).
// Why not a library: a broken display cable must never stall the pump protection. Every row is one
// short I2C transfer, the first error stops the update, and the display is set up again when it is back.
#pragma once
#include <Arduino.h>
#include <Wire.h>

class Lcd20x4 {
 public:
  Lcd20x4() { memset(want, ' ', sizeof(want)); memset(shown, 0, sizeof(shown)); }
  bool begin(TwoWire& bus) { wire = &bus; return start(); }
  bool present() const { return ok; }
  uint8_t address() const { return addr; }

  void setRow(uint8_t r, const char* text) {
    if (r > 3) return;
    size_t n = strlen(text);
    for (uint8_t i = 0; i < 20; i++) want[r][i] = i < n ? text[i] : ' ';
  }

  // Sends only the rows that changed. Sets the display up again every minute, because electrical
  // noise from the relay or pump can garble an LCD without any I2C error.
  void refresh() {
    unsigned long now = millis();
    if (!ok) {
      if (now - lastTry < 5000 || !start()) return;
    } else if (now - lastSetup >= 60000 && !start()) {
      return;
    }
    for (uint8_t r = 0; r < 4 && ok; r++)
      if (memcmp(want[r], shown[r], 20) != 0 && writeRow(r)) memcpy(shown[r], want[r], 20);
  }

 private:
  static const uint8_t RS = 0x01, EN = 0x04, LIGHT = 0x08;
  TwoWire* wire = nullptr;
  uint8_t addr = 0;
  bool ok = false, cleared = false;
  unsigned long lastTry = 0, lastSetup = 0;
  char want[4][20], shown[4][20];

  bool answers(uint8_t a) { wire->beginTransmission(a); return wire->endTransmission() == 0; }
  bool end() { ok = wire->endTransmission() == 0; if (!ok) cleared = false; return ok; }
  void nibble(uint8_t high4, uint8_t flags) {   // data is taken when EN falls
    uint8_t v = (high4 & 0xF0) | flags | LIGHT;
    wire->write((uint8_t)(v | EN));
    wire->write(v);
  }
  void byteOut(uint8_t b, uint8_t flags) { nibble(b, flags); nibble(b << 4, flags); }
  bool command(uint8_t c, uint8_t waitMs) {
    wire->beginTransmission(addr);
    wire->write(LIGHT);
    byteOut(c, 0);
    bool sent = end();
    delay(waitMs);
    return sent;
  }
  bool wakeNibble(uint8_t n, uint8_t waitMs) {
    wire->beginTransmission(addr);
    wire->write(LIGHT);
    nibble(n, 0);
    bool sent = end();
    delay(waitMs);
    return sent;
  }
  bool start() {
    lastTry = millis();
    addr = answers(0x3F) ? 0x3F : answers(0x27) ? 0x27 : 0;   // the shop page says 0x3F; 0x27 is the other common one
    if (!addr) { ok = cleared = false; return false; }
    // 8-bit "wake up" three times, then 4-bit mode: works from any state the display is in.
    if (!wakeNibble(0x30, 5) || !wakeNibble(0x30, 1) || !wakeNibble(0x30, 1) || !wakeNibble(0x20, 1)) return false;
    if (!command(0x28, 1) || !command(0x0C, 1) || !command(0x06, 1)) return false;  // 2-line mode, on, left to right
    if (!cleared) { if (!command(0x01, 3)) return false; cleared = true; }
    memset(shown, 0, sizeof(shown));   // send every row again
    lastSetup = millis();
    return true;
  }
  bool writeRow(uint8_t r) {
    static const uint8_t start[4] = {0x00, 0x40, 0x14, 0x54};
    wire->beginTransmission(addr);     // 1 + 4 + 1 + 80 bytes, below the 128 byte Wire buffer
    wire->write(LIGHT);
    byteOut(0x80 | start[r], 0);
    wire->write((uint8_t)(LIGHT | RS));
    for (uint8_t i = 0; i < 20; i++) byteOut((uint8_t)want[r][i], RS);
    return end();
  }
};
