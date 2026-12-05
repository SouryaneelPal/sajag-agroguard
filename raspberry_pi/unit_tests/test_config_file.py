"""config.yaml must load and contain the wiring the code relies on."""

from sensors.common import load_config


def test_config_has_the_current_wiring() -> None:
    config = load_config()
    assert config["i2c"]["bus_number"] == 1
    assert config["hw290_motion"]["mpu6050_address"] == 0x68
    assert config["hw290_motion"]["bmp180_address"] == 0x77
    assert config["hw290_motion"]["hmc5883l_address"] == 0x1E
    assert config["gps_neo6m"] == {"serial_port": "/dev/serial0", "baud_rate": 9600, "read_timeout_seconds": 1.0}
    assert config["ultrasonic_hcsr04"]["trigger_gpio"] == 23
    assert config["ultrasonic_hcsr04"]["echo_gpio"] == 24
    assert config["uno_serial_bridge"]["baud_rate"] == 115200
    assert config["logging"]["log_interval_seconds"] > 0
