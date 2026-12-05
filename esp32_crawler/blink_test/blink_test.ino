/*
  Sajag AgroGuard - ESP32 DevKit V1 blink test

  Purpose: prove that the ESP32 board, USB cable, driver and Arduino IDE
  settings all work before we write any motor code.

  Wiring: nothing to connect. The DevKit V1 has a blue on-board LED on GPIO2.

  Arduino IDE settings:
      Board: "ESP32 Dev Module" (from the esp32 board package by Espressif)
      Port:  /dev/cu.usbserial-XXXX or /dev/cu.SLAB_USBtoUART on a Mac
  If upload stalls at "Connecting....", hold the BOOT button until it starts.

  Expected result: LED blinks once per second and the Serial Monitor
  (115200 baud) prints "LED on" / "LED off".
*/

const int ONBOARD_LED_PIN = 2;
const unsigned long BLINK_HALF_PERIOD_MILLISECONDS = 500;

void setup() {
  Serial.begin(115200);
  pinMode(ONBOARD_LED_PIN, OUTPUT);
  Serial.println("Sajag AgroGuard ESP32 blink test started");
}

void loop() {
  digitalWrite(ONBOARD_LED_PIN, HIGH);
  Serial.println("LED on");
  delay(BLINK_HALF_PERIOD_MILLISECONDS);

  digitalWrite(ONBOARD_LED_PIN, LOW);
  Serial.println("LED off");
  delay(BLINK_HALF_PERIOD_MILLISECONDS);
}
