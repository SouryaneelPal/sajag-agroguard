# Setup guide: SD card → SSH from a Mac → first sensor test

## 1. Flash the SD card (on the Mac)

1. Install **Raspberry Pi Imager** from <https://www.raspberrypi.com/software/>.
2. Insert a microSD card (16 GB or more) and open Imager.
3. Choose:
   - **Device:** Raspberry Pi 4
   - **OS:** Raspberry Pi OS (64-bit). The "Lite" version (no desktop) is enough, because we work headless.
   - **Storage:** your SD card (check the size so you don't erase the wrong disk).
4. When asked to apply OS customisation, choose **Edit settings**:
   - Hostname: `agroguard`
   - Username and password: pick your own. **Do not write the password in this repo.**
   - Wireless LAN: your Wi-Fi name and password, and wireless LAN country `IN`.
   - Locale: time zone `Asia/Kolkata`.
   - **Services tab:** tick **Enable SSH**. Password authentication is fine for now.
5. Write the card, put it in the Pi, and power on with the **official 5 V 3 A USB-C supply**.
   Wait about 2 minutes for the first boot.

## 2. Connect over SSH (on the Mac)

The Mac and the Pi must be on the same Wi-Fi network.

```bash
ssh <your-username>@agroguard.local
```

Type `yes` the first time, then the password. If `agroguard.local` is not found,
look up the Pi's IP address in your router's device list and use `ssh <your-username>@<ip-address>`.

Optional: log in with a key instead of a password:

```bash
ssh-keygen -t ed25519                      # only if you don't already have a key
ssh-copy-id <your-username>@agroguard.local
```

VS Code's **Remote - SSH** extension can open the Pi's folders directly, which
is easier than editing with `nano`.

## 3. Get the code onto the Pi

The repository is private, so the Pi needs permission to download it. The
simplest way is GitHub CLI:

```bash
sudo apt-get install -y gh
gh auth login          # choose GitHub.com → HTTPS → log in with a web browser (copy the code shown)
gh repo clone SouryaneelPal/sajag-agroguard
cd sajag-agroguard/raspberry_pi
```

## 4. Run the setup script (on the Pi)

```bash
bash setup_pi.sh
sudo reboot
```

This enables I2C and the serial port, installs packages and creates the
virtual environment `~/agroguard-venv`. After the reboot, SSH in again and:

```bash
cd ~/sajag-agroguard/raspberry_pi
source ~/agroguard-venv/bin/activate     # do this every time you log in
```

## 5. Check the hardware is seen

With the Pi **switched off**, wire the sensors as in [wiring.md](wiring.md), then power on.

```bash
i2cdetect -y 1          # HW-290: expect 68 and 77
ls -l /dev/serial0      # GPS serial port should exist
ls /dev/serial/by-id/   # Arduino Uno (CH340 clone): expect usb-1a86_USB2.0-Ser_-if00-port0
```

## 6. Run the tests one at a time

```bash
python tests/test_hw290_motion.py
python tests/test_ultrasonic_hcsr04.py
python tests/test_gps_neo6m.py           # needs an outdoor sky view for a fix
python tests/test_uno_serial_bridge.py   # after flashing the Uno (step 7)
python tests/test_placeholders.py        # confirms placeholders refuse to run
```

Press **Ctrl+C** to stop each one. Then run the logger:

```bash
python data_logger.py --once     # single reading
python data_logger.py            # keeps logging to logs/*.csv
```

Copy a log file to the Mac (run this **on the Mac**):

```bash
scp <your-username>@agroguard.local:~/sajag-agroguard/raspberry_pi/logs/*.csv ~/Desktop/
```

## 7. Flash the Arduino Uno and ESP32 (Arduino IDE on the Mac)

1. Install **Arduino IDE 2** from <https://www.arduino.cc/en/software>.
2. **Uno:** open `arduino_uno/water_sensor_bridge/water_sensor_bridge.ino`,
   choose Board **Arduino Uno** and the port `/dev/cu.usbserial-…` (our CH340 clone; a
   genuine Uno shows as `/dev/cu.usbmodem…`), and click Upload.
   Open Serial Monitor at **57600** baud and you should see one JSON line per second.
   Close the Serial Monitor and move the USB cable to the Pi.
3. **ESP32:** in *Boards Manager* install **esp32 by Espressif Systems**.
   Open `esp32_crawler/blink_test/blink_test.ino`, choose **ESP32 Dev Module**
   and the port `/dev/cu.usbserial-…` or `/dev/cu.SLAB_USBtoUART`, and click Upload.
   If no port appears, install the CP210x or CH340 USB driver (it depends on the chip on your board).
   If upload is stuck at `Connecting....`, hold the **BOOT** button.

## Shutting down

Always shut down properly before pulling the power, or the SD card can get corrupted:

```bash
sudo shutdown -h now
```

Wait for the green LED to stop flashing before unplugging.
