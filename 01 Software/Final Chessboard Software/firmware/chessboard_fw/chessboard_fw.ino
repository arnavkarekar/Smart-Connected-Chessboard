/*
 * Smart chessboard firmware -- ESP32-S3 + 2x TMC2209 (CoreXY) + TB6612 magnet.
 *
 * The board is a motion server. It knows nothing about chess: the Raspberry Pi
 * works out which piece goes where, what has to move out of the way, and by
 * what route, then sends a flat list of segments. The board drives them and
 * answers with whether it managed it.
 *
 *   Pi   -> {"id":7,"cmd":"plan","uid":"9f1c","label":"Nf3","segs":[...]}
 *   board-> {"id":7,"ok":true,"r":{"accepted":15}}
 *   board-> {"ev":"progress","uid":"9f1c","i":1,"n":15,...}
 *   board-> {"ev":"done","uid":"9f1c","ok":true,"ms":27410}
 *
 * One JSON object per line over TCP on port 3232. See docs/PROTOCOL.md.
 *
 * Two cores, two jobs:
 *   core 0  WiFi and this file -- accept a client, parse lines, reply, forward
 *           events from the motion queue
 *   core 1  motion.cpp -- the stepping loop, uninterrupted
 *
 * Library needed:  ArduinoJson 7.x   (arduino-cli lib install ArduinoJson)
 */

#include <ArduinoJson.h>
#include <ESPmDNS.h>
#include <WiFi.h>

#include "config.h"
#include "motion.h"

static WiFiServer server(TCP_PORT);
static WiFiClient client;
static String inbox;
static uint32_t lastHeartbeat = 0;
static bool apMode = false;

// ---------------------------------------------------------------- utilities

static void sendLine(const char* json) {
  if (!client || !client.connected()) return;
  client.print(json);
  client.print('\n');
}

static void replyOk(long id, const char* resultJson) {
  char buf[640];
  if (resultJson == nullptr) {
    snprintf(buf, sizeof(buf), "{\"id\":%ld,\"ok\":true}", id);
  } else {
    snprintf(buf, sizeof(buf), "{\"id\":%ld,\"ok\":true,\"r\":%s}", id,
             resultJson);
  }
  sendLine(buf);
}

static void replyErr(long id, const char* code, const char* message) {
  char buf[320];
  snprintf(buf, sizeof(buf), "{\"id\":%ld,\"ok\":false,\"code\":\"%s\",\"msg\":\"%s\"}",
           id, code, message ? message : code);
  sendLine(buf);
}

static void stateJson(char* out, size_t len) {
  Snapshot s = motion.snapshot();
  const char* names[] = {"idle", "moving", "homing", "error"};
  snprintf(out, len,
           "{\"x\":%.2f,\"y\":%.2f,\"magnet\":%s,\"homed\":%s,\"state\":\"%s\","
           "\"uid\":%s%s%s,\"label\":\"%s\",\"seg\":%d,\"nseg\":%d,"
           "\"speed\":\"%s\",\"code\":%s%s%s,\"msg\":%s%s%s,"
           "\"fw\":\"" FW_VERSION "\",\"up\":%lu}",
           s.x, s.y, s.magnet ? "true" : "false", s.homed ? "true" : "false",
           names[s.state],
           s.uid[0] ? "\"" : "", s.uid[0] ? s.uid : "null", s.uid[0] ? "\"" : "",
           s.label, s.seg, s.nseg, s.carrySpeed ? "carry" : "travel",
           s.code[0] ? "\"" : "", s.code[0] ? s.code : "null",
           s.code[0] ? "\"" : "",
           s.message[0] ? "\"" : "", s.message[0] ? s.message : "null",
           s.message[0] ? "\"" : "",
           (unsigned long)millis());
}

static const char* errorText(const char* code) {
  if (!strcmp(code, "E_BUSY")) return "a plan is already running";
  if (!strcmp(code, "E_NOT_HOMED")) return "the board has not been homed";
  if (!strcmp(code, "E_BOUNDS")) return "target outside the travel envelope";
  if (!strcmp(code, "E_SEGS")) return "too many segments for the board";
  if (!strcmp(code, "E_PROTO")) return "the board could not understand that";
  if (!strcmp(code, "E_STATE")) return "the board cannot do that right now";
  return code;
}

// ---------------------------------------------------------------- commands

