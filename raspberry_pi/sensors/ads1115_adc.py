"""ADS1115 16-bit analogue-to-digital converter (HW-193 board): A0-A3 as voltages.

The Pi has no analogue inputs, so the ADS1115 turns voltages into numbers over I2C.
It will read the MiCS-6814 gas sensor (sensors/mics6814_gas.py) once that arrives; until
then A0-A3 are not connected, and the logger saves whatever they read (floating inputs
wander around 0.5-0.7 V, which is expected, not a fault).

Wiring (HW-193 -> breadboard lines shared with the HW-290 -> Raspberry Pi 4, physical pins):
    VDD  -> 3.3 V line -> pin 1     (3.3 V, so no input may ever go above 3.3 V)
    GND  -> GND line   -> pin 9
    SCL  -> SCL line   -> pin 5     (GPIO3, I2C1 SCL)
    SDA  -> SDA line   -> pin 3     (GPIO2, I2C1 SDA)
    ADDR -> GND        -> I2C address 0x48 (config.yaml: ads1115_adc: address)
    ALRT, A0-A3        -> not connected yet

Register addresses and bit patterns come from the TI ADS1115 datasheet (SBAS444):
conversion register 0x00, config register 0x01, both 16 bits, high byte first.
Uses smbus2 (MIT licence, https://github.com/kplindegaard/smbus2), the same I2C
library as the HW-290 driver, so nothing new needs installing on the Pi.

Tested on the real board on 25 Dec 2026: found at 0x48; A0 read -0.0001 V when tied to
GND and 3.2946 V when tied to the 3.3 V line (docs/hardware_status.md).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from sensors.common import SensorNotFoundError

try:
    from smbus2 import SMBus
except ImportError:
    # Not fatal at import time: ADS1115Board explains the problem when it is used,
    # so data_logger.py can skip this sensor and keep logging the others.
    SMBus = None

CHANNEL_NUMBERS = (0, 1, 2, 3)


@dataclass
class ChannelVoltages:
    a0_volts: float
    a1_volts: float
    a2_volts: float
    a3_volts: float


class ADS1115:
    REGISTER_CONVERSION = 0x00
    REGISTER_CONFIG = 0x01

    # Config register bits (datasheet, "Config Register"):
    START_ONE_CONVERSION = 0x8000          # OS = 1 (written) / conversion finished (read)
    INPUT_AGAINST_GROUND_FIRST = 0b100     # MUX 100..111 = AIN0..AIN3 measured against GND
    GAIN_PLUS_MINUS_4_096_VOLTS = 0b001    # PGA: full scale +/-4.096 V (inputs here are 0-3.3 V)
    SINGLE_SHOT_MODE = 0b1                 # MODE: convert once, then sleep
    RATE_128_SAMPLES_PER_SECOND = 0b100    # DR: 128 SPS, so one conversion takes about 8 ms
    COMPARATOR_OFF = 0b11                  # COMP_QUE: comparator (ALRT pin) disabled
    FULL_SCALE_VOLTS = 4.096
    RAW_COUNTS_AT_FULL_SCALE = 32768
    # One conversion takes about 8 ms at 128 SPS; give up after about 100 ms.
    CONVERSION_CHECKS = 50
    SECONDS_BETWEEN_CHECKS = 0.002

    def __init__(self, i2c_bus: SMBus, i2c_address: int = 0x48) -> None:
        self.i2c_bus = i2c_bus
        self.i2c_address = i2c_address
        # The ADS1115 has no "who am I" register. Instead: write our settings (without
        # starting a conversion) and read them back. Something else at 0x48 would not
        # give back exactly the same bits.
        settings_without_start = self._config_value(channel_number=0, start_conversion=False)
        try:
            self._write_register(self.REGISTER_CONFIG, settings_without_start)
            settings_read_back = self._read_register(self.REGISTER_CONFIG)
        except OSError as bus_error:
            raise SensorNotFoundError(
                f"ADS1115 not found at I2C address {i2c_address:#04x}. Check its VDD/GND/SDA/SCL "
                "wires on the breadboard, that ADDR goes to GND, and run 'i2cdetect -y 1'."
            ) from bus_error
        # Bit 15 reads 1 while the chip is idle, so it is left out of the comparison.
        if (settings_read_back & 0x7FFF) != (settings_without_start & 0x7FFF):
            raise SensorNotFoundError(
                f"Device at {i2c_address:#04x} did not keep the ADS1115 settings "
                f"(wrote {settings_without_start:#06x}, read {settings_read_back:#06x}). Is it an ADS1115?"
            )

    def _config_value(self, channel_number: int, start_conversion: bool = True) -> int:
        return ((self.START_ONE_CONVERSION if start_conversion else 0)
                | ((self.INPUT_AGAINST_GROUND_FIRST + channel_number) << 12)
                | (self.GAIN_PLUS_MINUS_4_096_VOLTS << 9)
                | (self.SINGLE_SHOT_MODE << 8)
                | (self.RATE_128_SAMPLES_PER_SECOND << 5)
                | self.COMPARATOR_OFF)

    def _write_register(self, register: int, value: int) -> None:
        self.i2c_bus.write_i2c_block_data(self.i2c_address, register, [value >> 8, value & 0xFF])

    def _read_register(self, register: int) -> int:
        high_byte, low_byte = self.i2c_bus.read_i2c_block_data(self.i2c_address, register, 2)
        return (high_byte << 8) | low_byte

    def read_channel_volts(self, channel_number: int) -> float:
        """Measure one input (A0-A3) against GND, in volts. Raises OSError if the chip stops answering."""
        if channel_number not in CHANNEL_NUMBERS:
            raise ValueError(f"channel_number must be 0, 1, 2 or 3, got {channel_number!r}")
        self._write_register(self.REGISTER_CONFIG, self._config_value(channel_number))
        for _ in range(self.CONVERSION_CHECKS):
            time.sleep(self.SECONDS_BETWEEN_CHECKS)
            if self._read_register(self.REGISTER_CONFIG) & self.START_ONE_CONVERSION:
                break       # bit 15 back to 1 = the conversion has finished
        else:
            raise TimeoutError(f"ADS1115 at {self.i2c_address:#04x} did not finish a conversion on A{channel_number}")
        raw_value = self._read_register(self.REGISTER_CONVERSION)
        if raw_value >= 0x8000:          # two's complement: values from 32768 up are negative
            raw_value -= 0x10000
        return raw_value * self.FULL_SCALE_VOLTS / self.RAW_COUNTS_AT_FULL_SCALE

    def read_all_channels(self) -> ChannelVoltages:
        a0_volts, a1_volts, a2_volts, a3_volts = (self.read_channel_volts(channel) for channel in CHANNEL_NUMBERS)
        return ChannelVoltages(a0_volts, a1_volts, a2_volts, a3_volts)


class ADS1115Board:
    """Opens the I2C bus and sets up the ADS1115 named in config.yaml (ads1115_adc).

    Raises SensorNotFoundError if the bus or the chip is missing, so data_logger.py can skip it.
    """

    def __init__(self, ads1115_config: dict, i2c_bus_number: int = 1) -> None:
        if SMBus is None:
            raise SensorNotFoundError(
                "smbus2 is not installed. Run setup_pi.sh, then: source ~/agroguard-venv/bin/activate"
            )
        try:
            self.i2c_bus = SMBus(i2c_bus_number)
        except (FileNotFoundError, PermissionError) as bus_error:
            raise SensorNotFoundError(
                f"Cannot open /dev/i2c-{i2c_bus_number}. Enable I2C with setup_pi.sh "
                "(or 'sudo raspi-config') and reboot."
            ) from bus_error
        try:
            self.converter = ADS1115(self.i2c_bus, int(ads1115_config["address"]))
        except SensorNotFoundError:
            self.i2c_bus.close()
            raise

    def read_all_channels(self) -> ChannelVoltages:
        return self.converter.read_all_channels()

    def close(self) -> None:
        self.i2c_bus.close()
