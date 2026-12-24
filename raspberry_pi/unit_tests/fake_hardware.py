"""Pretend hardware for tests: a fake I2C bus and a fake serial port."""

from __future__ import annotations


class FakeI2CBus:
    """Behaves like smbus2.SMBus for the calls our drivers make.

    registers_by_address maps an I2C address to {register number: byte value}.
    Talking to an address that is not in the map raises OSError, exactly like
    a real bus does when nothing answers.
    """

    def __init__(self, registers_by_address: dict[int, dict[int, int]]) -> None:
        self.registers_by_address = registers_by_address
        self.writes: list[tuple[int, int, int]] = []
        self.closed = False

    def _registers_for(self, i2c_address: int) -> dict[int, int]:
        if i2c_address not in self.registers_by_address:
            raise OSError(121, "Remote I/O error")  # the errno a real Pi gives
        return self.registers_by_address[i2c_address]

    def write_byte_data(self, i2c_address: int, register: int, value: int) -> None:
        self._registers_for(i2c_address)
        self.writes.append((i2c_address, register, value))

    def write_i2c_block_data(self, i2c_address: int, register: int, data: list[int]) -> None:
        registers = self._registers_for(i2c_address)
        for offset, value in enumerate(data):
            registers[register + offset] = value
            self.writes.append((i2c_address, register + offset, value))

    def read_byte_data(self, i2c_address: int, register: int) -> int:
        return self._registers_for(i2c_address).get(register, 0)

    def read_i2c_block_data(self, i2c_address: int, start_register: int, length: int) -> list[int]:
        registers = self._registers_for(i2c_address)
        return [registers.get(start_register + offset, 0) for offset in range(length)]

    def close(self) -> None:
        self.closed = True


class FakeADS1115Bus:
    """Behaves like smbus2.SMBus with one ADS1115 on it, for the calls sensors/ads1115_adc.py makes.

    volts_by_channel gives the voltage on A0-A3. Writing the config register with bit 15 set
    "converts" the chosen channel at once; conversions_never_finish lets a test play a stuck chip.
    keeps_settings=False plays some other chip at 0x48 that does not keep what is written.
    """

    def __init__(self, volts_by_channel: dict[int, float], i2c_address: int = 0x48,
                 conversions_never_finish: bool = False, keeps_settings: bool = True) -> None:
        self.volts_by_channel = volts_by_channel
        self.i2c_address = i2c_address
        self.conversions_never_finish = conversions_never_finish
        self.keeps_settings = keeps_settings
        self.config_register = 0x8583          # the datasheet's power-on value
        self.conversion_register = 0
        self.written_configs: list[int] = []
        self.closed = False

    def _check_address(self, i2c_address: int) -> None:
        if i2c_address != self.i2c_address:
            raise OSError(121, "Remote I/O error")

    def write_i2c_block_data(self, i2c_address: int, register: int, data: list[int]) -> None:
        self._check_address(i2c_address)
        value = (data[0] << 8) | data[1]
        if register != 0x01:
            return
        self.written_configs.append(value)
        if not self.keeps_settings:
            return
        if value & 0x8000:                     # start one conversion
            channel_number = ((value >> 12) & 0b111) - 0b100
            full_scale_volts = {0b000: 6.144, 0b001: 4.096, 0b010: 2.048}[(value >> 9) & 0b111]
            raw_value = round(self.volts_by_channel.get(channel_number, 0.0) / full_scale_volts * 32768)
            raw_value = max(-32768, min(32767, raw_value))
            self.conversion_register = raw_value & 0xFFFF
            finished_bit = 0 if self.conversions_never_finish else 0x8000
            self.config_register = (value & 0x7FFF) | finished_bit
        else:
            self.config_register = value | 0x8000   # idle: bit 15 reads 1

    def read_i2c_block_data(self, i2c_address: int, register: int, length: int) -> list[int]:
        self._check_address(i2c_address)
        value = self.config_register if register == 0x01 else self.conversion_register
        return [value >> 8, value & 0xFF][:length]

    def close(self) -> None:
        self.closed = True


def put_word(registers: dict[int, int], start_register: int, value: int) -> None:
    """Store a 16-bit value (high byte first) the way the sensor chips do."""
    value &= 0xFFFF  # turns negative numbers into two's complement
    registers[start_register] = value >> 8
    registers[start_register + 1] = value & 0xFF


class FakeSerialPort:
    """Behaves like serial.Serial for readline / in_waiting / write, fed from a list of lines.

    replies_by_command lets a test play the Uno's part: when the code under test writes
    a command (e.g. b"STOP\n"), the matching reply lines are queued to be read next.
    Everything written is kept in written_bytes so a test can check what was sent.
    """

    def __init__(self, lines: list[bytes], replies_by_command: dict[str, list[bytes]] | None = None) -> None:
        self.lines_still_to_send = list(lines)
        self.replies_by_command = replies_by_command or {}
        self.written_bytes: list[bytes] = []
        self.closed = False

    def write(self, data: bytes) -> int:
        self.written_bytes.append(data)
        command_text = data.decode("ascii").strip()
        self.lines_still_to_send.extend(self.replies_by_command.get(command_text, []))
        return len(data)

    def flush(self) -> None:
        pass  # nothing is buffered in the fake port

    @property
    def in_waiting(self) -> int:
        return sum(len(line) for line in self.lines_still_to_send)

    def readline(self) -> bytes:
        # A real port returns b"" when the read timeout runs out with no data.
        return self.lines_still_to_send.pop(0) if self.lines_still_to_send else b""

    def reset_input_buffer(self) -> None:
        pass  # keep the test lines: they stand for data arriving after the reset

    def close(self) -> None:
        self.closed = True


UNKNOWN_COMMAND_LINE = b'{"device":"uno","reply":"UNKNOWN","result":"refused","reason":"unknown command"}\r\n'


class FakeUnoMissingFirstCommands(FakeSerialPort):
    """Plays an Uno that has only just finished starting up: the first command(s) arrive
    garbled, so it answers "unknown command" instead of running them (as seen on 11 Dec).

    commands_garbled says how many commands, counted from the first, get that answer.
    """

    def __init__(self, lines: list[bytes], replies_by_command: dict[str, list[bytes]] | None = None,
                 commands_garbled: int = 1) -> None:
        super().__init__(lines, replies_by_command)
        self.commands_still_to_garble = commands_garbled

    def write(self, data: bytes) -> int:
        if self.commands_still_to_garble > 0:
            self.commands_still_to_garble -= 1
            self.written_bytes.append(data)
            self.lines_still_to_send.append(UNKNOWN_COMMAND_LINE)
            return len(data)
        return super().write(data)


def nmea_sentence(body: str) -> bytes:
    """Wrap an NMEA body (without $ and checksum) into a complete, valid line."""
    checksum = 0
    for character in body:
        checksum ^= ord(character)  # NMEA checksum = XOR of every character
    return f"${body}*{checksum:02X}\r\n".encode("ascii")
