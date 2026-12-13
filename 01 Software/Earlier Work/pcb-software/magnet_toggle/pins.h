#pragma once

/*
 * Verified against KICAD Files/controller/controller.kicad_pcb:
 *
 *   /MAG_ON  J2.9 GPIO39 → U6.8 AIN1  (Adafruit TB6612 #2448)
 *   U6.9  AIN2  → GND          (PCB ties AIN2 low; no reverse on stock board)
 *   U6.10 PWMA  → +3V3_MUX     (tied high in hardware)
 *   U6.7  STBY  → unconnected  (breakout 10k pull-up to VCC)
 *   U6.11/12 AO1/AO2 → magnet leads
 *
 * Bench mod (your working sketch): AIN2 jumper moved to GPIO40 for reverse.
 * Stock CAD on/off only needs GPIO39 (AIN1). GPIO40 is optional reverse.
 */

static const int PIN_MAG_AIN1 = 39;  // /MAG_ON — required
static const int PIN_MAG_AIN2 = 40;  // reverse only if AIN2 jumper mod is fitted
