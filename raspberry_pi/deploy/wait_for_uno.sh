#!/bin/sh
# Run by sajag-backend.service before the backend starts (ExecStartPre).
# At boot the Uno's USB serial port can appear a few seconds after systemd starts the
# backend; starting too early would leave the valve "unavailable" until a restart.
# So: when SAJAG_VALVE=uno, wait up to 30 s for the port named in config.yaml.
# This script ALWAYS exits 0: if the Uno never appears, the backend still starts and
# reports "valve unavailable" clearly, which is better than not starting at all.

if [ "${SAJAG_VALVE:-mock}" != "uno" ]; then
    exit 0
fi

# Read the port from config.yaml with the project's own loader, so there is one place to change it.
uno_port="$(/home/souryaneel/agroguard-venv/bin/python -c \
    'from sensors.common import load_config; print(load_config()["uno_serial_bridge"]["serial_port"])' 2>/dev/null)"
if [ -z "${uno_port}" ]; then
    echo "wait_for_uno: could not read the Uno's port from config.yaml; not waiting"
    exit 0
fi

seconds_waited=0
while [ ! -e "${uno_port}" ] && [ "${seconds_waited}" -lt 30 ]; do
    sleep 1
    seconds_waited=$((seconds_waited + 1))
done

if [ -e "${uno_port}" ]; then
    echo "wait_for_uno: ${uno_port} is there (waited ${seconds_waited} s)"
else
    echo "wait_for_uno: ${uno_port} not found after 30 s; starting anyway (valve will show as unavailable)"
fi
exit 0
