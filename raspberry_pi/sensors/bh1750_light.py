"""PLACEHOLDER - hardware not purchased yet. BH1750 ambient light sensor

THIS MODULE DOES NOT TALK TO ANY HARDWARE AND RETURNS NO READINGS.
It exists so the folder structure and the planned wiring are written down.
Every call raises SensorNotAvailableError until the real driver is written.

Planned wiring (Raspberry Pi 4 physical pin numbers):
    VCC -> pin 1 (3.3 V), GND -> pin 9
    SDA -> pin 3 (GPIO2), SCL -> pin 5 (GPIO3)
    ADDR -> GND gives I2C address 0x23

Why we need it: Light level lets us normalise camera images and decide whether NDVI readings are trustworthy.
Planned output: illuminance_in_lux
"""

from __future__ import annotations

from sensors.common import SensorNotAvailableError

HARDWARE_PURCHASED = False


class BH1750LightSensor:
    def __init__(self, *args, **kwargs) -> None:
        # Refuse to start so nobody mistakes this placeholder for a working sensor.
        raise SensorNotAvailableError(
            "BH1750LightSensor: hardware not purchased yet - placeholder module only."
        )

    def read_illuminance(self, *args, **kwargs):
        # TODO: implement once the hardware arrives and has been tested.
        raise SensorNotAvailableError("BH1750LightSensor.read_illuminance is not implemented yet.")
