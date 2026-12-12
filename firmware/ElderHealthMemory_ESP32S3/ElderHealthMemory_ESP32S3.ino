// Elder Health Memory - ESP32-S3 firmware (Arduino Core 3.x)

#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <NetworkClientSecure.h>
#include <Preferences.h>
#include <LittleFS.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <ArduinoJson.h>
#include <ESP_I2S.h>
#include <time.h>
#include <sys/time.h>
#include <mbedtls/sha256.h>

#include "config.h"

// Globals & State

Preferences prefs;
Adafruit_SSD1306 display(OLED_WIDTH, OLED_HEIGHT, &Wire, -1, 100000UL, 100000UL);
I2SClass i2s;

bool oledReady = false;
bool ds3231Present = false;
bool i2sReady = false;
bool fsReady = false;

String wifiSsid;
String wifiPass;
String serverUrl;
String deviceUid;
String deviceId;
String deviceToken;

// Pairing RAM-only state
String claimSecret;
String pairingCode;
unsigned long lastClaimPollMs = 0;
unsigned long pairingBackoffUntilMs = 0;

// Clock state
bool timeValid = false;
String timeSource = "rtc";  // "ntp" or "rtc"
unsigned long lastClockSyncMs = 0;

// Config & sync state
int configVersion = 0;
String lastConfigJson;
String patientFirstName = "";
String patientTimezone = "UTC";
int snoozeMinutes = 10;
int maxSnoozes = 2;
int repeatEveryMin = 5;
int maxRepeats = 3;

unsigned long lastSyncMs = 0;
unsigned long lastHeartbeatMs = 0;
unsigned long lastWifiCheckMs = 0;
bool wasWifiConnected = false;
bool needsImmediateSync = false;

// Reminder runtime state
String activeRingingKey = "";
String activeVoiceRid = "";
String activeRingL1 = "", activeRingL2 = "", activeRingL3 = "";
unsigned long lastReminderTickMs = 0;
unsigned long lastRingBurstMs = 0;
volatile bool stopAudioFlag = false;
bool pendingConfirmTone = false;
bool pendingSnoozeTone = false;

// Button state
struct BtnState {
  int pin;
  bool lastRaw = true;
  bool stable = true;
  unsigned long lastDebounceMs = 0;
  unsigned long pressedAtMs = 0;
  bool holdHandled = false;
};
BtnState btnOk{ PIN_BTN_OK };
BtnState btnLater{ PIN_BTN_LATER };
unsigned long bothHeldSinceMs = 0;

// Temporary OLED overlay message
String overlayLine1, overlayLine2, overlayLine3, overlayLine4;
unsigned long overlayUntilMs = 0;

// Forward declarations
void showOled(const String& l1, const String& l2 = "", const String& l3 = "", const String& l4 = "");
void setOverlay(const String& l1, const String& l2 = "", const String& l3 = "", const String& l4 = "", unsigned long ms = 4000);
void syncAll();
void playTone(float freqHz, int durationMs, float amplitude = 0.25f);
void playChime();
void playConfirmTone();
void playSnoozeTone();
void playReminderAudio(const String& schedVoiceId);
void checkButtons();

// Time & Timezone Helpers

// Howard Hinnant civil-from-days / days-from-civil (UTC epoch seconds without timegm)
int64_t daysFromCivil(int y, unsigned m, unsigned d) {
  y -= m <= 2;
  const int era = (y >= 0 ? y : y - 399) / 400;
  const unsigned yoe = static_cast<unsigned>(y - era * 400);
  const unsigned doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
  const unsigned doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
  return static_cast<int64_t>(era) * 146097LL + static_cast<int64_t>(doe) - 719468LL;
}

time_t utcComponentsToEpoch(int year, int month, int day, int hour, int minute, int second) {
  int64_t days = daysFromCivil(year, static_cast<unsigned>(month), static_cast<unsigned>(day));
  return static_cast<time_t>(days * 86400LL + hour * 3600LL + minute * 60LL + second);
}

bool parseIsoUtc(const String& iso, time_t& outEpoch) {
  // Parses "YYYY-MM-DDTHH:MM:SS..." (treats Z or +00:00 as UTC; adjusts numeric offset if present)
  if (iso.length() < 19) return false;
  int y = iso.substring(0, 4).toInt();
  int m = iso.substring(5, 7).toInt();
  int d = iso.substring(8, 10).toInt();
  int hh = iso.substring(11, 13).toInt();
  int mm = iso.substring(14, 16).toInt();
  int ss = iso.substring(17, 19).toInt();
  if (y < 2020 || m < 1 || m > 12 || d < 1 || d > 31) return false;
  time_t t = utcComponentsToEpoch(y, m, d, hh, mm, ss);
  // Check trailing offset like +05:30 or -04:00
  int tzPos = 19;
  while (tzPos < (int)iso.length() && iso[tzPos] != 'Z' && iso[tzPos] != '+' && iso[tzPos] != '-') {
    tzPos++;
  }
  if (tzPos < (int)iso.length() && (iso[tzPos] == '+' || iso[tzPos] == '-')) {
    int sign = (iso[tzPos] == '+') ? 1 : -1;
    int offH = iso.substring(tzPos + 1, tzPos + 3).toInt();
    int offM = (tzPos + 6 <= (int)iso.length()) ? iso.substring(tzPos + 4, tzPos + 6).toInt() : 0;
    t -= sign * (offH * 3600 + offM * 60);
  }
  outEpoch = t;
  return true;
}

String formatIsoUtc(time_t t) {
  struct tm tmUtc;
  gmtime_r(&t, &tmUtc);
  char buf[32];
  snprintf(buf, sizeof(buf), "%04d-%02d-%02dT%02d:%02d:%02d+00:00",
           tmUtc.tm_year + 1900, tmUtc.tm_mon + 1, tmUtc.tm_mday,
           tmUtc.tm_hour, tmUtc.tm_min, tmUtc.tm_sec);
  return String(buf);
}

const char* ianaToPosixTz(const String& iana) {
  if (iana == "Asia/Kolkata" || iana == "Asia/Calcutta") return "IST-5:30";
  if (iana == "UTC" || iana == "Etc/UTC") return "UTC0";
  if (iana == "Europe/London") return "GMT0BST,M3.5.0/1,M10.5.0";
  if (iana == "Europe/Berlin" || iana == "Europe/Paris") return "CET-1CEST,M3.5.0,M10.5.0/3";
  if (iana == "America/New_York") return "EST5EDT,M3.2.0,M11.1.0";
  if (iana == "America/Chicago") return "CST6CDT,M3.2.0,M11.1.0";
  if (iana == "America/Denver") return "MST7MDT,M3.2.0,M11.1.0";
  if (iana == "America/Los_Angeles") return "PST8PDT,M3.2.0,M11.1.0";
  if (iana == "Asia/Dubai") return "GST-4";
  if (iana == "Asia/Singapore") return "SGT-8";
  if (iana == "Asia/Tokyo") return "JST-9";
  if (iana == "Australia/Sydney") return "AEST-10AEDT,M10.1.0,M4.1.0/3";
  return "UTC0";
}

void applyTimezone(const String& iana) {
  patientTimezone = iana.length() ? iana : "UTC";
  setenv("TZ", ianaToPosixTz(patientTimezone), 1);
  tzset();
}

void setSystemEpoch(time_t epoch, const String& src) {
  struct timeval tv;
  tv.tv_sec = epoch;
  tv.tv_usec = 0;
  settimeofday(&tv, nullptr);
  timeValid = (epoch > 1700000000);
  timeSource = src;
}

// Optional DS3231 I2C RTC (auto-detected at 0x68)

uint8_t bcd2dec(uint8_t b) {
  return (b / 16 * 10) + (b % 16);
}
uint8_t dec2bcd(uint8_t d) {
  return ((d / 10) * 16) + (d % 10);
}

bool probeDs3231() {
  Wire.beginTransmission(DS3231_I2C_ADDR);
  return Wire.endTransmission() == 0;
}

bool readDs3231Utc(time_t& outEpoch) {
  if (!ds3231Present) return false;
  // Check OSF (Oscillator Stop Flag, reg 0x0F bit 7)
  Wire.beginTransmission(DS3231_I2C_ADDR);
  Wire.write(0x0F);
  if (Wire.endTransmission() != 0) return false;
  if (Wire.requestFrom(DS3231_I2C_ADDR, 1) != 1) return false;
  uint8_t status = Wire.read();
  if (status & 0x80) return false;  // RTC lost power

  Wire.beginTransmission(DS3231_I2C_ADDR);
  Wire.write(0x00);
  if (Wire.endTransmission() != 0) return false;
  if (Wire.requestFrom(DS3231_I2C_ADDR, 7) != 7) return false;

  uint8_t ss = bcd2dec(Wire.read() & 0x7F);
  uint8_t mm = bcd2dec(Wire.read() & 0x7F);
  uint8_t hh = bcd2dec(Wire.read() & 0x3F);
  Wire.read();  // weekday
  uint8_t dd = bcd2dec(Wire.read() & 0x3F);
  uint8_t mo = bcd2dec(Wire.read() & 0x1F);
  int yr = 2000 + bcd2dec(Wire.read());

  outEpoch = utcComponentsToEpoch(yr, mo, dd, hh, mm, ss);
  return outEpoch > 1700000000;
}

