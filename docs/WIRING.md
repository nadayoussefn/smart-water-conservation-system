# Wiring and setup — test rig (firmware 2.x)

Firmware: `esp32/smart_water_node/smart_water_node.ino`
Simulator (without hardware): `tools/simulate_esp32.py`
Step-by-step guide with drawings (Turkish): `docs/baglanti_rehberi.html`

> **⚠ marks what is not certain yet.** Measure it on the real part; the firmware already has a setting for it.

## 1. Water line

```
  5 L tank ──► AW500S pump ──► pressure sensor ──┬──► flow sensor 1 ──► TAP ──► container
     ▲                                           │
     │                                           ├──► LEAK TAP (no sensor) ──► container
     │                                           │
     └──────── flow sensor 2 (return, always open) ◄─┘
```

- The pressure sensor sits at the pump outlet, **before** the first branch.
- The arrow on each flow sensor must point in the direction of the water.
- The return line is always open, so the pump never works against a closed line.
- **Tap and leak water go to a separate container** (decided 2026-12-23); only the return line goes back to the tank.
  The container should hold at least 5 L and **must not touch the scale**. Server setting
  `water_destination = container`; `tools/register_device.py` sets it together with `tank_level_source = load_cell`, `tank_capacity_l = 5` and
  `tank_min_l = 1`. Run it again for a device that was added when the tank was 10 L (answer `n` to keep the key).
- **The 5 L tank empties quickly** (simulated ⚠): about 1 minute with the tap fully open, 2 minutes with only the leak open,
  50 seconds with both. Below 1 L the pump stops by itself; pour the water from the container back into the tank and go on.
- The pump is assumed to suck air below about 0.5 L ⚠. Check it on the rig: if air comes earlier, raise `tank_min_l`.
- The return line moves all the water of the tank about once in 45 seconds. Keep the end of the return hose under water and
  away from the pump inlet, so that the pump does not suck in air bubbles.

## 2. Electrical connections

| Part | Terminal | Connected to | Note |
|---|---|---|---|
| ESP32 | VIN, GND (next to VIN) | 5 V supply | USB or 24→5 V converter, never both at once |
| Flow sensor 1 (tap) | red / black / yellow | 5 V / GND / **GPIO27** | signal goes **through a divider**, see 2.1 |
| Flow sensor 2 (return) | red / black / yellow | 5 V / GND / **GPIO26** | signal goes **through a divider**, see 2.1 |
| Pressure sensor | red / black / yellow | 5 V / **ESP32 GND (next to 3V3)** / **GPIO34** | with a 10 kΩ series resistor, see 2.2 |
| Relay module (5 V coil) | VCC / GND / IN | 5 V / GND / **GPIO25** | no resistor on IN, see 2.3 |
| Pump | + / − | relay **NO** terminal / GND star point | flyback diode across the pump |
| LCD 20x4 I2C | GND / VCC / SDA / SCL | GND / 5 V / **GPIO21** / **GPIO22** | 10 kΩ from SDA and SCL to GND, see 2.7 |
| HX711 | VCC / GND / DT / SCK | 3.3 V / GND / **GPIO32** / **GPIO33** | |
| Load cell (20 kg) | E+ E− A+ A− | HX711 | wire colours depend on the model ⚠ |

**All grounds are connected** (minus of the 24 V supply, minus of the 5 V supply, ESP32 GND), but how they are
connected matters, see 2.5 (star point).

