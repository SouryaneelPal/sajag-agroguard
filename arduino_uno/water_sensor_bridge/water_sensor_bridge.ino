/*
  Sajag AgroGuard - Arduino Uno water / rain sensor bridge

  Reads the water/rain sensor on A0 once per second and sends the reading
  to the Raspberry Pi over USB as one JSON line, for example:
      {"device":"uno","sensor":"water","raw_value":512,"voltage":2.50,"uptime_ms":12000}

  Wiring (water sensor -> Arduino Uno):
      S (signal) -> A0
      +          -> 5V
      -          -> GND

  Connection to the Pi: USB cable, 115200 baud. Our clone Uno (CH340 chip) shows up on
  the Pi as /dev/serial/by-id/usb-1a86_USB2.0-Ser_-if00-port0 (also /dev/ttyUSB0).
  The Uno is powered by that USB cable, so no extra supply is needed.

  Notes:
  - raw_value is 0..1023 (10-bit ADC). Dry sensor reads low, wet reads high.
    These numbers are NOT calibrated to any unit yet.
  - The sensor traces corrode if powered all the time. Later we may power "+"
    from a digital pin and switch it on only while reading.
*/

const int WATER_SENSOR_PIN = A0;
const unsigned long READING_INTERVAL_MILLISECONDS = 1000;
const long SERIAL_BAUD_RATE = 115200;
const float ADC_REFERENCE_VOLTAGE = 5.0;   // Uno default analogue reference
const float ADC_MAXIMUM_VALUE = 1023.0;

unsigned long lastReadingTimeMilliseconds = 0;

void setup() {
  Serial.begin(SERIAL_BAUD_RATE);
  // A start-up line lets the Pi confirm it is talking to the right board.
  Serial.println("{\"device\":\"uno\",\"status\":\"started\",\"sketch\":\"water_sensor_bridge\"}");
}

void loop() {
  // millis() instead of delay() keeps the loop free for more sensors later.
  unsigned long currentTimeMilliseconds = millis();
  if (currentTimeMilliseconds - lastReadingTimeMilliseconds >= READING_INTERVAL_MILLISECONDS) {
    lastReadingTimeMilliseconds = currentTimeMilliseconds;

    int rawWaterValue = analogRead(WATER_SENSOR_PIN);
    float waterSensorVoltage = rawWaterValue * ADC_REFERENCE_VOLTAGE / ADC_MAXIMUM_VALUE;

    // Build the JSON by hand: no extra library needed for such a small message.
    Serial.print("{\"device\":\"uno\",\"sensor\":\"water\",\"raw_value\":");
    Serial.print(rawWaterValue);
    Serial.print(",\"voltage\":");
    Serial.print(waterSensorVoltage, 2);
    Serial.print(",\"uptime_ms\":");
    Serial.print(currentTimeMilliseconds);
    Serial.println("}");
  }
}