void writeDs3231Utc(time_t epoch) {
  if (!ds3231Present) return;
  struct tm t;
  gmtime_r(&epoch, &t);
  Wire.beginTransmission(DS3231_I2C_ADDR);
  Wire.write(0x00);
  Wire.write(dec2bcd(t.tm_sec));
  Wire.write(dec2bcd(t.tm_min));
  Wire.write(dec2bcd(t.tm_hour));
  Wire.write(dec2bcd(t.tm_wday + 1));
  Wire.write(dec2bcd(t.tm_mday));
  Wire.write(dec2bcd(t.tm_mon + 1));
  Wire.write(dec2bcd((t.tm_year + 1900) - 2000));
  Wire.endTransmission();

  // Clear OSF bit in 0x0F
  Wire.beginTransmission(DS3231_I2C_ADDR);
  Wire.write(0x0F);
  Wire.endTransmission();
  if (Wire.requestFrom(DS3231_I2C_ADDR, 1) == 1) {
    uint8_t st = Wire.read() & ~0x80;
    Wire.beginTransmission(DS3231_I2C_ADDR);
    Wire.write(0x0F);
    Wire.write(st);
    Wire.endTransmission();
  }
}

void syncClockFromNtp() {
  if (WiFi.status() != WL_CONNECTED) return;
  configTime(0, 0, "pool.ntp.org", "time.google.com", "time.nist.gov");
  applyTimezone(patientTimezone);
  time_t now = time(nullptr);
  unsigned long start = millis();
  while (now < 1700000000 && millis() - start < 4000) {
    delay(100);
    now = time(nullptr);
  }
  if (now >= 1700000000) {
    timeValid = true;
    timeSource = "ntp";
    lastClockSyncMs = millis();
    writeDs3231Utc(now);
    Serial.printf("[TIME] SNTP synced: %s\n", formatIsoUtc(now).c_str());
  }
}

// Display & LED

void showOled(const String& l1, const String& l2, const String& l3, const String& l4) {
  if (!oledReady) return;
  static String prevFrame = "";
  static unsigned long lastOledRefreshMs = 0;
  static bool oledNeedsReinit = false;
  String frame = l1.substring(0, 21) + "\n" + l2.substring(0, 21) + "\n" + l3.substring(0, 21) + "\n" + l4.substring(0, 21);
  if (frame == prevFrame && millis() - lastOledRefreshMs < 5000UL) return;

  Wire.beginTransmission(OLED_I2C_ADDR);
  if (Wire.endTransmission() != 0) {
    oledNeedsReinit = true;
    prevFrame = "";
    return;
  }
  if (oledNeedsReinit) {
    display.begin(SSD1306_SWITCHCAPVCC, OLED_I2C_ADDR, true, false);
    oledNeedsReinit = false;
  }
  display.ssd1306_command(SSD1306_DISPLAYON);
  prevFrame = frame;
  lastOledRefreshMs = millis();
  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);
  display.setCursor(0, 0);
  display.println(l1.substring(0, 21));
  display.setCursor(0, 16);
  display.println(l2.substring(0, 21));
  display.setCursor(0, 32);
  display.println(l3.substring(0, 21));
  display.setCursor(0, 48);
  display.println(l4.substring(0, 21));
  display.display();
}

void setOverlay(const String& l1, const String& l2, const String& l3, const String& l4, unsigned long ms) {
  overlayLine1 = l1;
  overlayLine2 = l2;
  overlayLine3 = l3;
  overlayLine4 = l4;
  overlayUntilMs = millis() + ms;
  showOled(l1, l2, l3, l4);
}

void setLedRaw(bool on) {
  if (PIN_STATUS_LED < 0) return;
  digitalWrite(PIN_STATUS_LED, (on == LED_ACTIVE_HIGH) ? HIGH : LOW);
}

void updateStatusLed() {
  unsigned long ms = millis();
  if (activeRingingKey.length() > 0) {
    // Fast blink when ringing
    setLedRaw((ms / 200) % 2 == 0);
  } else if (pairingCode.length() > 0) {
    // Slow blink when waiting to pair
    setLedRaw((ms / 800) % 2 == 0);
  } else if (!timeValid) {
    // Steady on for clock error
    setLedRaw(true);
  } else if (WiFi.status() != WL_CONNECTED) {
    // Double blink when offline
    unsigned long phase = ms % 2000;
    setLedRaw((phase < 150) || (phase >= 300 && phase < 450));
  } else {
    // Steady on when idle & connected
    setLedRaw(true);
  }
}

// I2S Audio Output

void initAudio() {
  if (!ENABLE_I2S_AUDIO || PIN_I2S_BCLK < 0 || PIN_I2S_LRC < 0 || PIN_I2S_DIN < 0) return;
  i2s.setPins(PIN_I2S_BCLK, PIN_I2S_LRC, PIN_I2S_DIN);
  // Use STEREO (L=R) so MAX98357A outputs audio regardless of SD channel selection
  if (i2s.begin(I2S_MODE_STD, 16000, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO)) {
    i2sReady = true;
    Serial.println("[AUDIO] I2S initialized (16kHz 16-bit stereo L=R)");
  } else {
    Serial.println("[AUDIO] Failed to initialize I2S");
  }
}

void playTone(float freqHz, int durationMs, float amplitude) {
  if (!i2sReady) return;
  const int sampleRate = 16000;
  const int totalSamples = (sampleRate * durationMs) / 1000;
  int16_t buf[256];
  int idx = 0;
  for (int i = 0; i < totalSamples; i++) {
    if (stopAudioFlag) break;
    float env = 1.0f;
    if (i < 160) env = (float)i / 160.0f;
    if (totalSamples - i < 160) env = (float)(totalSamples - i) / 160.0f;
    float s = sinf(2.0f * PI * freqHz * (float)i / (float)sampleRate) * amplitude * env;
    int16_t sample = static_cast<int16_t>(s * 32767.0f);
    buf[idx++] = sample;  // Left
    buf[idx++] = sample;  // Right
    if (idx == 256) {
      i2s.write(reinterpret_cast<const uint8_t*>(buf), sizeof(buf));
      idx = 0;
      checkButtons();
      updateStatusLed();
      handleSerialCli();
    }
  }
  if (idx > 0 && !stopAudioFlag) {
    i2s.write(reinterpret_cast<const uint8_t*>(buf), idx * sizeof(int16_t));
  }
}

void playChime() {
  stopAudioFlag = false;
  playTone(880.00f, 160, 1.0f);     // A5 (loud full-scale)
  playTone(1174.66f, 200, 1.0f);    // D6
}

void playConfirmTone() {
  stopAudioFlag = false;
  playTone(659.25f, 100, 0.90f);
  playTone(880.00f, 160, 0.90f);
}

void playSnoozeTone() {
  stopAudioFlag = false;
  playTone(784.00f, 120, 0.90f);
  playTone(587.33f, 180, 0.90f);
}

bool playWavFile(const String& path) {
  if (!i2sReady || !fsReady || !LittleFS.exists(path)) return false;
  File f = LittleFS.open(path, FILE_READ);
  if (!f || f.size() < 44) {
    if (f) f.close();
    return false;
  }
  uint8_t hdr[12];
  if (f.read(hdr, 12) != 12 || memcmp(hdr, "RIFF", 4) != 0 || memcmp(hdr + 8, "WAVE", 4) != 0) {
    f.close();
    return false;
  }
  // Find "data" chunk
  uint32_t dataSize = 0;
  bool foundData = false;
  while (f.available() >= 8) {
    uint8_t ch[8];
    if (f.read(ch, 8) != 8) break;
    uint32_t sz = (uint32_t)ch[4] | ((uint32_t)ch[5] << 8) | ((uint32_t)ch[6] << 16) | ((uint32_t)ch[7] << 24);
    if (memcmp(ch, "data", 4) == 0) {
      dataSize = sz;
      foundData = true;
      break;
    }
    f.seek(f.position() + sz);
  }
  if (!foundData || dataSize == 0) {
    f.close();
    return false;
  }

  Serial.printf("[AUDIO] Playing WAV %s (%u bytes)\n", path.c_str(), (unsigned)dataSize);
  int16_t monoBuf[256];
  int16_t stereoBuf[512];
  uint32_t remaining = dataSize;
  stopAudioFlag = false;
  while (remaining > 0 && f.available() && !stopAudioFlag) {
    size_t toRead = remaining < sizeof(monoBuf) ? remaining : sizeof(monoBuf);
    int n = f.read(reinterpret_cast<uint8_t*>(monoBuf), toRead);
    if (n <= 0) break;
    int samples = n / 2;
    for (int i = 0; i < samples; i++) {
      stereoBuf[i * 2] = monoBuf[i];
      stereoBuf[i * 2 + 1] = monoBuf[i];
    }
    i2s.write(reinterpret_cast<const uint8_t*>(stereoBuf), samples * 4);
    remaining -= n;
    checkButtons();
    updateStatusLed();
    handleSerialCli();
    yield();
  }
  f.close();
  return true;
}

