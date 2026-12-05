"""PLACEHOLDER - hardware not purchased yet. 2x ENS160 + AHT21 air-quality boards (e-nose chambers 1 and 2)

THIS MODULE DOES NOT TALK TO ANY HARDWARE AND RETURNS NO READINGS.
It exists so the folder structure and the planned wiring are written down.
Every call raises SensorNotAvailableError until the real driver is written.

Planned wiring (Raspberry Pi 4 physical pin numbers):
    Each board: VIN -> pin 1 (3.3 V), GND -> pin 9, SDA -> pin 3, SCL -> pin 5
    ENS160 addresses 0x52 and 0x53 (set by the ADD pin) so both fit on one bus.
    AHT21 is fixed at 0x38 on BOTH boards - they will clash. Plan: use a TCA9548A
    I2C multiplexer, or remove the AHT21 pull-ups/power on one board. Decide when parts arrive.

Why we need it: Two chambers (plant air vs reference air) let us subtract background smells from the field.
Planned output: tvoc_ppb, eco2_ppm, air_quality_index, temperature_in_celsius, relative_humidity_percent per chamber
"""

from __future__ import annotations

from sensors.common import SensorNotAvailableError

HARDWARE_PURCHASED = False


class ENS160AirQualitySensor:
    def __init__(self, *args, **kwargs) -> None:
        # Refuse to start so nobody mistakes this placeholder for a working sensor.
        raise SensorNotAvailableError(
            "ENS160AirQualitySensor: hardware not purchased yet - placeholder module only."
        )

    def read_chamber(self, *args, **kwargs):
        # TODO: implement once the hardware arrives and has been tested.
        raise SensorNotAvailableError("ENS160AirQualitySensor.read_chamber is not implemented yet.")