Board: **30-pin ESP32 with micro USB** (ESP32 DevKit V1 type, decided 2026-12-23). It replaces the 38-pin ESP-32U board,
which the PC did not detect over USB. All pins of the plan exist on it, so the firmware does not change.
- The antenna is on the module; no external antenna is needed. Keep that end away from metal, the supply and the pump.
- USB pointing down, left row from the top: EN, VP, VN, **D34**, D35, **D32**, **D33**, **D25**, **D26**, **D27**, D14, D12, D13, **GND**, **VIN**.
- Right row: D23, **D22**, TX0, RX0, **D21**, D19, D18, D5, TX2 (17), RX2 (16), D4, D2, D15, **GND**, **3V3**.
- ⚠ This is the usual order of these boards. Compare it with the print on the real board when it arrives; the print counts.
- **VIN (5 V) and 3V3 are in the two corners next to the USB socket.** 5 V on the 3V3 pin destroys the board.
- The USB chip is a CP2102 or a CH340. If flashing stops at `Connecting...`, hold the BOOT button until it goes on.

### Why these pins?

| Pin | Function | Check |
|---|---|---|
| GPIO27 | flow 1 | Does not affect booting, has a pull-up, supports interrupts ✓ |
| GPIO26 | flow 2 | Same ✓ |
| GPIO34 | pressure | ADC1 can be read while WiFi is on (ADC2 cannot). Input only, no pull-up; fine for analog ✓ |
| GPIO25 | pump | Does not affect booting. It **floats** for about 0.3–1 s between reset and `setup()`; the relay module stays released then, so no resistor is needed (2.3) ✓ |
| GPIO21 / 22 | LCD (I2C SDA / SCL) | Default I2C pins, do not affect booting ✓ |
| GPIO32 / 33 | HX711 | Normal pins unless the board has a 32 kHz crystal (DevKits do not). A floating SCK only puts the HX711 to sleep ✓ |

Pins to avoid:
- **0, 2, 5, 12, 15:** select the boot mode. The board does not start if 12 is HIGH at power-on.
- **6–11:** connected to the flash memory (not on the pin rows of this board).
- **1, 3:** USB serial port.
- **36, 39:** inputs with known WiFi interference.

Free, safe pins for later: 4, 13, 14, 16, 17, 18, 19, 23 (digital) and 35 (input only, ADC1).

### 2.1 Flow sensor signal — never connect the yellow wire directly to the ESP32!
The YF-S201 works with 5–18 V (at least 4.5 V). According to the datasheet its signal is **above 4.5–4.7 V when HIGH**
at a 5 V supply, and below 0.5 V when LOW. ESP32 pins take 3.3 V (absolute limit 3.6 V), so the voltage must be reduced.

**Method used: resistor divider.** Three 10 kΩ resistors (¼ W) per sensor:

```
yellow ──[10 kΩ]──┬── GPIO27 (flow 1) / GPIO26 (flow 2)
                  └──[10 kΩ]──[10 kΩ]── GND
```

Breadboard map: `docs/baglanti_rehberi.html`, section "Direnç haritası".

The datasheet does not say which pull-up resistor is inside the sensor. Calculated HIGH level (5 V supply; ESP32
limits: HIGH ≥ 2.475 V, never above 3.6 V):

| Pull-up inside the sensor | 10k / 20k, ESP32 not connected | 10k / 20k, ESP32 connected | 4.7k / 20k, ESP32 connected |
|---|---|---|---|
| none (driven directly) | 3.33 V | 3.33 V | 3.99 V ✗ |
| 5 kΩ | 2.86 V | 2.93 V | 3.36 V |
| 10 kΩ | 2.50 V | 2.65 V | 2.95 V |
| 20 kΩ | 2.00 V | 2.27 V ✗ | 2.45 V ✗ |

- Worst case (5.1 V, 5 % resistors): the pin sees 3.48 V, below the limit ✓.
- Worst case LOW is 0.72 V (limit 0.825 V) ✓.
- **Before connecting the ESP32**, measure the middle point: connect it if HIGH is **2.6–3.5 V**. Below 2.6 V, replace
  the upper 10 kΩ with **4.7 kΩ** and measure again. Never use 4.7 kΩ without measuring: if the output is driven
  directly, the pin would get about 4 V.
- Do not use small values such as 1 kΩ / 2 kΩ; with the resistor inside the sensor, HIGH can fall below 1 V.
- A 4-channel BSS138 level shifter also works and does not depend on the sensor's resistor.

