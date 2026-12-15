/*
  Sajag AgroGuard - Arduino Uno water / rain sensor bridge + timed valve with heartbeat safety

  1) Reads the water/rain sensor on A0 once per second and sends the reading
     to the Raspberry Pi over USB as one JSON line, for example:
      {"device":"uno","sensor":"water","raw_value":512,"voltage":2.50,"uptime_ms":12000,"valve":"closed"}

  2) Accepts simple text commands from the Pi (one per line, ending in a newline):
      DOSE <seconds>   open the valve for that many whole seconds, then close it
      STOP             close the valve immediately
      HEARTBEAT        "I am still here" - the Pi sends this every few seconds while a dose runs
     Every command gets one JSON reply line, for example:
      {"device":"uno","reply":"DOSE","result":"accepted","seconds":60}
      {"device":"uno","reply":"DOSE","result":"refused","reason":"over maximum","maximum_seconds":5728}
      {"device":"uno","reply":"STOP","result":"closed","reason":"stop command"}
      {"device":"uno","reply":"HEARTBEAT","result":"accepted","valve":"open"}
     When the valve closes on its own, the Uno reports it as an event line:
      {"device":"uno","event":"valve closed","reason":"dose complete","open_ms":60000}
      {"device":"uno","event":"valve closed","reason":"heartbeat lost","open_ms":12034}
     A command line that starts but never ends (no new byte for 100 ms) is thrown away, not run:
      {"device":"uno","event":"partial command dropped","length":2}

  SAFETY RULES (the firmware enforces these even if the Pi software has a bug):
  - The valve is CLOSED at power-on and after every reset (first thing in setup()).
  - A dose longer than MAXIMUM_VALVE_SECONDS is refused.
  - While the valve is open, if no HEARTBEAT (or DOSE) arrives for
    HEARTBEAT_TIMEOUT_SECONDS, the valve closes: if the Pi crashes, freezes or the USB
    cable is pulled, water cannot keep running.
  - A second DOSE while one is running is refused; send STOP first.

  NO PUMP OR VALVE IS CONNECTED YET. The built-in LED on pin 13 stands in for the valve.
  Before connecting a real valve: move it to a different pin. The Uno's bootloader
  flashes pin 13 for a moment after every reset, which would briefly open a real valve.

  Wiring (water sensor -> Arduino Uno):
      S (signal) -> A0
      +          -> 5V
      -          -> GND

  Connection to the Pi: USB cable, 57600 baud. Our clone Uno (CH340 chip) shows up on
  the Pi as /dev/serial/by-id/usb-1a86_USB2.0-Ser_-if00-port0 (also /dev/ttyUSB0).
  The Uno is powered by that USB cable, so no extra supply is needed.
  Why 57600 and not 115200: with its 16 MHz clock the Uno can only make 115200 baud about
  2.1 % too fast, and on 15 Dec 2026 the Pi saw about one damaged line in twenty (a byte
  missing). At 57600 the error is about 0.8 %, well inside what serial chips accept.
  config.yaml (uno_serial_bridge: baud_rate) must say the same number.

  Notes:
  - raw_value is 0..1023 (10-bit ADC). Dry sensor reads low, wet reads high.
    These numbers are NOT calibrated to any unit yet.
  - The sensor traces corrode if powered all the time. Later we may power "+"
    from a digital pin and switch it on only while reading.
*/

const int WATER_SENSOR_PIN = A0;
const int VALVE_PIN = LED_BUILTIN;   // pin 13 = built-in LED, standing in for the valve (see above)
const unsigned long READING_INTERVAL_MILLISECONDS = 1000;
const long SERIAL_BAUD_RATE = 57600;
const float ADC_REFERENCE_VOLTAGE = 5.0;   // Uno default analogue reference
const float ADC_MAXIMUM_VALUE = 1023.0;

// Longest dose the firmware will ever run, whatever the Pi asks for.
// It matches the KVK hard cap of 350 L per trigger (WATER_CAP_L in the Pi app) with the
// drip set-up the Pi uses: 55 drippers x 4 L/hour = 220 L/hour.
//     350 L / 220 L per hour = 1.591 hours = 95.5 minutes = 5727.3 s  -> rounded up to 5728 s.
// The usual Zone 7 dose of 300 L takes 300 / 220 h = 82 minutes (4909 s), so it fits.
// If the drippers or the KVK cap change, recalculate this number and re-upload.
const unsigned long MAXIMUM_VALVE_SECONDS = 5728UL;

// While the valve is open, the Pi must send HEARTBEAT at least this often.
const unsigned long HEARTBEAT_TIMEOUT_SECONDS = 10UL;

// Commands are short; anything longer is refused instead of overflowing memory.
const int MAXIMUM_COMMAND_LENGTH = 24;

