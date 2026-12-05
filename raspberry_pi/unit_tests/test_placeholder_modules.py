"""Every placeholder module must refuse to run, so it can never produce fake readings."""

import importlib
import inspect
import pkgutil

import pytest

import sensors
from sensors.common import SensorNotAvailableError


def find_placeholder_classes() -> list[type]:
    """Find every class in a sensors module that declares HARDWARE_PURCHASED = False."""
    placeholder_classes = []
    for module_info in pkgutil.iter_modules(sensors.__path__):
        module = importlib.import_module(f"sensors.{module_info.name}")
        if getattr(module, "HARDWARE_PURCHASED", True) is False:
            placeholder_classes += [
                member for _, member in inspect.getmembers(module, inspect.isclass)
                if member.__module__ == module.__name__
            ]
    return placeholder_classes


PLACEHOLDER_CLASSES = find_placeholder_classes()


def test_all_planned_hardware_has_a_placeholder() -> None:
    # 11 sensor placeholders + the irrigation relays. Lower this only when a real driver replaces one.
    assert len(PLACEHOLDER_CLASSES) >= 12


@pytest.mark.parametrize("placeholder_class", PLACEHOLDER_CLASSES, ids=lambda cls: cls.__name__)
def test_placeholder_refuses_to_start(placeholder_class: type) -> None:
    with pytest.raises(SensorNotAvailableError):
        placeholder_class()
