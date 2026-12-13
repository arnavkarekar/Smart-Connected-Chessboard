/*
 * Tiny motor smoke test — no magnet.
 *
 * Confirmed pins (see pins.h):
 *   X/A: STEP=14 DIR=15
 *   Y/B: STEP=16 DIR=17
 *   EN shared = 18 (active LOW)
 *
 * On boot / every few seconds: nudge X, then Y, a few steps each way.
 */

#include "pins.h"

static const int STEPS_NUDGE   = 40;
static const int STEP_DELAY_US = 1200;
static const int LED_PIN       = LED_BUILTIN;

void enableMotors(bool on) {
  // TMC2209 EN is active LOW
  digitalWrite(PIN_DRV_EN, on ? LOW : HIGH);
}

void pulseStep(int stepPin) {
  digitalWrite(stepPin, HIGH);
  delayMicroseconds(STEP_DELAY_US / 2);
  digitalWrite(stepPin, LOW);
  delayMicroseconds(STEP_DELAY_US / 2);
}

void stepAxis(int stepPin, int dirPin, bool forward, int steps) {
  digitalWrite(dirPin, forward ? HIGH : LOW);
  for (int i = 0; i < steps; i++) {
    pulseStep(stepPin);
  }
}

void blinkLed(int times) {
  for (int i = 0; i < times; i++) {
    digitalWrite(LED_PIN, HIGH);
    delay(60);
    digitalWrite(LED_PIN, LOW);
    delay(60);
  }
}

void runSequence() {
  Serial.println("--- nudge start ---");
  blinkLed(2);

  enableMotors(true);
  delay(50);

  Serial.println("X forward");
  stepAxis(PIN_A_STEP, PIN_A_DIR, true, STEPS_NUDGE);
  delay(200);
  Serial.println("X back");
  stepAxis(PIN_A_STEP, PIN_A_DIR, false, STEPS_NUDGE);
  delay(300);

  Serial.println("Y forward");
  stepAxis(PIN_B_STEP, PIN_B_DIR, true, STEPS_NUDGE);
  delay(200);
  Serial.println("Y back");
  stepAxis(PIN_B_STEP, PIN_B_DIR, false, STEPS_NUDGE);

  enableMotors(false);
  Serial.println("--- nudge done ---");
}

void setup() {
  Serial.begin(115200);
  delay(500);

  pinMode(LED_PIN, OUTPUT);
  pinMode(PIN_A_STEP, OUTPUT);
  pinMode(PIN_A_DIR, OUTPUT);
  pinMode(PIN_B_STEP, OUTPUT);
  pinMode(PIN_B_DIR, OUTPUT);
  pinMode(PIN_DRV_EN, OUTPUT);

  enableMotors(false);

  Serial.println("motor nudge test");
  Serial.printf("X: STEP=%d DIR=%d\n", PIN_A_STEP, PIN_A_DIR);
  Serial.printf("Y: STEP=%d DIR=%d\n", PIN_B_STEP, PIN_B_DIR);
  Serial.printf("EN(shared)=%d (active LOW)\n", PIN_DRV_EN);

  runSequence();
}

void loop() {
  delay(3000);
  runSequence();
}
