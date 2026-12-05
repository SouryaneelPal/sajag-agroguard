# CI/CD: automatic checks and firmware releases

GitHub Actions runs our checks on GitHub's own servers. Nobody has to remember to
run the tests: every change is checked automatically, and a release is a single
`git tag` away. The workflow files live in [`.github/workflows/`](../.github/workflows/).

| Workflow | Starts when | What it does |
|---|---|---|
| **CI** (`ci.yml`) | Push or pull request to `main` (or by hand from the Actions tab) | Checks the Python code and compiles all firmware |
| **Firmware release** (`release.yml`) | A tag like `v0.1.0` is pushed | Builds the firmware and publishes it on the Releases page |
| **Pi deployment** | *Not added yet* | See [Coming later](#coming-later-automatic-deployment-to-the-pi) |

## 1. CI – checks on every change

CI has two jobs that run side by side. A green tick ✅ next to a commit or pull
request means both passed; a red cross ❌ means something needs fixing. Click it to
see which step failed and why.

**Python checks** (Ubuntu, Python 3.11)
1. Installs `raspberry_pi/requirements-dev.txt`. The Pi-only package `lgpio` is
   skipped automatically on non-ARM computers (see the marker in `requirements.txt`).
   The other sensor packages (`smbus2`, `pyserial`, `gpiozero`…) install fine on Ubuntu.
2. Runs `python -m py_compile` on every `.py` file, which catches syntax errors.
3. Runs `ruff check raspberry_pi`, which catches mistakes like unused imports and undefined names.
4. Runs `pytest` on [`raspberry_pi/unit_tests/`](../raspberry_pi/unit_tests/). These tests use
   a **fake I2C bus and fake serial port**, so they need no sensors. The live scripts in
   `raspberry_pi/tests/` need real hardware and are **not** run by CI.

**Arduino and ESP32 builds**
1. Installs `arduino-cli` and the board cores (`arduino:avr` 1.8.8, `esp32:esp32` 3.3.13).
   The cores are cached, so only the first CI run downloads them (several hundred MB).
   Release builds skip the cache and always download fresh cores.
2. Runs [`tools/compile_firmware.sh`](../tools/compile_firmware.sh), which compiles
   `water_sensor_bridge` for the Uno and `blink_test` and `motor_control` for the ESP32.

To change a core version, edit the defaults in
[`.github/actions/setup-arduino-cores/action.yml`](../.github/actions/setup-arduino-cores/action.yml).
To add a sketch, add one line to `tools/compile_firmware.sh`.

### Run the same checks on your laptop before pushing

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r raspberry_pi/requirements-dev.txt
ruff check raspberry_pi
pytest
bash tools/compile_firmware.sh     # needs arduino-cli with both cores installed
```

## 2. Firmware releases

A release is a numbered, downloadable copy of the firmware. You can flash it to a
board without opening the Arduino IDE, and you always know which version a board is running.

**How to make one** (from an up-to-date `main`):

```bash
git switch main && git pull
git tag v0.1.0              # version numbers: MAJOR.MINOR.PATCH
git push origin v0.1.0
```

About 5 minutes later the release appears under **Releases** on the GitHub repo page with:

| File | What it is |
|---|---|
| `water_sensor_bridge-uno-vX.Y.Z.hex` | Arduino Uno firmware |
| `blink_test-esp32-vX.Y.Z-full.bin`, `motor_control-esp32-vX.Y.Z-full.bin` | Complete ESP32 images, flash at address `0x0` |
| `blink_test-esp32-vX.Y.Z.bin`, `motor_control-esp32-vX.Y.Z.bin` | ESP32 app only, flash at address `0x10000` |
| `SHA256SUMS.txt` | Checksums to confirm the downloads are not corrupted |

The release notes list every commit since the previous tag. If any sketch fails to
compile, no release is created.

**Flashing a downloaded release** (port names differ per computer):

```bash
# Arduino Uno
arduino-cli upload -p /dev/cu.usbmodem1101 --fqbn arduino:avr:uno \
    --input-file water_sensor_bridge-uno-v0.1.0.hex

# ESP32 (install esptool with: pip install esptool)
esptool --chip esp32 --port /dev/cu.usbserial-0001 write-flash 0x0 blink_test-esp32-v0.1.0-full.bin
```

Releases are built automatically; they are **not** tested on hardware unless the
release notes say so.

## Coming later: automatic deployment to the Pi

Pi deployment will be added once the Raspberry Pi is set up. The plan: after CI
passes on `main`, a GitHub **self-hosted runner** on the Pi will pull the new code,
update the Python packages, run a quick check, and restart the data logger service.
If any step fails, the old version keeps running.

When we get there, these are the steps to install the runner on the Pi:

1. On GitHub, open the repo → **Settings → Actions → Runners → New self-hosted runner**.
2. Choose **Linux** and architecture **ARM64**. GitHub shows a list of commands with a
   one-time token. Run them **on the Pi** over SSH, in a new folder such as `~/actions-runner`.
3. When `./config.sh` asks for extra labels, type `agroguard-pi`. The runner then has the
   labels `self-hosted, Linux, ARM64, agroguard-pi`, and the deploy workflow will target
   exactly this Pi.
4. Install it as a service so it survives reboots:
   ```bash
   sudo ./svc.sh install
   sudo ./svc.sh start
   sudo ./svc.sh status      # should say "active (running)"
   ```
5. Back on GitHub, the runner should show as **Idle** (green).

### Security note

- **Keep this repository private.** A self-hosted runner executes whatever code a workflow
  tells it to, on the Pi, inside your home network.
- **Never use a self-hosted runner with a public repository or with pull requests from forks.**
  Anyone could open a pull request that runs their own code on the Pi.
- Give the runner's user only the permissions it needs. The deploy step will be allowed to
  restart exactly one service with `sudo`, and nothing else.
- Never put passwords, SIM PINs or phone numbers in workflow files. Use the Pi's `.env` file,
  or GitHub **Settings → Secrets and variables → Actions**.

## Recommended GitHub settings

- **Settings → Branches → Add branch protection rule** for `main`: tick *Require status checks
  to pass* and choose **Python checks** and **Arduino and ESP32 builds**. This stops broken
  code from being merged.
- Private repositories get a limited number of free Actions minutes per month. Check
  **Settings → Billing** now and then. Caching keeps each run short.
