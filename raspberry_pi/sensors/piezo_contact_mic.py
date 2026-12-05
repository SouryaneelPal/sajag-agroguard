"""PLACEHOLDER - hardware not purchased yet. Piezo contact microphone clipped to the plant stem

THIS MODULE DOES NOT TALK TO ANY HARDWARE AND RETURNS NO READINGS.
It exists so the folder structure and the planned wiring are written down.
Every call raises SensorNotAvailableError until the real driver is written.

Planned wiring (Raspberry Pi 4 physical pin numbers):
    Piezo disc -> preamplifier -> USB sound card -> Pi USB port (ALSA audio device)
    Exact preamplifier not chosen yet. Do NOT connect a bare piezo to a GPIO pin:
    it can generate voltage spikes well above 3.3 V when tapped.

Why we need it: Published research reports that water-stressed stems give off ultrasonic/acoustic clicks (cavitation); counting them hints at drought stress.
Planned output: recorded audio clip path and a count of acoustic events per minute
"""

from __future__ import annotations

from sensors.common import SensorNotAvailableError

HARDWARE_PURCHASED = False


class PiezoContactMicrophone:
    def __init__(self, *args, **kwargs) -> None:
        # Refuse to start so nobody mistakes this placeholder for a working sensor.
        raise SensorNotAvailableError(
            "PiezoContactMicrophone: hardware not purchased yet - placeholder module only."
        )

    def record_clip(self, *args, **kwargs):
        # TODO: implement once the hardware arrives and has been tested.
        raise SensorNotAvailableError("PiezoContactMicrophone.record_clip is not implemented yet.")
