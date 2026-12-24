# Sajag AgroGuard

[![CI](https://github.com/SouryaneelPal/sajag-agroguard/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/SouryaneelPal/sajag-agroguard/actions/workflows/ci.yml)
[![Firmware release](https://github.com/SouryaneelPal/sajag-agroguard/actions/workflows/release.yml/badge.svg)](https://github.com/SouryaneelPal/sajag-agroguard/actions/workflows/release.yml)

Software and firmware for **Sajag AgroGuard**, Team **eYIC##2000**'s entry in the
**e-Yantra Innovation Challenge (eYIC) 2026-27**, IIT Bombay.

> **Status:** early development. The drivers for the HC-SR04, the GPS, the water
> sensor and the Arduino Uno valve **were tested on the real hardware on 8–10 Dec 2026**
> (results in [docs/hardware_status.md](docs/hardware_status.md)). The HW-290 is not
> wired yet, and the GPS got its first outdoor fix but cannot hold it yet; a retry
> from open ground is planned. Sensors we have not bought
> yet are placeholders that deliberately return no readings.

## What is AgroGuard?

AgroGuard is a **Smart Pod** full of sensors, carried by a narrow rubber-tracked
robot called the **Furrow Crawler**. The crawler drives along the furrow between
crop rows, so it can check plants and soil without trampling the crop.

| Phase | What it does |
|---|---|
| **Phase 0** – before sowing | Tests the soil (N, P, K, pH, EC, moisture, temperature) and recommends crops. |
| **Phase 1** – growing season | Looks for early signs of crop stress with a NoIR camera (NDVI), an infrared leaf thermometer (CWSI), a two-chamber "electronic nose" and a contact microphone on the stem. |
| **Phase 1.5** – care | Waters and fertilises automatically using a solenoid valve, dosing pump and flow sensor. |
| **Alerts** | Sends farmers SMS messages in their own language through a 4G module. |

## Team

| Name | Role |
|---|---|
| Souryaneel Pal | Team lead |
| Divyanka Shah | Team member |
| Surashri Banerjee | Team member |
| Suryansh Khanna | Team member |
| Dr. Aruna M. | Mentor |

## Hardware status

| Part | Status | Code |
|---|---|---|
| Raspberry Pi 4 Model B 8 GB | ✅ Have | `raspberry_pi/` |
| HW-290 / GY-87 (MPU-6050, BMP180, HMC5883L) | ✅ Have | `sensors/hw290_motion.py` |
| u-blox NEO-6M GPS | ✅ Have | `sensors/gps_neo6m.py` |
| HC-SR04 ultrasonic | ✅ Have | `sensors/ultrasonic_hcsr04.py` |
| Water / rain sensor + Arduino Uno (also runs the timed valve through a relay on pin 7; no valve wired yet) | ✅ Have | `arduino_uno/`, `sensors/uno_serial_bridge.py`, `sensors/uno_valve_control.py` |
| ESP32 DevKit V1 | ✅ Have | `esp32_crawler/blink_test/` |
| MLX90614, NoIR camera + webcam, RS485 soil probe, pH kit, BME280, BH1750, MiCS-6814 + ADS1115, 2x ENS160 + AHT21, piezo mic, HX711 + load cell, YF-S201, 4G module | 🛒 To buy | placeholders in `sensors/` |
| Gearmotors + encoders, Cytron MDD10A | 🛒 To buy | `esp32_crawler/motor_control/` (skeleton) |
| NEMA17 + TMC2209, linear actuator, MG996R servos, solenoid valve, dosing pump, relay | 🛒 To buy | planned |

There is a full list in [docs/hardware_status.md](docs/hardware_status.md).

## Folder guide

```
raspberry_pi/
  deploy/              systemd services: start the backend and logger at boot
  config.yaml          all pins, I2C addresses, serial ports and the log interval
  requirements.txt     Python packages
  setup_pi.sh          one-time Pi setup (I2C, serial, packages, venv)
  data_logger.py       logs every connected sensor to a CSV file
  sensors/             one Python module per sensor (placeholders marked clearly)
  tests/               one runnable test per sensor, prints readings every second
  unit_tests/          hardware-free pytest tests (run automatically by CI)
arduino_uno/
  water_sensor_bridge/ Uno sketch: water sensor -> JSON lines over USB, plus the timed
                       valve (DOSE / STOP / HEARTBEAT commands, see docs/hardware_status.md)
esp32_crawler/
  blink_test/          first ESP32 test (on-board LED)
  motor_control/       crawler motor pin plan and structure (TODO, motors not bought)
tools/
  compile_firmware.sh  compiles every sketch with arduino-cli (used by CI)
.github/workflows/     CI and firmware release automation
docs/
  wiring.md            pin tables for every sensor
  ci_cd.md             how the automatic checks and releases work
  setup_guide.md       flash the SD card, SSH from a Mac, flash the boards
  hardware_status.md   what we have and what we still need to buy
  pi_autostart.md      start the backend and logger at boot (systemd)
```

## Quick start (on the Raspberry Pi)

The step-by-step version, starting from a blank SD card, is in [docs/setup_guide.md](docs/setup_guide.md).

```bash
ssh <your-username>@agroguard.local
cd ~/sajag-agroguard/raspberry_pi
bash setup_pi.sh && sudo reboot          # first time only

# every time you log in:
cd ~/sajag-agroguard/raspberry_pi
source ~/agroguard-venv/bin/activate
```

Run one test at a time (Ctrl+C stops it):

| Sensor | Command |
|---|---|
| HW-290 motion / pressure / compass | `python tests/test_hw290_motion.py` |
| HC-SR04 distance | `python tests/test_ultrasonic_hcsr04.py` |
| NEO-6M GPS | `python tests/test_gps_neo6m.py` |
| Arduino Uno water sensor | `python tests/test_uno_serial_bridge.py` |
| Placeholders (works without hardware) | `python tests/test_placeholders.py` |
| All sensors to CSV | `python data_logger.py` (or `--once`, or `--interval 10`) |
| Backend + UI, mock valve (default) | `uvicorn app.main:app` then open `/ui/ui-prototype.html` |
| Backend + UI, Uno valve (relay on pin 7) | `SAJAG_VALVE=uno uvicorn app.main:app` (add `SAJAG_DEMO_MODE=1` for 10 s demo runs) |

With `SAJAG_VALVE=uno`, approving a dose in the UI sends `DOSE` to the Uno and the backend
owns the Uno's serial port: it keeps sending `HEARTBEAT` while the valve is open and saves
the Uno's water readings itself. Start `data_logger.py` with the same `SAJAG_VALVE=uno`
so it skips the Uno. `SAJAG_VALVE=uno` opens a real valve from an API with no login yet
(see the TODO(security) list in `app/main.py`): bench testing only, never on a farm.

On a laptop (no hardware needed) you can run the automatic checks the same way CI does:
`pip install -r raspberry_pi/requirements-dev.txt`, then `ruff check raspberry_pi` and `pytest`.
See [docs/ci_cd.md](docs/ci_cd.md).

Log files are saved in `raspberry_pi/logs/`. They are git-ignored, so field
data never ends up on GitHub by accident.

## Auto-start on the Pi

To have the backend and the logger start by themselves at boot, and restart if they crash or
freeze, install the systemd services once:

```bash
bash ~/sajag-agroguard/raspberry_pi/deploy/install_services.sh
journalctl -u sajag-backend -f        # watch the backend's log
```

The backend then listens on 127.0.0.1 only, with the Uno valve and **demo mode on**.
How to check it, read the logs, turn demo mode off and remove it all is in
[docs/pi_autostart.md](docs/pi_autostart.md).

## Safety

- **The Raspberry Pi's GPIO pins are 3.3 V only.** Putting 5 V on any GPIO pin
  can permanently damage the Pi. The 5 V pins (2 and 4) are power outputs only.
- **HC-SR04 Echo must go through the voltage divider** (1 kΩ from Echo to GPIO24,
  2.2 kΩ from GPIO24 to GND, ≈3.4 V at the GPIO). Echo outputs 5 V. Never connect it directly.
- The Arduino Uno is a 5 V board. Only connect it to the Pi by **USB**, never
  pin-to-pin, unless you use a level shifter.
- **The Uno's timed valve protects itself:** it starts closed after every power-on or
  reset, refuses any dose over 5,728 s (the 350 L cap at 55 drippers × 4 L/h), and
  closes if the Pi sends no `HEARTBEAT` for 10 s. Tested with the built-in LED on
  9 Dec 2026 (results in [docs/hardware_status.md](docs/hardware_status.md)).
- **The valve relay is on Uno pin 7, never pin 13.** The bootloader blinks pin 13 after
  every reset, which would briefly switch on a relay there. The relay board's inputs are
  active-low, so the sketch holds pin 7 HIGH (relay off, valve closed) from the moment it
  starts; the "L" LED on pin 13 just shows the valve state. Wiring in
  [docs/wiring.md](docs/wiring.md).
- The ESP32 is also 3.3 V only. Motor encoders powered from 5 V need dividers too.
- **Power the Pi with a good 5 V 3 A USB-C supply** (the official one is best).
  Weak supplies cause random crashes and SD card corruption. A lightning-bolt
  icon or "under-voltage" in `dmesg` means the supply is too weak.
- **Turn the power off before changing any wiring.**
- Motors, servos, the valve, the pump and the 4G module must have **their own power
  supplies**, never the Pi's 5 V pin. They all need a common ground.
- Shut down with `sudo shutdown -h now` before unplugging the Pi.
- Never commit passwords, phone numbers, SIM PINs or API keys. Put them in a
  `.env` file on the Pi (copy `.env.example`). `.env` is git-ignored.

## Libraries and credits

All code in this repository was written for this project. We use these
open-source libraries and tools, and thank their authors:

| Library / tool | Used for | Licence |
|---|---|---|
| [smbus2](https://github.com/kplindegaard/smbus2) | I2C access | MIT |
| [pySerial](https://github.com/pyserial/pyserial) | Serial ports (GPS, Arduino) | BSD-3-Clause |
| [pynmea2](https://github.com/Knio/pynmea2) | Parsing GPS NMEA sentences | MIT |
| [gpiozero](https://github.com/gpiozero/gpiozero) | HC-SR04 timing on GPIO | BSD-3-Clause |
| [lgpio](https://abyz.me.uk/lg/) | GPIO back-end for gpiozero | Unlicense |
| [PyYAML](https://github.com/yaml/pyyaml) | Reading `config.yaml` | MIT |
| [FastAPI](https://github.com/fastapi/fastapi) (with Starlette and Pydantic) | Backend web API (`raspberry_pi/app/`) | MIT (Starlette: BSD-3-Clause) |
| [Uvicorn](https://github.com/encode/uvicorn) | Web server for the backend | BSD-3-Clause |
| [HTTPX](https://github.com/encode/httpx) | FastAPI test client in the unit tests | BSD-3-Clause |
| [pytest](https://pytest.org) | Hardware-free tests | MIT |
| [Ruff](https://github.com/astral-sh/ruff) | Code checking | MIT |
| [arduino-cli](https://github.com/arduino/arduino-cli) | Compiling firmware in CI | GPL-3.0 |
| [GitHub Actions](https://docs.github.com/actions) (`actions/checkout`, `actions/setup-python`, `actions/cache`, `arduino/setup-arduino-cli`) | CI and releases | MIT |
| [Arduino core](https://github.com/arduino/ArduinoCore-avr) / [Arduino-ESP32 core](https://github.com/espressif/arduino-esp32) | Uno and ESP32 firmware | LGPL-2.1 |

Fonts: Noto Sans Devanagari and Noto Sans Tamil, © The Noto Project Authors,
SIL OFL 1.1. They are bundled in `docs/fonts/` so the UI works offline; the
licence is in [`docs/fonts/OFL.txt`](docs/fonts/OFL.txt).

The sensor register maps and compensation formulas come from the manufacturers'
datasheets: InvenSense MPU-6000/MPU-6050 Register Map, Bosch Sensortec BMP180
datasheet, and the Honeywell HMC5883L datasheet.