// LittleFS Storage

String readFileText(const String& path) {
  if (!fsReady || !LittleFS.exists(path)) return "";
  File f = LittleFS.open(path, FILE_READ);
  if (!f) return "";
  String s = f.readString();
  f.close();
  return s;
}

bool writeFileAtomic(const String& path, const String& content) {
  if (!fsReady) return false;
  String tmp = path + ".tmp";
  File f = LittleFS.open(tmp, FILE_WRITE);
  if (!f) return false;
  size_t written = f.print(content);
  f.close();
  if (written != content.length()) {
    LittleFS.remove(tmp);
    return false;
  }
  if (LittleFS.exists(path)) LittleFS.remove(path);
  return LittleFS.rename(tmp, path);
}

String sha256HexFile(const String& path) {
  File f = LittleFS.open(path, FILE_READ);
  if (!f) return "";
  mbedtls_sha256_context ctx;
  mbedtls_sha256_init(&ctx);
  mbedtls_sha256_starts(&ctx, 0);
  uint8_t buf[1024];
  while (f.available()) {
    int n = f.read(buf, sizeof(buf));
    if (n > 0) mbedtls_sha256_update(&ctx, buf, n);
  }
  f.close();
  uint8_t digest[32];
  mbedtls_sha256_finish(&ctx, digest);
  mbedtls_sha256_free(&ctx);
  char hex[65];
  for (int i = 0; i < 32; i++) sprintf(hex + i * 2, "%02x", digest[i]);
  hex[64] = '\0';
  return String(hex);
}

int countQueueEvents() {
  if (!fsReady || !LittleFS.exists("/queue.jsonl")) return 0;
  File f = LittleFS.open("/queue.jsonl", FILE_READ);
  if (!f) return 0;
  int count = 0;
  while (f.available()) {
    String line = f.readStringUntil('\n');
    line.trim();
    if (line.length() > 2) count++;
  }
  f.close();
  return count;
}

String makeEventId() {
  String suffix = deviceUid.length() >= 6 ? deviceUid.substring(deviceUid.length() - 6) : deviceUid;
  suffix.replace(".", "-");
  suffix.replace(":", "-");
  uint32_t r1 = esp_random();
  uint32_t r2 = esp_random();
  char buf[40];
  snprintf(buf, sizeof(buf), "%s-%08lx%08lx", suffix.c_str(), (unsigned long)r1, (unsigned long)r2);
  return String(buf);
}

bool enqueueEvent(const String& doseKey, const String& type) {
  if (doseKey.startsWith("TEST|")) return true;
  if (!timeValid || !fsReady) return false;
  if (type != "triggered" && type != "acknowledged" && type != "snoozed" && type != "no_response") {
    return false;  // Never send taken or skipped from hardware
  }

  // Enforce bounded queue by dropping oldest "triggered" first if full
  std::vector<String> lines;
  if (LittleFS.exists("/queue.jsonl")) {
    File rf = LittleFS.open("/queue.jsonl", FILE_READ);
    while (rf && rf.available()) {
      String l = rf.readStringUntil('\n');
      l.trim();
      if (l.length() > 2) lines.push_back(l);
    }
    if (rf) rf.close();
  }

  if ((int)lines.size() >= MAX_QUEUE_EVENTS) {
    int dropIdx = -1;
    for (int i = 0; i < (int)lines.size(); i++) {
      if (lines[i].indexOf("\"triggered\"") >= 0) {
        dropIdx = i;
        break;
      }
    }
    if (dropIdx < 0) dropIdx = 0;
    Serial.printf("[QUEUE] Full (%d), dropping oldest event\n", (int)lines.size());
    lines.erase(lines.begin() + dropIdx);
  }

  JsonDocument doc;
  doc["event_id"] = makeEventId();
  doc["dose_key"] = doseKey;
  doc["type"] = type;
  doc["occurred_at"] = formatIsoUtc(time(nullptr));
  doc["config_version"] = configVersion;
  doc["time_source"] = timeSource;

  String line;
  serializeJson(doc, line);
  lines.push_back(line);

  String out;
  for (const auto& l : lines) out += l + "\n";
  bool ok = writeFileAtomic("/queue.jsonl", out);
  Serial.printf("[QUEUE] Enqueued %s for %s (q=%d)\n", type.c_str(), doseKey.c_str(), (int)lines.size());
  return ok;
}

void parseLoadedConfig(const String& json) {
  JsonDocument doc;
  if (deserializeJson(doc, json) != DeserializationError::Ok) return;
  configVersion = doc["config_version"] | 0;
  patientFirstName = doc["patient_first_name"] | "";
  applyTimezone(doc["timezone"] | "UTC");
  JsonObject rem = doc["reminder"];
  if (!rem.isNull()) {
    snoozeMinutes = rem["snooze_minutes"] | 10;
    maxSnoozes = rem["max_snoozes"] | 2;
    repeatEveryMin = rem["repeat_every_min"] | 5;
    maxRepeats = rem["max_repeats"] | 3;
  }
  lastConfigJson = json;
}

void loadFiredDoc(JsonDocument& doc) {
  doc.clear();
  String s = readFileText("/fired.json");
  if (s.length() > 1) deserializeJson(doc, s);
  if (!doc.is<JsonObject>()) doc.to<JsonObject>();
}

void saveFiredDoc(const JsonDocument& doc) {
  String s;
  serializeJson(doc, s);
  writeFileAtomic("/fired.json", s);
}

void loadAnsweredDoc(JsonDocument& doc) {
  doc.clear();
  String s = readFileText("/answered.json");
  if (s.length() > 1) deserializeJson(doc, s);
  if (!doc.is<JsonObject>()) doc.to<JsonObject>();
}

// HTTP Client Helper

int apiRequest(const String& method, const String& path, const String& body,
               String& outResp, const String& extraHeaderName = "",
               const String& extraHeaderVal = "", String* outEtag = nullptr) {
  if (WiFi.status() != WL_CONNECTED) return -100;
  String fullUrl = serverUrl + path;
  HTTPClient http;
  NetworkClientSecure secClient;
  bool began = false;
  if (fullUrl.startsWith("https://") && TLS_INSECURE_FOR_DEV) {
    secClient.setInsecure();
    began = http.begin(secClient, fullUrl);
  } else {
    began = http.begin(fullUrl);
  }
  if (!began) return -101;

  http.setReuse(false);
  http.setTimeout(8000);
  http.addHeader("Connection", "close");
  http.addHeader("Accept", "application/json");
  if (deviceToken.length() > 0 && path != "/api/device/v1/register" && path != "/api/device/v1/claim") {
    http.addHeader("Authorization", "Bearer " + deviceToken);
  }
  if (extraHeaderName.length() > 0) {
    http.addHeader(extraHeaderName, extraHeaderVal);
  }
  const char* collect[] = { "ETag", "X-Content-SHA256" };
  http.collectHeaders(collect, 2);

  int code = -1;
  if (method == "GET") {
    code = http.GET();
  } else if (method == "POST") {
    http.addHeader("Content-Type", "application/json");
    code = http.POST(body);
  }
  if (code > 0) {
    outResp = http.getString();
    if (outEtag && http.hasHeader("ETag")) {
      *outEtag = http.header("ETag");
    }
  }
  http.end();
  return code;
}

void handleRevocationIfNeeded(int httpCode, const String& resp) {
  if (httpCode != 401) return;
  if (resp.indexOf("invalid_device_token") >= 0) {
    Serial.println("[AUTH] Device token revoked/invalid. Clearing token and re-pairing.");
    deviceToken = "";
    deviceId = "";
    prefs.remove("device_token");
    prefs.remove("device_id");
    claimSecret = "";
    pairingCode = "";
    setOverlay("NOT PAIRED", "Device was revoked", "Re-registering...", "", 5000);
  }
}

// Pairing Sequence

