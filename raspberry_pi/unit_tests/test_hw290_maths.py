"""HW-290 drivers checked against fake chips and the BMP180 datasheet worked example."""

import pytest

from fake_hardware import FakeI2CBus, put_word
from sensors import hw290_motion
from sensors.common import SensorNotFoundError
from sensors.hw290_motion import BMP180, HMC5883L, MPU6050, HW290Module, combine_bytes_signed

MPU_ADDRESS, BMP_ADDRESS, COMPASS_ADDRESS = 0x68, 0x77, 0x1E


def test_combine_bytes_signed_handles_twos_complement() -> None:
    assert combine_bytes_signed(0x7F, 0xFF) == 32767
    assert combine_bytes_signed(0x80, 0x00) == -32768
    assert combine_bytes_signed(0xFF, 0xFF) == -1


# ---------------- BMP180 ----------------

def make_bmp180_registers() -> dict[int, int]:
    """Calibration values from the worked example in the Bosch BMP180 datasheet."""
    registers = {0xD0: 0x55}
    datasheet_calibration = [408, -72, -14383, 32741, 32757, 23153, 6190, 4, -32768, -8711, 2868]
    for index, value in enumerate(datasheet_calibration):
        put_word(registers, 0xAA + 2 * index, value)
    return registers


def test_bmp180_matches_datasheet_worked_example(monkeypatch: pytest.MonkeyPatch) -> None:
    pressure_sensor = BMP180(FakeI2CBus({BMP_ADDRESS: make_bmp180_registers()}), BMP_ADDRESS, oversampling_setting=0)
    # The datasheet example uses these raw readings and oversampling 0.
    monkeypatch.setattr(pressure_sensor, "_read_uncompensated_temperature", lambda: 27898)
    monkeypatch.setattr(pressure_sensor, "_read_uncompensated_pressure", lambda: 23843)

    reading = pressure_sensor.read()

    assert reading.air_temperature_in_celsius == 15.0        # datasheet: 150 x 0.1 C
    assert reading.pressure_in_hectopascals == 699.64        # datasheet: 69964 Pa


def test_bmp180_rejects_a_chip_with_the_wrong_id() -> None:
    with pytest.raises(SensorNotFoundError, match="chip id"):
        BMP180(FakeI2CBus({BMP_ADDRESS: {0xD0: 0x58}}), BMP_ADDRESS)


def test_bmp180_reports_missing_chip_clearly() -> None:
    with pytest.raises(SensorNotFoundError, match="BMP180 not found"):
        BMP180(FakeI2CBus({}), BMP_ADDRESS)


# ---------------- MPU-6050 ----------------

def test_mpu6050_wakes_up_and_scales_readings() -> None:
    registers: dict[int, int] = {0x75: 0x68}
    put_word(registers, 0x3B, 16384)   # accel X = +1 g
    put_word(registers, 0x3D, -8192)   # accel Y = -0.5 g
    put_word(registers, 0x3F, 0)       # accel Z = 0 g
    put_word(registers, 0x41, 0)       # temperature raw 0 -> 36.53 C
    put_word(registers, 0x43, 131)     # gyro X = +1 deg/s
    put_word(registers, 0x45, -262)    # gyro Y = -2 deg/s
    put_word(registers, 0x47, 0)
    fake_bus = FakeI2CBus({MPU_ADDRESS: registers})

    motion_sensor = MPU6050(fake_bus, MPU_ADDRESS)
    reading = motion_sensor.read()

    assert (MPU_ADDRESS, 0x6B, 0x00) in fake_bus.writes  # sleep mode switched off
    assert reading.acceleration_x_in_g == 1.0
    assert reading.acceleration_y_in_g == -0.5
    assert reading.rotation_x_in_degrees_per_second == 1.0
    assert reading.rotation_y_in_degrees_per_second == -2.0
    assert reading.chip_temperature_in_celsius == pytest.approx(36.53)


