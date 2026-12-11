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

    def read_byte_data(self, i2c_address: int, register: int) -> int:
        return self._registers_for(i2c_address).get(register, 0)

    def read_i2c_block_data(self, i2c_address: int, start_register: int, length: int) -> list[int]:
        registers = self._registers_for(i2c_address)
        return [registers.get(start_register + offset, 0) for offset in range(length)]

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
