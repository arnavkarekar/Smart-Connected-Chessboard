#pragma once
#include <Arduino.h>

/*
 * digitalWrite() costs a few microseconds on an ESP32-S3, which is most of the
 * budget for a 113 us step period. These write the GPIO set/clear registers
 * directly instead. GPIOs above 31 live in the second bank, which matters here
 * because the magnet is on GPIO39/40.
 */

static inline void fastWrite(int pin, bool high) {
  if (pin < 32) {
    if (high) REG_WRITE(GPIO_OUT_W1TS_REG, 1UL << pin);
    else      REG_WRITE(GPIO_OUT_W1TC_REG, 1UL << pin);
  } else {
    const uint32_t mask = 1UL << (pin - 32);
    if (high) REG_WRITE(GPIO_OUT1_W1TS_REG, mask);
    else      REG_WRITE(GPIO_OUT1_W1TC_REG, mask);
  }
}

static inline void fastHigh(int pin) { fastWrite(pin, true); }
static inline void fastLow(int pin)  { fastWrite(pin, false); }