def test_mpu6050_bypass_turns_on_the_aux_bus_switch() -> None:
    fake_bus = FakeI2CBus({MPU_ADDRESS: {}})
    MPU6050(fake_bus, MPU_ADDRESS).enable_i2c_bypass()
    assert (MPU_ADDRESS, 0x6A, 0x00) in fake_bus.writes  # internal I2C master off
    assert (MPU_ADDRESS, 0x37, 0x02) in fake_bus.writes  # I2C_BYPASS_EN on


# ---------------- HMC5883L ----------------

def make_compass_registers(raw_x: int, raw_y: int, raw_z: int = 0) -> dict[int, int]:
    registers = {0x0A: ord("H"), 0x0B: ord("4"), 0x0C: ord("3")}
    put_word(registers, 0x03, raw_x)
    put_word(registers, 0x05, raw_z)  # the chip stores Z before Y
    put_word(registers, 0x07, raw_y)
    return registers


@pytest.mark.parametrize(
    ("raw_x", "raw_y", "expected_heading"),
    [(100, 0, 0.0), (100, 100, 45.0), (0, 100, 90.0), (100, -100, 315.0)],
)
def test_compass_heading_is_between_0_and_360(raw_x: int, raw_y: int, expected_heading: float) -> None:
    compass = HMC5883L(FakeI2CBus({COMPASS_ADDRESS: make_compass_registers(raw_x, raw_y)}), COMPASS_ADDRESS)
    assert compass.read().heading_in_degrees == pytest.approx(expected_heading)


def test_compass_declination_is_added() -> None:
    fake_bus = FakeI2CBus({COMPASS_ADDRESS: make_compass_registers(100, 0)})
    compass = HMC5883L(fake_bus, COMPASS_ADDRESS, declination_in_degrees=-1.5)
    assert compass.read().heading_in_degrees == pytest.approx(358.5)


def test_compass_overflow_raises_instead_of_giving_a_wrong_heading() -> None:
    compass = HMC5883L(FakeI2CBus({COMPASS_ADDRESS: make_compass_registers(-4096, 10)}), COMPASS_ADDRESS)
    with pytest.raises(ValueError, match="overflow"):
        compass.read()


def test_compass_clone_chip_is_not_mistaken_for_hmc5883l() -> None:
    with pytest.raises(SensorNotFoundError, match="did not identify"):
        HMC5883L(FakeI2CBus({COMPASS_ADDRESS: {}}), COMPASS_ADDRESS)


# ---------------- Whole board ----------------

HW290_CONFIG = {"mpu6050_address": 0x68, "bmp180_address": 0x77, "hmc5883l_address": 0x1E}


def test_board_keeps_working_when_only_some_chips_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_bus = FakeI2CBus({BMP_ADDRESS: make_bmp180_registers()})  # MPU and compass missing
    monkeypatch.setattr(hw290_motion, "SMBus", lambda bus_number: fake_bus)

    board = HW290Module(HW290_CONFIG)

    assert board.pressure_sensor is not None
    assert board.motion_sensor is None
    assert board.compass_sensor is None
    assert any("MPU-6050 not found" in problem for problem in board.problems)


def test_board_with_no_chips_raises_and_closes_the_bus(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_bus = FakeI2CBus({})
    monkeypatch.setattr(hw290_motion, "SMBus", lambda bus_number: fake_bus)
    with pytest.raises(SensorNotFoundError, match="No chip"):
        HW290Module(HW290_CONFIG)
    assert fake_bus.closed


def test_board_explains_a_disabled_i2c_bus(monkeypatch: pytest.MonkeyPatch) -> None:
    def bus_that_does_not_exist(bus_number: int) -> None:
        raise FileNotFoundError("/dev/i2c-1")

    monkeypatch.setattr(hw290_motion, "SMBus", bus_that_does_not_exist)
    with pytest.raises(SensorNotFoundError, match="Enable I2C"):
        HW290Module(HW290_CONFIG)