static void cmdHello(long id, JsonDocument& doc) {
  if (doc["proto"].as<int>() != PROTOCOL_VERSION) {
    replyErr(id, "E_PROTO", "protocol version mismatch");
    return;
  }
  char state[512];
  stateJson(state, sizeof(state));
  char buf[900];
  snprintf(buf, sizeof(buf),
           "{\"fw\":\"" FW_NAME " " FW_VERSION "\",\"proto\":%d,"
           "\"simulated\":false,\"max_segments\":%d,"
           "\"steps_per_mm\":%.3f,\"carry_mm_per_s\":%.2f,"
           "\"travel_mm_per_s\":%.2f,\"travel_multiplier\":%.1f,"
           "\"square_mm\":%.1f,\"a1_center_mm\":[%.1f,%.1f],"
           "\"homing\":%s,"
           "\"envelope\":{\"x\":[%.1f,%.1f],\"y\":[%.1f,%.1f]},"
           "\"ip\":\"%s\",\"state\":%s}",
           PROTOCOL_VERSION, MAX_SEGMENTS, STEPS_PER_MM, CARRY_MM_PER_S,
           TRAVEL_MM_PER_S, TRAVEL_MULTIPLIER, SQUARE_MM,
           A1_CENTER_X_MM, A1_CENTER_Y_MM,
           ENABLE_HOMING ? "true" : "false",
           X_MIN_MM, X_MAX_MM, Y_MIN_MM, Y_MAX_MM,
           (apMode ? WiFi.softAPIP() : WiFi.localIP()).toString().c_str(),
           state);
  replyOk(id, buf);
}

static void cmdStatus(long id) {
  char state[512];
  stateJson(state, sizeof(state));
  replyOk(id, state);
}

static void cmdPlan(long id, JsonDocument& doc) {
  JsonArray segs = doc["segs"].as<JsonArray>();
  if (segs.isNull() || segs.size() == 0) {
    replyErr(id, "E_PROTO", "segs must be a non-empty array");
    return;
  }
  if (segs.size() > (size_t)MAX_SEGMENTS) {
    replyErr(id, "E_SEGS", "plan is longer than the board's buffer");
    return;
  }

  static Segment parsed[MAX_SEGMENTS];
  int count = 0;
  for (JsonObject item : segs) {
    const char* kind = item["t"] | "";
    Segment& seg = parsed[count];
    seg.ms = 0;
    seg.rx = seg.ry = 0.0f;
    seg.x = seg.y = 0.0f;
    seg.carry = false;

    if (!strcmp(kind, "move")) {
      if (!item["x"].is<float>() || !item["y"].is<float>()) {
        replyErr(id, "E_PROTO", "move needs numeric x and y");
        return;
      }
      seg.kind = SEG_MOVE;
      seg.x = item["x"].as<float>();
      seg.y = item["y"].as<float>();
      seg.carry = !strcmp(item["s"] | "travel", "carry");
    } else if (!strcmp(kind, "grab")) {
      seg.kind = SEG_GRAB;
      seg.ms = item["ms"] | GRAB_SETTLE_MS;
    } else if (!strcmp(kind, "release")) {
      seg.kind = SEG_RELEASE;
      seg.ms = item["ms"] | RELEASE_SETTLE_MS;
      seg.rx = item["rx"] | 0.0f;
      seg.ry = item["ry"] | 0.0f;
    } else if (!strcmp(kind, "dwell")) {
      seg.kind = SEG_DWELL;
      seg.ms = item["ms"] | 0;
    } else {
      replyErr(id, "E_PROTO", "unknown segment type");
      return;
    }
    count++;
  }

  const char* uid = doc["uid"] | "";
  const char* label = doc["label"] | "plan";
  const char* why = "E_STATE";
  if (!motion.submit(parsed, count, uid, label, &why)) {
    replyErr(id, why, errorText(why));
    return;
  }
  char buf[120];
  snprintf(buf, sizeof(buf), "{\"accepted\":%d,\"uid\":\"%s\"}", count, uid);
  replyOk(id, buf);
}

static void cmdGoto(long id, JsonDocument& doc) {
  const float x = doc["x"] | 0.0f;
  const float y = doc["y"] | 0.0f;
  const bool carry = !strcmp(doc["s"] | "travel", "carry");
  if (!Motion::inEnvelope(x, y)) {
    replyErr(id, "E_BOUNDS", "target outside the travel envelope");
    return;
  }
  const char* why = "E_STATE";
  if (!motion.submitSingle(x, y, carry, "goto", &why)) {
    replyErr(id, why, errorText(why));
    return;
  }
  replyOk(id, "{\"started\":true}");
}

static void cmdJog(long id, JsonDocument& doc) {
  Snapshot s = motion.snapshot();
  const float x = s.x + (doc["dx"] | 0.0f);
  const float y = s.y + (doc["dy"] | 0.0f);
  const bool carry = !strcmp(doc["s"] | "travel", "carry");
  if (!Motion::inEnvelope(x, y)) {
    replyErr(id, "E_BOUNDS", "that jog would leave the travel envelope");
    return;
  }
  const char* why = "E_STATE";
  if (!motion.submitSingle(x, y, carry, "jog", &why)) {
    replyErr(id, why, errorText(why));
    return;
  }
  replyOk(id, "{\"started\":true}");
}

