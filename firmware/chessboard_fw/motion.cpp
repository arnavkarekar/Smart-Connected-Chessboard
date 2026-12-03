#include "motion.h"

#include <esp_task_wdt.h>
#include <math.h>
#include <stdarg.h>

#include "fast_gpio.h"

Motion motion;

// --------------------------------------------------------------- lifecycle

void Motion::begin() {
  mutex_ = xSemaphoreCreateMutex();
  work_ = xSemaphoreCreateBinary();
  eventQueue_ = xQueueCreate(24, sizeof(EventLine));

  // Magnet off and drivers disabled before the pins become outputs, so a reset
  // mid-move cannot leave a piece stuck to a live magnet.
  digitalWrite(PIN_MAG_AIN1, LOW);
  digitalWrite(PIN_MAG_AIN2, LOW);
  pinMode(PIN_MAG_AIN1, OUTPUT);
  pinMode(PIN_MAG_AIN2, OUTPUT);

  digitalWrite(PIN_DRV_EN, HIGH);          // active LOW: HIGH = disabled
  pinMode(PIN_DRV_EN, OUTPUT);
  digitalWrite(PIN_DRV_EN, HIGH);

  pinMode(PIN_A_STEP, OUTPUT);
  pinMode(PIN_A_DIR, OUTPUT);
  pinMode(PIN_B_STEP, OUTPUT);
  pinMode(PIN_B_DIR, OUTPUT);
  fastLow(PIN_A_STEP);
  fastLow(PIN_B_STEP);

#if ENABLE_HOMING
  pinMode(PIN_ENDSTOP_X, ENDSTOP_ACTIVE_LOW ? INPUT_PULLUP : INPUT);
  pinMode(PIN_ENDSTOP_Y, ENDSTOP_ACTIVE_LOW ? INPUT_PULLUP : INPUT);
#endif

  applyMagnet(false);
  enableDrivers(false);

#if !ENABLE_HOMING
  // With no trusted endstops the operator parks the head in the corner and
  // sends set_origin. Start out "not homed" so nothing moves until they do.
  homed_ = false;
#endif
}

void Motion::lock() { xSemaphoreTake(mutex_, portMAX_DELAY); }
void Motion::unlock() { xSemaphoreGive(mutex_); }

// ----------------------------------------------------------------- geometry

/*
 * Two frames live here.
 *
 *   (u, v)  the motors' own frame, the one the bench sketch measured:
 *             dA = (dV - dU) * steps/mm,  dB = (-dV - dU) * steps/mm
 *   (x, y)  the board's frame, the one everything above this file speaks
 *
 * COREXY_ROTATE_90 is the quarter turn between them. Forward and inverse are
 * both written from that one definition, so they cannot disagree: get the
 * rotation wrong and the head goes the wrong way, but the position it reports
 * still matches where it actually is.
 */
#if COREXY_ROTATE_90
#define BOARD_TO_MOTOR(x, y, u, v)  do { (u) = -(y); (v) =  (x); } while (0)
#define MOTOR_TO_BOARD(u, v, x, y)  do { (x) =  (v); (y) = -(u); } while (0)
#else
#define BOARD_TO_MOTOR(x, y, u, v)  do { (u) =  (x); (v) =  (y); } while (0)
#define MOTOR_TO_BOARD(u, v, x, y)  do { (x) =  (u); (y) =  (v); } while (0)
#endif

/** The motors' frame, from the step counters. */
static inline void motorFrame(long a, long b, float* u, float* v) {
  *u = -(float)(a + b) / (2.0f * STEPS_PER_MM);
  *v = (float)(a - b) / (2.0f * STEPS_PER_MM);
}

float Motion::curX() {
  float u, v, x, y;
  motorFrame(posA_, posB_, &u, &v);
  MOTOR_TO_BOARD(u, v, x, y);
  (void)y;
  return x;
}

float Motion::curY() {
  float u, v, x, y;
  motorFrame(posA_, posB_, &u, &v);
  MOTOR_TO_BOARD(u, v, x, y);
  (void)x;
  return y;
}

void Motion::stepsForTarget(float x, float y, long* ta, long* tb) {
  float u, v;
  BOARD_TO_MOTOR(x, y, u, v);
  *ta = lroundf((v - u) * STEPS_PER_MM);
  *tb = lroundf((-v - u) * STEPS_PER_MM);
}