// The Pi sends each command in one go (a few milliseconds). If part of a line arrives and
// then nothing more for this long, the rest was lost (for example a reset or a damaged
// byte), so the part is thrown away instead of sticking to the front of the next command.
const unsigned long PARTIAL_COMMAND_TIMEOUT_MILLISECONDS = 100UL;

unsigned long lastReadingTimeMilliseconds = 0;

bool valveIsOpen = false;
unsigned long valveOpenedAtMilliseconds = 0;
unsigned long valveOpenDurationMilliseconds = 0;
unsigned long lastHeartbeatMilliseconds = 0;

char commandBuffer[MAXIMUM_COMMAND_LENGTH + 1];
int commandLength = 0;
bool commandTooLong = false;
unsigned long lastCommandByteMilliseconds = 0;

void closeValve() {
  digitalWrite(VALVE_PIN, LOW);
  valveIsOpen = false;
}

void openValveForSeconds(unsigned long valveSeconds) {
  valveOpenedAtMilliseconds = millis();
  valveOpenDurationMilliseconds = valveSeconds * 1000UL;
  lastHeartbeatMilliseconds = valveOpenedAtMilliseconds;  // starting a dose counts as a heartbeat
  valveIsOpen = true;
  digitalWrite(VALVE_PIN, HIGH);
}

void reportValveClosedEvent(const char *reason) {
  // Unsigned subtraction keeps working when millis() wraps round after about 49 days.
  unsigned long openMilliseconds = millis() - valveOpenedAtMilliseconds;
  Serial.print("{\"device\":\"uno\",\"event\":\"valve closed\",\"reason\":\"");
  Serial.print(reason);
  Serial.print("\",\"open_ms\":");
  Serial.print(openMilliseconds);
  Serial.println("}");
}

void replyRefused(const char *commandName, const char *reason) {
  Serial.print("{\"device\":\"uno\",\"reply\":\"");
  Serial.print(commandName);
  Serial.print("\",\"result\":\"refused\",\"reason\":\"");
  Serial.print(reason);
  Serial.println("\"}");
}

// Reads a whole number of seconds made only of digits (no sign, no decimal point).
// Returns false for anything else, or for more than 7 digits (far above the maximum).
bool parseWholeSeconds(const char *text, unsigned long *parsedSeconds) {
  int digitCount = 0;
  unsigned long value = 0;
  for (const char *character = text; *character != '\0'; character++) {
    if (*character < '0' || *character > '9') {
      return false;
    }
    digitCount = digitCount + 1;
    if (digitCount > 7) {
      return false;
    }
    value = value * 10UL + (unsigned long)(*character - '0');
  }
  if (digitCount == 0) {
    return false;
  }
  *parsedSeconds = value;
  return true;
}

void handleDoseCommand(const char *secondsText) {
  unsigned long requestedSeconds = 0;
  if (!parseWholeSeconds(secondsText, &requestedSeconds)) {
    replyRefused("DOSE", "seconds must be a whole number");
    return;
  }
  if (requestedSeconds == 0) {
    replyRefused("DOSE", "seconds must be at least 1");
    return;
  }
  if (requestedSeconds > MAXIMUM_VALVE_SECONDS) {
    Serial.print("{\"device\":\"uno\",\"reply\":\"DOSE\",\"result\":\"refused\",\"reason\":\"over maximum\",\"maximum_seconds\":");
    Serial.print(MAXIMUM_VALVE_SECONDS);
    Serial.println("}");
    return;
  }
  if (valveIsOpen) {
    replyRefused("DOSE", "dose already running, send STOP first");
    return;
  }
  openValveForSeconds(requestedSeconds);
  Serial.print("{\"device\":\"uno\",\"reply\":\"DOSE\",\"result\":\"accepted\",\"seconds\":");
  Serial.print(requestedSeconds);
  Serial.println("}");
}

void handleStopCommand() {
  bool wasOpen = valveIsOpen;
  closeValve();
  Serial.print("{\"device\":\"uno\",\"reply\":\"STOP\",\"result\":\"closed\",\"reason\":\"");
  Serial.print(wasOpen ? "stop command" : "stop command, valve was already closed");
  Serial.println("\"}");
}

void handleHeartbeatCommand() {
  if (valveIsOpen) {
    lastHeartbeatMilliseconds = millis();
  }
  Serial.print("{\"device\":\"uno\",\"reply\":\"HEARTBEAT\",\"result\":\"accepted\",\"valve\":\"");
  Serial.print(valveIsOpen ? "open" : "closed");
  Serial.println("\"}");
}