The firmware needs no change (`INPUT_PULLUP`, counting falling edges). Keep the signal wires short and away from the pump
and the 24 V wires.

### 2.2 Pressure sensor
- It measures 0–1.2 MPa (0–12 bar) as 0.5–4.5 V. This pump reaches about 0.5 bar at most, so the output stays below
  about **0.67 V**.
- That is why there is no divider. The ESP32 reads in its most sensitive range (0 dB, about 0–0.95 V), which gives about
  4 times better resolution.
- **Protection:** sensor → **10 kΩ series resistor** → GPIO34, and **100 nF** from GPIO34 to GND. If a fault puts
  nearly 5 V on the output, the resistor limits the current. A Schottky diode (such as BAT85) from GPIO34 to 3.3 V is
  an optional extra.
- With a divider (for example 10k / 20k), set `PRESSURE_DIVIDER_RATIO = 1.5` and use `ADC_11db` instead of `ADC_0db`.
- The zero voltage is measured at every start with the pump off (0.5 V is used if it is not between 0.40 and 0.60 V).
- **The ESP32 is accurate between about 0.10 and 0.95 V at 0 dB** (Espressif). The signal of 0.5–0.67 V is in the
  middle ✓. Above about 1.3 bar (a stronger pump) the reading would hit its limit.
- **Supply voltage:** the output of such sensors usually depends on their supply voltage ⚠. The 5V/VIN pin of an ESP32
  board powered by USB can be about 4.7 V because of a diode, which means about 6 % error. Use a proper 5 V supply
  (the 24→5 V converter), or calibrate with the final wiring.
- **If the sensor is not connected** (cable off, no 5 V), the voltage is far below the 0.5 V of an empty pipe. After three
  such readings the board reports `pressure_fault`, the display shows "Pressure: no sensor" and the server gives the warning
  `PRESSURE_SENSOR_FAULT`. The leak is then estimated with the load cell only. A loose cable can also float to a
  believable voltage ⚠; that cannot be noticed.

### 2.3 Pump relay (decided 2026-12-22, instead of a MOSFET)
The pump is only switched on and off, so a relay is enough. A relay cannot control the speed and is not made for
switching often.
- **Module:** one channel, **5 V coil** (for example SRD-05VDC), contact rated at least 30 VDC 5 A. Best is a model
  with an H / L trigger jumper that works with 3.3 V. ⚠ The model is not known yet.
- **Power side:** 24 V + → **COM**; **NO** → pump `+`; pump `−` → GND star point (thick wire). **NC stays empty**, so the
  pump stops when the power is lost.
- **Control side:** VCC → 5 V converter (the coil needs about 80 mA, not from the ESP32 3V3 pin), GND → GND, IN → GPIO25.
- **Flyback diode** across the pump: the striped end (cathode) at `+` (1N5819 / SS34). The diode on the module only
  protects the coil.
- **No pull-up or pull-down on IN.** With IN open the relay stays released, so the pump does not run while the ESP32
  starts. On a LOW-trigger module a resistor to GND could switch the relay on.
- **Trigger level:** `PUMP_RELAY = RELAY_HIGH_TRIGGER` or `RELAY_LOW_TRIGGER`. The default is `RELAY_UNKNOWN`: the board
  does not touch the relay pin and refuses ON. Do not connect IN to GPIO25 before the level is known and set. With the
  wrong setting the pump runs at power-on, and the local dry-run protection cannot stop it.
- **Checks without the ESP32:** with IN open its voltage must not be above 3.6 V. Touch IN to 3.3 V and to GND: the relay
  must switch on with one and off with the other. If it is on with both, 3.3 V cannot switch this module off. On a
  module with a separate `JD-VCC` pin, remove the jumper, feed VCC from 3V3 and JD-VCC from 5 V.
- **If the contact sticks**, the software cannot stop the pump; the server only warns with `PUMP_NOT_STOPPED`. Put a hand
  switch in the 24 V + line.

