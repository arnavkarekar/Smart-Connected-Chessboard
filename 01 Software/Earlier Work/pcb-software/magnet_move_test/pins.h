#pragma once

/*
 * Verified against KICAD Files/controller/controller.kicad_pcb nets:
 *
 *   /X_STEP  J1.20 GPIO14 → J3.7  (TMC2209 X STEP)
 *   /X_DIR   J1.8  GPIO15 → J3.8  (TMC2209 X DIR)
 *   /Y_STEP  J1.9  GPIO16 → J5.7  (TMC2209 Y STEP)
 *   /Y_DIR   J1.10 GPIO17 → J5.8  (TMC2209 Y DIR)
 *   /DRV_EN  J1.11 GPIO18 → J3.1 + J5.1  (shared, active LOW)
 *
 * Schematic note: "DRV_EN is active LOW: GPIO18 LOW enables both drivers"
 */

// ---- Motor A / X axis (TMC2209 in J3) ----
static const int PIN_A_STEP = 14;
static const int PIN_A_DIR  = 15;

// ---- Motor B / Y axis (TMC2209 in J5) ----
static const int PIN_B_STEP = 16;
static const int PIN_B_DIR  = 17;

// ---- Shared driver enable (net /DRV_EN) ----
static const int PIN_DRV_EN = 18;
