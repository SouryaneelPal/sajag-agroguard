"""Shared helpers for every sensor module: error types and config loading.

No wiring in this file - it only contains code used by the other modules.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

# config.yaml sits one folder above sensors/, i.e. in raspberry_pi/.
RASPBERRY_PI_FOLDER = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = RASPBERRY_PI_FOLDER / "config.yaml"


class SensorNotFoundError(Exception):
    """Raised when a sensor we own is not detected (loose wire, wrong address, port missing).

    Having one named error lets data_logger.py skip that sensor and keep logging
    the others, instead of the whole program crashing.
    """


class SensorNotAvailableError(Exception):
    """Raised by placeholder modules for hardware the team has not bought yet."""


def load_config(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    """Read config.yaml and return it as a dictionary.

    PyYAML is imported here (not at the top) so that a missing package gives a
    clear instruction instead of a confusing traceback.
    """
    try:
        import yaml
    except ImportError as import_error:
        raise SystemExit(
            "PyYAML is not installed. Activate the venv first:\n"
            "    source ~/agroguard-venv/bin/activate"
        ) from import_error

    if not config_path.exists():
        raise SystemExit(f"Config file not found: {config_path}")

    with config_path.open("r", encoding="utf-8") as config_file:
        return yaml.safe_load(config_file)