### 2.4 Power
- Pump: 24 V, 920 mA (datasheet). The supply should give at least **24 V 2 A** (reserve for starting).
- ESP32 and sensors: 5 V from USB or a 24→5 V converter (such as LM2596 / MP1584, at least 1 A). Do not connect USB and
  the converter to the ESP32 at the same time.
- The 24 V line can drop for a moment when the pump starts. Put a **470 µF** capacitor between 24 V + and − on the COM side
  of the relay. If the 5 V drops, the ESP32 restarts and the pump stays off (the safe side).

### 2.5 Grounding — important for the pressure reading
The pressure signal changes by only about 0.17 V for 0.5 bar: **1 mV ≈ 0.003 bar.** If the pump current (about 1 A)
flows through the ESP32 ground wire, even a small voltage drop (0.05 Ω × 1 A = 50 mV ≈ 0.15 bar) falsifies the pressure
while the pump runs.
- The pump current (24 V + → relay → pump → 24 V −) returns **directly to the supply** through its own thick wires.
- The ESP32 ground goes to the minus of the supply at **one single point** (star point).
- The minus rail of the breadboard goes to the **OUT− of the 5 V converter**, not to the ESP32 GND pin. The relay coil
  (about 80 mA), the display and the flow sensors use this rail, so their current does not flow through the ESP32 board.
- On long breadboards the + and − rails can be interrupted in the middle; join both halves with a wire.
- The ground of the pressure sensor and the 100 nF use an ESP32 GND pin **of their own** (right row, next to 3V3). The relay
  and the display do not share it.

### 2.6 Load cell
- A full tank weighs about 5.3 kg (5 L of water + empty jug ⚠) plus the platform. A **10 kg** bar load cell is enough; a 20 kg
  one works too.
- The HX711 is powered from 3.3 V, so its DT signal fits the ESP32.
- **The hoses must not pull on the scale.** Leave the hoses to and from the tank loose and fix them somewhere outside the
  scale. A tight hose falsifies the weight and therefore the leak amount.
- On in the firmware (`HAS_LOAD_CELL 1`); needs the "HX711" library by Bogdan Necula. Until it is calibrated the board
  sends no weight and the display shows `Tank: not calibrated`.

### 2.7 Display (20x4, I2C)
Product: [Robotistan 20x4 I2C LCD](https://www.robotistan.com/20x4-lcd-ekran-i2c-lehimli-mavi-display).
According to the page: 5 V supply, address **0x3F**, pin order GND VCC SDA SCL.
- VCC → 5 V converter, GND → GND, SDA → GPIO21, SCL → GPIO22.
- **Voltage ⚠:** the page does not mention the I2C pull-up resistors. On such modules SDA and SCL usually have about
  4.7 kΩ to 5 V. A **10 kΩ** resistor from each line to GND lowers this to about 3.4 V. Measure before connecting the
  ESP32: it must be **3.0–3.5 V**. (With 2.2 kΩ pull-ups it would be 4.1 V, with 10 kΩ 2.5 V; then other resistors are needed.)
- On paper the 5 V chip wants about 3.5 V for HIGH. 3.4 V usually works but is not guaranteed. If the display is
  unstable, a BSS138 level shifter solves it.
- 100 kHz, cable shorter than 30 cm. No library is needed (`lcd20x4.h`). The address 0x3F is tried first, then 0x27.
- Rows: 1) pressure, 2) tap and return flow (L/min), 3) water in the tank, 4) pump and WiFi. With a warning, row 4
  alternates between the warning and the state. The measurements stay visible without WiFi. If the display cable comes
  off, the board keeps working and the display recovers by itself.

## 3. First start and calibration

1. Create an account on the website, then run `venv/Scripts/python.exe tools/register_device.py`. It adds the device to
   the account and writes the server address and the device key to `esp32/smart_water_node/secrets.h`. Add the WiFi name
   and password to the same file yourself (2.4 GHz network).
