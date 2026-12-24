"""ADS1115 driver against a fake chip (no hardware): volts, settings, missing chip, stuck chip."""

import pytest

from fake_hardware import FakeADS1115Bus, FakeI2CBus
from sensors import ads1115_adc
from sensors.ads1115_adc import ADS1115, ADS1115Board
from sensors.common import SensorNotFoundError

ADS1115_CONFIG = {"address": 0x48}


def test_reads_each_channel_in_volts() -> None:
    # The values measured on 25 Dec 2026: A0 tied to GND, then to 3.3 V; a floating input.
    fake_bus = FakeADS1115Bus({0: 3.2946, 1: 0.0, 2: 0.6, 3: -0.0001})
    converter = ADS1115(fake_bus, 0x48)

    assert converter.read_channel_volts(0) == pytest.approx(3.2946, abs=0.0002)
    assert converter.read_channel_volts(1) == 0.0
    assert converter.read_channel_volts(2) == pytest.approx(0.6, abs=0.0002)
    assert converter.read_channel_volts(3) == pytest.approx(-0.000125)     # raw -1, a negative count


def test_read_all_channels_returns_a0_to_a3_in_order() -> None:
    voltages = ADS1115(FakeADS1115Bus({0: 0.5, 1: 1.0, 2: 1.5, 3: 2.0}), 0x48).read_all_channels()
    assert [voltages.a0_volts, voltages.a1_volts, voltages.a2_volts, voltages.a3_volts] == pytest.approx(
        [0.5, 1.0, 1.5, 2.0], abs=0.0002)


def test_each_conversion_uses_the_datasheet_settings() -> None:
    fake_bus = FakeADS1115Bus({})
    converter = ADS1115(fake_bus, 0x48)
    fake_bus.written_configs.clear()

    for channel_number in range(4):
        converter.read_channel_volts(channel_number)

    # 0xC383 = start, AIN0 vs GND, +/-4.096 V, single-shot, 128 SPS, comparator off; the
    # channel is the MUX field (bits 14-12): 100, 101, 110, 111 for A0-A3.
    assert fake_bus.written_configs == [0xC383, 0xD383, 0xE383, 0xF383]


@pytest.mark.parametrize("bad_channel_number", [-1, 4, 1.5, "0"])
def test_only_channels_0_to_3_exist(bad_channel_number) -> None:
    converter = ADS1115(FakeADS1115Bus({}), 0x48)
    with pytest.raises(ValueError, match="0, 1, 2 or 3"):
        converter.read_channel_volts(bad_channel_number)


def test_missing_chip_gives_a_clear_error() -> None:
    with pytest.raises(SensorNotFoundError, match="ADS1115 not found at I2C address 0x48"):
        ADS1115(FakeI2CBus({}), 0x48)


def test_another_chip_at_0x48_is_not_taken_for_an_ads1115() -> None:
    with pytest.raises(SensorNotFoundError, match="did not keep the ADS1115 settings"):
        ADS1115(FakeADS1115Bus({}, keeps_settings=False), 0x48)


def test_a_stuck_conversion_raises_instead_of_giving_a_number() -> None:
    converter = ADS1115(FakeADS1115Bus({0: 1.0}, conversions_never_finish=True), 0x48)
    with pytest.raises(TimeoutError, match="did not finish a conversion on A0"):
        converter.read_channel_volts(0)


def test_board_opens_the_bus_from_config_and_closes_it(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_bus = FakeADS1115Bus({0: 1.25})
    monkeypatch.setattr(ads1115_adc, "SMBus", lambda bus_number: fake_bus)

    board = ADS1115Board(ADS1115_CONFIG)
    assert board.read_all_channels().a0_volts == pytest.approx(1.25, abs=0.0002)
    board.close()

    assert fake_bus.closed


def test_board_with_no_chip_closes_the_bus_and_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    empty_bus = FakeI2CBus({})
    monkeypatch.setattr(ads1115_adc, "SMBus", lambda bus_number: empty_bus)
    with pytest.raises(SensorNotFoundError, match="ADS1115 not found"):
        ADS1115Board(ADS1115_CONFIG)
    assert empty_bus.closed


def test_board_without_an_i2c_bus_gives_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def bus_that_does_not_exist(bus_number):
        raise FileNotFoundError("/dev/i2c-1")

    monkeypatch.setattr(ads1115_adc, "SMBus", bus_that_does_not_exist)
    with pytest.raises(SensorNotFoundError, match="Cannot open /dev/i2c-1"):
        ADS1115Board(ADS1115_CONFIG)
