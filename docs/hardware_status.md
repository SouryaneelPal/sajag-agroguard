# Hardware status

"Code" describes what exists in this repository. Nothing here should be
read as "tested and working" until the team has run it on real hardware
and recorded the result.

## Have now

| Part | Connected to | Code | Status |
|---|---|---|---|
| Raspberry Pi 4 Model B 8 GB | — (main computer, hostname `agroguard`) | `raspberry_pi/` | Running headless, SSH works |
| HW-290 / GY-87 (MPU-6050, BMP180, HMC5883L) | Pi I2C bus 1 | `sensors/hw290_motion.py` | Not wired yet: header pins need soldering |
| u-blox NEO-6M GPS (GY-GPS6MV2) | Pi UART `/dev/serial0` | `sensors/gps_neo6m.py` | Wired and tested on 7 Dec 2026: data link OK, no fix indoors yet; outdoor fix test pending |
| HC-SR04 ultrasonic | Pi GPIO23 / GPIO24 (divider) | `sensors/ultrasonic_hcsr04.py` | Not tested yet |
| Water / rain sensor | Arduino Uno A0 | `arduino_uno/water_sensor_bridge/` | Not tested yet |
| Arduino Uno | Pi USB `/dev/ttyACM0` | `sensors/uno_serial_bridge.py` | Not tested yet |
| ESP32 DevKit V1 (ESP32-WROOM-32) | USB (for flashing) | `esp32_crawler/blink_test/` | Not tested yet |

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
