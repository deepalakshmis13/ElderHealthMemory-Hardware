#pragma once

// Wi-Fi & server defaults (can also be set over Serial at runtime)
#define DEFAULT_WIFI_SSID      "YOUR_WIFI_SSID"
#define DEFAULT_WIFI_PASSWORD  "YOUR_WIFI_PASSWORD"
#define DEFAULT_SERVER_URL     "https://elderhealthmemory-hardware-1.onrender.com"
#define TLS_INSECURE_FOR_DEV   false
#define FIRMWARE_VERSION       "esp32s3-1.0.0"

// I2C (OLED 0x3C + optional DS3231 0x68)
#define PIN_I2C_SDA            8
#define PIN_I2C_SCL            9
#define OLED_I2C_ADDR          0x3C
#define OLED_WIDTH             128
#define OLED_HEIGHT            64
#define DS3231_I2C_ADDR        0x68

// Buttons (active LOW with INPUT_PULLUP)
#define PIN_BTN_OK             4
#define PIN_BTN_LATER          5
#define BTN_DEBOUNCE_MS        35
#define BTN_HOLD_MS            2000
#define BTN_FACTORY_RESET_MS   5000

// Status LED
#define PIN_STATUS_LED         6
#define LED_ACTIVE_HIGH        true

// I2S audio (MAX98357A)
#define ENABLE_I2S_AUDIO       true
#define PIN_I2S_BCLK           15
#define PIN_I2S_LRC            16
#define PIN_I2S_DIN            17

// Optional battery ADC (-1 to disable)
#define PIN_BATTERY_ADC        -1
#define BATTERY_DIVIDER_RATIO  2.0f

// Timings & limits
#define SYNC_INTERVAL_MS       60000UL
#define HEARTBEAT_INTERVAL_MS  300000UL
#define CLAIM_POLL_MS          10000UL
#define CLOCK_RESYNC_MS        21600000UL
#define MAX_QUEUE_EVENTS       200
#define MAX_AUDIO_CLIP_BYTES   490000

struct DoseInfo {
  String doseKey;
  String medName;
  String doseText;
  String localTime;
  String voiceRid;
  time_t scheduledAt;
  int graceMinutes;
};
