"""PLACEHOLDER - hardware not purchased yet. Actuators for irrigation and the sensor mast.

THIS MODULE DOES NOT SWITCH ANYTHING. Every call raises SensorNotAvailableError.

Planned hardware and wiring (Raspberry Pi 4 physical pin numbers):
    Relay module (2 channel, opto-isolated, 3.3 V-trigger compatible):
        IN1 -> pin 13 (GPIO27)  solenoid valve (12 V) - Phase 1.5 irrigation
        IN2 -> pin 15 (GPIO22)  dosing pump (12 V)    - Phase 1.5 fertigation
        VCC -> 5 V, GND -> GND; the 12 V loads use a SEPARATE 12 V supply.
        Fit a flyback diode across the valve and pump coils if the relay board lacks one.
    NEMA17 stepper + TMC2209 driver (sensor mast up/down)  - planned on the ESP32, see esp32_crawler/
    Linear actuator (pushes the soil probe into the ground) - driver not chosen yet
    MG996R servos (camera pan / probe arm)                  - planned on the ESP32 or a PCA9685 board;
        they draw up to ~2.5 A stall each, so NEVER power them from the Pi's 5 V pin.

Safety rule for later: every "on" command must have a maximum on-time, so a crash
in the software can never leave the valve or pump running.
"""

from __future__ import annotations

from sensors.common import SensorNotAvailableError

HARDWARE_PURCHASED = False


class IrrigationRelays:
    def __init__(self, *args, **kwargs) -> None:
        raise SensorNotAvailableError("IrrigationRelays: relay, valve and pump not purchased yet.")

    def open_valve_for_seconds(self, duration_in_seconds: float) -> None:
        # TODO: switch GPIO27 on, wait, switch off - with a hard maximum duration.
        raise SensorNotAvailableError("open_valve_for_seconds is not implemented yet.")

    def run_dosing_pump_for_seconds(self, duration_in_seconds: float) -> None:
        # TODO: switch GPIO22 on, wait, switch off - with a hard maximum duration.
        raise SensorNotAvailableError("run_dosing_pump_for_seconds is not implemented yet.")
