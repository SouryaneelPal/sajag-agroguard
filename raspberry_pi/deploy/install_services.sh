#!/usr/bin/env bash
# Install (or update) the Sajag systemd services on the Raspberry Pi.
#
# Run ON THE PI as your normal user (not with sudo), from anywhere:
#     bash ~/sajag-agroguard/raspberry_pi/deploy/install_services.sh
# It asks for your password because a few steps need sudo; each one says why.
# Safe to run again (for example after a git pull that changed the unit files):
# your /etc/sajag/sajag.env settings are never overwritten.
#
# What it does:
#   1. Checks that the paths in the unit files exist and nothing was started by hand.
#   2. Copies the two unit files to /etc/systemd/system/.
#   3. Copies sajag.env.example to /etc/sajag/sajag.env, only if that file does not exist yet.
#   4. Reloads systemd, enables both services at boot and (re)starts them now.
#   5. Prints their status.

# Stop at the first error instead of carrying on half-installed.
set -euo pipefail

DEPLOY_FOLDER="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RASPBERRY_PI_FOLDER="$(dirname "${DEPLOY_FOLDER}")"
SERVICE_NAMES=(sajag-backend sajag-logger)
SETTINGS_FOLDER=/etc/sajag
SETTINGS_FILE="${SETTINGS_FOLDER}/sajag.env"
# Must match User=, WorkingDirectory= and the python path inside the unit files.
EXPECTED_USER=souryaneel
EXPECTED_RASPBERRY_PI_FOLDER="/home/${EXPECTED_USER}/sajag-agroguard/raspberry_pi"
EXPECTED_VENV_PYTHON="/home/${EXPECTED_USER}/agroguard-venv/bin/python"

echo "==> Checking this is the Pi and the paths match the unit files"
if ! command -v systemctl >/dev/null 2>&1; then
    echo "ERROR: systemctl not found. Run this on the Raspberry Pi, not on the Mac."
    exit 1
fi
if [[ "$(id -un)" == "root" ]]; then
    echo "ERROR: run this as ${EXPECTED_USER} (without sudo); it uses sudo itself where needed."
    exit 1
fi
if [[ "$(id -un)" != "${EXPECTED_USER}" ]]; then
    echo "ERROR: the unit files are written for user ${EXPECTED_USER}, but you are $(id -un)."
    echo "       Change User= and the /home/${EXPECTED_USER}/ paths in ${DEPLOY_FOLDER}/*.service first."
    exit 1
fi
if [[ "${RASPBERRY_PI_FOLDER}" != "${EXPECTED_RASPBERRY_PI_FOLDER}" ]]; then
    echo "ERROR: the repo is at ${RASPBERRY_PI_FOLDER}, but the unit files expect ${EXPECTED_RASPBERRY_PI_FOLDER}."
    exit 1
fi
if [[ ! -x "${EXPECTED_VENV_PYTHON}" ]]; then
    echo "ERROR: ${EXPECTED_VENV_PYTHON} not found. Run setup_pi.sh first to create the venv."
    exit 1
fi
if ! "${EXPECTED_VENV_PYTHON}" -c "import fastapi, uvicorn, serial, yaml" 2>/dev/null; then
    echo "ERROR: the venv is missing packages. Run:"
    echo "       source ~/agroguard-venv/bin/activate && pip install -r ${RASPBERRY_PI_FOLDER}/requirements.txt"
    exit 1
fi

# A backend or logger started by hand (for example in a test) would hold port 8000 or the
# Uno's serial port, and the services would fail. The [u] and [d] stop pgrep from matching
# its own command line.
hand_started_processes="$(pgrep -af "[u]vicorn app.main:app|[d]ata_logger.py" || true)"
if [[ -n "${hand_started_processes}" ]]; then
    running_service_process_ids=" $(systemctl show -p MainPID --value "${SERVICE_NAMES[@]}" | tr '\n' ' ')"
    while read -r process_id process_command; do
        if [[ "${running_service_process_ids}" != *" ${process_id} "* ]]; then
            echo "ERROR: a backend or logger is already running outside systemd:"
            echo "       ${process_id} ${process_command}"
            echo "       Stop it first (for the backend: kill -INT ${process_id}, so it closes the valve)."
            exit 1
        fi
    done <<< "${hand_started_processes}"
fi

echo "==> Copying the unit files (sudo: /etc/systemd/system belongs to root)"
for service_name in "${SERVICE_NAMES[@]}"; do
    sudo install -m 0644 "${DEPLOY_FOLDER}/${service_name}.service" "/etc/systemd/system/${service_name}.service"
done

echo "==> Settings file ${SETTINGS_FILE} (sudo: /etc belongs to root)"
sudo install -d -m 0755 "${SETTINGS_FOLDER}"
if sudo test -e "${SETTINGS_FILE}"; then
    echo "    kept your existing ${SETTINGS_FILE} (not overwritten)"
else
    # 0600 = only root can read it; systemd reads it as root. Later it may hold secrets.
    sudo install -m 0600 "${DEPLOY_FOLDER}/sajag.env.example" "${SETTINGS_FILE}"
    echo "    created ${SETTINGS_FILE} from sajag.env.example (DEMO MODE ON; see the file to turn it off)"
fi

# The database folder is created as you (not root), so both services can write to it.
mkdir -p "${RASPBERRY_PI_FOLDER}/data" "${RASPBERRY_PI_FOLDER}/logs"

echo "==> Reloading systemd and starting the services (sudo: managing system services)"
sudo systemctl daemon-reload
sudo systemctl enable "${SERVICE_NAMES[@]/%/.service}"
# Clear an old "start limit hit" state, then restart so changed unit files take effect.
# Restarting the backend sends STOP to the Uno first if a dose was running.
sudo systemctl reset-failed "${SERVICE_NAMES[@]/%/.service}" 2>/dev/null || true
sudo systemctl restart "${SERVICE_NAMES[@]/%/.service}"

echo "==> Waiting a few seconds, then showing the status"
sleep 5
for service_name in "${SERVICE_NAMES[@]}"; do
    echo
    systemctl --no-pager --lines=8 status "${service_name}.service" || true
done

echo
echo "Done. Both services now start at every boot."
echo "Logs:    journalctl -u sajag-backend -f      (and -u sajag-logger)"
echo "Status:  systemctl status sajag-backend sajag-logger"
echo "Remove:  bash ${DEPLOY_FOLDER}/uninstall_services.sh"
