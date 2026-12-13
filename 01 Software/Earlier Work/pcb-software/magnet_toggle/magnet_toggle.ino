/*
 * Electromagnet on/off test — CAD + bench wiring.
 *
 * PCB (controller.kicad_pcb):
 *   GPIO39 (/MAG_ON) → TB6612 AIN1; PWMA=+3V3; AIN2=GND; STBY pull-up
 * Bench mod: AIN2 moved to GPIO40 for reverse ('r' command).
 *
 * Auto: ON 2s → OFF 2s → repeat
 * Serial (115200): f=forward, r=reverse (needs AIN2 mod), o=off
 */

#include "pins.h"

static const unsigned long ON_MS  = 2000;
static const unsigned long OFF_MS = 2000;
static const int LED_PIN = LED_BUILTIN;

void magnetOff() {
  digitalWrite(PIN_MAG_AIN1, LOW);
  digitalWrite(PIN_MAG_AIN2, LOW);
  digitalWrite(LED_PIN, LOW);
}

void magnetOn(bool reverse) {
  magnetOff();
  delay(50);

  if (reverse) {
    digitalWrite(PIN_MAG_AIN2, HIGH);  // reverse
  } else {
    digitalWrite(PIN_MAG_AIN1, HIGH);  // forward
  }
  digitalWrite(LED_PIN, HIGH);
}

void setup() {
  digitalWrite(PIN_MAG_AIN1, LOW);
  digitalWrite(PIN_MAG_AIN2, LOW);
  pinMode(PIN_MAG_AIN1, OUTPUT);
  pinMode(PIN_MAG_AIN2, OUTPUT);
  pinMode(LED_PIN, OUTPUT);

  magnetOff();

  Serial.begin(115200);
  delay(1000);

  Serial.println("=== magnet_toggle ===");
  Serial.printf("AIN1=GPIO%d  AIN2=GPIO%d\n", PIN_MAG_AIN1, PIN_MAG_AIN2);
  Serial.println("Auto toggle running. Serial: f / r / o");
}

void loop() {
  // Manual override via serial
  if (Serial.available() > 0) {
    char command = Serial.read();
    switch (command) {
      case 'f':
      case 'F':
        Serial.println("FORWARD ON");
        magnetOn(false);
        delay(ON_MS);
        magnetOff();
        Serial.println("OFF");
        break;
      case 'r':
      case 'R':
        Serial.println("REVERSE ON");
        magnetOn(true);
        delay(ON_MS);
        magnetOff();
        Serial.println("OFF");
        break;
      case 'o':
      case 'O':
        magnetOff();
        Serial.println("OFF");
        break;
      case '\n':
      case '\r':
        break;
      default:
        break;
    }
    return;
  }

  // Auto toggle (forward polarity)
  Serial.println("ON");
  magnetOn(false);
  delay(ON_MS);

  Serial.println("OFF");
  magnetOff();
  delay(OFF_MS);
}
