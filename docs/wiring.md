# Wiring

All Raspberry Pi pins are given as **physical pin number (BCM GPIO name)**.
Pin 1 is the corner pin nearest the SD card slot, marked with a square pad.
The same values live in [`raspberry_pi/config.yaml`](../raspberry_pi/config.yaml);
if you change wiring, change both.

> **Power off the Pi before changing any wiring.** See the Safety section in the README.

## Raspberry Pi 4 pin usage summary

| Physical pin | Name | Used by |
|---|---|---|
| 1 | 3.3 V | Breadboard 3.3 V line: HW-290 VCC, ADS1115 VDD |
| 2 | 5 V | NEO-6M GPS VCC |
| 3 | GPIO2 / SDA1 | Breadboard SDA line: HW-290 SDA, ADS1115 SDA (I2C bus 1) |
| 4 | 5 V | HC-SR04 VCC |
| 5 | GPIO3 / SCL1 | Breadboard SCL line: HW-290 SCL, ADS1115 SCL (I2C bus 1) |
| 6 | GND | GPS GND |
| 8 | GPIO14 / TXD | GPS RX (optional) |
| 9 | GND | Breadboard GND line: HW-290 GND, ADS1115 GND, ADS1115 ADDR |
| 10 | GPIO15 / RXD | GPS TX |
| 14 | GND | HC-SR04 GND, bottom of echo divider |
| 16 | GPIO23 | HC-SR04 Trig |
| 18 | GPIO24 | HC-SR04 Echo **through divider** |
| USB | — | Arduino Uno (`/dev/serial/by-id/usb-1a86_USB2.0-Ser_-if00-port0`, also `/dev/ttyUSB0`) |

## Connected now

### Shared I2C breadboard lines (since 25 Dec 2026)

Pi pins 1, 3, 5 and 9 each go to one line on the breadboard. The HW-290 and the
ADS1115 both plug into those lines, so they share the 3.3 V power, the ground and
I2C bus 1. Each chip has its own address, so they do not clash.

| Pi pin | Breadboard line | HW-290 | ADS1115 (HW-193) |
|---|---|---|---|
| 1 (3.3 V) | 3.3 V | VCC | VDD |
| 9 (GND) | GND | GND | GND and ADDR |
| 3 (GPIO2, SDA1) | SDA | SDA | SDA |
| 5 (GPIO3, SCL1) | SCL | SCL | SCL |

`i2cdetect -y 1` should show `1e`, `48`, `68` and `77`
(`1e` only after the HW-290 compass is switched on, see below).

### HW-290 / GY-87 (MPU-6050 + BMP180 + HMC5883L)

| HW-290 pin | Raspberry Pi | Note |
|---|---|---|
| VCC | pin 1 (3.3 V), through the breadboard 3.3 V line | Board has its own regulator |
| GND | pin 9 (GND), through the breadboard GND line | |
| SDA | pin 3 (GPIO2), through the breadboard SDA line | I2C bus 1 |
| SCL | pin 5 (GPIO3), through the breadboard SCL line | I2C bus 1 |
| FSYNC, INTA, DRDY | not connected | |

I2C addresses: MPU-6050 `0x68`, BMP180 `0x77`, HMC5883L `0x1E`.
The compass only appears after the MPU-6050 "I2C bypass" is switched on, which
`hw290_motion.py` does. Check with `i2cdetect -y 1`: before running the test you
should see `68` and `77`; after running it, `1e` as well. If you see `0d` instead
of `1e`, your board has a QMC5883L clone compass, which needs a different driver.

### ADS1115 16-bit ADC (HW-193 board)

| ADS1115 pin | Raspberry Pi | Note |
|---|---|---|
| VDD | pin 1 (3.3 V), through the breadboard 3.3 V line | Inputs must stay between GND and 3.3 V |
| GND | pin 9 (GND), through the breadboard GND line | |
| SCL | pin 5 (GPIO3), through the breadboard SCL line | I2C bus 1 |
| SDA | pin 3 (GPIO2), through the breadboard SDA line | I2C bus 1 |
| ADDR | breadboard GND line | Sets address `0x48` |
| ALRT | not connected | |
| A0–A3 | not connected yet | Will take the MiCS-6814 outputs (see Planned). Unconnected inputs float at about 0.5–0.7 V |

Driver: `raspberry_pi/sensors/ads1115_adc.py` (address in `config.yaml` under `ads1115_adc`).

### NEO-6M GPS (GY-GPS6MV2)

This is exactly the wiring we used for the GPS test on 8 Dec 2026 (data link worked both ways).

| GPS pin | Raspberry Pi | Note |
|---|---|---|
| VCC | pin 2 (5 V) | Board has its own 3.3 V regulator |
| GND | pin 6 (GND) | |
| TX | pin 10 (GPIO15, RXD) | GPS → Pi: the position data |
| RX | pin 8 (GPIO14, TXD) | Pi → GPS: only needed for sending settings to the GPS |

TX always goes to RX (one side talks, the other listens). Swapping these two wires is the most
common reason for getting no data at all.

Serial port `/dev/serial0`, 9600 baud. The serial **login console must be off**
and the serial **hardware on** (`setup_pi.sh` does this).

### HC-SR04 ultrasonic

| HC-SR04 pin | Raspberry Pi | Note |
|---|---|---|
| VCC | pin 4 (5 V) | |
| GND | pin 14 (GND) | |
| Trig | pin 16 (GPIO23) | 3.3 V pulse is enough |
| Echo | pin 18 (GPIO24) **via divider** | Echo is a 5 V signal |

Echo voltage divider (5 V → 3.3 V):

