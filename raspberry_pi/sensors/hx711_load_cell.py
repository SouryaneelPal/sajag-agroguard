"""PLACEHOLDER - hardware not purchased yet. HX711 amplifier + load cell

THIS MODULE DOES NOT TALK TO ANY HARDWARE AND RETURNS NO READINGS.
It exists so the folder structure and the planned wiring are written down.
Every call raises SensorNotAvailableError until the real driver is written.

Planned wiring (Raspberry Pi 4 physical pin numbers):
    HX711 VCC -> pin 1 (3.3 V), GND -> pin 9
    HX711 DT (data)  -> pin 29 (GPIO5)
    HX711 SCK (clock)-> pin 31 (GPIO6)
    Load cell red/black/white/green -> HX711 E+/E-/A-/A+ (check your load cell's colour code)

Why we need it: Weighs samples or the fertiliser tank so the dosing system knows how much is left.
Planned output: weight_in_grams (after calibration with a known weight)
"""

from __future__ import annotations

from sensors.common import SensorNotAvailableError

HARDWARE_PURCHASED = False


class HX711LoadCell:
    def __init__(self, *args, **kwargs) -> None:
        # Refuse to start so nobody mistakes this placeholder for a working sensor.
        raise SensorNotAvailableError(
            "HX711LoadCell: hardware not purchased yet - placeholder module only."
        )

    def read_weight(self, *args, **kwargs):
        # TODO: implement once the hardware arrives and has been tested.
        raise SensorNotAvailableError("HX711LoadCell.read_weight is not implemented yet.")