bool Motion::inEnvelope(float x, float y) {
  return x >= X_MIN_MM - 0.01f && x <= X_MAX_MM + 0.01f &&
         y >= Y_MIN_MM - 0.01f && y <= Y_MAX_MM + 0.01f;
}

// ------------------------------------------------------------------ outputs

void Motion::enableDrivers(bool on) {
  if (on == driversEnabled_) {
    if (on) driversOnSince_ = millis();
    return;
  }
  driversEnabled_ = on;
  fastWrite(PIN_DRV_EN, on ? LOW : HIGH);   // active LOW
  if (on) {
    driversOnSince_ = millis();
    delay(20);                              // let the TMC2209s wake up
  }
}

void Motion::applyMagnet(bool on) {
  if (!on) {
    fastLow(PIN_MAG_AIN1);
    fastLow(PIN_MAG_AIN2);
    magnet_ = false;
    return;
  }
  fastLow(PIN_MAG_AIN2);
  fastHigh(PIN_MAG_AIN1);
  magnet_ = true;
}

void Motion::setDirections(bool aForward, bool bForward) {
#if INVERT_A
  aForward = !aForward;
#endif
#if INVERT_B
  bForward = !bForward;
#endif
  fastWrite(PIN_A_DIR, aForward ? HIGH : LOW);
  fastWrite(PIN_B_DIR, bForward ? HIGH : LOW);
  delayMicroseconds(20);                    // TMC2209 DIR setup time
}

void Motion::pulse(bool a, bool b, uint32_t halfPeriodUs) {
  if (a) fastHigh(PIN_A_STEP);
  if (b) fastHigh(PIN_B_STEP);
  delayMicroseconds(halfPeriodUs);
  if (a) fastLow(PIN_A_STEP);
  if (b) fastLow(PIN_B_STEP);
  delayMicroseconds(halfPeriodUs);
}

bool Motion::endstopTriggered(int pin) {
#if ENABLE_HOMING
  const int level = digitalRead(pin);
  return ENDSTOP_ACTIVE_LOW ? (level == LOW) : (level == HIGH);
#else
  (void)pin;
  return false;
#endif
}

// ------------------------------------------------------------- submissions

bool Motion::submit(const Segment* segs, int count, const char* uid,
                    const char* label, const char** why) {
  if (count <= 0) { *why = "E_PROTO"; return false; }
  if (count > MAX_SEGMENTS) { *why = "E_SEGS"; return false; }

  lock();
  if (state_ == ST_MOVING || state_ == ST_HOMING || haveWork_) {
    unlock();
    *why = "E_BUSY";
    return false;
  }
  if (!homed_) {
    unlock();
    *why = "E_NOT_HOMED";
    return false;
  }
  for (int i = 0; i < count; i++) {
    if (segs[i].kind == SEG_MOVE && !inEnvelope(segs[i].x, segs[i].y)) {
      unlock();
      *why = "E_BOUNDS";
      return false;
    }
  }
  memcpy(plan_, segs, sizeof(Segment) * count);
  planCount_ = count;
  snprintf(uid_, sizeof(uid_), "%s", uid ? uid : "");
  snprintf(label_, sizeof(label_), "%s", label ? label : "plan");
  segIndex_ = 0;
  abort_ = false;
  haveWork_ = true;
  homingRequest_ = false;
  unlock();

  xSemaphoreGive(work_);
  return true;
}

bool Motion::submitSingle(float x, float y, bool carry, const char* label,
                          const char** why) {
  Segment seg;
  seg.kind = SEG_MOVE;
  seg.x = x;
  seg.y = y;
  seg.carry = carry;
  seg.ms = 0;
  seg.rx = seg.ry = 0.0f;
  return submit(&seg, 1, "", label, why);
}

bool Motion::startHoming(const char** why) {
#if !ENABLE_HOMING
  *why = "E_STATE";
  return false;
#else
  lock();
  if (state_ == ST_MOVING || state_ == ST_HOMING || haveWork_) {
    unlock();
    *why = "E_BUSY";
    return false;
  }
  planCount_ = 0;
  segIndex_ = 0;
  abort_ = false;
  haveWork_ = true;
  homingRequest_ = true;
  snprintf(uid_, sizeof(uid_), "%s", "");
  snprintf(label_, sizeof(label_), "%s", "home");
  unlock();
  xSemaphoreGive(work_);
  return true;
#endif
}

