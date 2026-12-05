/*
  Sajag AgroGuard - Furrow Crawler motor control (ESP32 DevKit V1)

  ********************************************************************
  *  TODO: STRUCTURE AND PIN PLAN ONLY. THE MOTORS ARE NOT BOUGHT YET. *
  *  This sketch keeps both motor outputs OFF. It does not drive       *
  *  anything. Do not connect the 12 V battery until the TODOs are     *
  *  done and the code has been reviewed by the team.                  *
  ********************************************************************

  Planned hardware:
      2x 12 V DC gearmotors with quadrature (A/B) encoders, one per track
      Cytron MDD10A dual-channel motor driver (sign-magnitude: PWM + DIR per channel)

  Pin plan (ESP32 GPIO numbers). Chosen to avoid the boot "strapping" pins
  (0, 2, 5, 12, 15), the flash pins (6-11) and the input-only pins (34-39) for outputs.
      Left motor  PWM  -> GPIO25   -> MDD10A PWM1
      Left motor  DIR  -> GPIO26   -> MDD10A DIR1
      Right motor PWM  -> GPIO32   -> MDD10A PWM2
      Right motor DIR  -> GPIO33   -> MDD10A DIR2
      ESP32 GND        -> MDD10A GND (common ground is REQUIRED)
      Left encoder  A  -> GPIO18,  B -> GPIO19
      Right encoder A  -> GPIO16,  B -> GPIO17
      Encoder power    -> 3.3 V if the encoder supports it. If it needs 5 V, its A/B
                          outputs may be 5 V: add a 1k/2k divider on each line,
                          because ESP32 pins are 3.3 V only.
      Battery 12 V     -> MDD10A power terminals ONLY (never to the ESP32)

  MDD10A accepts 3.3 V logic on PWM/DIR, so no level shifter is needed (confirm with datasheet).
*/

// ---------------- Pin plan ----------------
const int LEFT_MOTOR_PWM_PIN = 25;
const int LEFT_MOTOR_DIRECTION_PIN = 26;
const int RIGHT_MOTOR_PWM_PIN = 32;
const int RIGHT_MOTOR_DIRECTION_PIN = 33;

const int LEFT_ENCODER_A_PIN = 18;
const int LEFT_ENCODER_B_PIN = 19;
const int RIGHT_ENCODER_A_PIN = 16;
const int RIGHT_ENCODER_B_PIN = 17;

// ---------------- Planned settings (TODO: tune when motors arrive) ----------------
const int MOTOR_PWM_FREQUENCY_HERTZ = 20000;  // above human hearing, so the motors do not whine
const int MOTOR_PWM_RESOLUTION_BITS = 8;       // duty cycle 0..255
const unsigned long COMMAND_TIMEOUT_MILLISECONDS = 500;  // stop if the Pi goes quiet

// ---------------- Encoder counters ----------------
// "volatile" because they are changed inside interrupts and read in loop().
volatile long leftEncoderCount = 0;
volatile long rightEncoderCount = 0;

unsigned long lastCommandTimeMilliseconds = 0;

// Interrupts run on every rising edge of channel A; channel B tells the direction.
// "count = count + 1" instead of "count++": newer C++ deprecates ++/-- on volatile variables.
void IRAM_ATTR handleLeftEncoderPulse() {
  if (digitalRead(LEFT_ENCODER_B_PIN) == HIGH) {
    leftEncoderCount = leftEncoderCount + 1;
  } else {
    leftEncoderCount = leftEncoderCount - 1;
  }
}

void IRAM_ATTR handleRightEncoderPulse() {
  if (digitalRead(RIGHT_ENCODER_B_PIN) == HIGH) {
    rightEncoderCount = rightEncoderCount + 1;
  } else {
    rightEncoderCount = rightEncoderCount - 1;
  }
}

// Forces both motor outputs LOW. Called at start-up and whenever anything looks wrong.
void stopBothMotors() {
  // TODO: once PWM is set up with ledcAttach(), use ledcWrite(pin, 0) here instead.
  digitalWrite(LEFT_MOTOR_PWM_PIN, LOW);
  digitalWrite(RIGHT_MOTOR_PWM_PIN, LOW);
}

// TODO: set speed (-255..255) for one motor: sign -> DIR pin, size -> PWM duty.
void setMotorSpeed(int pwmPin, int directionPin, int signedSpeed) {
  // Intentionally empty until the motors and driver are bought and tested.
  // Planned:
  //   digitalWrite(directionPin, signedSpeed >= 0 ? HIGH : LOW);
  //   ledcWrite(pwmPin, constrain(abs(signedSpeed), 0, 255));
}

// TODO: read commands from the Raspberry Pi over USB serial, e.g. "M 120 120\n"
// for left/right speed, and reply with encoder counts. Update lastCommandTimeMilliseconds.
void readCommandsFromPi() {
  // Intentionally empty for now.
}

void setup() {
  Serial.begin(115200);

  // Make the motor pins outputs and drive them LOW straight away, so the
  // motors can never twitch while the board is booting.
  pinMode(LEFT_MOTOR_PWM_PIN, OUTPUT);
  pinMode(LEFT_MOTOR_DIRECTION_PIN, OUTPUT);
  pinMode(RIGHT_MOTOR_PWM_PIN, OUTPUT);
  pinMode(RIGHT_MOTOR_DIRECTION_PIN, OUTPUT);
  digitalWrite(LEFT_MOTOR_DIRECTION_PIN, LOW);
  digitalWrite(RIGHT_MOTOR_DIRECTION_PIN, LOW);
  stopBothMotors();

  // TODO: ESP32 Arduino core 3.x PWM setup (check which core version is installed):
  //   ledcAttach(LEFT_MOTOR_PWM_PIN,  MOTOR_PWM_FREQUENCY_HERTZ, MOTOR_PWM_RESOLUTION_BITS);
  //   ledcAttach(RIGHT_MOTOR_PWM_PIN, MOTOR_PWM_FREQUENCY_HERTZ, MOTOR_PWM_RESOLUTION_BITS);

  pinMode(LEFT_ENCODER_A_PIN, INPUT_PULLUP);
  pinMode(LEFT_ENCODER_B_PIN, INPUT_PULLUP);
  pinMode(RIGHT_ENCODER_A_PIN, INPUT_PULLUP);
  pinMode(RIGHT_ENCODER_B_PIN, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(LEFT_ENCODER_A_PIN), handleLeftEncoderPulse, RISING);
  attachInterrupt(digitalPinToInterrupt(RIGHT_ENCODER_A_PIN), handleRightEncoderPulse, RISING);

  Serial.println("Furrow Crawler motor_control skeleton started - motors held OFF (TODO)");
}

void loop() {
  readCommandsFromPi();

  // Safety: if the Pi stops sending commands (crash, cable pulled), stop the crawler.
  if (millis() - lastCommandTimeMilliseconds > COMMAND_TIMEOUT_MILLISECONDS) {
    stopBothMotors();
  }

  // TODO: speed control loop using encoder counts (e.g. PI controller per track).
  // TODO: emergency-stop button input that overrides everything.
}