```
HC-SR04 Echo ──[ 1 kΩ ]──┬──► GPIO24 (pin 18)
                         │
                     [ 2.2 kΩ ]
                         │
                        GND
```

1 kΩ + 2.2 kΩ (≈3.4 V at the GPIO): 5 V × 2.2 kΩ / (1 kΩ + 2.2 kΩ) ≈ 3.4 V.
Swapping the two resistors gives about 1.6 V,
which is too low to read reliably, so double-check which one goes to GND.

### Water / rain sensor → Arduino Uno

Wired and tested on 9 Dec 2026 (results in [hardware_status.md](hardware_status.md)).

| Sensor pin | Arduino Uno |
|---|---|
| S | A0 |
| + | 5V |
| − | GND |

### Valve relay (HL-52S 2-channel board) → Arduino Uno

Relay 1 switches the irrigation valve. **No valve is wired to the screw terminals yet.**
The board has SRD-05VDC 5 V relays and optocoupler inputs. Its inputs are
**active-low**: IN1 LOW = relay on (valve open); IN1 HIGH or not connected = relay off
(valve closed).

| Relay board pin | Arduino Uno | Note |
|---|---|---|
| VCC | 5V | Shared with the water sensor's + (the Uno has only one 5V pin, so use a breadboard 5V line) |
| GND | GND | Any Uno GND pin |
| IN1 | pin 7 | `VALVE_RELAY_PIN` in the sketch. **Not pin 13:** the bootloader blinks pin 13 after every reset |
| IN2 | not connected | Floating = relay 2 off |
| JD-VCC jumper | fitted to VCC | The relay coils run from the same 5 V as VCC |

| Relay 1 screw terminal | Use |
|---|---|
| COM | Valve circuit (later) |
| NO (normally open) | Valve circuit (later): connected to COM only while the relay is on, so relay off = valve closed |
| NC (normally closed) | Not used |

The sketch writes pin 7 HIGH before making it an output, so the relay stays off while
the Uno starts. The Uno's "L" LED (pin 13) still lights while the valve is open.
One relay coil draws about 70–90 mA, which the Uno's USB supply can give.

### Arduino Uno → Raspberry Pi

| Uno | Raspberry Pi | Note |
|---|---|---|
| USB-B port | any USB port | 57600 baud; the USB cable also powers the Uno |

Our Uno is a clone with a CH340 USB chip, so the Pi names it
`/dev/serial/by-id/usb-1a86_USB2.0-Ser_-if00-port0` (also `/dev/ttyUSB0`),
not `/dev/ttyACM0` like a genuine Uno. `config.yaml` uses the by-id name because
it does not change if another USB serial device grabs `ttyUSB0` first.
A second CH340 board would get a similar by-id name and would need a different rule.

The Uno's 5 V pins are never wired to the Pi's GPIO, so the Uno being a 5 V
board is not a problem here.

### ESP32 DevKit V1

Only USB for now (blink test uses the on-board LED on GPIO2).

## Planned (hardware not bought yet)

Values are planned defaults from datasheets and seller listings. **Confirm them
when the parts arrive** before wiring.

### Extra I2C boards (all on pins 3 / 5, 3.3 V power)

| Board | Planned address | Note |
|---|---|---|
| MLX90614 leaf thermometer | `0x5A` | Buy the 3.3 V version |
| BME280 | `0x76` | `0x77` would clash with the BMP180 |
| BH1750 | `0x23` | ADDR pin to GND |
| ENS160 #1 / #2 | `0x52` / `0x53` | Set by the ADD pin |
| AHT21 on both ENS160 boards | `0x38` / `0x38` | **Clash** – plan a TCA9548A multiplexer |

### MiCS-6814 → ADS1115

| MiCS-6814 | ADS1115 |
|---|---|
| RED | A0 |
| OX | A1 |
| NH3 | A2 |

### Other planned Pi connections

| Part | Pi connection | Note |
|---|---|---|
| Pi Camera Module 3 NoIR | CSI camera connector | |
| USB webcam | USB | |
| 7-in-1 RS485 soil probe | RS485-to-USB adapter → USB (`/dev/ttyUSB0`) | Probe needs its own 5–30 V (check label), Modbus RTU, usually 4800 baud |
| HX711 DT / SCK | pin 29 (GPIO5) / pin 31 (GPIO6) | |
| YF-S201 flow sensor pulse | pin 11 (GPIO17) **via 1k/2k divider** | |
| Relay IN1 (solenoid valve) | pin 13 (GPIO27) | Replaced: the valve relay is now driven by the Uno (see above) |
| Relay IN2 (dosing pump) | pin 15 (GPIO22) | Pump on separate 12 V supply |
| 4G module (A7670C / SIM7600) | USB | Needs its own 2 A-capable supply |
| Piezo contact mic | preamp → USB sound card | Never directly to GPIO |

### Planned ESP32 connections (Furrow Crawler)

| Signal | ESP32 GPIO | Goes to |
|---|---|---|
| Left motor PWM | 25 | MDD10A PWM1 |
| Left motor DIR | 26 | MDD10A DIR1 |
| Right motor PWM | 32 | MDD10A PWM2 |
| Right motor DIR | 33 | MDD10A DIR2 |
| Left encoder A / B | 18 / 19 | Encoder outputs (3.3 V level!) |
| Right encoder A / B | 16 / 17 | Encoder outputs (3.3 V level!) |
| GND | GND | MDD10A GND (common ground) |

NEMA17 + TMC2209 mast stepper, linear actuator and MG996R servos: pins not
assigned yet. Servos must have their own 5–6 V supply.