static void cmdMagnet(long id, JsonDocument& doc) {
  if (motion.busy()) {
    replyErr(id, "E_BUSY", errorText("E_BUSY"));
    return;
  }
  const bool on = doc["on"] | false;
  motion.setMagnet(on);
  char buf[48];
  snprintf(buf, sizeof(buf), "{\"magnet\":%s}", on ? "true" : "false");
  replyOk(id, buf);
}

static void cmdHome(long id) {
  const char* why = "E_STATE";
  if (!motion.startHoming(&why)) {
    replyErr(id, why,
             !strcmp(why, "E_STATE")
                 ? "homing is disabled; park the head in the corner and send "
                   "set_origin"
                 : errorText(why));
    return;
  }
  replyOk(id, "{\"started\":true}");
}

static void cmdRelease(long id) {
  if (!motion.release()) {
    replyErr(id, "E_BUSY", errorText("E_BUSY"));
    return;
  }
  char state[512];
  stateJson(state, sizeof(state));
  replyOk(id, state);
}

static void cmdSetOrigin(long id) {
  if (motion.busy()) {
    replyErr(id, "E_BUSY", errorText("E_BUSY"));
    return;
  }
  motion.setOrigin();
  char state[512];
  stateJson(state, sizeof(state));
  replyOk(id, state);
}

static void cmdAbort(long id) {
  motion.requestAbort();
  replyOk(id, "{\"aborting\":true}");
}

static void cmdConfig(long id) {
  // Read-only: the numbers are compiled in from config.h so the board and the
  // laser-cut plate can never disagree at runtime. Report them instead.
  char buf[400];
  snprintf(buf, sizeof(buf),
           "{\"applied\":{},\"motion\":{\"steps_per_mm\":%.3f,"
           "\"carry_steps_per_s\":%.1f,\"travel_steps_per_s\":%.1f,"
           "\"max_step_rate\":%.1f,\"ramp_steps\":%ld,"
           "\"grab_settle_ms\":%d,\"release_settle_ms\":%d}}",
           STEPS_PER_MM, CARRY_STEPS_PER_S, TRAVEL_STEPS_PER_S, MAX_STEP_RATE,
           (long)RAMP_STEPS, GRAB_SETTLE_MS, RELEASE_SETTLE_MS);
  replyOk(id, buf);
}

// ----------------------------------------------------------------- dispatch

static void handleLine(const String& line) {
  JsonDocument doc;
  DeserializationError error = deserializeJson(doc, line);
  if (error) {
    replyErr(0, "E_PROTO", error.c_str());
    return;
  }
  if (!doc["id"].is<long>()) {
    replyErr(0, "E_PROTO", "missing numeric id");
    return;
  }
  const long id = doc["id"].as<long>();
  const char* cmd = doc["cmd"] | "";

  if (!strcmp(cmd, "hello")) cmdHello(id, doc);
  else if (!strcmp(cmd, "status")) cmdStatus(id);
  else if (!strcmp(cmd, "plan")) cmdPlan(id, doc);
  else if (!strcmp(cmd, "goto")) cmdGoto(id, doc);
  else if (!strcmp(cmd, "jog")) cmdJog(id, doc);
  else if (!strcmp(cmd, "magnet")) cmdMagnet(id, doc);
  else if (!strcmp(cmd, "home")) cmdHome(id);
  else if (!strcmp(cmd, "set_origin")) cmdSetOrigin(id);
  else if (!strcmp(cmd, "release")) cmdRelease(id);
  else if (!strcmp(cmd, "abort")) cmdAbort(id);
  else if (!strcmp(cmd, "config")) cmdConfig(id);
  else replyErr(id, "E_PROTO", "unknown command");
}

// --------------------------------------------------------------------- WiFi

