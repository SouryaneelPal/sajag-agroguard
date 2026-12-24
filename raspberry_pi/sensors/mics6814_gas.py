"""PLACEHOLDER - hardware not purchased yet.
MiCS-6814 three-channel gas sensor read through an ADS1115 ADC (e-nose chamber 1).

THIS MODULE DOES NOT TALK TO ANY HARDWARE AND RETURNS NO READINGS.
It exists so the folder structure and the planned wiring are written down.
Every call raises SensorNotAvailableError until the real driver is written.

Planned wiring (Raspberry Pi 4 physical pin numbers):
    MiCS-6814 has analogue outputs (RED, OX, NH3); the Pi has no ADC, so an ADS1115 is used.
    ADS1115 VDD -> pin 1 (3.3 V), GND -> pin 9, SDA -> pin 3, SCL -> pin 5, ADDR -> GND (0x48)
    The ADS1115 itself is wired and has a real driver: sensors/ads1115_adc.py (25 Dec 2026).
    MiCS-6814 RED -> ADS1115 A0, OX -> A1, NH3 -> A2
    MiCS-6814 heater needs 5 V: VCC -> pin 4 (5 V). Check the breakout's output voltage
    stays below the ADS1115's VDD before connecting.

Why we need it: Plants under stress or disease release different volatile gases; the e-nose looks for those changes.
Planned output: reducing_gas_resistance_ohms, oxidising_gas_resistance_ohms, ammonia_resistance_ohms (raw, uncalibrated)
"""

from __future__ import annotations

from sensors.common import SensorNotAvailableError

HARDWARE_PURCHASED = False


class MiCS6814GasSensor:
    def __init__(self, *args, **kwargs) -> None:
        # Refuse to start so nobody mistakes this placeholder for a working sensor.
        raise SensorNotAvailableError(
            "MiCS6814GasSensor: hardware not purchased yet - placeholder module only."
        )

    def read_gas_resistances(self, *args, **kwargs):
        # TODO: implement once the hardware arrives and has been tested.
        raise SensorNotAvailableError("MiCS6814GasSensor.read_gas_resistances is not implemented yet.")
