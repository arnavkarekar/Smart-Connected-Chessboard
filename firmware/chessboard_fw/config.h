#pragma once

/*
 * All the physical numbers for the board, in one place.
 *
 * Pins are taken from KICAD Files/controller/controller.kicad_pcb and match
 * the bench sketches in pcb-software/ that are known to work.
 *
 *   /X_STEP   J1.20  GPIO14 -> TMC2209 in J3, STEP
 *   /X_DIR    J1.8   GPIO15 -> TMC2209 in J3, DIR
 *   /Y_STEP   J1.9   GPIO16 -> TMC2209 in J5, STEP
 *   /Y_DIR    J1.10  GPIO17 -> TMC2209 in J5, DIR
 *   /DRV_EN   J1.11  GPIO18 -> both drivers, ACTIVE LOW
 *   /MAG_ON   J2.9   GPIO39 -> TB6612 AIN1 (PWMA tied to +3V3, AIN2 to GND)
 *   /X_ENDSTOP J2.18
 *   /Y_ENDSTOP J2.10
 *
 * Geometry comes from Chessboard Laser Engraving/Chessboard.svg: 8x8 of 40 mm
 * squares with the playing area at 62..382 mm on a 444 mm plate, so a1's
 * centre is 82 mm in from each edge of the home corner.
 */

// ----------------------------------------------------------------- identity

#define FW_VERSION      "1.0.0"
#define FW_NAME         "chessboard-fw"
#define PROTOCOL_VERSION 1

// -------------------------------------------------------------------- WiFi

// Put real credentials here, or leave them empty to bring up a soft access
// point called "chessboard" instead -- handy on a bench with no network.
#define WIFI_SSID       "TamuFabLab_STUDENT"
#define WIFI_PASSWORD   "TFL_Student609"
#define WIFI_HOSTNAME   "chessboard"
#define AP_FALLBACK_SSID     "chessboard"
#define AP_FALLBACK_PASSWORD "chessmate"   // >= 8 characters
#define TCP_PORT        3232
#define WIFI_CONNECT_TIMEOUT_MS 20000

// --------------------------------------------------------------------- pins

static const int PIN_A_STEP = 14;   // motor A (the "X"-labelled driver)
static const int PIN_A_DIR  = 15;
static const int PIN_B_STEP = 16;   // motor B (the "Y"-labelled driver)
static const int PIN_B_DIR  = 17;
static const int PIN_DRV_EN = 18;   // shared, ACTIVE LOW

static const int PIN_MAG_AIN1 = 39; // required
static const int PIN_MAG_AIN2 = 40; // only if the reverse-polarity mod is on

/*
 * Endstop pins. The nets exist on the PCB (J2.18 and J2.10) but the GPIO
 * numbers below are inferred from the ESP32-S3-DevKitC-1 header order, in
 * which J2.9 is GPIO39 -- which the magnet net confirms. VERIFY THEM WITH A
 * METER before turning ENABLE_HOMING on. Until then the board is homed by
 * parking the head in the corner by hand and sending "set_origin", which is
 * exactly as accurate and cannot crash the gantry.
 */
static const int PIN_ENDSTOP_X = 21;
static const int PIN_ENDSTOP_Y = 38;

#define ENABLE_HOMING    0   // 1 once the endstop pins are confirmed
#define ENDSTOP_ACTIVE_LOW 1 // mechanical switch to GND with a pull-up

// ----------------------------------------------------------------- geometry

static const float SQUARE_MM = 40.0f;

/*
 * The origin is the centre of a1.
 *
 * You set it by releasing the motors, sliding the head onto a1 by eye and
 * sending set_origin, so the one place the machine's zero can be put exactly
 * is a square you can see -- not a corner of the frame, which corresponds to
 * nothing on the plate.
 *
 * That puts a1 at (0, 0) and makes travel towards the home corner NEGATIVE.
 * It has to: the off-board ring that holds captured pieces sits one square
 * outside the board, at -40 mm, and a floor of zero would refuse every one of
 * those cells. The numbers below come straight from the laser-cutting file --
 * a1's centre is 82 mm in from the corner of a 444 mm plate.
 */
static const float A1_CENTER_X_MM = 0.0f;
static const float A1_CENTER_Y_MM = 0.0f;

static const float A1_FROM_PLATE_CORNER_MM = 82.0f;
static const float PLATE_MM                = 444.0f;

// Travel envelope, millimetres from a1's centre. Anything outside this is
// refused before a single step is taken.
static const float X_MIN_MM = -A1_FROM_PLATE_CORNER_MM;
static const float X_MAX_MM = PLATE_MM - A1_FROM_PLATE_CORNER_MM;
static const float Y_MIN_MM = -A1_FROM_PLATE_CORNER_MM;
static const float Y_MAX_MM = PLATE_MM - A1_FROM_PLATE_CORNER_MM;

