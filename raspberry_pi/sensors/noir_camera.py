"""PLACEHOLDER - hardware not purchased yet. Pi Camera Module 3 NoIR + USB webcam (for NDVI plant-health images)

THIS MODULE DOES NOT TALK TO ANY HARDWARE AND RETURNS NO READINGS.
It exists so the folder structure and the planned wiring are written down.
Every call raises SensorNotAvailableError until the real driver is written.

Planned wiring (Raspberry Pi 4 physical pin numbers):
    Pi Camera Module 3 NoIR -> CSI camera connector (ribbon cable, blue side towards the USB ports)
    USB webcam              -> any Pi USB port (normal colour reference image)
    Software planned: picamera2 (Raspberry Pi Ltd) and OpenCV

Why we need it: A NoIR camera with a blue filter sees near-infrared light; healthy leaves
reflect much more NIR, which NDVI measures.
Planned output: file paths of a NoIR image, an RGB image and a computed NDVI image
"""

from __future__ import annotations

from sensors.common import SensorNotAvailableError

HARDWARE_PURCHASED = False


class NoIRCamera:
    def __init__(self, *args, **kwargs) -> None:
        # Refuse to start so nobody mistakes this placeholder for a working sensor.
        raise SensorNotAvailableError(
            "NoIRCamera: hardware not purchased yet - placeholder module only."
        )

    def capture_ndvi_image(self, *args, **kwargs):
        # TODO: implement once the hardware arrives and has been tested.
        raise SensorNotAvailableError("NoIRCamera.capture_ndvi_image is not implemented yet.")
