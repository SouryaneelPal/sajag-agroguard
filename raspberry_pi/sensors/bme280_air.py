"""PLACEHOLDER - hardware not purchased yet. BME280 air temperature, humidity and pressure sensor

THIS MODULE DOES NOT TALK TO ANY HARDWARE AND RETURNS NO READINGS.
It exists so the folder structure and the planned wiring are written down.
Every call raises SensorNotAvailableError until the real driver is written.

Planned wiring (Raspberry Pi 4 physical pin numbers):
    VIN -> pin 1 (3.3 V)
    GND -> pin 9 (GND)
    SDA -> pin 3 (GPIO2), SCL -> pin 5 (GPIO3)
    I2C address 0x76 (or 0x77 if SDO is tied high - 0x77 is already used by the BMP180!)

Why we need it: Air temperature and humidity are needed to compute the vapour pressure deficit for CWSI.
Planned output: air_temperature_in_celsius, relative_humidity_percent, pressure_in_hectopascals
"""

from __future__ import annotations

from sensors.common import SensorNotAvailableError

HARDWARE_PURCHASED = False


class BME280AirSensor:
    def __init__(self, *args, **kwargs) -> None:
        # Refuse to start so nobody mistakes this placeholder for a working sensor.
        raise SensorNotAvailableError(
            "BME280AirSensor: hardware not purchased yet - placeholder module only."
        )

    def read_air(self, *args, **kwargs):
        # TODO: implement once the hardware arrives and has been tested.
        raise SensorNotAvailableError("BME280AirSensor.read_air is not implemented yet.")
