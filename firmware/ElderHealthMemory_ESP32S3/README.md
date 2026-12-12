# Elder Health Memory — ESP32-S3 Firmware

Wiring defaults (`config.h`):

| Component | Module Pin | ESP32-S3 Pin | Notes |
|---|---|---|---|
| SSD1306 OLED (128x64 I2C) | `VCC` / `GND` | `3.3V` / `GND` | Address `0x3C` |
| | `SDA` / `SCL` | `GPIO 8` / `GPIO 9` | Shared I2C bus |
| OK button | Pin 1 / Pin 2 | `GPIO 4` / `GND` | `INPUT_PULLUP` |
| LATER button | Pin 1 / Pin 2 | `GPIO 5` / `GND` | `INPUT_PULLUP` |
| Status LED | `+` (220–330Ω) / `-` | `GPIO 6` / `GND` | Active HIGH |
| MAX98357A I2S amp | `VIN` / `GND` | `5V` (or `3.3V`) / `GND` | |
| | `BCLK` / `LRC` / `DIN` | `GPIO 15` / `16` / `17` | |
| | `SD` | `3.3V` | Enables amp output |
| DS3231 RTC (optional) | `VCC` / `GND` / `SDA` / `SCL` | `3.3V` / `GND` / `GPIO 8` / `9` | `0x68`, optional |

Hold **OK + LATER** for 5s (or send `reset` over Serial) to clear pairing credentials.
