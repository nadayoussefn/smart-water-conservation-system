"""Build the ESP32 firmware in Docker and flash it over USB.

    venv/Scripts/python.exe tools/flash_esp32.py              # check, build, flash, show the first output
    venv/Scripts/python.exe tools/flash_esp32.py --check      # only the checks, nothing is written
    ... --relay high|low      which level switches the pump relay ON (default: unknown = pump disabled)
    ... --no-wifi             flash even though the WiFi name/password are not filled in
    ... --clear-settings      first empty the settings memory of the board (also forgets the load cell calibration);
                              needed if the board was used in another project
    ... --port COM7           if more than one USB serial board is connected

Needs: pip install esptool, Docker. WiFi and key come from esp32/smart_water_node/secrets.h and are never printed.
"""
import argparse
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

import serial
from serial.tools import list_ports

SKETCH = pathlib.Path(__file__).resolve().parents[1] / "esp32" / "smart_water_node"
USB_VENDORS = {0x10C4: "CP210x", 0x1A86: "CH340/CH910x", 0x0403: "FTDI", 0x303A: "Espressif"}
RELAY = {"unknown": 0, "high": 1, "low": 2}
INI = """[env:board]
platform = espressif32
board = esp32dev
board_build.partitions = min_spiffs.csv
framework = arduino
lib_deps =
    bblanchon/ArduinoJson@^7
    bogde/HX711@^0.7.5
build_flags = -DPUMP_RELAY={relay}
"""
BUILD = ("pip install -q --no-cache-dir platformio > /tmp/log 2>&1 && pio run -j 8 > /tmp/log 2>&1 "
         "&& cp .pio/build/board/bootloader.bin .pio/build/board/partitions.bin .pio/build/board/firmware.bin "
         "/root/.platformio/packages/framework-arduinoespressif32/tools/partitions/boot_app0.bin /proj/out/ "
         "|| { echo 'PROBLEM: the build failed, nothing was written to the board. Last lines:'; tail -25 /tmp/log; exit 1; }")


def find_board(wanted):
    boards = [p for p in list_ports.comports() if p.vid in USB_VENDORS]
    if wanted:
        boards = [p for p in boards if p.device.upper() == wanted.upper()]
    return boards


def check(args):
    problems = []
    boards = find_board(args.port)
    if not boards:
        problems.append("No ESP32 on USB. Use a data cable (not charge-only); if it is plugged in, the USB driver may be missing.")
    elif len(boards) > 1:
        problems.append("Several boards: " + ", ".join(p.device for p in boards) + ". Choose one with --port.")
    path = SKETCH / "secrets.h"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    value = {k: v for k, v in re.findall(r'^\s*#define\s+(\w+)\s+"([^"]*)"', text, re.M)}
    if value.get("WIFI_SSID", "") in ("", "WIFI_ADI", "YOUR_WIFI") or value.get("WIFI_PASS", "") in ("WIFI_SIFRESI", "YOUR_PASSWORD"):
        if not args.no_wifi:
            problems.append("WiFi name or password is not filled in: esp32/smart_water_node/secrets.h (or use --no-wifi).")
    server, key = value.get("SERVER", ""), value.get("API_KEY", "")
    try:
        request = urllib.request.Request(server + "/api/device/config", headers={"X-API-Key": key})
        print(f"asking {server} (the online server can need a minute to wake up) ...", flush=True)
        urllib.request.urlopen(request, timeout=90 if server.startswith("https") else 5).close()
        print(f"server {server}: reachable, device key accepted")
    except Exception as e:  # noqa: BLE001 - any failure means the board could not report either
        problems.append(f"Server {server} did not accept the device ({e}). Online server: run tools/register_device.py. PC: has its IP address changed?")
    return problems, boards


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port")
    ap.add_argument("--relay", choices=RELAY, default="unknown")
    ap.add_argument("--no-wifi", action="store_true")
    ap.add_argument("--clear-settings", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    problems, boards = check(args)
    for p in problems:
        print("PROBLEM:", p)
    if problems:
        return 1
    port = boards[0].device
    print(f"board on {port} ({USB_VENDORS[boards[0].vid]})")
    if args.check:
        return 0

    work = pathlib.Path(tempfile.mkdtemp(prefix="swcs_fw_"))   # holds the WiFi password: always removed
    try:
        shutil.copytree(SKETCH, work / "src")
        (work / "out").mkdir()
        (work / "platformio.ini").write_text(INI.format(relay=RELAY[args.relay]), encoding="utf-8")
        print("building ...", flush=True)
        subprocess.run(["docker", "run", "--rm", "--name", "swcs-fw-build", "--memory", "3g",
                        "--tmpfs", "/proj/.pio:size=900m", "-v", f"{work}:/proj",
                        "-v", "swcs_pio_cache:/root/.platformio", "-w", "/proj",
                        "python:3.12-slim", "sh", "-c", BUILD], check=True)
        out = work / "out"
        if args.clear_settings:
            subprocess.run([sys.executable, "-m", "esptool", "--chip", "esp32", "--port", port,
                            "erase-region", "0x9000", "0x5000"], check=True)   # the "nvs" partition
        print("flashing ...", flush=True)
        subprocess.run([sys.executable, "-m", "esptool", "--chip", "esp32", "--port", port, "--baud", "460800",
                        "write-flash", "0x1000", str(out / "bootloader.bin"), "0x8000", str(out / "partitions.bin"),
                        "0xe000", str(out / "boot_app0.bin"), "0x10000", str(out / "firmware.bin")], check=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print("first output of the board:", flush=True)
    with serial.Serial(port, 115200, timeout=1) as s:
        s.dtr = False
        s.rts = True     # reset, so the start messages are visible
        time.sleep(0.1)
        s.rts = False
        end = time.time() + 20
        while time.time() < end:
            line = s.readline().decode("utf-8", "replace").rstrip()
            if line:
                print("  ", line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