void doRegister() {
  if (WiFi.status() != WL_CONNECTED || millis() < pairingBackoffUntilMs) return;
  JsonDocument req;
  req["device_uid"] = deviceUid;
  req["firmware_version"] = FIRMWARE_VERSION;
  String body, resp;
  serializeJson(req, body);
  int code = apiRequest("POST", "/api/device/v1/register", body, resp);
  if (code == 201) {
    JsonDocument doc;
    if (deserializeJson(doc, resp) == DeserializationError::Ok) {
      pairingCode = doc["pairing_code"] | "";
      claimSecret = doc["claim_secret"] | "";
      lastClaimPollMs = millis();
      Serial.println("============================================");
      Serial.printf("  PAIRING CODE: %s\n", pairingCode.c_str());
      Serial.printf("  DEVICE UID:   %s\n", deviceUid.c_str());
      Serial.println("  Enter this 6-digit code in the web app -> Devices");
      Serial.println("============================================");
      String formatted = pairingCode.length() == 6
                           ? (pairingCode.substring(0, 3) + " " + pairingCode.substring(3))
                           : pairingCode;
      showOled("PAIRING CODE", "    " + formatted, "Enter in Care App", deviceUid.substring(0, 20));
    }
  } else if (code == 409 && resp.indexOf("device_already_paired") >= 0) {
    Serial.println("[PAIR] Server says device_already_paired. Revoke in web app first.");
    showOled("ALREADY PAIRED", "Revoke in web app", "then wait or reset", deviceUid.substring(0, 20));
    pairingBackoffUntilMs = millis() + 30000UL;
  } else if (code == 429) {
    Serial.println("[PAIR] Rate limited (429), waiting 60s...");
    pairingBackoffUntilMs = millis() + 60000UL;
  } else {
    Serial.printf("[PAIR] Register failed (%d): %s\n", code, resp.c_str());
    pairingBackoffUntilMs = millis() + 15000UL;
  }
}

void doClaimPoll() {
  if (WiFi.status() != WL_CONNECTED || claimSecret.length() == 0) return;
  if (millis() - lastClaimPollMs < CLAIM_POLL_MS) return;
  lastClaimPollMs = millis();

  JsonDocument req;
  req["device_uid"] = deviceUid;
  req["claim_secret"] = claimSecret;
  String body, resp;
  serializeJson(req, body);
  int code = apiRequest("POST", "/api/device/v1/claim", body, resp);
  if (code == 200) {
    JsonDocument doc;
    if (deserializeJson(doc, resp) == DeserializationError::Ok) {
      deviceToken = doc["device_token"] | "";
      deviceId = doc["device_id"] | "";
      patientFirstName = doc["patient_first_name"] | "";
      prefs.putString("device_token", deviceToken);
      prefs.putString("device_id", deviceId);
      claimSecret = "";
      pairingCode = "";
      Serial.printf("[PAIR] Paired! Device ID=%s Patient=%s\n", deviceId.c_str(), patientFirstName.c_str());
      playConfirmTone();
      setOverlay("PAIRED!", "Hello " + patientFirstName, "Syncing schedules...", "", 3000);
      needsImmediateSync = true;
    }
  } else if (code == 202) {
    Serial.println("[PAIR] Waiting for caretaker to enter pairing code...");
  } else if (code == 410 || code == 401) {
    Serial.printf("[PAIR] Claim returned %d (%s), re-registering...\n", code, resp.c_str());
    claimSecret = "";
    pairingCode = "";
  }
}

// Sync Steps

void uploadQueue() {
  if (!fsReady || !LittleFS.exists("/queue.jsonl")) return;
  File rf = LittleFS.open("/queue.jsonl", FILE_READ);
  if (!rf) return;
  std::vector<String> lines;
  while (rf.available()) {
    String l = rf.readStringUntil('\n');
    l.trim();
    if (l.length() > 2) lines.push_back(l);
  }
  rf.close();
  if (lines.empty()) return;

  while (!lines.empty() && WiFi.status() == WL_CONNECTED) {
    int batchCount = min((int)lines.size(), 50);
    JsonDocument batchDoc;
    JsonArray arr = batchDoc["events"].to<JsonArray>();
    std::vector<String> batchIds;
    for (int i = 0; i < batchCount; i++) {
      JsonDocument evDoc;
      if (deserializeJson(evDoc, lines[i]) == DeserializationError::Ok) {
        arr.add(evDoc.as<JsonObject>());
        batchIds.push_back(evDoc["event_id"] | "");
      }
    }
    String body, resp;
    serializeJson(batchDoc, body);
    int code = apiRequest("POST", "/api/device/v1/events", body, resp);
    if (code == 401) {
      handleRevocationIfNeeded(code, resp);
      return;
    }
    if (code != 200) {
      Serial.printf("[SYNC] Event upload failed (%d): %s\n", code, resp.c_str());
      return;
    }

    JsonDocument resDoc;
    if (deserializeJson(resDoc, resp) != DeserializationError::Ok) return;
    std::vector<String> doneIds;
    for (JsonVariant v : resDoc["accepted"].as<JsonArray>()) doneIds.push_back(v.as<String>());
    for (JsonVariant v : resDoc["duplicates"].as<JsonArray>()) doneIds.push_back(v.as<String>());
    for (JsonVariant v : resDoc["rejected"].as<JsonArray>()) {
      String eid = v["event_id"] | "";
      String rsn = v["reason"] | "";
      Serial.printf("[SYNC] Event rejected %s: %s\n", eid.c_str(), rsn.c_str());
      doneIds.push_back(eid);
    }

    std::vector<String> remaining;
    for (const auto& l : lines) {
      JsonDocument evDoc;
      deserializeJson(evDoc, l);
      String eid = evDoc["event_id"] | "";
      bool removeIt = false;
      for (const auto& d : doneIds) {
        if (d == eid) {
          removeIt = true;
          break;
        }
      }
      if (!removeIt) remaining.push_back(l);
    }
    lines.swap(remaining);
    String out;
    for (const auto& l : lines) out += l + "\n";
    writeFileAtomic("/queue.jsonl", out);
    if (doneIds.empty()) break;
  }
}

void syncConfig() {
  String resp;
  String hdrName = (configVersion > 0) ? "If-None-Match" : "";
  String hdrVal = (configVersion > 0) ? ("\"" + String(configVersion) + "\"") : "";
  int code = apiRequest("GET", "/api/device/v1/config", "", resp, hdrName, hdrVal);
  if (code == 401) {
    handleRevocationIfNeeded(code, resp);
    return;
  }
  if (code == 304) return;
  if (code == 200 && resp.length() > 2) {
    JsonDocument doc;
    if (deserializeJson(doc, resp) == DeserializationError::Ok) {
      if (!timeValid && doc["server_time"].is<const char*>()) {
        time_t srv = 0;
        if (parseIsoUtc(doc["server_time"].as<String>(), srv)) {
          setSystemEpoch(srv, "ntp");
          writeDs3231Utc(srv);
        }
      }
      writeFileAtomic("/config.json", resp);
      parseLoadedConfig(resp);
      Serial.printf("[SYNC] Config updated to v%d (patient=%s, tz=%s, schedules=%d)\n",
                    configVersion, patientFirstName.c_str(), patientTimezone.c_str(),
                    (int)doc["schedules"].as<JsonArray>().size());
    }
  }
}

void syncUpcomingAnswered() {
  String resp;
  int code = apiRequest("GET", "/api/device/v1/doses/upcoming?hours=48", "", resp);
  if (code == 401) {
    handleRevocationIfNeeded(code, resp);
    return;
  }
  if (code != 200) return;

  JsonDocument arrDoc;
  if (deserializeJson(arrDoc, resp) != DeserializationError::Ok) return;
  JsonDocument ansDoc;
  JsonObject ansObj = ansDoc.to<JsonObject>();
  for (JsonObject d : arrDoc.as<JsonArray>()) {
    String st = d["status"] | "scheduled";
    String dk = d["dose_key"] | "";
    if (dk.length() && st != "scheduled" && st != "triggered" && st != "snoozed") {
      ansObj[dk] = st;
    }
  }
  String out;
  serializeJson(ansDoc, out);
  writeFileAtomic("/answered.json", out);
}