// ------------------------------------------------------------------- motion

// 200 step/rev motors, 16 microsteps, 20-tooth pulleys on 2 mm pitch belt.
static const int   MOTOR_STEPS_REV = 200;
static const int   MICROSTEPS      = 16;
static const int   PULLEY_TEETH    = 20;
static const float BELT_PITCH_MM   = 2.0f;
static const float STEPS_PER_MM =
    (float)(MOTOR_STEPS_REV * MICROSTEPS) / (PULLEY_TEETH * BELT_PITCH_MM);

/*
 * The two speeds.
 *
 *   carry  -- "1x", the rate the bench sketch proved. Used whenever the magnet
 *             is on, because a piece dragged faster than this slides off its
 *             magnet and falls over.
 *   travel -- 5x carry. Only ever used with the magnet off, including the
 *             retreat straight after a piece is released.
 *
 * Both are *cartesian* rates. A 45 degree diagonal needs sqrt(2) times as many
 * motor steps per millimetre of travel on a CoreXY, so the step rate the
 * firmware actually produces is higher; MAX_STEP_RATE caps it.
 */
static const float CARRY_STEPS_PER_S  = 1250.0f;
static const float TRAVEL_MULTIPLIER  = 5.0f;
static const float TRAVEL_STEPS_PER_S = CARRY_STEPS_PER_S * TRAVEL_MULTIPLIER;
static const float CARRY_MM_PER_S     = CARRY_STEPS_PER_S / STEPS_PER_MM;
static const float TRAVEL_MM_PER_S    = TRAVEL_STEPS_PER_S / STEPS_PER_MM;

// Hard ceiling on the pulse rate, steps/s. Diagonal travel moves ask for
// about 8840 steps/s; anything above this is clamped, which slows the move
// rather than dropping steps.
static const float MAX_STEP_RATE = 12000.0f;

// Trapezoidal ramp, as in the bench sketch.
static const float START_STEPS_PER_S = 312.0f;
static const long  RAMP_STEPS        = 800;

// Magnet timing.
static const int GRAB_SETTLE_MS    = 180;
static const int RELEASE_SETTLE_MS = 150;

// How long the drivers stay energised after a move before being disabled, so a
// burst of segments does not re-enable them over and over.
static const uint32_t DRIVER_IDLE_MS = 1500;

// Homing feed rates and pull-off.
static const float HOMING_MM_PER_S      = 20.0f;
static const float HOMING_SLOW_MM_PER_S = 5.0f;
static const float HOMING_BACKOFF_MM    = 5.0f;
static const float HOMING_MAX_TRAVEL_MM = 600.0f;

// -------------------------------------------------------------------- limits

// Longest plan the board will accept in one message.
static const int MAX_SEGMENTS = 64;
// Longest protocol line, bytes. 64 move segments is about 3 kB.
static const size_t MAX_LINE = 6144;

// How often the board volunteers its state while idle, milliseconds.
static const uint32_t STATE_HEARTBEAT_MS = 1000;
// How often it reports position while a move is running.
static const uint32_t PROGRESS_TICK_MS = 100;

// ------------------------------------------------------------------ CoreXY
//
// Verified by hand on the bench (working_code.txt):
//
//   +Y  forward   A forward,  B backward
//   -Y  backward  A backward, B forward
//   -X  left      A forward,  B forward
//   +X  right     A backward, B backward
//
// which is the mapping
//
//   dA = (dY - dX) * STEPS_PER_MM
//   dB = (-dY - dX) * STEPS_PER_MM
//
// If your belts are routed the other way, flip these two.
#define INVERT_A 0
#define INVERT_B 0

/*
 * Quarter turn of the whole frame.
 *
 * The mapping above was taken off the bench sketch, and it is right for the
 * belt routing that sketch was built on. On the assembled board it came out
 * rotated: a +Y command drove the head +X, +X drove it -Y, and so on round.
 * That is a rotation, not a reflection -- INVERT_A and INVERT_B can mirror an
 * axis but neither can turn one into the other -- so it needs its own switch.
 *
 *   1  dashboard +X goes right along the ranks, +Y goes up the files
 *   0  the bench sketch's raw mapping
 *
 * If after this the board is mirrored rather than turned (a1 and h1 swapped,
 * say) that IS a reflection: leave this at 1 and flip INVERT_A or INVERT_B.
 */
#define COREXY_ROTATE_90 1
