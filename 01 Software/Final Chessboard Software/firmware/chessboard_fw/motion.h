#pragma once

#include <Arduino.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/semphr.h>

#include "config.h"

/*
 * The motion engine.
 *
 * Runs on its own FreeRTOS task pinned to core 1 so the tight stepping loop is
 * never interrupted by WiFi work, which lives on core 0. The network side hands
 * it a plan and then only reads state and drains events; the two never touch
 * the same mutable field without the state mutex.
 */

enum SegmentKind : uint8_t {
  SEG_MOVE = 0,
  SEG_GRAB = 1,
  SEG_RELEASE = 2,
  SEG_DWELL = 3,
};

struct Segment {
  SegmentKind kind;
  float x;        // SEG_MOVE: absolute target, mm
  float y;
  bool carry;     // SEG_MOVE: true = 1x carry speed, false = 5x travel
  uint16_t ms;    // SEG_GRAB / SEG_RELEASE / SEG_DWELL: settle or wait
  float rx;       // SEG_RELEASE: retreat offset, mm, away from board centre
  float ry;
};

enum MachineState : uint8_t {
  ST_IDLE = 0,
  ST_MOVING = 1,
  ST_HOMING = 2,
  ST_ERROR = 3,
};

struct Snapshot {
  float x;
  float y;
  bool magnet;
  bool homed;
  MachineState state;
  char uid[20];
  char label[40];
  int seg;
  int nseg;
  bool carrySpeed;
  char code[16];
  char message[80];
};

// A pre-formatted JSON line waiting to go out to the Pi.
struct EventLine {
  char json[320];
};

class Motion {
 public:
  void begin();

  // --- called from the network task -------------------------------------

  // Copies the plan in and wakes the motion task. False if it is busy or the
  // plan does not fit; `why` is filled with a protocol error code.
  bool submit(const Segment* segs, int count, const char* uid,
              const char* label, const char** why);
  bool startHoming(const char** why);
  // A one-off move, used by goto and jog. Reported with a null uid.
  bool submitSingle(float x, float y, bool carry, const char* label,
                    const char** why);

  void requestAbort();
  void setMagnet(bool on);
  void setOrigin();
  /** Drop the drivers now, so the head can be pushed by hand. */
  bool release();
  bool busy();
  Snapshot snapshot();
  // True if (x, y) is inside the travel envelope.
  static bool inEnvelope(float x, float y);

  QueueHandle_t events() { return eventQueue_; }

  // --- the motion task --------------------------------------------------

  void taskLoop();

 private:
  // state, guarded by mutex_
  SemaphoreHandle_t mutex_ = nullptr;
  QueueHandle_t eventQueue_ = nullptr;
  SemaphoreHandle_t work_ = nullptr;   // signalled when a plan is waiting

  long posA_ = 0;                      // motor positions, microsteps
  long posB_ = 0;
  bool magnet_ = false;
  bool homed_ = false;
  volatile MachineState state_ = ST_IDLE;
  volatile bool abort_ = false;
  bool carrySpeed_ = false;
  char code_[16] = {0};
  char message_[80] = {0};

  // the pending/running plan
  Segment plan_[MAX_SEGMENTS];
  int planCount_ = 0;
  char uid_[20] = {0};
  char label_[40] = {0};
  volatile int segIndex_ = 0;
  volatile bool haveWork_ = false;
  volatile bool homingRequest_ = false;
  uint32_t driversOnSince_ = 0;
  bool driversEnabled_ = false;

  // --- internals --------------------------------------------------------

  void runPlan();
  void runHoming();
  bool runMove(float tx, float ty, bool carry);
  bool homeAxis(bool xAxis);
  void pulse(bool a, bool b, uint32_t halfPeriodUs);
  void enableDrivers(bool on);
  void applyMagnet(bool on);
  void setDirections(bool aForward, bool bForward);
  bool endstopTriggered(int pin);

  float curX();
  float curY();
  void stepsForTarget(float x, float y, long* ta, long* tb);

  void emit(const char* json);
  void emitProgress(int index, int total);
  void emitDone(bool ok, const char* code, const char* message,
                uint32_t elapsedMs);
  void emitLog(const char* level, const char* fmt, ...);
  void emitState();
  void fail(const char* code, const char* message);
  void clearFault();
  void lock();
  void unlock();
};

extern Motion motion;