2. Flash with `venv/Scripts/python.exe tools/flash_esp32.py` (add `--relay high` or `--relay low` once the trigger level is
   known). The tool shows the first output of the board. Look for `Pressure zero: 0.5xx V`.
   If the board prints `NOT SAVED: the settings memory is full` (it was used in another project), flash once with
   `--clear-settings`. This also deletes a stored load cell calibration.
3. Start the pump from the website. With the taps closed, expect about 0.2–0.3 bar and a return flow of about 5–8 L/min
   (from the simulator ⚠).
4. **Flow sensors:** fill exactly 1 L from the tap into a measuring cup, note the counted litres and correct
   `PULSES_PER_L_1`. Do the same for the return sensor (`PULSES_PER_L_2`).
5. **Load cell:** type these commands in the Serial Monitor (115200):
   - `t`: tare. Send it **with the empty tank on the scale**.
   - `c 2000`: put a known weight (for example 2000 g) next to the empty tank, then send it.
   - `p`: print the current weight.

   The values are stored on the board. Because the empty tank is part of the tare, `tank_empty_weight_g` stays **0**
   on the server (default), and the display and the server show the same tank level.
6. **Leak estimate (about 3 minutes):** with the pump running, start `venv/Scripts/python.exe tools/calibrate_leak.py`
   (texts in Turkish). With the **leak tap closed** it asks you to hold the normal tap closed, half open and fully open.
   Calibrate the flow sensors (step 4) **first**, and repeat this step after changing the pump or a sensor.
   - The tank does not last for the whole calibration (about 5 L). Before the last position the tool asks you to close the tap
     and pour the water back.
   - **Checking the accuracy:** collect the leak water in a measuring cup for 1 minute and compare it with the display.
   - Do this step even if the load cell is calibrated: the load cell measures the amount more exactly, the pump curve
     reacts faster. The system uses both and lets them confirm each other for an early stop.
7. **Tank level:** `tank_level_source = load_cell` (set by `tools/register_device.py`). Without a load cell use `estimate`
   and send `POST /api/devices/<id>/tank {"volume_l": 10}` after filling the tank.

## 4. Protections

| Situation | Who notices | What happens |
|---|---|---|
| Pump on, no pressure and no flow (6 s) | **Board**, even without the server | Pump stops; the server gets `local_stop_reason: DRY_RUN` |
| Pump on, no contact with the server for 30 s | **Board** | Pump stops, because nobody would notice a leak; the server gets `local_stop_reason: NO_SERVER` later |
| Pump on, no pressure and no flow | Server (`PUMP_NO_PRESSURE`) | Critical alert + OFF command |
| Tank below `tank_min_l` | Server (`TANK_LOW`) | Critical alert + OFF (if the level is known) |
| Leak of 1.4 L/min or more | Server (`LEAK_DETECTED`) | Critical alert + OFF, if `auto_pump_stop` is on |
| Pump "off" but still pressure | Server (`PUMP_NOT_STOPPED`) | Warning |
| Pressure sensor not connected | Board + server (`PRESSURE_SENSOR_FAULT`) | Warning; the pressure is not used for the leak estimate |
| Load cell cannot be read | Server (`LOAD_CELL_FAULT`) | Warning; the estimate is used |

The pump is **never started automatically**; it needs a command from the website. A start command that does not reach the
board within 30 s is dropped.

## 5. Limits of the leak estimate
- The flow sensors read 0 below about 1 L/min. A tap that is only just open looks like a small leak; the system warns but
  does not stop the pump.
- The pump stops at 1.4 L/min or more, and a warning is given from 0.6 L/min (`leak_alarm_lpm`, `leak_warn_lpm`).
- Without the pump calibration the reaction is slower. Without the load cell as well, the amount is unknown and only a
  sudden leak gives a warning.
- The numbers come from simulation. The real accuracy must be measured on the rig (section 3, step 6).
