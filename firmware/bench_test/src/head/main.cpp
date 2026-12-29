// AIDA head bench-test firmware (Seeed XIAO ESP32S3 Sense).
// Serial menu at 115200 baud over USB CDC. Camera stays off until asked and
// captures single frames only. Pins: firmware/head/lib/aida_embedded/include/
// aida_embedded/board_xiao.h. Does not touch the production head firmware.
#include <Arduino.h>
#include <Wire.h>
#include <driver/i2s.h>
#include <esp_camera.h>

#include <cmath>
#include <cstdlib>
#include <cstring>
#include <cctype>

#include "../../../head/lib/aida_embedded/include/aida_embedded/board_xiao.h"

namespace xiao = aida::boards::xiao;

namespace {

constexpr i2s_port_t kMicPort = I2S_NUM_0;  // PDM RX is supported on I2S0 only
constexpr std::uint32_t kMicRateHz = 16000;
constexpr std::uint32_t kLiveMaxMs = 10000;

bool camera_ready = false;
bool mic_ready = false;
char line[64];
std::size_t line_len = 0;

void ledOff() {
    pinMode(xiao::kStatusLedPin, OUTPUT);
    digitalWrite(xiao::kStatusLedPin, HIGH);  // active low (camera_node)
}

bool keyPressed() {
    if (Serial.available() > 0) {
        while (Serial.available() > 0) Serial.read();
        return true;
    }
    return false;
}

void cameraOff() {
    if (!camera_ready) return;
    esp_camera_deinit();
    camera_ready = false;
}

bool cameraOn() {
    if (camera_ready) return true;
    camera_config_t c{};
    c.pin_pwdn = xiao::kCameraPowerPin;
    c.pin_reset = xiao::kCameraResetPin;
    c.pin_xclk = xiao::kCameraXclkPin;
    c.pin_sccb_sda = xiao::kCameraSiodPin;
    c.pin_sccb_scl = xiao::kCameraSiocPin;
    c.pin_d7 = xiao::kCameraY9Pin;
    c.pin_d6 = xiao::kCameraY8Pin;
    c.pin_d5 = xiao::kCameraY7Pin;
    c.pin_d4 = xiao::kCameraY6Pin;
    c.pin_d3 = xiao::kCameraY5Pin;
    c.pin_d2 = xiao::kCameraY4Pin;
    c.pin_d1 = xiao::kCameraY3Pin;
    c.pin_d0 = xiao::kCameraY2Pin;
    c.pin_vsync = xiao::kCameraVsyncPin;
    c.pin_href = xiao::kCameraHrefPin;
    c.pin_pclk = xiao::kCameraPclkPin;
    c.xclk_freq_hz = 20000000;
    c.ledc_timer = LEDC_TIMER_0;
    c.ledc_channel = LEDC_CHANNEL_0;
    c.pixel_format = PIXFORMAT_JPEG;
    c.frame_size = FRAMESIZE_QVGA;
    c.jpeg_quality = 12;
    c.fb_count = 1;
    c.fb_location = CAMERA_FB_IN_PSRAM;
    c.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
    camera_ready = esp_camera_init(&c) == ESP_OK;
    return camera_ready;
}

void testCamera() {
    if (!cameraOn()) {
        Serial.println(F("RESULT camera=FAIL init (check Sense expansion board seating)"));
        cameraOff();
        return;
    }
    sensor_t* s = esp_camera_sensor_get();
    // Discard the first frame so exposure settles.
    camera_fb_t* fb = esp_camera_fb_get();
    if (fb) esp_camera_fb_return(fb);
    fb = esp_camera_fb_get();
    if (!fb) {
        Serial.println(F("RESULT camera=FAIL capture"));
    } else {
        const bool jpeg = fb->len > 2 && fb->buf[0] == 0xFF && fb->buf[1] == 0xD8;
        Serial.printf("RESULT camera=OK pid=0x%02X frame=%ux%u bytes=%u jpeg_soi=%s psram=%s\n",
                      s ? s->id.PID : 0, fb->width, fb->height, (unsigned)fb->len,
                      jpeg ? "yes" : "no", psramFound() ? "yes" : "no");
        esp_camera_fb_return(fb);
    }
    cameraOff();
    Serial.println(F("camera off"));
}

void testCameraScan() {
    // The camera SCCB bus is I2C on SIOD/SIOC. Scan it only while the camera
    // driver is not running, then release the pins.
    if (camera_ready) cameraOff();
    Wire.begin(xiao::kCameraSiodPin, xiao::kCameraSiocPin);
    Wire.setClock(100000);
    int found = 0;
    for (std::uint8_t a = 0x08; a <= 0x77; ++a) {
        Wire.beginTransmission(a);
        if (Wire.endTransmission() == 0) {
            Serial.printf("I2C camera-SCCB: device at 0x%02X\n", a);
            ++found;
        }
    }
    Wire.end();
    Serial.printf("RESULT i2c_scan devices_found=%d\n", found);
}

bool micOn() {
    if (mic_ready) return true;
    i2s_config_t c{};
    c.mode = static_cast<i2s_mode_t>(I2S_MODE_MASTER | I2S_MODE_RX | I2S_MODE_PDM);
    c.sample_rate = kMicRateHz;
    c.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
    c.channel_format = I2S_CHANNEL_FMT_ONLY_LEFT;
    c.communication_format = I2S_COMM_FORMAT_STAND_I2S;
    c.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
    c.dma_buf_count = 4;
    c.dma_buf_len = 256;
    if (i2s_driver_install(kMicPort, &c, 0, nullptr) != ESP_OK) return false;
    i2s_pin_config_t p{};
    p.mck_io_num = I2S_PIN_NO_CHANGE;
    p.bck_io_num = I2S_PIN_NO_CHANGE;
    p.ws_io_num = xiao::kMicPdmClockPin;
    p.data_out_num = I2S_PIN_NO_CHANGE;
    p.data_in_num = xiao::kMicPdmDataPin;
    if (i2s_set_pin(kMicPort, &p) != ESP_OK) {
        i2s_driver_uninstall(kMicPort);
        return false;
    }
    mic_ready = true;
    return true;
}

void micOff() {
    if (!mic_ready) return;
    i2s_driver_uninstall(kMicPort);
    mic_ready = false;
}

void testMic(std::uint32_t ms) {
    if (!micOn()) {
        Serial.println(F("RESULT mic=FAIL init"));
        return;
    }
    if (ms == 0 || ms > kLiveMaxMs) ms = 5000;
    Serial.printf("MIC level for %lu ms: stay quiet first, then speak (any key ends)\n", (unsigned long)ms);
    std::int16_t buf[256];
    // Drop the first block (PDM filter start-up).
    std::size_t n = 0;
    i2s_read(kMicPort, buf, sizeof(buf), &n, pdMS_TO_TICKS(200));
    const std::uint32_t t0 = millis();
    std::uint32_t window = millis();
    double sumsq = 0;
    std::int32_t peak = 0;
    std::uint32_t count = 0;
    std::uint64_t total = 0;
    while (millis() - t0 < ms) {
        if (keyPressed()) break;
        if (i2s_read(kMicPort, buf, sizeof(buf), &n, pdMS_TO_TICKS(200)) != ESP_OK) continue;
        const std::size_t samples = n / sizeof(std::int16_t);
        for (std::size_t i = 0; i < samples; ++i) {
            const std::int32_t v = buf[i];
            sumsq += static_cast<double>(v) * v;
            const std::int32_t a = v < 0 ? -v : v;
            if (a > peak) peak = a;
        }
        count += samples;
        total += samples;
        if (millis() - window >= 500 && count > 0) {
            Serial.printf("mic samples=%lu rms=%.1f peak=%ld\n", (unsigned long)count,
                          std::sqrt(sumsq / count), (long)peak);
            window = millis();
            sumsq = 0;
            peak = 0;
            count = 0;
        }
    }
    micOff();
    Serial.printf("RESULT mic=%s total_samples=%llu mic_off\n", total > 0 ? "OK" : "FAIL_no_samples",
                  (unsigned long long)total);
}

void testLed() {
    Serial.println(F("LED GPIO21 blink 3 times"));
    for (int i = 0; i < 3; ++i) {
        digitalWrite(xiao::kStatusLedPin, LOW);
        delay(300);
        digitalWrite(xiao::kStatusLedPin, HIGH);
        delay(300);
    }
    ledOff();
    Serial.println(F("RESULT led=done led_off"));
}

void printMenu() {
    Serial.println(F("==== AIDA head bench test (XIAO ESP32S3 Sense) ===="));
    Serial.println(F("  menu        show this menu"));
    Serial.println(F("  cam         capture one QVGA JPEG frame, print sensor PID and size"));
    Serial.println(F("  mic [ms]    PDM mic level (rms/peak) every 500 ms"));
    Serial.println(F("  led         blink status LED (GPIO21) 3 times"));
    Serial.println(F("  i2c         scan camera SCCB bus (GPIO40/39)"));
    Serial.println(F("  off         camera, mic and LED off"));
    Serial.println(F("Head battery voltage cannot be measured: the XIAO head has no battery divider."));
}

void handle(char* cmd) {
    char* save = nullptr;
    char* tok = strtok_r(cmd, " ", &save);
    if (!tok) return;
    for (char* p = tok; *p; ++p) *p = static_cast<char>(std::tolower(static_cast<unsigned char>(*p)));
    const char* a1 = strtok_r(nullptr, " ", &save);
    const std::uint32_t u1 = a1 ? static_cast<std::uint32_t>(std::strtoul(a1, nullptr, 10)) : 0;
    if (!std::strcmp(tok, "menu") || !std::strcmp(tok, "help")) printMenu();
    else if (!std::strcmp(tok, "cam")) testCamera();
    else if (!std::strcmp(tok, "mic")) testMic(u1);
    else if (!std::strcmp(tok, "led")) testLed();
    else if (!std::strcmp(tok, "i2c")) testCameraScan();
    else if (!std::strcmp(tok, "off")) { cameraOff(); micOff(); ledOff(); Serial.println(F("RESULT all_off")); }
    else Serial.println(F("unknown command; type menu"));
}

}  // namespace

void setup() {
    ledOff();
    Serial.begin(115200);
    const std::uint32_t t0 = millis();
    while (!Serial && millis() - t0 < 3000) delay(10);
    delay(200);
    Serial.println(F("AIDA head bench test ready. Camera, mic and LED OFF."));
    printMenu();
}

void loop() {
    while (Serial.available() > 0) {
        const char c = static_cast<char>(Serial.read());
        if (c == '\n' || c == '\r') {
            if (line_len > 0) {
                line[line_len] = '\0';
                handle(line);
                line_len = 0;
            }
        } else if (line_len + 1 < sizeof(line)) {
            line[line_len++] = c;
        }
    }
    delay(2);
}
