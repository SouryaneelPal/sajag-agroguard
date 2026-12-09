# Hardware status

"Code" describes what exists in this repository. Nothing here should be
read as "tested and working" until the team has run it on real hardware
and recorded the result.

## Have now

| Part | Connected to | Code | Status |
|---|---|---|---|
| Raspberry Pi 4 Model B 8 GB | — (main computer, hostname `agroguard`) | `raspberry_pi/` | Running headless, SSH works |
| HW-290 / GY-87 (MPU-6050, BMP180, HMC5883L) | Pi I2C bus 1 | `sensors/hw290_motion.py` | Not wired yet: header pins need soldering |
| u-blox NEO-6M GPS (GY-GPS6MV2) | Pi UART `/dev/serial0` | `sensors/gps_neo6m.py` | Wired and tested on 8 Dec 2026: data link OK, no fix indoors yet; outdoor fix test pending |
| HC-SR04 ultrasonic | Pi GPIO23 / GPIO24 (divider) | `sensors/ultrasonic_hcsr04.py` | Wired and tested on 8 Dec 2026: readings within 0.15 cm of measured distances (see below) |
| Water / rain sensor | Arduino Uno A0 | `arduino_uno/water_sensor_bridge/` | Wired and tested on 9 Dec 2026: dry 0, wet ~252–277 (see below) |
| Arduino Uno (CH340 clone) | Pi USB `/dev/serial/by-id/usb-1a86_USB2.0-Ser_-if00-port0` | `sensors/uno_serial_bridge.py` | Wired and tested on 9 Dec 2026: Pi reads every message, 0 bad lines (see below) |
| ESP32 DevKit V1 (ESP32-WROOM-32) | USB (for flashing) | `esp32_crawler/blink_test/` | Not tested yet |

## HC-SR04 test notes (8 Dec 2026)

Wiring used:

| HC-SR04 pin | Raspberry Pi |
|---|---|
| VCC | pin 4 (5 V) |
| GND | pin 14 (GND) |
| Trig | pin 16 (GPIO23) |
| Echo | pin 18 (GPIO24) through a 1 kΩ + 2.2 kΩ divider (≈3.4 V at the GPIO) |

First run (`tests/test_ultrasonic_hcsr04.py`, 20 seconds): 20 readings, all
36.2–36.3 cm, no missed echoes.

Wall accuracy check: sensor facing a wall, 10 seconds per round, one reading
every 0.5 s (19 readings per round, no missed echoes in any round).

| Round | Reference distance | Average | Min | Max | Difference (average − reference) |
|---|---|---|---|---|---|
| 1 | 29.5 cm (ruler) | 29.50 cm | 29.5 cm | 29.5 cm | +0.00 cm |
| 2 | 21.0 cm (ruler) | 21.10 cm | 21.1 cm | 21.1 cm | +0.10 cm |
| 3 | ~15.6 cm (calculator used as the ruler) | 15.75 cm | 15.5 cm | 15.9 cm | +0.15 cm |

- All three rounds were within our 1 cm target.
- Round 3 used a calculator (~15.6 cm long) as the ruler, so its reference
  distance is less exact than rounds 1 and 2.
- Known small limit: in round 3 the reading switched between 15.5 and 15.9 cm.
  gpiozero times the echo in software, and Linux can be a few tens of microseconds late,
  which shows up as a few millimetres. Using the pigpio pin factory could
  improve this later.
- The HC-SR04 cannot measure closer than about 2 cm, and readings get jumpy if
  it is not facing the surface straight on.

## Water sensor + Arduino Uno test notes (9 Dec 2026)

Wiring used:

| From | To |
|---|---|
| Water sensor S | Uno A0 |
| Water sensor + | Uno 5V |
| Water sensor − | Uno GND |
| Uno USB-B port | Pi USB port (also powers the Uno) |

Sketch: `arduino_uno/water_sensor_bridge`, 115200 baud, one JSON line per second.
Each run lasted 15 seconds. "Wet" means the striped part of the sensor was
dipped halfway into water.

| Run | Readings | Bad lines skipped | Min | Max | Average |
|---|---|---|---|---|---|
| Uno → Mac, dry | 13 | — | 0 | 0 | 0.0 |
| Uno → Mac, wet | 14 | — | 221 | 268 | 251.6 (≈1.23 V) |
| Uno → Pi, dry | 14 | 0 | 0 | 0 | 0.0 |
| Uno → Pi, wet | 14 | 0 | 262 | 285 | 277.1 |

- Dry reads 0 and wet reads about 250–280 out of 1023, so the sensor and the
  Pi ↔ Uno link both work. Through the Pi, every message arrived, one per
  second, with 0 bad lines.
- Opening the port restarts the Uno. The driver waits 2 s and throws away
  everything received before that, so start-up noise never became a reading.
  This also throws away the Uno's `"started"` line.
- The Pi names this clone Uno `/dev/ttyUSB0`, not `/dev/ttyACM0`; `config.yaml`
  now uses its `/dev/serial/by-id/` name.
- This sensor only shows water / no water and a rough depth. It is not
  calibrated to any unit, and the wet reading creeps up for a while after dipping.
- Its bare tracks corrode if left wet and powered: dry it after each test.

## To buy

| Part | Purpose / phase | Code |
|---|---|---|
| MLX90614 IR thermometer | Leaf temperature, CWSI (Phase 1) | placeholder |
| Pi Camera Module 3 NoIR + USB webcam | NDVI imaging (Phase 1) | placeholder |
| 7-in-1 RS485 soil probe + RS485-USB adapter | NPK, pH, EC, moisture, temp (Phase 0) | placeholder |
| pH kit | Cross-checking the soil probe pH | — |
| BME280 | Air temperature / humidity / pressure | placeholder |
| BH1750 | Light level | placeholder |
| MiCS-6814 + ADS1115 | E-nose chamber 1 (Phase 1) | placeholder |
| 2x ENS160 + AHT21 | E-nose chambers 1 and 2 (Phase 1) | placeholder |
| Piezo contact mic (+ preamp, USB sound card) | Stem acoustic emissions (Phase 1) | placeholder |
| HX711 + load cell | Weighing | placeholder |
| YF-S201 flow sensor | Irrigation volume (Phase 1.5) | placeholder |
| 4G module (A7670C or SIM7600) | Farmer SMS alerts | placeholder |
| 2x 12 V gearmotors with encoders | Furrow Crawler tracks | `esp32_crawler/motor_control/` (skeleton) |
| Cytron MDD10A | Motor driver | `esp32_crawler/motor_control/` (skeleton) |
| NEMA17 + TMC2209 | Sensor mast | — |
| Linear actuator | Push soil probe into ground | — |
| MG996R servos | Pan / arm movement | — |
| Solenoid valve | Irrigation (Phase 1.5) | placeholder (`sensors/actuators.py`) |
| Dosing pump | Fertigation (Phase 1.5) | placeholder (`sensors/actuators.py`) |
| Relay module | Switching valve and pump | placeholder (`sensors/actuators.py`) |

When a part arrives: write its real driver, add `tests/test_<part>.py`,
remove it from `tests/test_placeholders.py`, and move it to "Have now".
