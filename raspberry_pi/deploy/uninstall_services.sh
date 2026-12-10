#!/usr/bin/env bash
# Remove the Sajag systemd services from the Raspberry Pi.
#
# Run ON THE PI as your normal user:
#     bash ~/sajag-agroguard/raspberry_pi/deploy/uninstall_services.sh
#     bash ~/sajag-agroguard/raspberry_pi/deploy/uninstall_services.sh --remove-settings
# It stops both services (the backend sends STOP to the Uno first), turns off their
# start at boot and deletes the unit files. The settings file /etc/sajag/sajag.env is
# kept unless you add --remove-settings. The database and CSV logs are never touched.
# Safe to run again: missing services are skipped.

set -euo pipefail

SERVICE_NAMES=(sajag-backend sajag-logger)
SETTINGS_FOLDER=/etc/sajag
remove_settings=false
if [[ "${1:-}" == "--remove-settings" ]]; then
    remove_settings=true
fi

echo "==> Stopping and disabling the services (sudo: managing system services)"
for service_name in "${SERVICE_NAMES[@]}"; do
    # "|| true": a service that is not installed is not an error here.
    sudo systemctl disable --now "${service_name}.service" 2>/dev/null || true
done

echo "==> Removing the unit files (sudo: /etc/systemd/system belongs to root)"
for service_name in "${SERVICE_NAMES[@]}"; do
    sudo rm -f "/etc/systemd/system/${service_name}.service"
done
sudo systemctl daemon-reload
sudo systemctl reset-failed "${SERVICE_NAMES[@]/%/.service}" 2>/dev/null || true

if [[ "${remove_settings}" == true ]]; then
    echo "==> Removing ${SETTINGS_FOLDER} (sudo: /etc belongs to root)"
    sudo rm -rf "${SETTINGS_FOLDER}"
else
    echo "==> Kept ${SETTINGS_FOLDER}/sajag.env (add --remove-settings to delete it too)"
fi

echo
for service_name in "${SERVICE_NAMES[@]}"; do
    if systemctl list-unit-files "${service_name}.service" --no-legend 2>/dev/null | grep -q .; then
        echo "WARNING: ${service_name}.service is still known to systemd"
    else
        echo "${service_name}.service removed"
    fi
done
echo "The backend and logger no longer start at boot. Start them by hand as before if needed."
