# Hardware status

"Code" describes what exists in this repository. Nothing here should be
read as "tested and working" until the team has run it on real hardware
and recorded the result.

## Have now

| Part | Connected to | Code | Status |
|---|---|---|---|
| Raspberry Pi 4 Model B 8 GB | — (main computer, hostname `agroguard`) | `raspberry_pi/` | Running headless, SSH works |
| HW-290 / GY-87 (MPU-6050, BMP180, HMC5883L) | Pi I2C bus 1, through the shared breadboard lines | `sensors/hw290_motion.py` | Wired. Tilt, pressure and compass checked live in the app (PR #20). The compass overflows near metal and sometimes skips readings |
| ADS1115 16-bit ADC (HW-193 board) | Pi I2C bus 1 at `0x48`, through the shared breadboard lines | `sensors/ads1115_adc.py` | Wired and tested on 25 Dec 2026: A0 read 0 V and 3.3 V correctly (see below). Nothing on A0–A3 yet; the logger saves the four voltages, the app does not show them |
| u-blox NEO-6M GPS (GY-GPS6MV2) | Pi UART `/dev/serial0` | `sensors/gps_neo6m.py` | Wired and tested on 8 Dec 2026: data link OK. Outdoor test on 9 Dec 2026: first fix after about 15.2 min, but it cannot hold it yet (partial pass, see below) |
| HC-SR04 ultrasonic | Pi GPIO23 / GPIO24 (divider) | `sensors/ultrasonic_hcsr04.py` | Wired and tested on 8 Dec 2026: readings within 0.15 cm of measured distances (see below) |
| Water / rain sensor | Arduino Uno A0 | `arduino_uno/water_sensor_bridge/` | Wired and tested on 9 Dec 2026: dry 0, wet ~252–277 (see below) |
| Arduino Uno (CH340 clone) | Pi USB `/dev/serial/by-id/usb-1a86_USB2.0-Ser_-if00-port0` | `sensors/uno_serial_bridge.py` | Wired and tested on 9 Dec 2026: Pi reads every message, 0 bad lines (see below) |
| Uno timed valve: HL-52S 2-channel relay board, relay 1 (no valve on its terminals yet; relay 2 free for the pump later); the L LED on pin 13 shows the state | Arduino Uno pin 7 (relay IN1, active-low) | `arduino_uno/water_sensor_bridge/`, `sensors/uno_valve_control.py` | Relay on pin 7 bench-tested on the Mac on 25 Dec 2026 with nothing on its terminals: stays off at power-up and reset, DOSE 5, STOP and the 10 s heartbeat cut-off all passed (see below). Earlier, with the LED standing in: tested on the Mac on 9 Dec 2026: DOSE, STOP, HEARTBEAT and the 10 s heartbeat cut-off all worked (see below). Tested through the Pi on 10 Dec 2026: approve → DOSE → HEARTBEAT, Stop, Pi crash and one port owner all passed with the backend (`app/valve.py`, `SAJAG_VALVE=uno`) (see below) |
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

## GPS outdoor test notes (9 Dec 2026)

- Outdoors, with the Pi running on a power bank.
- First fix after about 15.2 minutes.
- The fix kept dropping and never held for a full 60 seconds; only about 4 usable
  satellites.
- **Result: partial pass.** The module and wiring work; the fix is not yet stable.
- **Next:** retry from a more open spot (rooftop or open ground) with the antenna about
  30 cm away from the Pi. If it still fails, add an active GPS antenna on the module's
  u.FL connector.

## Water sensor + Arduino Uno test notes (9 Dec 2026)

Wiring used:

| From | To |
|---|---|
| Water sensor S | Uno A0 |
| Water sensor + | Uno 5V |
| Water sensor − | Uno GND |
| Uno USB-B port | Pi USB port (also powers the Uno) |

Sketch: `arduino_uno/water_sensor_bridge`, 115200 baud at the time (57600 since 15 Dec 2026), one JSON line per second.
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

## Uno timed valve + heartbeat test notes (9 Dec 2026)

No valve or pump is connected. The Uno's built-in "L" LED (pin 13) stands in for
the valve: LED on = valve open. The same `water_sensor_bridge` sketch also keeps
sending the water reading every second, now with a `"valve":"open"|"closed"` field.

Commands the Pi can send (one text line each, 57600 baud). The Uno answers every
command with one JSON line:

| Command | What the Uno does | Reply `result` |
|---|---|---|
| `DOSE <seconds>` | Opens the valve, closes it by itself after that many seconds | `accepted`, or `refused` with a reason |
| `STOP` | Closes the valve at once (also fine if already closed) | `closed` |
| `HEARTBEAT` | "The Pi is still alive"; the reply says if the valve is open | `accepted` |
| anything else | Nothing | `refused` (`"reply":"UNKNOWN"`) |

When the Uno closes the valve by itself it sends an event line, for example
`{"device":"uno","event":"valve closed","reason":"heartbeat lost","open_ms":10000}`.
The reason is either `dose complete` or `heartbeat lost`.

Safety limits, built into the Uno so they still hold if the Pi software has a bug:

- **Closed at power-on and after every reset.** `setup()` closes the valve before doing anything else.
- **Longest dose: 5,728 s (95.5 min).** That is the 350 L KVK cap at 55 drippers × 4 L/h
  (350 ÷ 220 L/h = 5,727.3 s, rounded up). The usual 300 L dose takes 82 min, so it fits.
  `DOSE 6000` is refused. If the dripper count, flow or cap changes, update
  `MAXIMUM_VALVE_SECONDS` in the sketch and in `sensors/uno_valve_control.py`; a unit test checks they match.
- **Heartbeat timeout: 10 s.** While the valve is open, the Pi must send `HEARTBEAT` at
  least every 10 s. If the Pi crashes or the cable is pulled, the valve closes by itself.
- **One dose at a time.** A second `DOSE` while one is running is refused; send `STOP` first.
- **Do not put a real valve on pin 13.** The Uno's bootloader blinks pin 13 for a moment
  after every reset, which would briefly open a real valve. Move it to another pin first.
  (Done on 25 Dec 2026: the relay is on pin 7.)

The Pi side is `sensors/uno_valve_control.py` (`UnoValveController`). The backend uses it
through `app/valve.py` when started with `SAJAG_VALVE=uno`: approving a dose sends `DOSE`,
a background thread sends `HEARTBEAT` every 3 s, and Stop sends `STOP`. It was tested
with the real Uno through the Pi on 10 Dec 2026 (next section).

Test set-up: Uno on the Mac's USB (`/dev/cu.usbserial-10`), sketch uploaded with
`arduino-cli`, driven by `UnoValveController`. The whole test was run three times.
Times are measured on the Mac from sending the command; `open_ms` is the Uno's own count.

| Step | Expected | Result (3 runs) |
|---|---|---|
| a. Start-up | `"started"` line, valve closed | Valve read `closed` in all 3 runs. `"started"` line received in run 2; see the note below for runs 1 and 3 |
| b. `DOSE 5` + heartbeats every 3 s | accepted, closes after 5 s | Pass ×3: `dose complete` after 5.02 s, `open_ms` 5000 |
| c. `DOSE 30`, no heartbeats | closes ~10 s later | Pass ×3: `heartbeat lost` after 10.01–10.03 s, `open_ms` 10000 |
| d. `DOSE 30` + heartbeats, `STOP` after ~4 s | closes at once | Pass ×3: `closed` reply 0.010 s after `STOP` (dose ran 4.02–4.03 s); next heartbeat said `closed` |
| e. `DOSE 6000` | refused | Pass ×3: the Python helper refused before sending; sent straight to the Uno anyway, it replied `refused`, `over maximum`, `maximum_seconds` 5728 |
| f. `DOSE 5` twice | second refused | Pass ×3: second reply `dose already running, send STOP first`; first dose completed after 5 s |
| g. Water readings throughout | one per second, `valve` field right | Runs 2 and 3: 31 and 35 readings, all exactly 1,000 ms apart. Run 1: 34 readings with one 2,000 ms gap (one line lost). 24 readings said `open` in every run, matching the dose times (5 + 10 + 4 + 5 s) |

- Runs 1 and 3 opened the port straight after an upload. Each time, the first line
  (the `"started"` line) arrived unreadable and was skipped. In run 1 one water
  line was also lost (the gap in step g). Opening the port eight more times without
  an upload gave a clean `"started"` line every time, so the cause looks like left-over
  bytes from the upload. It is not fully explained yet. The valve was never affected:
  it read `closed` throughout. In normal use the driver throws away the first 2 s anyway.
- The times in the table come from the Uno's replies and events. The LED itself
  was not timed.
- The Uno-on-the-Pi test is the next section.

## Approve drives the valve, through the Pi (10 Dec 2026)

Set-up: Uno (CH340 clone, `water_sensor_bridge` sketch) plugged into the Pi by USB
(`/dev/serial/by-id/usb-1a86_USB2.0-Ser_-if00-port0`). Backend on the Pi, branch
`approve-drives-valve`, started with `SAJAG_VALVE=uno SAJAG_DEMO_MODE=1` and a throw-away
database in `/tmp`. Every step was driven with HTTP requests on the Pi (not the UI), polling
`GET /api/valve/state` every 0.5 s. The backend checks the Uno once a second, so a "closed"
time measured by the Pi can be up to about 1.5 s late. LED times are from a stopwatch.
`vcgencmd get_throttled` was `0x0` (no under-voltage) before and after.

| Test | Expected | Measured by the Pi | LED (stopwatch) | Result |
|---|---|---|---|---|
| A. Approve, 10 s demo run | LED on within ~1 s, off after ~10 s; `completed`, `dose complete` | Uno replied `accepted` to `DOSE 10` 0.02 s after approve; heartbeats at 3.6, 6.6, 9.6 s (3); closed seen at 10.65 s, reason `dose complete`; status `completed`; audited | On instantly, off after about 10.06 s | Pass |
| B. Stop mid-dose (60 s run) | LED off at once; `stopped`, audited | `DOSE 60` accepted; 1 heartbeat; `STOP` sent at 5.07 s, Uno replied `closed` (`stop command`) at once; status `stopped`, `valve_closed_confirmed: true`; audited | On instantly, off after about 5.1 s | Pass |
| C. Pi crash: `kill -9` of the backend ~10 s into a 60 s run | LED goes off by itself within ~10 s of the kill, long before 60 s | Backend killed at 10.19 s; heartbeats about every 3 s, the last one due at about 10.1 s. After a restart the dose showed `aborted (backend restarted)`, audited, chain OK | Stayed on after the kill, off about 20 s after it came on (about 10 s after the kill) | Pass |
| D. Freeze (`kill -STOP`) | only needed if C closed the valve at the moment of the kill | Not run: in C the LED stayed on after the kill, so closing the port did not reset the Uno | — | Not needed |
| E. One port owner | backend saves water readings; `data_logger.py` skips the Uno | `/api/readings/latest` showed `water_sensor` (`raw_value` 0, dry); 65 readings saved, one every 5 s; `SAJAG_VALVE=uno python data_logger.py --once --no-database` printed `[skip] Arduino Uno: SAJAG_VALVE=uno, so the backend owns its serial port…` | — | Pass |

- In test C the LED went off 10 s after the **last heartbeat** (about 10.1 s), not at the
  kill (10.19 s). This is the Uno's own safety cut-off working with no help from the Pi.
- Stopping the backend with Ctrl+C (`kill -INT`) shut it down cleanly. No dose was running
  at that moment, so the "STOP first on shut-down" step was not seen on hardware (it is
  covered by a unit test).
- Not tested yet: a real valve or pump (the LED on pin 13 still stands in).

## UI driving the real Uno, through the Pi (10 Dec 2026)

Set-up: same Uno and Pi, backend started with `SAJAG_VALVE=uno SAJAG_DEMO_MODE=1
SAJAG_DEMO_VALVE_SECONDS=15` and a throw-away database in `/tmp`, bound to 127.0.0.1:8000.
The UI ran in Chrome on the Mac through an SSH tunnel (Mac port 8001 → Pi port 8000).
Every step was clicked by hand; the Pi's valve state and audit log were checked over SSH
after each step. Audit times are whole seconds. `vcgencmd get_throttled` was `0x0`.

| Step | What was clicked | LED (stopwatch) | Screen | Pi record | Result |
|---|---|---|---|---|---|
| a. Approve, 15 s run | Reset demo → Approve → Approve in the sheet | On at once, off after about 13.5 s (probably a late stopwatch start: the Uno was told 15 s and has timed itself exactly in every earlier test) | Countdown, then "Valve closed: dose complete (reported by the Uno)", "Dose complete", card "Last closed: dose complete" | Opened 19:59:21, completed 19:59:36 (15 s), 4 heartbeats, status `completed`, audited | Pass |
| b. Stop mid-dose | Reset demo → Approve → "Stop valve now" after about 5 s | On at once, off at once when Stop was clicked (5.74 s) | "Valve closed (confirmed by the …). Dose 3 stopped and logged.", card shows closed | Opened 20:02:10, stopped 20:02:15, Uno confirmed `closed`, status `stopped`, audited | Pass |
| c. KVK cap below the dose | KVK → Caps → water 350 → 300 L; Farmer → Doses → Reply 1 | Stayed off | Approve greyed out "Blocked by KVK cap"; red box "Blocked by the Pi…"; red blocked SMS; card Closed | `Set water cap to 300 L`, then `BLOCKED dose 4: 350 L exceeds KVK cap 300 L` (HTTP 409); no DOSE sent | Pass |
| d. Second approve while running | Reset demo → Approve → Doses → Reply 1 while running; a helper script on the Pi also tried to approve a real second dose 2 s in | On once, no flicker, off after about 15.1 s | Red box "SMS Reply 1 failed: dose is already running" (replaced by "Valve closed" a few seconds later); no refusal SMS under the "1" | Second dose: HTTP 409 "dose 5 is still running on the valve", audited. Reply 1: HTTP 409 but **not audited**. Valve kept running dose 5 to `dose complete` | Pi and LED pass; screen and audit problems (fixed below) |
| e. Screen check | Looked over every screen | — | Problems listed below | Audit chain verified (27 entries) | Problems found (fixed below) |

Problems found in steps d and e, fixed the same evening on the `approve-drives-valve`
branch (commits after this test):

- A red box could be replaced by a later green message. Now red boxes stay until the next
  click; the green message is shown under it.
- A refused SMS "1" got no answer. The Pi now sends "Sajag: not approved. <reason>", and
  the UI's phone shows it.
- "Dose is already running" refusals were not audited. They are now
  (`REFUSED approval of dose N: it is already running`).
- The yellow "Mock hardware" chip next to "Valve: Arduino Uno" looked like it was about the
  valve. It is now "Sensors: demo switches".
- After a dose finished, Home said "All good" while other zones were still dry. It now says
  "Dose complete" (and "Watering now" while the valve is open).
- "confirmed by the uno valve" now reads "confirmed by the Uno".
- "Sent 1 queued SMS after signal returned" appeared after every approval with no signal
  loss. The audit now says "Sent approval SMS" (or refusal / valve-failure SMS), and only
  says "after signal returned" when the signal really came back.
- The left-panel note on Doses said "300 L water (82 min)"; it now shows the real dose.
- "Stop valve now" on Doses is greyed out while the valve is closed.
- The second line on Home ("The valve will run about 95 minutes") was pale on pink in dark
  mode; it now keeps a dark colour.

These fixes were checked with unit tests and a headless browser against the mock valve
(also in dark mode). The backend fixes were then re-checked on the real Uno (next section).

## Re-check of the 10 Dec fixes on real hardware

Same Pi and Uno, latest `approve-drives-valve` pulled on the Pi. Backend started with
`SAJAG_VALVE=uno SAJAG_DEMO_MODE=1 SAJAG_DEMO_VALVE_SECONDS=10` and a throw-away database
in `/tmp`. Driven with HTTP requests on the Pi (no UI). LED times are from a stopwatch.

| Test | What the Pi measured | LED (stopwatch) | Result |
|---|---|---|---|
| 1. Approve, 10 s run | The Uno accepted `DOSE 10` in 0.02 s, 3 heartbeats, closed at 10.65 s with `dose complete`; the audit says "Sent approval SMS" | On at once, off at 10.25 s | Pass |
| 2. SMS "1" plus a second dose while a dose runs | Both refused with HTTP 409. The SMS "1" was audited as `REFUSED approval of dose 2: it is already running`, and a "not approved" SMS is in the outbox, marked `SENT`. The second dose was `BLOCKED` (dose 3). Only one "Valve opened" entry; closed at 10.66 s; audit chain OK | On once, no flicker, off at 10.15 s | Pass |

The UI-only fixes (red box stays until clicked, the "Sensors: demo switches" chip name,
greyed-out Stop button) were checked in the headless browser only, not by eye on the real
Uno yet.

## "unknown command" fix on real hardware (15 Dec 2026)

Pi on `main` at `ed45037` (PR #18), `SAJAG_VALVE=uno`, demo mode with 10 s runs, Uno at
115200 baud. LED checked by eye.

| Test | What the Pi measured | LED | Result |
|---|---|---|---|
| A. Restart the backend, then propose and approve at once (5 rounds) | Every round: the sketch started 1.6 s after the port opened, `DOSE 10` accepted 1.4 s after `/health` came up, no "unknown command", dose `completed` | On about 10 s, 5 of 5 | Pass |
| B. Junk `xx` sent before `DOSE 5` (backend stopped, one-off script) | `unknown command` → STOP confirmed the valve closed → second `DOSE 5` accepted → `dose complete` after 5000 ms | On about 5 s | Pass (2nd try) |

Problem found: **the cable link lost bytes at 115200 baud.** Three damaged or missing lines
in about 15 minutes: a water reading with one `"` missing, one HEARTBEAT reply lost (round
1), and the reply in the first try of test B. A 16 MHz Uno makes 115200 baud about 2.1 % too
fast. Changed to 57600 baud (about 0.8 % off) on both sides, and the sketch now throws away
a command line that stops arriving for 100 ms. Not yet re-tested on the real Uno.

## ADS1115 ADC test notes (25 Dec 2026)

HW-193 ADS1115 board on the breadboard, sharing I2C bus 1 with the HW-290. Wiring:
VDD → pin 1 (3.3 V), GND → pin 9, SCL → pin 5, SDA → pin 3, ADDR → GND, ALRT and A0–A3
not connected. The Pi was on the official 5.1 V 3 A supply; `vcgencmd get_throttled`
gave `0x0`. `i2cdetect -y 1` showed `1e`, `48`, `68`, `77`, so the ADS1115 is at `0x48`.

Read-only test with smbus2 (single-shot reads, ±4.096 V range, 128 samples per second):

| Test | Expected | Measured | Result |
|---|---|---|---|
| A0–A3 floating (nothing connected) | Wander, no fixed value | 0.546–0.652 V, changing between reads | Pass |
| A0 jumpered to GND | About 0.000 V | −0.0001 V (raw −1), 5 of 5 reads | Pass |
| A0 jumpered to VDD (3.3 V) | About 3.3 V | 3.2945–3.2948 V (raw 26356–26358) | Pass |

During the A0 tests, A1–A3 stayed floating at about 0.55–0.65 V. The first A0-to-GND try
still floated because the jumper was not making contact; it read correctly once the jumper
was reseated.

## Valve relay bench test (25 Dec 2026)

HL-52S 2-channel relay board (SRD-05VDC 5 V coils, optocoupler inputs, active-low,
JD-VCC jumper on VCC) driven by the Uno on `relay-valve-output`. Wiring: relay VCC → Uno
5V, GND → Uno GND, IN1 → Uno pin 7, IN2 not connected. **Nothing in the screw
terminals.** The Uno was on the Mac (`/dev/cu.usbserial-10`, 57600 baud); commands were
sent from a one-off Python script on the Mac. The board has no power LED, only DS1 and
DS2 for the two relays. Relay and LEDs were checked by eye and ear; times come from the
Uno's own replies.

| Test | Expected | What the Uno reported | What was seen | Result |
|---|---|---|---|---|
| Power-up (USB plugged in) | Relay 1 off, no click | `started`, `"valve":"closed"` | DS1 off, no click; L blinked once (bootloader) | Pass |
| Reset button ×3, plus 5 restarts from opening the port | Relay 1 off, no click | `started`, `"valve":"closed"` each time | DS1 off, no click; L blinked once each time | Pass |
| `DOSE 5` (run twice) | Relay 1 on for about 5 s, then off by itself | `accepted`, then `valve closed`, `dose complete`, `open_ms` 5000 | Click on, DS1 and L lit about 5 s, click off | Pass |
| `DOSE 60`, then `STOP` after 4 s | Relay 1 off at once on STOP | `STOP` → `closed`, `stop command` within 10 ms | Click on, DS1 and L lit about 4 s, click off at STOP | Pass |
| `DOSE 60`, `HEARTBEAT` at about 3, 6 and 9 s, then nothing | Relay stays on while heartbeats arrive, off about 10 s after the last one | Each `HEARTBEAT` → `accepted`; `valve closed`, `heartbeat lost`, `open_ms` 19389, 10.0 s after the last heartbeat | Click on, DS1 and L lit about 19 s, click off by itself | Pass |

Relay 2 and DS2 stayed off in every test. The power-up checks count only because the
DOSE tests then showed the board was powered (it has no power LED).

Seen once: the first time the Mac opened the port after the Uno had been running a
while with nobody reading, it got a burst of junk and cut-off lines (old data the Mac
had stored). Clearing the input first gave clean lines every time after that. The Pi
code already skips damaged lines.

Not tested yet: a real valve on COM + NO, and the new "close on an unknown, too long or
half-received command" paths on real hardware (covered by unit tests). The relay driven
through the Pi and the backend was tested the same day (next section).

## Valve relay driven through the Pi and the backend (25 Dec 2026)

Pi on `main` at `78f795d` (PR #23), Uno back on the Pi's USB with the relay still wired
and nothing in its screw terminals. Relay 1 did not click when the Uno was plugged in.
The real `sajag-backend` service was used (`SAJAG_VALVE=uno`, demo mode with 10 s runs),
not a throw-away database. The UI ran in Chrome on the Mac through an SSH tunnel (Mac
port 8001 → Pi port 8000). Relay checked by eye and ear; Pi records checked read-only
over SSH afterwards. `vcgencmd get_throttled` was `0x0`.

Before the test: the backend journal showed `Valve driver: uno` and "the sketch is
running (first reading 3.4 s after the port was opened)"; `/api/valve/state` said
`available`, `closed`.

| Test | What was clicked | Relay | Screen | Pi record (audit times are whole seconds) | Result |
|---|---|---|---|---|---|
| A. Dose runs to the end | Reset demo → Approve → Approve in the sheet | Clicked on at once (DS1 and L lit), off by itself after about 10 s | Countdown, then "Valve closed: dose complete (reported by the Uno)"; card "Last closed: dose complete (dose 14)" | Opened 05:33:44, `Dose 14 completed: valve closed (dose complete)` at 05:33:54 (10 s) | Pass |
| B. Stop mid-dose | Reset demo → Approve → Approve → "Stop valve now" after about 5 s | Clicked on, off at once on Stop | Valve closed, dose stopped | Opened 05:36:47, `Stopped dose 15 … valve closed (confirmed by the Uno)` at 05:36:53; status `stopped`, last close reason `stop command` | Pass |

Relay 2 stayed off in both tests. Afterwards the valve state was `closed` with no error,
and `/api/audit/verify` gave `chain_ok: true` (83 entries).

## To buy

| Part | Purpose / phase | Code |
|---|---|---|
| MLX90614 IR thermometer | Leaf temperature, CWSI (Phase 1) | placeholder |
| Pi Camera Module 3 NoIR + USB webcam | NDVI imaging (Phase 1) | placeholder |
| 7-in-1 RS485 soil probe + RS485-USB adapter | NPK, pH, EC, moisture, temp (Phase 0) | placeholder |
| pH kit | Cross-checking the soil probe pH | — |
| BME280 | Air temperature / humidity / pressure | placeholder |
| BH1750 | Light level | placeholder |
| MiCS-6814 (the ADS1115 for it is already wired, see above) | E-nose chamber 1 (Phase 1) | placeholder |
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

When a part arrives: write its real driver, add `tests/test_<part>.py`,
remove it from `tests/test_placeholders.py`, and move it to "Have now".