void Motion::requestAbort() {
  abort_ = true;
  // Drop the piece immediately rather than dragging it to a stop.
  applyMagnet(false);
  emitLog("warning", "abort requested");
}

void Motion::setMagnet(bool on) {
  lock();
  applyMagnet(on);
  unlock();
  emitLog("info", on ? "magnet on" : "magnet off");
  emitState();
}

bool Motion::release() {
  // Refused mid-plan: cutting the current to the motors while a piece is
  // being carried drops it, and on a belt machine the head can coast.
  if (busy()) return false;
  lock();
  enableDrivers(false);
  unlock();
  emitLog("info", "motors released: the head can be pushed by hand");
  emitState();
  return true;
}

void Motion::setOrigin() {
  lock();
  posA_ = 0;
  posB_ = 0;
  homed_ = true;
  clearFault();
  unlock();
  emitLog("info", "origin set to the current position");
  emitState();
}

bool Motion::busy() {
  return state_ == ST_MOVING || state_ == ST_HOMING || haveWork_;
}

Snapshot Motion::snapshot() {
  Snapshot s;
  lock();
  s.x = curX();
  s.y = curY();
  s.magnet = magnet_;
  s.homed = homed_;
  s.state = state_;
  snprintf(s.uid, sizeof(s.uid), "%s", uid_);
  snprintf(s.label, sizeof(s.label), "%s", label_);
  s.seg = segIndex_;
  s.nseg = planCount_;
  s.carrySpeed = carrySpeed_;
  snprintf(s.code, sizeof(s.code), "%s", code_);
  snprintf(s.message, sizeof(s.message), "%s", message_);
  unlock();
  return s;
}

void Motion::fail(const char* code, const char* message) {
  snprintf(code_, sizeof(code_), "%s", code ? code : "");
  snprintf(message_, sizeof(message_), "%s", message ? message : "");
}

void Motion::clearFault() {
  code_[0] = 0;
  message_[0] = 0;
}

// -------------------------------------------------------------------- events

void Motion::emit(const char* json) {
  EventLine line;
  snprintf(line.json, sizeof(line.json), "%s", json);
  // Never block the stepping loop on a full queue: a dropped progress event
  // costs nothing, a missed step costs a piece on the floor.
  xQueueSend(eventQueue_, &line, 0);
}

void Motion::emitProgress(int index, int total) {
  char buf[200];
  snprintf(buf, sizeof(buf),
           "{\"ev\":\"progress\",\"uid\":%s%s%s,\"i\":%d,\"n\":%d,"
           "\"x\":%.2f,\"y\":%.2f,\"magnet\":%s,\"speed\":\"%s\"}",
           uid_[0] ? "\"" : "", uid_[0] ? uid_ : "null", uid_[0] ? "\"" : "",
           index, total, curX(), curY(), magnet_ ? "true" : "false",
           carrySpeed_ ? "carry" : "travel");
  emit(buf);
}

void Motion::emitDone(bool ok, const char* code, const char* message,
                      uint32_t elapsedMs) {
  char buf[300];
  snprintf(buf, sizeof(buf),
           "{\"ev\":\"done\",\"uid\":%s%s%s,\"ok\":%s,\"code\":%s%s%s,"
           "\"msg\":%s%s%s,\"label\":\"%s\",\"seg\":%d,\"n\":%d,"
           "\"x\":%.2f,\"y\":%.2f,\"ms\":%lu}",
           uid_[0] ? "\"" : "", uid_[0] ? uid_ : "null", uid_[0] ? "\"" : "",
           ok ? "true" : "false",
           code ? "\"" : "", code ? code : "null", code ? "\"" : "",
           message ? "\"" : "", message ? message : "null",
           message ? "\"" : "",
           label_, segIndex_, planCount_, curX(), curY(),
           (unsigned long)elapsedMs);
  emit(buf);
}

