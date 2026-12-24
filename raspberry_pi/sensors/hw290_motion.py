"""HW-290 / GY-87 10-axis module driver: MPU-6050 + BMP180 + HMC5883L.

Wiring (HW-290 -> Raspberry Pi 4, physical pin numbers). Since 25 Dec 2026 these go
through breadboard lines that the ADS1115 ADC shares (see docs/wiring.md):
    VCC  -> pin 1  (3.3 V)   the board has its own regulator, 3.3 V is enough
    GND  -> pin 9  (GND)
    SDA  -> pin 3  (GPIO2, I2C1 SDA)
    SCL  -> pin 5  (GPIO3, I2C1 SCL)
    FSYNC, INTA, DRDY -> not connected

I2C addresses (bus 1):
    MPU-6050 accelerometer + gyroscope   0x68
    BMP180   pressure + temperature      0x77
    HMC5883L compass                     0x1E  (hidden behind the MPU-6050;
             it only appears on the bus after we switch on "I2C bypass")

Register addresses and formulas come from the manufacturers' datasheets:
InvenSense MPU-6000/6050 Register Map, Bosch BMP180 datasheet (BST-BMP180-DS000),
Honeywell HMC5883L datasheet.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from sensors.common import SensorNotFoundError

try:
    from smbus2 import SMBus
except ImportError:
    # Not fatal at import time: HW290Module explains the problem when it is used,
    # so data_logger.py can skip this sensor and keep logging the others.
    SMBus = None


# ---------------------------------------------------------------------------
# Small helpers for turning raw register bytes into numbers
# ---------------------------------------------------------------------------

def combine_bytes_signed(high_byte: int, low_byte: int) -> int:
    """Join two bytes into a signed 16-bit number (two's complement)."""
    combined_value = (high_byte << 8) | low_byte
    # Values of 32768 and above are really negative numbers in two's complement.
    if combined_value >= 0x8000:
        combined_value -= 0x10000
    return combined_value


def combine_bytes_unsigned(high_byte: int, low_byte: int) -> int:
    """Join two bytes into an unsigned 16-bit number."""
    return (high_byte << 8) | low_byte


# ---------------------------------------------------------------------------
# MPU-6050: accelerometer + gyroscope + die temperature
# ---------------------------------------------------------------------------

@dataclass
class MotionReading:
    acceleration_x_in_g: float
    acceleration_y_in_g: float
    acceleration_z_in_g: float
    rotation_x_in_degrees_per_second: float
    rotation_y_in_degrees_per_second: float
    rotation_z_in_degrees_per_second: float
    chip_temperature_in_celsius: float


class MPU6050:
    REGISTER_POWER_MANAGEMENT_1 = 0x6B
    REGISTER_GYRO_CONFIG = 0x1B
    REGISTER_ACCEL_CONFIG = 0x1C
    REGISTER_INTERRUPT_PIN_CONFIG = 0x37
    REGISTER_USER_CONTROL = 0x6A
    REGISTER_FIRST_DATA_BYTE = 0x3B  # ACCEL_XOUT_H; 14 data bytes follow in order
    REGISTER_WHO_AM_I = 0x75

    # With the default ranges (+/-2 g and +/-250 deg/s) the datasheet gives these scale factors.
    RAW_COUNTS_PER_G = 16384.0
    RAW_COUNTS_PER_DEGREE_PER_SECOND = 131.0

    def __init__(self, i2c_bus: SMBus, i2c_address: int = 0x68) -> None:
        self.i2c_bus = i2c_bus
        self.i2c_address = i2c_address
        try:
            # The chip starts in sleep mode after power-on; writing 0 wakes it up.
            self.i2c_bus.write_byte_data(i2c_address, self.REGISTER_POWER_MANAGEMENT_1, 0x00)
            time.sleep(0.1)  # give the oscillator time to settle
            # Set the ranges explicitly so the scale factors above are always correct.
            self.i2c_bus.write_byte_data(i2c_address, self.REGISTER_ACCEL_CONFIG, 0x00)
            self.i2c_bus.write_byte_data(i2c_address, self.REGISTER_GYRO_CONFIG, 0x00)
            self.identity_value = self.i2c_bus.read_byte_data(i2c_address, self.REGISTER_WHO_AM_I)
        except OSError as bus_error:
            raise SensorNotFoundError(
                f"MPU-6050 not found at I2C address {i2c_address:#04x}. "
                "Check SDA/SCL wiring and run 'i2cdetect -y 1'."
            ) from bus_error

    def enable_i2c_bypass(self) -> None:
        """Connect the hidden auxiliary I2C bus (where the HMC5883L lives) to the Pi's bus."""
        # The MPU's own I2C master must be OFF, otherwise it fights the Pi for the compass.
        self.i2c_bus.write_byte_data(self.i2c_address, self.REGISTER_USER_CONTROL, 0x00)
        # Bit 1 of INT_PIN_CFG is I2C_BYPASS_EN.
        self.i2c_bus.write_byte_data(self.i2c_address, self.REGISTER_INTERRUPT_PIN_CONFIG, 0x02)
        time.sleep(0.01)

    def read(self) -> MotionReading:
        # Reading all 14 bytes in one go means accel, temp and gyro come from the same moment.
        raw_bytes = self.i2c_bus.read_i2c_block_data(self.i2c_address, self.REGISTER_FIRST_DATA_BYTE, 14)
        raw_values = [combine_bytes_signed(raw_bytes[index], raw_bytes[index + 1]) for index in range(0, 14, 2)]
        (raw_accel_x, raw_accel_y, raw_accel_z, raw_temperature,
         raw_gyro_x, raw_gyro_y, raw_gyro_z) = raw_values

        return MotionReading(
            acceleration_x_in_g=raw_accel_x / self.RAW_COUNTS_PER_G,
            acceleration_y_in_g=raw_accel_y / self.RAW_COUNTS_PER_G,
            acceleration_z_in_g=raw_accel_z / self.RAW_COUNTS_PER_G,
            rotation_x_in_degrees_per_second=raw_gyro_x / self.RAW_COUNTS_PER_DEGREE_PER_SECOND,
            rotation_y_in_degrees_per_second=raw_gyro_y / self.RAW_COUNTS_PER_DEGREE_PER_SECOND,
            rotation_z_in_degrees_per_second=raw_gyro_z / self.RAW_COUNTS_PER_DEGREE_PER_SECOND,
            # Formula from the MPU-6050 register map document.
            chip_temperature_in_celsius=raw_temperature / 340.0 + 36.53,
        )


# ---------------------------------------------------------------------------
# BMP180: barometric pressure + air temperature
# ---------------------------------------------------------------------------

@dataclass
class PressureReading:
    air_temperature_in_celsius: float
    pressure_in_hectopascals: float
    estimated_altitude_in_metres: float


class BMP180:
    REGISTER_CHIP_ID = 0xD0
    EXPECTED_CHIP_ID = 0x55
    REGISTER_CALIBRATION_START = 0xAA  # 22 bytes of factory calibration
    REGISTER_CONTROL = 0xF4
    REGISTER_RESULT = 0xF6
    COMMAND_READ_TEMPERATURE = 0x2E
    COMMAND_READ_PRESSURE = 0x34
    SEA_LEVEL_PRESSURE_IN_PASCALS = 101325.0

    def __init__(self, i2c_bus: SMBus, i2c_address: int = 0x77, oversampling_setting: int = 1) -> None:
        self.i2c_bus = i2c_bus
        self.i2c_address = i2c_address
        # Oversampling 0..3: higher = less noise but slower. 1 is a reasonable middle.
        self.oversampling_setting = oversampling_setting
        try:
            chip_id = self.i2c_bus.read_byte_data(i2c_address, self.REGISTER_CHIP_ID)
        except OSError as bus_error:
            raise SensorNotFoundError(
                f"BMP180 not found at I2C address {i2c_address:#04x}. Run 'i2cdetect -y 1'."
            ) from bus_error
        if chip_id != self.EXPECTED_CHIP_ID:
            raise SensorNotFoundError(
                f"Device at {i2c_address:#04x} reports chip id {chip_id:#04x}, expected 0x55 (BMP180)."
            )
        self._read_calibration()

    def _read_calibration(self) -> None:
        """Every BMP180 has unique factory calibration numbers stored inside it."""
        calibration_bytes = self.i2c_bus.read_i2c_block_data(self.i2c_address, self.REGISTER_CALIBRATION_START, 22)

        def signed_word(word_index: int) -> int:
            return combine_bytes_signed(calibration_bytes[2 * word_index], calibration_bytes[2 * word_index + 1])

        def unsigned_word(word_index: int) -> int:
            return combine_bytes_unsigned(calibration_bytes[2 * word_index], calibration_bytes[2 * word_index + 1])

        # Names match the datasheet (AC1..AC6, B1, B2, MB, MC, MD) so they can be cross-checked.
        self.calibration_ac1 = signed_word(0)
        self.calibration_ac2 = signed_word(1)
        self.calibration_ac3 = signed_word(2)
        self.calibration_ac4 = unsigned_word(3)
        self.calibration_ac5 = unsigned_word(4)
        self.calibration_ac6 = unsigned_word(5)
        self.calibration_b1 = signed_word(6)
        self.calibration_b2 = signed_word(7)
        self.calibration_mb = signed_word(8)
        self.calibration_mc = signed_word(9)
        self.calibration_md = signed_word(10)

    def _read_uncompensated_temperature(self) -> int:
        self.i2c_bus.write_byte_data(self.i2c_address, self.REGISTER_CONTROL, self.COMMAND_READ_TEMPERATURE)
        time.sleep(0.005)  # datasheet: max conversion time 4.5 ms
        result_bytes = self.i2c_bus.read_i2c_block_data(self.i2c_address, self.REGISTER_RESULT, 2)
        return combine_bytes_unsigned(result_bytes[0], result_bytes[1])

    def _read_uncompensated_pressure(self) -> int:
        command = self.COMMAND_READ_PRESSURE + (self.oversampling_setting << 6)
        self.i2c_bus.write_byte_data(self.i2c_address, self.REGISTER_CONTROL, command)
        # Conversion time grows with oversampling: 4.5, 7.5, 13.5, 25.5 ms.
        conversion_time_in_milliseconds = 2 + (3 << self.oversampling_setting)
        time.sleep((conversion_time_in_milliseconds + 1) / 1000)
        result_bytes = self.i2c_bus.read_i2c_block_data(self.i2c_address, self.REGISTER_RESULT, 3)
        raw_value = (result_bytes[0] << 16) | (result_bytes[1] << 8) | result_bytes[2]
        return raw_value >> (8 - self.oversampling_setting)

    def read(self) -> PressureReading:
        uncompensated_temperature = self._read_uncompensated_temperature()
        uncompensated_pressure = self._read_uncompensated_pressure()
        oss = self.oversampling_setting

        # --- Temperature compensation (Bosch datasheet, section 3.5) ---
        x1 = ((uncompensated_temperature - self.calibration_ac6) * self.calibration_ac5) >> 15
        # int(a / b) truncates toward zero like C division in the datasheet (// would round down).
        x2 = int((self.calibration_mc * 2048) / (x1 + self.calibration_md))
        b5 = x1 + x2
        temperature_in_tenths_of_celsius = (b5 + 8) >> 4

        # --- Pressure compensation (same section; integer maths on purpose,
        #     because the calibration constants are designed for it) ---
        b6 = b5 - 4000
        x1 = (self.calibration_b2 * ((b6 * b6) >> 12)) >> 11
        x2 = (self.calibration_ac2 * b6) >> 11
        x3 = x1 + x2
        b3 = (((self.calibration_ac1 * 4 + x3) << oss) + 2) // 4
        x1 = (self.calibration_ac3 * b6) >> 13
        x2 = (self.calibration_b1 * ((b6 * b6) >> 12)) >> 16
        x3 = ((x1 + x2) + 2) >> 2
        b4 = (self.calibration_ac4 * (x3 + 32768)) >> 15
        b7 = (uncompensated_pressure - b3) * (50000 >> oss)
        pressure_in_pascals = (b7 * 2) // b4 if b7 < 0x80000000 else (b7 // b4) * 2
        x1 = (pressure_in_pascals >> 8) * (pressure_in_pascals >> 8)
        x1 = (x1 * 3038) >> 16
        x2 = (-7357 * pressure_in_pascals) >> 16
        pressure_in_pascals = pressure_in_pascals + ((x1 + x2 + 3791) >> 4)

        # International barometric formula; only an estimate because weather changes sea-level pressure.
        estimated_altitude = 44330.0 * (1.0 - (pressure_in_pascals / self.SEA_LEVEL_PRESSURE_IN_PASCALS) ** (1 / 5.255))

        return PressureReading(
            air_temperature_in_celsius=temperature_in_tenths_of_celsius / 10.0,
            pressure_in_hectopascals=pressure_in_pascals / 100.0,
            estimated_altitude_in_metres=estimated_altitude,
        )


# ---------------------------------------------------------------------------
# HMC5883L: 3-axis magnetometer (compass)
# ---------------------------------------------------------------------------

@dataclass
class CompassReading:
    magnetic_x_in_gauss: float
    magnetic_y_in_gauss: float
    magnetic_z_in_gauss: float
    heading_in_degrees: float  # 0 = magnetic north (plus declination), clockwise


class HMC5883L:
    REGISTER_CONFIG_A = 0x00
    REGISTER_CONFIG_B = 0x01
    REGISTER_MODE = 0x02
    REGISTER_FIRST_DATA_BYTE = 0x03  # order is X, Z, Y (not X, Y, Z!)
    REGISTER_IDENTIFICATION_A = 0x0A  # three bytes: 'H', '4', '3'
    COUNTS_PER_GAUSS = 1090.0  # for the default gain setting (+/-1.3 gauss)
    OVERFLOW_VALUE = -4096     # the chip reports this when the field is too strong

    def __init__(self, i2c_bus: SMBus, i2c_address: int = 0x1E, declination_in_degrees: float = 0.0) -> None:
        self.i2c_bus = i2c_bus
        self.i2c_address = i2c_address
        self.declination_in_degrees = declination_in_degrees
        try:
            identification_bytes = self.i2c_bus.read_i2c_block_data(i2c_address, self.REGISTER_IDENTIFICATION_A, 3)
        except OSError as bus_error:
            raise SensorNotFoundError(
                f"HMC5883L not found at {i2c_address:#04x}. Was MPU-6050 bypass enabled? "
                "Note: some GY-87 clones carry a QMC5883L at 0x0D instead - check 'i2cdetect -y 1'."
            ) from bus_error
        if bytes(identification_bytes) != b"H43":
            raise SensorNotFoundError(
                f"Device at {i2c_address:#04x} did not identify as HMC5883L (got {bytes(identification_bytes)!r})."
            )
        # 0x70 = average 8 samples, 15 Hz output, normal measurement.
        self.i2c_bus.write_byte_data(i2c_address, self.REGISTER_CONFIG_A, 0x70)
        # 0x20 = gain +/-1.3 gauss, which matches COUNTS_PER_GAUSS above.
        self.i2c_bus.write_byte_data(i2c_address, self.REGISTER_CONFIG_B, 0x20)
        # 0x00 = continuous measurement mode.
        self.i2c_bus.write_byte_data(i2c_address, self.REGISTER_MODE, 0x00)
        time.sleep(0.07)  # wait for the first measurement

    def read(self) -> CompassReading:
        raw_bytes = self.i2c_bus.read_i2c_block_data(self.i2c_address, self.REGISTER_FIRST_DATA_BYTE, 6)
        raw_x = combine_bytes_signed(raw_bytes[0], raw_bytes[1])
        raw_z = combine_bytes_signed(raw_bytes[2], raw_bytes[3])
        raw_y = combine_bytes_signed(raw_bytes[4], raw_bytes[5])
        if self.OVERFLOW_VALUE in (raw_x, raw_y, raw_z):
            raise ValueError("HMC5883L reading overflowed - a magnet or motor may be too close.")

        # Heading only makes sense when the module is held flat (no tilt compensation yet).
        heading = math.degrees(math.atan2(raw_y, raw_x)) + self.declination_in_degrees
        heading_in_degrees = heading % 360.0

        return CompassReading(
            magnetic_x_in_gauss=raw_x / self.COUNTS_PER_GAUSS,
            magnetic_y_in_gauss=raw_y / self.COUNTS_PER_GAUSS,
            magnetic_z_in_gauss=raw_z / self.COUNTS_PER_GAUSS,
            heading_in_degrees=heading_in_degrees,
        )


# ---------------------------------------------------------------------------
# The whole HW-290 board: opens the bus and sets up whichever chips respond
# ---------------------------------------------------------------------------

class HW290Module:
    """Opens I2C bus 1 and sets up the three chips. A missing chip is reported, not fatal.

    After creating it, check .motion_sensor / .pressure_sensor / .compass_sensor:
    each is None if that chip was not found, and .problems explains why.
    """

    def __init__(self, hw290_config: dict, i2c_bus_number: int = 1) -> None:
        self.problems: list[str] = []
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

        self.motion_sensor: MPU6050 | None = None
        self.pressure_sensor: BMP180 | None = None
        self.compass_sensor: HMC5883L | None = None

        try:
            self.motion_sensor = MPU6050(self.i2c_bus, int(hw290_config["mpu6050_address"]))
        except SensorNotFoundError as error:
            self.problems.append(str(error))

        try:
            self.pressure_sensor = BMP180(self.i2c_bus, int(hw290_config["bmp180_address"]))
        except SensorNotFoundError as error:
            self.problems.append(str(error))

        # The compass can only be reached through the MPU-6050 bypass switch.
        if self.motion_sensor is not None:
            try:
                self.motion_sensor.enable_i2c_bypass()
                self.compass_sensor = HMC5883L(
                    self.i2c_bus,
                    int(hw290_config["hmc5883l_address"]),
                    float(hw290_config.get("magnetic_declination_degrees", 0.0)),
                )
            except (SensorNotFoundError, OSError) as error:
                self.problems.append(str(error))
        else:
            self.problems.append("HMC5883L skipped because the MPU-6050 (needed for bypass) was not found.")

        if self.motion_sensor is None and self.pressure_sensor is None and self.compass_sensor is None:
            self.close()
            raise SensorNotFoundError("No chip on the HW-290 responded:\n  " + "\n  ".join(self.problems))

    def close(self) -> None:
        self.i2c_bus.close()
