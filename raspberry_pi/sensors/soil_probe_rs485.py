"""PLACEHOLDER - hardware not purchased yet. 7-in-1 RS485 soil probe (N, P, K, pH, EC, moisture, temperature) - Phase 0

THIS MODULE DOES NOT TALK TO ANY HARDWARE AND RETURNS NO READINGS.
It exists so the folder structure and the planned wiring are written down.
Every call raises SensorNotAvailableError until the real driver is written.

Planned wiring (Raspberry Pi 4 physical pin numbers):
    Probe brown (V+)  -> 12 V supply (most 7-in-1 probes need 5-30 V; check the label)
    Probe black (GND) -> supply GND
    Probe yellow (A)  -> RS485-to-USB adapter A+
    Probe blue (B)    -> RS485-to-USB adapter B-
    Adapter USB       -> Pi USB port (/dev/ttyUSB0), Modbus RTU, usually 4800 baud, address 1
    Wire colours and register addresses differ between sellers: confirm with the seller's manual.

Why we need it: Tests soil before sowing so the system can recommend suitable crops and fertiliser.
Planned output: nitrogen, phosphorus, potassium (mg/kg), ph, electrical_conductivity (uS/cm),
moisture (%), temperature (C)
"""

from __future__ import annotations

from sensors.common import SensorNotAvailableError

HARDWARE_PURCHASED = False


class SoilProbeRS485:
    def __init__(self, *args, **kwargs) -> None:
        # Refuse to start so nobody mistakes this placeholder for a working sensor.
        raise SensorNotAvailableError(
            "SoilProbeRS485: hardware not purchased yet - placeholder module only."
        )

    def read_soil_profile(self, *args, **kwargs):
        # TODO: implement once the hardware arrives and has been tested.
        raise SensorNotAvailableError("SoilProbeRS485.read_soil_profile is not implemented yet.")