void Motion::emitLog(const char* level, const char* fmt, ...) {
  char text[160];
  va_list args;
  va_start(args, fmt);
  vsnprintf(text, sizeof(text), fmt, args);
  va_end(args);
  char buf[240];
  snprintf(buf, sizeof(buf), "{\"ev\":\"log\",\"level\":\"%s\",\"msg\":\"%s\"}",
           level, text);
  emit(buf);
}

void Motion::emitState() {
  Snapshot s = snapshot();
  const char* names[] = {"idle", "moving", "homing", "error"};
  char buf[320];
  snprintf(buf, sizeof(buf),
           "{\"ev\":\"state\",\"x\":%.2f,\"y\":%.2f,\"magnet\":%s,"
           "\"homed\":%s,\"state\":\"%s\",\"uid\":%s%s%s,\"seg\":%d,"
           "\"nseg\":%d,\"speed\":\"%s\",\"code\":%s%s%s,\"fw\":\"" FW_VERSION
           "\",\"up\":%lu}",
           s.x, s.y, s.magnet ? "true" : "false", s.homed ? "true" : "false",
           names[s.state],
           s.uid[0] ? "\"" : "", s.uid[0] ? s.uid : "null",
           s.uid[0] ? "\"" : "", s.seg, s.nseg,
           s.carrySpeed ? "carry" : "travel",
           s.code[0] ? "\"" : "", s.code[0] ? s.code : "null",
           s.code[0] ? "\"" : "", (unsigned long)millis());
  emit(buf);
}

// --------------------------------------------------------------- the task

void Motion::taskLoop() {
  // A tight stepping loop starves this core's idle task, which the task
  // watchdog notices. Unsubscribe idle on core 1; core 0 still watches the
  // network side.
  TaskHandle_t idle = xTaskGetIdleTaskHandleForCPU(1);
  if (idle != nullptr) esp_task_wdt_delete(idle);

  for (;;) {
    if (xSemaphoreTake(work_, pdMS_TO_TICKS(200)) == pdTRUE) {
      if (homingRequest_) {
        runHoming();
      } else {
        runPlan();
      }
      lock();
      haveWork_ = false;
      unlock();
    }

    // Drop the drivers after a quiet spell so they stop cooking.
    if (driversEnabled_ && !busy() &&
        millis() - driversOnSince_ > DRIVER_IDLE_MS) {
      lock();
      enableDrivers(false);
      unlock();
    }
  }
}

void Motion::runPlan() {
  const uint32_t started = millis();
  lock();
  state_ = ST_MOVING;
  clearFault();
  const int total = planCount_;
  unlock();
  emitState();

  for (int i = 0; i < total; i++) {
    if (abort_) {
      lock();
      applyMagnet(false);
      enableDrivers(false);
      state_ = ST_IDLE;
      fail("E_ABORT", "aborted by the Pi");
      unlock();
      emitDone(false, "E_ABORT", "aborted by the Pi", millis() - started);
      emitState();
      return;
    }

    const Segment& seg = plan_[i];
    bool ok = true;

    switch (seg.kind) {
      case SEG_MOVE:
        ok = runMove(seg.x, seg.y, seg.carry);
        break;

      case SEG_GRAB:
        lock();
        applyMagnet(true);
        unlock();
        emitLog("info", "magnet on at %.0f,%.0f", curX(), curY());
        delay(seg.ms ? seg.ms : GRAB_SETTLE_MS);
        break;

      case SEG_RELEASE: {
        lock();
        applyMagnet(false);
        unlock();
        emitLog("info", "magnet off at %.0f,%.0f", curX(), curY());
        delay(seg.ms ? seg.ms : RELEASE_SETTLE_MS);
        // Retreat away from the board centre, magnet off, at travel speed.
        float tx = curX() + seg.rx;
        float ty = curY() + seg.ry;
        if (tx < X_MIN_MM) tx = X_MIN_MM;
        if (tx > X_MAX_MM) tx = X_MAX_MM;
        if (ty < Y_MIN_MM) ty = Y_MIN_MM;
        if (ty > Y_MAX_MM) ty = Y_MAX_MM;
        ok = runMove(tx, ty, false);
        break;
      }

      case SEG_DWELL:
        delay(seg.ms);
        break;
    }

    if (!ok) {
      const char* code = code_[0] ? code_ : "E_STATE";
      const char* message = message_[0] ? message_ : "segment failed";
      lock();
      applyMagnet(false);
      enableDrivers(false);
      state_ = (strcmp(code, "E_LIMIT") == 0) ? ST_ERROR : ST_IDLE;
      unlock();
      emitDone(false, code, message, millis() - started);
      emitState();
      return;
    }

    segIndex_ = i + 1;
    emitProgress(i + 1, total);
  }

  lock();
  if (magnet_) {
    // A well-formed plan always ends with the piece put down. If one does not,
    // let go rather than holding a piece until the next command.
    applyMagnet(false);
    emitLog("warning", "plan ended with the magnet on; released");
  }
  state_ = ST_IDLE;
  clearFault();
  unlock();
  emitDone(true, nullptr, nullptr, millis() - started);
  emitState();
}