void handleCommand(const char *commandText) {
  if (strncmp(commandText, "DOSE ", 5) == 0) {
    handleDoseCommand(commandText + 5);
  } else if (strcmp(commandText, "STOP") == 0) {
    handleStopCommand();
  } else if (strcmp(commandText, "HEARTBEAT") == 0) {
    handleHeartbeatCommand();
  } else {
    // The unknown text is not echoed back, so the reply is always valid JSON.
    replyRefused("UNKNOWN", "unknown command");
  }
}

// Throws away a command line that started but never finished (see
// PARTIAL_COMMAND_TIMEOUT_MILLISECONDS). It is reported as an event, never run.
void dropStalePartialCommand() {
  bool partLineWaiting = commandLength > 0 || commandTooLong;
  if (!partLineWaiting) {
    return;
  }
  // Unsigned subtraction keeps working when millis() wraps round after about 49 days.
  if (millis() - lastCommandByteMilliseconds < PARTIAL_COMMAND_TIMEOUT_MILLISECONDS) {
    return;
  }
  Serial.print("{\"device\":\"uno\",\"event\":\"partial command dropped\",\"length\":");
  Serial.print(commandLength);
  Serial.println("}");
  commandLength = 0;
  commandTooLong = false;
}

// Collects characters until a newline, then runs the command. Never waits for input,
// so the readings and the safety checks in loop() keep running.
void readCommandsFromPi() {
  dropStalePartialCommand();
  while (Serial.available() > 0) {
    char receivedCharacter = (char)Serial.read();
    lastCommandByteMilliseconds = millis();
    if (receivedCharacter == '\r') {
      continue;  // accept both "\n" and "\r\n" line endings
    }
    if (receivedCharacter == '\n') {
      commandBuffer[commandLength] = '\0';
      if (commandTooLong) {
        replyRefused("UNKNOWN", "command too long");
      } else if (commandLength > 0) {
        handleCommand(commandBuffer);
      }
      commandLength = 0;
      commandTooLong = false;
    } else if (commandLength < MAXIMUM_COMMAND_LENGTH) {
      commandBuffer[commandLength] = receivedCharacter;
      commandLength = commandLength + 1;
    } else {
      commandTooLong = true;
    }
  }
}

void checkValveSafety() {
  if (!valveIsOpen) {
    return;
  }
  unsigned long currentTimeMilliseconds = millis();
  if (currentTimeMilliseconds - valveOpenedAtMilliseconds >= valveOpenDurationMilliseconds) {
    closeValve();
    reportValveClosedEvent("dose complete");
  } else if (currentTimeMilliseconds - lastHeartbeatMilliseconds >= HEARTBEAT_TIMEOUT_SECONDS * 1000UL) {
    closeValve();
    reportValveClosedEvent("heartbeat lost");
  }
}

void sendWaterReading(unsigned long currentTimeMilliseconds) {
  int rawWaterValue = analogRead(WATER_SENSOR_PIN);
  float waterSensorVoltage = rawWaterValue * ADC_REFERENCE_VOLTAGE / ADC_MAXIMUM_VALUE;

  // Build the JSON by hand: no extra library needed for such a small message.
  Serial.print("{\"device\":\"uno\",\"sensor\":\"water\",\"raw_value\":");
  Serial.print(rawWaterValue);
  Serial.print(",\"voltage\":");
  Serial.print(waterSensorVoltage, 2);
  Serial.print(",\"uptime_ms\":");
  Serial.print(currentTimeMilliseconds);
  Serial.print(",\"valve\":\"");
  Serial.print(valveIsOpen ? "open" : "closed");
  Serial.println("\"}");
}

void setup() {
  // Valve closed FIRST, before anything else can happen after power-on or a reset.
  pinMode(VALVE_PIN, OUTPUT);
  closeValve();

  Serial.begin(SERIAL_BAUD_RATE);
  // A start-up line lets the Pi confirm it is talking to the right board.
  Serial.print("{\"device\":\"uno\",\"status\":\"started\",\"sketch\":\"water_sensor_bridge\",\"valve\":\"closed\",\"maximum_valve_seconds\":");
  Serial.print(MAXIMUM_VALVE_SECONDS);
  Serial.print(",\"heartbeat_timeout_seconds\":");
  Serial.print(HEARTBEAT_TIMEOUT_SECONDS);
  Serial.println("}");
}

void loop() {
  readCommandsFromPi();
  checkValveSafety();

  // millis() instead of delay() keeps the loop free for commands and safety checks.
  unsigned long currentTimeMilliseconds = millis();
  if (currentTimeMilliseconds - lastReadingTimeMilliseconds >= READING_INTERVAL_MILLISECONDS) {
    lastReadingTimeMilliseconds = currentTimeMilliseconds;
    sendWaterReading(currentTimeMilliseconds);
  }
}