void syncAudioClips() {
  if (!fsReady || lastConfigJson.length() == 0) return;
  if (!LittleFS.exists("/voice")) LittleFS.mkdir("/voice");

  JsonDocument cfgDoc;
  if (deserializeJson(cfgDoc, lastConfigJson) != DeserializationError::Ok) return;
  JsonArray manifest = cfgDoc["audio_manifest"].as<JsonArray>();

  // Delete cached clips not in manifest
  File dir = LittleFS.open("/voice");
  if (dir && dir.isDirectory()) {
    File f = dir.openNextFile();
    while (f) {
      String name = String(f.name());
      int slash = name.lastIndexOf('/');
      String base = (slash >= 0) ? name.substring(slash + 1) : name;
      f.close();
      if (base.endsWith(".wav")) {
        String rid = base.substring(0, base.length() - 4);
        bool keep = false;
        for (JsonObject m : manifest) {
          if (String(m["recording_id"] | "") == rid) {
            keep = true;
            break;
          }
        }
        if (!keep) {
          LittleFS.remove("/voice/" + base);
          Serial.printf("[AUDIO] Removed obsolete clip %s\n", rid.c_str());
        }
      }
      f = dir.openNextFile();
    }
    dir.close();
  }

  // Download missing or changed clips
  for (JsonObject m : manifest) {
    String rid = m["recording_id"] | "";
    String expectedSha = m["sha256"] | "";
    size_t expectedSize = m["size_bytes"] | 0;
    String path = m["path"] | "";
    if (rid.length() == 0 || path.length() == 0 || expectedSize > MAX_AUDIO_CLIP_BYTES) continue;

    String wavPath = "/voice/" + rid + ".wav";
    if (LittleFS.exists(wavPath)) {
      File ef = LittleFS.open(wavPath, FILE_READ);
      size_t curSize = ef ? ef.size() : 0;
      if (ef) ef.close();
      if (curSize == expectedSize && sha256HexFile(wavPath) == expectedSha) continue;
    }

    size_t freeBytes = LittleFS.totalBytes() - LittleFS.usedBytes();
    if (freeBytes < expectedSize + 16384) {
      Serial.printf("[AUDIO] Not enough LittleFS space for %s (%u free, %u needed)\n",
                    rid.c_str(), (unsigned)freeBytes, (unsigned)expectedSize);
      continue;
    }

    String fullUrl = serverUrl + path;
    HTTPClient http;
    NetworkClientSecure secClient;
    bool began = (fullUrl.startsWith("https://") && TLS_INSECURE_FOR_DEV)
                   ? (secClient.setInsecure(), http.begin(secClient, fullUrl))
                   : http.begin(fullUrl);
    if (!began) continue;
    http.setReuse(false);
    http.setTimeout(15000);
    http.addHeader("Connection", "close");
    http.addHeader("Authorization", "Bearer " + deviceToken);
    const char* hdrs[] = { "X-Content-SHA256" };
    http.collectHeaders(hdrs, 1);

    int code = http.GET();
    if (code == 200) {
      String hdrSha = http.header("X-Content-SHA256");
      String tmpPath = "/voice/" + rid + ".tmp";
      File tf = LittleFS.open(tmpPath, FILE_WRITE);
      if (tf) {
        int written = http.writeToStream(&tf);
        tf.close();
        size_t total = (written > 0) ? (size_t)written : 0;
        String actualSha = sha256HexFile(tmpPath);
        if (total == expectedSize && actualSha == expectedSha && (hdrSha.length() == 0 || hdrSha == actualSha)) {
          if (LittleFS.exists(wavPath)) LittleFS.remove(wavPath);
          LittleFS.rename(tmpPath, wavPath);
          Serial.printf("[AUDIO] Cached voice clip %s (%u bytes)\n", rid.c_str(), (unsigned)total);
        } else {
          Serial.printf("[AUDIO] Checksum/size mismatch for %s, discarded\n", rid.c_str());
          LittleFS.remove(tmpPath);
        }
      }
    } else {
      Serial.printf("[AUDIO] Download %s failed (%d)\n", rid.c_str(), code);
    }
    http.end();
  }
}

void sendHeartbeat() {
  JsonDocument hb;
  if (PIN_BATTERY_ADC >= 0) {
    // Simple linear 3.3V-4.2V mapping if divider is connected
    int mv = analogReadMilliVolts(PIN_BATTERY_ADC);
    float vbat = (mv / 1000.0f) * BATTERY_DIVIDER_RATIO;
    int pct = constrain((int)roundf((vbat - 3.3f) / (4.2f - 3.3f) * 100.0f), 0, 100);
    hb["battery_pct"] = pct;
  }
  hb["wifi_rssi"] = WiFi.RSSI();
  if (fsReady) {
    hb["storage_free_kb"] = (int)((LittleFS.totalBytes() - LittleFS.usedBytes()) / 1024);
  }
  hb["queue_len"] = countQueueEvents();
  hb["time_valid"] = timeValid;
  hb["config_version"] = configVersion;
  hb["firmware_version"] = FIRMWARE_VERSION;

  JsonArray cached = hb["cached_recording_ids"].to<JsonArray>();
  if (fsReady && LittleFS.exists("/voice")) {
    File dir = LittleFS.open("/voice");
    if (dir && dir.isDirectory()) {
      File f = dir.openNextFile();
      while (f) {
        String name = String(f.name());
        int slash = name.lastIndexOf('/');
        String base = (slash >= 0) ? name.substring(slash + 1) : name;
        f.close();
        if (base.endsWith(".wav")) {
          cached.add(base.substring(0, base.length() - 4));
        }
        f = dir.openNextFile();
      }
      dir.close();
    }
  }

  String body, resp;
  serializeJson(hb, body);
  int code = apiRequest("POST", "/api/device/v1/heartbeat", body, resp);
  if (code == 401) {
    handleRevocationIfNeeded(code, resp);
    return;
  }
  if (code == 200) {
    lastHeartbeatMs = millis();
    JsonDocument res;
    if (deserializeJson(res, resp) == DeserializationError::Ok) {
      if (!timeValid && res["server_time"].is<const char*>()) {
        time_t srv = 0;
        if (parseIsoUtc(res["server_time"].as<String>(), srv)) {
          setSystemEpoch(srv, "ntp");
          writeDs3231Utc(srv);
        }
      }
      if (res["config_changed"] | false) {
        syncConfig();
        syncAudioClips();
      }
    }
  }
}

void syncAll() {
  if (WiFi.status() != WL_CONNECTED || deviceToken.length() == 0) return;
  Serial.println("[SYNC] start");
  if (!timeValid || millis() - lastClockSyncMs >= CLOCK_RESYNC_MS) {
    syncClockFromNtp();
  }
  checkButtons(); updateStatusLed();
  uploadQueue();
  if (deviceToken.length() == 0) return;
  checkButtons(); updateStatusLed();
  int oldVer = configVersion;
  syncConfig();
  if (deviceToken.length() == 0) return;
  checkButtons(); updateStatusLed();
  syncUpcomingAnswered();
  checkButtons(); updateStatusLed();
  syncAudioClips();
  checkButtons(); updateStatusLed();
  if (configVersion != oldVer || lastHeartbeatMs == 0 || millis() - lastHeartbeatMs >= HEARTBEAT_INTERVAL_MS) {
    sendHeartbeat();
  }
  lastSyncMs = millis();
  needsImmediateSync = false;
  Serial.println("[SYNC] done");
}

// Local Reminder Engine

int weekdayMon0(const struct tm& t) {
  // C tm_wday: 0=Sun..6=Sat -> Backend: 0=Mon..6=Sun
  return (t.tm_wday + 6) % 7;
}

void formatLocalDate(const struct tm& t, char* out11) {
  snprintf(out11, 11, "%04d-%02d-%02d", t.tm_year + 1900, t.tm_mon + 1, t.tm_mday);
}

std::vector<DoseInfo> computeDosesAroundNow(time_t nowEpoch) {
  std::vector<DoseInfo> list;
  if (!timeValid || lastConfigJson.length() == 0) return list;

  JsonDocument cfg;
  if (deserializeJson(cfg, lastConfigJson) != DeserializationError::Ok) return list;
  JsonArray schedules = cfg["schedules"].as<JsonArray>();

  // Check yesterday, today, tomorrow in patient's local timezone
  for (int dayOffset = -1; dayOffset <= 1; dayOffset++) {
    time_t ref = nowEpoch + dayOffset * 86400;
    struct tm localDay;
    localtime_r(&ref, &localDay);
    char dateStr[11];
    formatLocalDate(localDay, dateStr);
    String dateS(dateStr);
    int wd = weekdayMon0(localDay);

    for (JsonObject s : schedules) {
      String startD = s["start_date"] | "";
      String endD = s["end_date"].is<const char*>() ? s["end_date"].as<String>() : "";
      if (dateS < startD || (endD.length() && dateS > endD)) continue;

      bool dayMatch = false;
      for (int d : s["days_of_week"].as<JsonArray>()) {
        if (d == wd) {
          dayMatch = true;
          break;
        }
      }
      if (!dayMatch) continue;

      for (JsonVariant tv : s["times"].as<JsonArray>()) {
        String hm = tv.as<String>();
        if (hm.length() < 5) continue;
        struct tm dt = localDay;
        dt.tm_hour = hm.substring(0, 2).toInt();
        dt.tm_min = hm.substring(3, 5).toInt();
        dt.tm_sec = 0;
        dt.tm_isdst = -1;
        time_t schedEpoch = mktime(&dt);

        DoseInfo di;
        di.doseKey = String(s["schedule_id"] | "") + "|" + dateS + "|" + hm;
        di.medName = s["medication_name"] | "Medicine";
        di.doseText = s["dose_text"] | "";
        di.localTime = hm;
        di.voiceRid = s["voice_recording_id"].is<const char*>() ? s["voice_recording_id"].as<String>() : "";
        di.scheduledAt = schedEpoch;
        di.graceMinutes = s["grace_minutes"] | 60;
        list.push_back(di);
      }
    }
  }

  std::sort(list.begin(), list.end(), [](const DoseInfo& a, const DoseInfo& b) {
    return a.scheduledAt < b.scheduledAt;
  });
  return list;
}