bool Motion::runMove(float tx, float ty, bool carry) {
  if (!inEnvelope(tx, ty)) {
    fail("E_BOUNDS", "target outside the travel envelope");
    return false;
  }

  long targetA, targetB;
  lock();
  // The speed clamp, enforced here rather than trusted to the Pi: a piece
  // dragged at travel speed falls over.
  if (magnet_ && !carry) carry = true;
  carrySpeed_ = carry;
  stepsForTarget(tx, ty, &targetA, &targetB);
  const long deltaA = targetA - posA_;
  const long deltaB = targetB - posB_;
  const float fromX = curX();
  const float fromY = curY();
  unlock();

  const long stepsA = labs(deltaA);
  const long stepsB = labs(deltaB);
  const long total = stepsA > stepsB ? stepsA : stepsB;
  if (total == 0) return true;

  const float distMm = sqrtf((tx - fromX) * (tx - fromX) +
                             (ty - fromY) * (ty - fromY));
  const float feed = carry ? CARRY_MM_PER_S : TRAVEL_MM_PER_S;

  // Steps per second on whichever motor has further to go, so that the *head*
  // moves at the requested millimetres per second. On a CoreXY a 45 degree
  // diagonal needs sqrt(2) times the step rate of an axis move.
  float rate = (distMm > 0.001f) ? ((float)total * feed / distMm) : feed;
  if (rate > MAX_STEP_RATE) rate = MAX_STEP_RATE;
  if (rate < 1.0f) rate = 1.0f;

  float startRate = START_STEPS_PER_S;
  if (startRate > rate) startRate = rate;

  lock();
  enableDrivers(true);
  setDirections(deltaA >= 0, deltaB >= 0);
  unlock();

  long accA = 0;
  long accB = 0;
  long doneA = 0;
  long doneB = 0;
  uint32_t lastProgress = millis();

  for (long i = 0; i < total; i++) {
    if ((i & 0x3F) == 0) {
      if (abort_) {
        lock();
        posA_ += (deltaA >= 0 ? doneA : -doneA);
        posB_ += (deltaB >= 0 ? doneB : -doneB);
        unlock();
        fail("E_ABORT", "aborted mid-move");
        return false;
      }
      // Hand the core back briefly so WiFi housekeeping on the other core and
      // this core's idle task are not starved.
      taskYIELD();
    }

    // Trapezoidal ramp, symmetric in and out.
    const long rampPos = (i < total - 1 - i) ? i : (total - 1 - i);
    const long ramp = rampPos < RAMP_STEPS ? rampPos : RAMP_STEPS;
    const float nowRate =
        startRate + (rate - startRate) * ((float)ramp / (float)RAMP_STEPS);
    uint32_t halfPeriod = (uint32_t)(500000.0f / nowRate);
    if (halfPeriod < 2) halfPeriod = 2;

    // Bresenham: the dominant motor steps every tick, the other in proportion.
    accA += stepsA;
    const bool stepA = accA >= total;
    if (stepA) { accA -= total; doneA++; }
    accB += stepsB;
    const bool stepB = accB >= total;
    if (stepB) { accB -= total; doneB++; }

    pulse(stepA, stepB, halfPeriod);

#if ENABLE_HOMING
    // An endstop closing mid-move means the gantry hit something and the step
    // count no longer describes reality. Stop and say so.
    if ((i & 0xFF) == 0 &&
        (endstopTriggered(PIN_ENDSTOP_X) || endstopTriggered(PIN_ENDSTOP_Y))) {
      lock();
      posA_ += (deltaA >= 0 ? doneA : -doneA);
      posB_ += (deltaB >= 0 ? doneB : -doneB);
      homed_ = false;
      applyMagnet(false);
      unlock();
      fail("E_LIMIT", "endstop hit during a move; position lost");
      return false;
    }
#endif

    if (millis() - lastProgress > PROGRESS_TICK_MS) {
      lastProgress = millis();
      lock();
      const long savedA = posA_, savedB = posB_;
      posA_ += (deltaA >= 0 ? doneA : -doneA);
      posB_ += (deltaB >= 0 ? doneB : -doneB);
      const float x = curX(), y = curY();
      posA_ = savedA;
      posB_ = savedB;
      unlock();
      char buf[200];
      snprintf(buf, sizeof(buf),
               "{\"ev\":\"pos\",\"x\":%.2f,\"y\":%.2f,\"magnet\":%s,"
               "\"speed\":\"%s\"}",
               x, y, magnet_ ? "true" : "false", carry ? "carry" : "travel");
      emit(buf);
    }
  }

  lock();
  posA_ = targetA;
  posB_ = targetB;
  unlock();
  return true;
}

