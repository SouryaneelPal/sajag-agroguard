"""PLACEHOLDER - hardware not purchased yet. 4G LTE modem (A7670C or SIM7600) for farmer SMS alerts

THIS MODULE DOES NOT TALK TO ANY HARDWARE AND RETURNS NO READINGS.
It exists so the folder structure and the planned wiring are written down.
Every call raises SensorNotAvailableError until the real driver is written.

Planned wiring (Raspberry Pi 4 physical pin numbers):
    Module USB -> Pi USB port (appears as several /dev/ttyUSB* ports; AT commands on one of them)
    Module needs its own supply able to give 2 A peaks - do NOT power it from a Pi GPIO pin.
    SIM PIN and phone numbers come from the .env file, never from code or git.

Why we need it: Sends local-language SMS alerts to farmers where there is no Wi-Fi.
Planned output: (no reading) - provides send_sms(phone_number, message_text)
"""

from __future__ import annotations

from sensors.common import SensorNotAvailableError

HARDWARE_PURCHASED = False


class Cellular4GModem:
    def __init__(self, *args, **kwargs) -> None:
        # Refuse to start so nobody mistakes this placeholder for a working sensor.
        raise SensorNotAvailableError(
            "Cellular4GModem: hardware not purchased yet - placeholder module only."
        )

    def send_sms(self, *args, **kwargs):
        # TODO: implement once the hardware arrives and has been tested.
        raise SensorNotAvailableError("Cellular4GModem.send_sms is not implemented yet.")
