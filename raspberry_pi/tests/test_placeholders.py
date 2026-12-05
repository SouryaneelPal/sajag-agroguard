"""Confirms that every placeholder module refuses to run (no fake readings).

Run from the raspberry_pi/ folder (works on the Mac too - no hardware needed):
    python tests/test_placeholders.py

When a sensor is bought and its real driver is written, remove it from this list
and add a proper tests/test_<sensor>.py like the others.
"""

import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sensors.common import SensorNotAvailableError  # noqa: E402

PLACEHOLDER_MODULES_AND_CLASSES = [
    ("sensors.mlx90614_leaf_temperature", "MLX90614LeafThermometer"),
    ("sensors.noir_camera", "NoIRCamera"),
    ("sensors.soil_probe_rs485", "SoilProbeRS485"),
    ("sensors.bme280_air", "BME280AirSensor"),
    ("sensors.bh1750_light", "BH1750LightSensor"),
    ("sensors.mics6814_gas", "MiCS6814GasSensor"),
    ("sensors.ens160_air_quality", "ENS160AirQualitySensor"),
    ("sensors.piezo_contact_mic", "PiezoContactMicrophone"),
    ("sensors.hx711_load_cell", "HX711LoadCell"),
    ("sensors.yfs201_flow", "YFS201FlowSensor"),
    ("sensors.cellular_4g_modem", "Cellular4GModem"),
    ("sensors.actuators", "IrrigationRelays"),
]


def main() -> None:
    all_placeholders_refused = True
    for module_name, class_name in PLACEHOLDER_MODULES_AND_CLASSES:
        placeholder_class = getattr(importlib.import_module(module_name), class_name)
        try:
            placeholder_class()
        except SensorNotAvailableError as error:
            print(f"OK    {class_name}: {error}")
        else:
            all_placeholders_refused = False
            print(f"FAIL  {class_name} started without hardware - it must raise SensorNotAvailableError")
    sys.exit(0 if all_placeholders_refused else 1)


if __name__ == "__main__":
    main()
