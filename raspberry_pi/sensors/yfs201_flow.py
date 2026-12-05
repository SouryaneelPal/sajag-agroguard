"""PLACEHOLDER - hardware not purchased yet. YF-S201 water flow sensor (Phase 1.5 irrigation)

THIS MODULE DOES NOT TALK TO ANY HARDWARE AND RETURNS NO READINGS.
It exists so the folder structure and the planned wiring are written down.
Every call raises SensorNotAvailableError until the real driver is written.

Planned wiring (Raspberry Pi 4 physical pin numbers):
    Red -> 5 V (pin 2), Black -> GND
    Yellow (pulse) -> voltage divider (1k/2k, same as HC-SR04 echo) -> pin 11 (GPIO17)
    The pulse output can be pulled up to 5 V, so it MUST go through a divider.

Why we need it: Counts how many litres actually flowed so irrigation can stop at the right amount.
Planned output: flow_rate_litres_per_minute, total_litres
"""

from __future__ import annotations

from sensors.common import SensorNotAvailableError

HARDWARE_PURCHASED = False


class YFS201FlowSensor:
    def __init__(self, *args, **kwargs) -> None:
        # Refuse to start so nobody mistakes this placeholder for a working sensor.
        raise SensorNotAvailableError(
            "YFS201FlowSensor: hardware not purchased yet - placeholder module only."
        )

    def read_flow(self, *args, **kwargs):
        # TODO: implement once the hardware arrives and has been tested.
        raise SensorNotAvailableError("YFS201FlowSensor.read_flow is not implemented yet.")
