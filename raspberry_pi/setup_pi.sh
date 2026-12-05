#!/usr/bin/env bash
# Sajag AgroGuard - one-time Raspberry Pi setup
#
# Run ON THE PI (not on the Mac), from the raspberry_pi/ folder:
#     bash setup_pi.sh
# Then reboot so the I2C, serial and group changes take effect.
#
# What it does:
#   1. Enables I2C and the hardware UART (and turns OFF the serial login
#      console, because the GPS needs that UART to itself).
#   2. Installs system packages (I2C tools, Python venv support, lgpio).
#   3. Creates a Python virtual environment and installs requirements.txt.
#   4. Adds the current user to the groups that may use I2C, GPIO and serial.

# Stop at the first error instead of carrying on half-configured.
set -euo pipefail

SCRIPT_FOLDER="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VIRTUAL_ENVIRONMENT_FOLDER="${HOME}/agroguard-venv"

if ! command -v raspi-config >/dev/null 2>&1; then
    echo "ERROR: raspi-config not found. Run this script on the Raspberry Pi, not on the Mac."
    exit 1
fi

echo "==> Enabling I2C (0 means 'enable' for raspi-config nonint)"
sudo raspi-config nonint do_i2c 0

echo "==> Enabling the serial port hardware and disabling the serial login console"
# do_serial_hw 0 = UART hardware on; do_serial_cons 1 = login shell on serial OFF.
sudo raspi-config nonint do_serial_hw 0
sudo raspi-config nonint do_serial_cons 1

echo "==> Installing system packages"
sudo apt-get update
sudo apt-get install -y \
    python3-venv python3-dev python3-pip \
    i2c-tools \
    python3-lgpio liblgpio-dev swig \
    git

echo "==> Adding ${USER} to the i2c, gpio and dialout groups"
sudo usermod -aG i2c,gpio,dialout "${USER}"

echo "==> Creating virtual environment at ${VIRTUAL_ENVIRONMENT_FOLDER}"
python3 -m venv "${VIRTUAL_ENVIRONMENT_FOLDER}"
"${VIRTUAL_ENVIRONMENT_FOLDER}/bin/pip" install --upgrade pip
"${VIRTUAL_ENVIRONMENT_FOLDER}/bin/pip" install -r "${SCRIPT_FOLDER}/requirements.txt"

echo
echo "Setup finished. Next steps:"
echo "  1. sudo reboot"
echo "  2. source ${VIRTUAL_ENVIRONMENT_FOLDER}/bin/activate"
echo "  3. i2cdetect -y 1        # should show 68 and 77"
echo "  4. python tests/test_hw290_motion.py"