static void startNetwork() {
  WiFi.setHostname(WIFI_HOSTNAME);

  if (strlen(WIFI_SSID) > 0) {
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    Serial.printf("connecting to \"%s\"", WIFI_SSID);
    const uint32_t started = millis();
    while (WiFi.status() != WL_CONNECTED &&
           millis() - started < WIFI_CONNECT_TIMEOUT_MS) {
      delay(300);
      Serial.print('.');
    }
    Serial.println();
  }

  if (WiFi.status() == WL_CONNECTED) {
    apMode = false;
    Serial.printf("joined %s as %s\n", WIFI_SSID,
                  WiFi.localIP().toString().c_str());
  } else {
    // No network, or the wrong credentials: put up an access point so the Pi
    // can still reach the board on a bench.
    apMode = true;
    WiFi.mode(WIFI_AP);
    WiFi.softAP(AP_FALLBACK_SSID, AP_FALLBACK_PASSWORD);
    Serial.printf("access point \"%s\" at %s\n", AP_FALLBACK_SSID,
                  WiFi.softAPIP().toString().c_str());
  }

  if (MDNS.begin(WIFI_HOSTNAME)) {
    MDNS.addService("chessboard", "tcp", TCP_PORT);
    Serial.printf("mDNS: %s.local:%d\n", WIFI_HOSTNAME, TCP_PORT);
  }

  server.begin();
  server.setNoDelay(true);
}

// --------------------------------------------------------------- the tasks

static void motionTask(void*) { motion.taskLoop(); }

static void networkTask(void*) {
  for (;;) {
    // Accept a client. A second connection replaces the first, so a Pi that
    // crashed and came back is not locked out by its own dead socket.
    if (server.hasClient()) {
      WiFiClient incoming = server.accept();
      if (client && client.connected()) {
        Serial.println("replacing the previous client");
        client.stop();
      }
      client = incoming;
      client.setNoDelay(true);
      inbox = "";
      Serial.printf("client %s connected\n",
                    client.remoteIP().toString().c_str());
      char state[512];
      stateJson(state, sizeof(state));
      char hello[640];
      snprintf(hello, sizeof(hello),
               "{\"ev\":\"hello\",\"fw\":\"" FW_NAME " " FW_VERSION
               "\",\"proto\":%d,\"state\":%s}",
               PROTOCOL_VERSION, state);
      sendLine(hello);
    }

    // Read whole lines from the client.
    while (client && client.connected() && client.available()) {
      const char c = (char)client.read();
      if (c == '\n') {
        if (inbox.length() > 0) handleLine(inbox);
        inbox = "";
      } else if (c != '\r') {
        if (inbox.length() < MAX_LINE) {
          inbox += c;
        } else {
          // Runaway line: drop it rather than running out of heap.
          inbox = "";
          replyErr(0, "E_PROTO", "line too long");
        }
      }
    }

    if (client && !client.connected()) {
      Serial.println("client disconnected");
      client.stop();
      // Losing the link mid-move is not a reason to keep carrying a piece
      // around with nobody watching.
      if (motion.busy()) {
        Serial.println("aborting the running plan: no client");
        motion.requestAbort();
      }
    }

    // Forward whatever the motion task has to say.
    EventLine line;
    while (xQueueReceive(motion.events(), &line, 0) == pdTRUE) {
      sendLine(line.json);
    }

    if (millis() - lastHeartbeat > STATE_HEARTBEAT_MS) {
      lastHeartbeat = millis();
      if (client && client.connected()) {
        char state[512];
        stateJson(state, sizeof(state));
        char buf[560];
        // stateJson writes {"x":...}; skip its opening brace and splice the
        // rest into a state event.
        snprintf(buf, sizeof(buf), "{\"ev\":\"state\",%s", state + 1);
        sendLine(buf);
      }
    }

    vTaskDelay(pdMS_TO_TICKS(5));
  }
}

// -------------------------------------------------------------------- setup

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println();
  Serial.println("=== " FW_NAME " " FW_VERSION " ===");
  Serial.printf("steps/mm %.2f  carry %.1f mm/s  travel %.1f mm/s (%.0fx)\n",
                STEPS_PER_MM, CARRY_MM_PER_S, TRAVEL_MM_PER_S,
                TRAVEL_MULTIPLIER);
  Serial.printf("square %.1f mm, a1 centre (%.1f, %.1f), envelope "
                "x %.0f..%.0f y %.0f..%.0f\n",
                SQUARE_MM, A1_CENTER_X_MM, A1_CENTER_Y_MM, X_MIN_MM, X_MAX_MM,
                Y_MIN_MM, Y_MAX_MM);
  Serial.printf("homing %s\n", ENABLE_HOMING ? "enabled"
                                             : "DISABLED (use set_origin)");

  motion.begin();
  startNetwork();

  // Motion gets core 1 to itself; WiFi and this file live on core 0.
  xTaskCreatePinnedToCore(motionTask, "motion", 6144, nullptr, 5, nullptr, 1);
  xTaskCreatePinnedToCore(networkTask, "network", 8192, nullptr, 3, nullptr, 0);

  Serial.println("ready");
}

void loop() {
  // Everything happens in the two tasks above.
  vTaskDelay(pdMS_TO_TICKS(1000));
}