void playReminderAudio(const String& schedVoiceId) {
  playChime();
  if (stopAudioFlag) return;
  if (schedVoiceId.length() && playWavFile("/voice/" + schedVoiceId + ".wav")) return;

  String defId = "";
  if (lastConfigJson.length()) {
    JsonDocument cfg;
    if (deserializeJson(cfg, lastConfigJson) == DeserializationError::Ok && cfg["default_recording_id"].is<const char*>()) {
      defId = cfg["default_recording_id"].as<String>();
    }
  }
  if (defId.length() && playWavFile("/voice/" + defId + ".wav")) return;

  // Built-in loud dual-tone alarm sequence (loops continuously while activeRingingKey is set)
  playTone(1046.5f, 200, 1.0f);  // C6
  if (stopAudioFlag) return;
  playTone(1396.9f, 200, 1.0f);  // F6
  if (stopAudioFlag) return;
  playTone(1046.5f, 220, 1.0f);  // C6
}

void startRinging(const DoseInfo& d, JsonDocument& firedDoc) {
  time_t now = time(nullptr);
  JsonObject entry = firedDoc[d.doseKey].is<JsonObject>()
                       ? firedDoc[d.doseKey].as<JsonObject>()
                       : firedDoc[d.doseKey].to<JsonObject>();
  if (!entry["snoozes"].is<int>()) entry["snoozes"] = 0;
  entry["state"] = "ringing";
  entry["rings"] = 1;
  entry["next_at"] = (long long)(now + repeatEveryMin * 60);
  entry["med"] = d.medName;
  entry["dose"] = d.doseText;
  entry["time"] = d.localTime;
  entry["voice"] = d.voiceRid;
  saveFiredDoc(firedDoc);

  activeRingingKey = d.doseKey;
  activeVoiceRid = d.voiceRid;
  activeRingL1 = d.localTime + " MEDICINE";
  activeRingL2 = d.medName;
  activeRingL3 = d.doseText;
  lastRingBurstMs = 0;
  enqueueEvent(d.doseKey, "triggered");
  Serial.printf("[REMINDER] RINGING: %s %s (%s)\n", d.localTime.c_str(), d.medName.c_str(), d.doseText.c_str());
  showOled(activeRingL1, activeRingL2, activeRingL3, "OK=seen hold LATER");
}

void checkReminders() {
  if (!timeValid || lastConfigJson.length() == 0) return;
  time_t now = time(nullptr);
  JsonDocument firedDoc, ansDoc;
  loadFiredDoc(firedDoc);
  loadAnsweredDoc(ansDoc);
  bool changed = false;

  std::vector<DoseInfo> doses = computeDosesAroundNow(now);
  for (const auto& d : doses) {
    if (d.scheduledAt <= now && now <= d.scheduledAt + (time_t)d.graceMinutes * 60) {
      if (firedDoc[d.doseKey].isNull()) {
        if (!ansDoc[d.doseKey].isNull()) {
          JsonObject e = firedDoc[d.doseKey].to<JsonObject>();
          e["state"] = "answered_in_app";
          changed = true;
        } else if (activeRingingKey.length() == 0) {
          startRinging(d, firedDoc);
        }
      }
    }
  }

  for (JsonPair kv : firedDoc.as<JsonObject>()) {
    String key = kv.key().c_str();
    JsonObject e = kv.value().as<JsonObject>();
    String st = e["state"] | "";
    long long nextAt = e["next_at"] | 0LL;
    if (nextAt <= 0) continue;
    if (st == "ringing") {
      if (activeRingingKey.length() == 0 && (time_t)nextAt > now) {
        activeRingingKey = key;
        activeVoiceRid = e["voice"] | "";
        activeRingL1 = (e["time"] | String("")) + " MEDICINE";
        activeRingL2 = e["med"] | "";
        activeRingL3 = e["dose"] | "";
        lastRingBurstMs = 0;
        showOled(activeRingL1, activeRingL2, activeRingL3, "OK=seen hold LATER");
        continue;
      }
      if ((time_t)nextAt > now) continue;
      int rings = e["rings"] | 1;
      if (rings < maxRepeats) {
        e["rings"] = rings + 1;
        e["next_at"] = (long long)(now + repeatEveryMin * 60);
        changed = true;
        activeRingingKey = key;
        activeVoiceRid = e["voice"] | "";
        activeRingL1 = (e["time"] | String("")) + " MEDICINE";
        activeRingL2 = e["med"] | "";
        activeRingL3 = e["dose"] | "";
        Serial.printf("[REMINDER] Repeat %d for %s\n", rings + 1, key.c_str());
        showOled(activeRingL1, activeRingL2, activeRingL3, "OK=seen hold LATER");
      } else {
        e["state"] = "no_response";
        enqueueEvent(key, "no_response");
        if (activeRingingKey == key) {
          activeRingingKey = "";
          stopAudioFlag = true;
        }
        changed = true;
        Serial.printf("[REMINDER] No response for %s\n", key.c_str());
      }
    } else if (st == "snoozed" && activeRingingKey.length() == 0 && (time_t)nextAt <= now) {
      e["state"] = "ringing";
      e["rings"] = 1;
      e["next_at"] = (long long)(now + repeatEveryMin * 60);
      saveFiredDoc(firedDoc);
      activeRingingKey = key;
      activeVoiceRid = e["voice"] | "";
      activeRingL1 = (e["time"] | String("")) + " SNOOZE END";
      activeRingL2 = e["med"] | "";
      activeRingL3 = e["dose"] | "";
      lastRingBurstMs = 0;
      enqueueEvent(key, "triggered");
      showOled(activeRingL1, activeRingL2, activeRingL3, "OK=seen hold LATER");
      changed = false;
    }
  }

  if (changed) saveFiredDoc(firedDoc);
}

// Button Actions & Idle OLED

void onOkShort() {
  stopAudioFlag = true;
  if (activeRingingKey.length() > 0) {
    String key = activeRingingKey;
    activeRingingKey = "";
    if (!key.startsWith("TEST|")) {
      JsonDocument firedDoc;
      loadFiredDoc(firedDoc);
      firedDoc[key]["state"] = "acknowledged";
      saveFiredDoc(firedDoc);
      enqueueEvent(key, "acknowledged");
      needsImmediateSync = true;
    }
    pendingConfirmTone = true;
    Serial.println("[BTN] OK -> acknowledged (Reminder seen)");
    setOverlay("THANK YOU", "Reminder seen", "(Not marked taken)", "", 3500);
    return;
  }

  // Idle: show next scheduled medicine
  if (!timeValid) {
    setOverlay("CLOCK NOT SET", "Connect to Wi-Fi", "Reminders paused", "", 3000);
    return;
  }
  time_t now = time(nullptr);
  for (const auto& d : computeDosesAroundNow(now)) {
    if (d.scheduledAt >= now - 60) {
      setOverlay("NEXT MEDICINE", d.localTime + " " + d.medName, d.doseText, "", 4000);
      return;
    }
  }
  setOverlay("NEXT MEDICINE", "No medicine soon", "", "", 3000);
}

void onLaterShort() {
  if (activeRingingKey.length() > 0) {
    setOverlay("HOLD LATER 2s", "to snooze, or", "press OK when seen", "", 2500);
    return;
  }
  int q = countQueueEvents();
  String wifiStr = (WiFi.status() == WL_CONNECTED) ? ("WiFi OK " + String(WiFi.RSSI()) + "dBm") : "WiFi OFF";
  String pairStr = deviceToken.length() ? ("Paired: " + patientFirstName) : "NOT PAIRED";
  setOverlay("DEVICE STATUS", wifiStr, pairStr, "Queue: " + String(q) + "  v" + String(configVersion), 4000);
}

void onLaterHold() {
  stopAudioFlag = true;
  if (activeRingingKey.length() == 0) {
    onLaterShort();
    return;
  }
  if (activeRingingKey.startsWith("TEST|")) {
    activeRingingKey = "";
    pendingSnoozeTone = true;
    setOverlay("TEST SNOOZED", "Again in " + String(snoozeMinutes) + " min", "", "", 3500);
    return;
  }
  JsonDocument firedDoc;
  loadFiredDoc(firedDoc);
  JsonObject entry = firedDoc[activeRingingKey].as<JsonObject>();
  int sn = entry["snoozes"] | 0;
  if (sn >= maxSnoozes) {
    setOverlay("NO MORE SNOOZES", "Press OK when seen", "", "", 3000);
    return;
  }
  time_t now = time(nullptr);
  entry["state"] = "snoozed";
  entry["snoozes"] = sn + 1;
  entry["next_at"] = (long long)(now + snoozeMinutes * 60);
  saveFiredDoc(firedDoc);
  enqueueEvent(activeRingingKey, "snoozed");
  activeRingingKey = "";
  pendingSnoozeTone = true;
  Serial.printf("[BTN] LATER hold -> snoozed %d min\n", snoozeMinutes);
  setOverlay("SNOOZED", "Again in " + String(snoozeMinutes) + " min", "", "", 3500);
  needsImmediateSync = true;
}

