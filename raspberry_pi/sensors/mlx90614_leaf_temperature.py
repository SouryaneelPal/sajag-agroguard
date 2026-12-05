"""PLACEHOLDER - hardware not purchased yet. MLX90614 infrared leaf thermometer (for the Crop Water Stress Index, CWSI)

THIS MODULE DOES NOT TALK TO ANY HARDWARE AND RETURNS NO READINGS.
It exists so the folder structure and the planned wiring are written down.
Every call raises SensorNotAvailableError until the real driver is written.

Planned wiring (Raspberry Pi 4 physical pin numbers):
    VIN -> pin 1 (3.3 V)    buy the 3.3 V version (MLX90614ESF-BAA/DCI) or a board with regulator
    GND -> pin 9 (GND)
    SDA -> pin 3 (GPIO2)    shares I2C bus 1 with the HW-290
    SCL -> pin 5 (GPIO3)
    I2C address 0x5A (factory default)

Why we need it: Leaf surface temperature vs air temperature tells us if the plant is closing its stomata (water stress).
Planned output: leaf_temperature_in_celsius, ambient_temperature_in_celsius
"""

from __future__ import annotations

from sensors.common import SensorNotAvailableError

HARDWARE_PURCHASED = False


class MLX90614LeafThermometer:
    def __init__(self, *args, **kwargs) -> None:
        # Refuse to start so nobody mistakes this placeholder for a working sensor.
        raise SensorNotAvailableError(
            "MLX90614LeafThermometer: hardware not purchased yet - placeholder module only."
        )

    def read_leaf_temperature(self, *args, **kwargs):
        # TODO: implement once the hardware arrives and has been tested.
        raise SensorNotAvailableError("MLX90614LeafThermometer.read_leaf_temperature is not implemented yet.")