// -------------------------------------------------------------------- homing

void Motion::runHoming() {
#if !ENABLE_HOMING
  lock();
  state_ = ST_IDLE;
  unlock();
  emitDone(false, "E_STATE",
           "homing is disabled in config.h; park the head and use set_origin",
           0);
#else
  const uint32_t started = millis();
  lock();
  state_ = ST_HOMING;
  homed_ = false;
  applyMagnet(false);
  clearFault();
  unlock();
  emitState();
  emitLog("info", "homing");

  if (!homeAxis(true) || !homeAxis(false)) {
    lock();
    enableDrivers(false);
    state_ = ST_ERROR;
    unlock();
    emitDone(false, code_[0] ? code_ : "E_LIMIT",
             message_[0] ? message_ : "homing failed", millis() - started);
    emitState();
    return;
  }

  lock();
  posA_ = 0;
  posB_ = 0;
  homed_ = true;
  state_ = ST_IDLE;
  enableDrivers(false);
  clearFault();
  unlock();
  emitLog("success", "homed");
  emitDone(true, nullptr, nullptr, millis() - started);
  emitState();
#endif
}

bool Motion::homeAxis(bool xAxis) {
#if !ENABLE_HOMING
  (void)xAxis;
  return false;
#else
  const int pin = xAxis ? PIN_ENDSTOP_X : PIN_ENDSTOP_Y;
  // Toward the home corner: -X is A forward, B forward; -Y is A back, B fwd.
  const bool aFwd = xAxis ? true : false;
  const bool bFwd = xAxis ? true : true;

  for (int pass = 0; pass < 2; pass++) {
    const float feed = pass == 0 ? HOMING_MM_PER_S : HOMING_SLOW_MM_PER_S;
    const float rate = feed * STEPS_PER_MM;
    const uint32_t halfPeriod = (uint32_t)(500000.0f / rate);
    const long limit = (long)(HOMING_MAX_TRAVEL_MM * STEPS_PER_MM);

    lock();
    enableDrivers(true);
    setDirections(aFwd, bFwd);
    unlock();

    long moved = 0;
    while (!endstopTriggered(pin)) {
      if (abort_) {
        fail("E_ABORT", "homing aborted");
        return false;
      }
      if (++moved > limit) {
        fail("E_LIMIT", xAxis ? "X endstop never closed"
                              : "Y endstop never closed");
        return false;
      }
      pulse(true, true, halfPeriod);
      if ((moved & 0x3F) == 0) taskYIELD();
    }

    if (pass == 0) {
      // Back off and come in slowly for a repeatable trigger point.
      lock();
      setDirections(!aFwd, !bFwd);
      unlock();
      const long back = (long)(HOMING_BACKOFF_MM * STEPS_PER_MM);
      for (long i = 0; i < back; i++) {
        pulse(true, true, halfPeriod);
        if ((i & 0x3F) == 0) taskYIELD();
      }
    }
  }
  return true;
#endif
}