void factoryReset() {
  Serial.println("[SYS] Factory reset triggered!");
  prefs.remove("device_token");
  prefs.remove("device_id");
  deviceToken = "";
  deviceId = "";
  claimSecret = "";
  pairingCode = "";
  configVersion = 0;
  lastConfigJson = "";
  activeRingingKey = "";
  if (fsReady) {
    LittleFS.remove("/config.json");
    LittleFS.remove("/fired.json");
    LittleFS.remove("/answered.json");
  }
  setOverlay("FACTORY RESET", "Pairing cleared", "Restarting...", "", 2000);
  delay(1500);
  ESP.restart();
}

void pollOneButton(BtnState& b, void (*onShort)(), void (*onHold)()) {
  bool raw = digitalRead(b.pin);
  unsigned long now = millis();
  if (raw != b.lastRaw) {
    b.lastDebounceMs = now;
    b.lastRaw = raw;
  }
  if (now - b.lastDebounceMs >= BTN_DEBOUNCE_MS && raw != b.stable) {
    b.stable = raw;
    if (!b.stable) {  // Pressed (active LOW)
      b.pressedAtMs = now;
      b.holdHandled = false;
    } else {  // Released
      if (!b.holdHandled) onShort();
    }
  }
  if (!b.stable && !b.holdHandled && onHold && (now - b.pressedAtMs >= BTN_HOLD_MS)) {
    b.holdHandled = true;
    onHold();
  }
}

void checkButtons() {
  pollOneButton(btnOk, onOkShort, nullptr);
  pollOneButton(btnLater, onLaterShort, onLaterHold);

  if (!btnOk.stable && !btnLater.stable) {
    if (bothHeldSinceMs == 0) bothHeldSinceMs = millis();
    if (millis() - bothHeldSinceMs >= BTN_FACTORY_RESET_MS) {
      bothHeldSinceMs = 0;
      factoryReset();
    }
  } else {
    bothHeldSinceMs = 0;
  }
}

void refreshIdleDisplay() {
  if (millis() < overlayUntilMs) return;
  if (activeRingingKey.length() > 0) {
    showOled(activeRingL1, activeRingL2, activeRingL3, "OK=seen hold LATER");
    return;
  }
  if (pairingCode.length() > 0) {
    String formatted = pairingCode.length() == 6
      ? (pairingCode.substring(0, 3) + " " + pairingCode.substring(3))
      : pairingCode;
    showOled("PAIRING CODE", "    " + formatted, "Enter in Care App", deviceUid.substring(0, 20));
    return;
  }

  if (!timeValid) {
    showOled("CLOCK NOT SET", WiFi.status() == WL_CONNECTED ? "Syncing NTP..." : "Connect to Wi-Fi",
             "Reminders paused", deviceUid.substring(0, 20));
    return;
  }

  time_t now = time(nullptr);
  struct tm lt;
  localtime_r(&now, &lt);
  char top[24];
  strftime(top, sizeof(top), "%H:%M  %a %d %b", &lt);

  String line2 = deviceToken.length() ? "No medicine today" : "Not paired";
  for (const auto& d : computeDosesAroundNow(now)) {
    if (d.scheduledAt >= now - 60) {
      line2 = "Next " + d.localTime + " " + d.medName;
      break;
    }
  }
  String line3 = (WiFi.status() == WL_CONNECTED ? "Wi-Fi OK" : "OFFLINE") + String("  Q:") + String(countQueueEvents());
  String line4 = patientFirstName.length() ? ("Patient: " + patientFirstName) : deviceUid.substring(0, 20);
  showOled(String(top), line2, line3, line4);
}

// Serial CLI

void handleSerialCli() {
  if (!Serial.available()) return;
  String cmd = Serial.readStringUntil('\n');
  cmd.trim();
  if (cmd.length() == 0) return;
  Serial.printf("[CMD] %s\n", cmd.c_str());

  if (cmd == "help") {
    Serial.println("Commands: status | doses | test | audiotest | ringtest | scan | sync | ok | later | wifi <ssid>|<pass> | txpower <8|11|15|19> | server <url> | reset");
  } else if (cmd == "status") {
    time_t now = time(nullptr);
    struct tm lt;
    localtime_r(&now, &lt);
    char tbuf[24];
    strftime(tbuf, sizeof(tbuf), "%Y-%m-%d %H:%M:%S", &lt);
    Serial.printf("UID=%s Paired=%s WiFi=%s(%s,%d) Server=%s TimeValid=%s(%s) Local=%s TZ=%s CfgV=%d Q=%d BTN_OK=%d BTN_LATER=%d\n",
                  deviceUid.c_str(), deviceToken.length() ? "YES" : "NO",
                  WiFi.status() == WL_CONNECTED ? "ON" : "OFF", wifiSsid.c_str(), WiFi.RSSI(),
                  serverUrl.c_str(), timeValid ? "YES" : "NO", timeSource.c_str(),
                  tbuf, patientTimezone.c_str(), configVersion, countQueueEvents(),
                  digitalRead(PIN_BTN_OK), digitalRead(PIN_BTN_LATER));
  } else if (cmd == "doses") {
    time_t now = time(nullptr);
    std::vector<DoseInfo> list = computeDosesAroundNow(now);
    Serial.printf("[DOSES] count=%d (now=%lld, tz=%s)\n", (int)list.size(), (long long)now, patientTimezone.c_str());
    JsonDocument firedDoc;
    loadFiredDoc(firedDoc);
    for (const auto& d : list) {
      String st = firedDoc[d.doseKey]["state"] | "pending";
      Serial.printf("  %s | %s (%s) | delta=%llds | state=%s\n",
                    d.doseKey.c_str(), d.medName.c_str(), d.doseText.c_str(),
                    (long long)(d.scheduledAt - now), st.c_str());
    }
  } else if (cmd == "test") {
    Serial.println("[TEST] Running hardware self-test...");
    Serial.printf("  OLED=%s  I2S=%s  DS3231=%s  LittleFS=%s\n",
                  oledReady ? "OK" : "NOT_FOUND", i2sReady ? "OK" : "FAIL",
                  ds3231Present ? "OK" : "NONE", fsReady ? "OK" : "FAIL");
    Serial.printf("  Buttons: OK(GPIO%d)=%d  LATER(GPIO%d)=%d (1=idle, 0=pressed)\n",
                  PIN_BTN_OK, digitalRead(PIN_BTN_OK), PIN_BTN_LATER, digitalRead(PIN_BTN_LATER));
    Serial.print("  I2C devices:");
    for (uint8_t addr = 0x08; addr <= 0x77; addr++) {
      Wire.beginTransmission(addr);
      if (Wire.endTransmission() == 0) Serial.printf(" 0x%02X", addr);
    }
    Serial.println();
    if (!oledReady && display.begin(SSD1306_SWITCHCAPVCC, OLED_I2C_ADDR)) {
      oledReady = true;
      Serial.println("  OLED recovered!");
    }
    setOverlay("HARDWARE TEST", "LED + Audio + OLED", "Checking peripherals", "Press OK/LATER", 4000);
    for (int i = 0; i < 6; i++) {
      setLedRaw(i % 2 == 0);
      delay(150);
    }
    playChime();
    playTone(784.0f, 180, 0.60f);
    Serial.println("[TEST] Hardware self-test done.");
  } else if (cmd == "audiotest") {
    Serial.printf("[AUDIO] Playing 3s 440Hz tone (BCLK=%d LRC=%d DIN=%d). Check MAX98357A SD->3.3V!\n",
                  PIN_I2S_BCLK, PIN_I2S_LRC, PIN_I2S_DIN);
    stopAudioFlag = false;
    playTone(440.0f, 3000, 0.70f);
    Serial.println("[AUDIO] 3s tone finished.");
  } else if (cmd == "ringtest") {
    Serial.println("[TEST] Simulating local reminder alert (not sent to server)...");
    DoseInfo demo;
    demo.doseKey = "TEST|0000-00-00|00:00";
    demo.medName = "Test Medicine";
    demo.doseText = "1 tablet";
    demo.localTime = "TEST";
    activeRingingKey = demo.doseKey;
    activeVoiceRid = "";
    activeRingL1 = "TEST MEDICINE";
    activeRingL2 = demo.medName;
    activeRingL3 = demo.doseText;
    lastRingBurstMs = 0;
    showOled(activeRingL1, activeRingL2, activeRingL3, "OK=seen hold LATER");
    Serial.println("[TEST] Ringing active continuously: press OK (GPIO4) or hold LATER (GPIO5)");
  } else if (cmd == "scan") {
    Serial.println("[WIFI] Scanning 2.4 GHz networks...");
    int n = WiFi.scanNetworks();
    for (int i = 0; i < n; i++) {
      Serial.printf("  %d: %s (RSSI %d, ch %d)\n", i + 1, WiFi.SSID(i).c_str(), WiFi.RSSI(i), WiFi.channel(i));
    }
    if (n <= 0) Serial.println("  (no 2.4 GHz networks found)");
    WiFi.scanDelete();
  } else if (cmd == "sync") {
    needsImmediateSync = true;
  } else if (cmd == "ok") {
    onOkShort();
  } else if (cmd == "later") {
    onLaterHold();
  } else if (cmd.startsWith("wifi ")) {
    String rest = cmd.substring(5);
    int sep = rest.indexOf('|');
    if (sep > 0) {
      wifiSsid = rest.substring(0, sep);
      wifiPass = rest.substring(sep + 1);
      prefs.putString("wifi_ssid", wifiSsid);
      prefs.putString("wifi_pass", wifiPass);
      Serial.printf("[CFG] Saved Wi-Fi SSID=%s. Reconnecting...\n", wifiSsid.c_str());
      WiFi.disconnect(true);
      delay(150);
      WiFi.setSleep(false);
      WiFi.setMinSecurity(WIFI_AUTH_WPA_PSK);
      WiFi.setTxPower(WIFI_POWER_11dBm);
      WiFi.begin(wifiSsid.c_str(), wifiPass.c_str());
    }
  } else if (cmd.startsWith("txpower ")) {
    int dbm = cmd.substring(8).toInt();
    wifi_power_t p = WIFI_POWER_11dBm;
    if (dbm <= 8) p = WIFI_POWER_8_5dBm;
    else if (dbm <= 11) p = WIFI_POWER_11dBm;
    else if (dbm <= 15) p = WIFI_POWER_15dBm;
    else p = WIFI_POWER_19_5dBm;
    WiFi.setTxPower(p);
    Serial.printf("[WIFI] TX power set (~%d dBm)\n", dbm);
  } else if (cmd.startsWith("server ")) {
    serverUrl = cmd.substring(7);
    serverUrl.trim();
    while (serverUrl.endsWith("/")) serverUrl.remove(serverUrl.length() - 1);
    prefs.putString("server_url", serverUrl);
    Serial.printf("[CFG] Saved Server URL=%s\n", serverUrl.c_str());
  } else if (cmd == "reset") {
    factoryReset();
  }
}

// Setup & Main Loop

void setup() {
  Serial.begin(115200);
  delay(400);
  Serial.println("\n=== Elder Health Memory ESP32-S3 Firmware ===");

  pinMode(PIN_BTN_OK, INPUT_PULLUP);
  pinMode(PIN_BTN_LATER, INPUT_PULLUP);
  if (PIN_STATUS_LED >= 0) {
    pinMode(PIN_STATUS_LED, OUTPUT);
    setLedRaw(false);
  }

  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
  Wire.setTimeOut(50);
  if (display.begin(SSD1306_SWITCHCAPVCC, OLED_I2C_ADDR, true, false)) {
    oledReady = true;
    showOled("ELDER HEALTH MEMORY", "Starting up...", FIRMWARE_VERSION, "");
  } else {
    Serial.println("[OLED] SSD1306 not detected (continuing with Serial output)");
  }

  ds3231Present = probeDs3231();
  if (ds3231Present) {
    Serial.println("[RTC] DS3231 detected at 0x68");
    time_t rtcEpoch = 0;
    if (readDs3231Utc(rtcEpoch)) {
      setSystemEpoch(rtcEpoch, "rtc");
      Serial.printf("[RTC] Boot time from DS3231: %s\n", formatIsoUtc(rtcEpoch).c_str());
    }
  }

  fsReady = LittleFS.begin(true);
  if (!fsReady) Serial.println("[FS] LittleFS mount failed!");

  prefs.begin("ehm_cfg", false);
  // If config.h defaults changed since last flash, apply the new defaults
  if (prefs.getString("def_ssid", "") != DEFAULT_WIFI_SSID || prefs.getString("def_pass", "") != DEFAULT_WIFI_PASSWORD) {
    prefs.putString("def_ssid", DEFAULT_WIFI_SSID);
    prefs.putString("def_pass", DEFAULT_WIFI_PASSWORD);
    prefs.putString("wifi_ssid", DEFAULT_WIFI_SSID);
    prefs.putString("wifi_pass", DEFAULT_WIFI_PASSWORD);
  }
  if (prefs.getString("def_srv", "") != DEFAULT_SERVER_URL) {
    prefs.putString("def_srv", DEFAULT_SERVER_URL);
    prefs.putString("server_url", DEFAULT_SERVER_URL);
  }

  wifiSsid = prefs.getString("wifi_ssid", DEFAULT_WIFI_SSID);
  wifiPass = prefs.getString("wifi_pass", DEFAULT_WIFI_PASSWORD);
  serverUrl = prefs.getString("server_url", DEFAULT_SERVER_URL);
  while (serverUrl.endsWith("/")) serverUrl.remove(serverUrl.length() - 1);

  deviceUid = prefs.getString("device_uid", "");
  if (deviceUid.length() == 0) {
    uint64_t mac = ESP.getEfuseMac();
    char buf[32];
    snprintf(buf, sizeof(buf), "ESP32S3-%04X%08X", (uint16_t)(mac >> 32), (uint32_t)mac);
    deviceUid = String(buf);
    prefs.putString("device_uid", deviceUid);
  }
  deviceId = prefs.getString("device_id", "");
  deviceToken = prefs.getString("device_token", "");

  Serial.printf("[SYS] Device UID: %s\n", deviceUid.c_str());
  Serial.printf("[SYS] Server URL: %s\n", serverUrl.c_str());
  Serial.printf("[SYS] Paired: %s\n", deviceToken.length() ? "YES" : "NO");

  String savedCfg = readFileText("/config.json");
  if (savedCfg.length() > 2) parseLoadedConfig(savedCfg);

  initAudio();

  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  WiFi.setMinSecurity(WIFI_AUTH_WPA_PSK);
  WiFi.setTxPower(WIFI_POWER_11dBm);

  WiFi.onEvent([](WiFiEvent_t event, WiFiEventInfo_t info) {
    if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
      Serial.printf("[WIFI] Disconnect reason=%d (201=NO_AP_FOUND, 15/202=AUTH_FAIL)\n",
                    info.wifi_sta_disconnected.reason);
    }
  });

  if (wifiSsid != "YOUR_WIFI_SSID" && wifiSsid.length() > 0) {
    WiFi.begin(wifiSsid.c_str(), wifiPass.c_str());
    Serial.printf("[WIFI] Connecting to %s...\n", wifiSsid.c_str());
  } else {
    Serial.println("[WIFI] Set Wi-Fi in config.h or send: wifi <ssid>|<pass>");
  }
}

void loop() {
  handleSerialCli();
  checkButtons();
  updateStatusLed();

  bool wifiNow = (WiFi.status() == WL_CONNECTED);
  if (wifiNow && !wasWifiConnected) {
    Serial.printf("[WIFI] Connected! IP=%s RSSI=%d\n", WiFi.localIP().toString().c_str(), WiFi.RSSI());
    syncClockFromNtp();
    needsImmediateSync = true;
  } else if (!wifiNow && wasWifiConnected) {
    Serial.println("[WIFI] Disconnected");
  }
  wasWifiConnected = wifiNow;

  if (!wifiNow && wifiSsid != "YOUR_WIFI_SSID" && millis() - lastWifiCheckMs > 30000UL) {
    lastWifiCheckMs = millis();
    WiFi.disconnect(false);
    delay(100);
    WiFi.begin(wifiSsid.c_str(), wifiPass.c_str());
  }

  // Pairing or normal sync (pause background polling while alarm is actively ringing)
  if (wifiNow) {
    if (deviceToken.length() == 0) {
      if (claimSecret.length() == 0) doRegister();
      else doClaimPoll();
    } else if (needsImmediateSync || (activeRingingKey.length() == 0 && (lastSyncMs == 0 || millis() - lastSyncMs >= SYNC_INTERVAL_MS))) {
      syncAll();
    }
  }

  // Reminder engine (1 Hz)
  if (millis() - lastReminderTickMs >= 1000UL) {
    lastReminderTickMs = millis();
    checkReminders();
    refreshIdleDisplay();
  }

  // Continuous alarm loop until OK / LATER / no_response
  if (activeRingingKey.length() > 0 && (lastRingBurstMs == 0 || millis() - lastRingBurstMs >= 300UL)) {
    stopAudioFlag = false;
    playReminderAudio(activeVoiceRid);
    lastRingBurstMs = millis();
  }
  if (pendingConfirmTone) {
    pendingConfirmTone = false;
    playConfirmTone();
  }
  if (pendingSnoozeTone) {
    pendingSnoozeTone = false;
    playSnoozeTone();
  }

  delay(10);
}
