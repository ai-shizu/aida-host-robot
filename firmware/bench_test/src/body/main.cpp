// AIDA body bench-test firmware (Waveshare ESP32-S3-DEV-KIT-N16R8).
// Serial menu at 115200 baud. Every output starts OFF and returns to OFF after
// each test. Pins follow firmware/body/esp32/board_config.h (differential2)
// and docs/electrical-design-2026-12-09.md. This file does not touch the
// policy / production firmware.
#include <Arduino.h>
#include <ESP32Encoder.h>
#include <ICM42688.h>
#include <SPI.h>
#include <VL53L4CD.h>
#include <Wire.h>
#include <driver/i2s.h>

#include <cctype>
#include <cmath>
#include <cstdlib>
#include <cstring>

#include "../../common/bench_logic.h"
#include "../../../body/esp32/board_config.h"

namespace board = aida::body::board;
namespace bench = aida::bench;

namespace {

// Motors: left = A (GPIO4/5), right = B (GPIO6/7).
constexpr std::uint8_t kMotorIn[2][2] = {{4, 5}, {6, 7}};
constexpr std::uint8_t kEncPins[2][2] = {{8, 9}, {10, 11}};
constexpr const char* kMotorName[2] = {"A(left)", "B(right)"};

constexpr std::uint8_t kServoChannel = 7;
constexpr std::uint32_t kServoPeriodUs = 20000;
constexpr std::uint8_t kServoBits = 14;
constexpr std::uint8_t kIcmWhoAmIReg = 0x75;
constexpr std::uint8_t kIcmWhoAmIExpected = 0x47;
constexpr i2s_port_t kAudioPort = I2S_NUM_0;
constexpr std::uint32_t kAudioRateHz = 16000;

ESP32Encoder encoders[2];
ICM42688 imu(SPI, board::kImuCsPin);
VL53L4CD tof[3];

bool motors_ready = false;
bool encoders_ready = false;
bool servo_attached = false;
bool imu_spi_ready = false;
bool imu_ready = false;
bool audio_ready = false;
bool wire_ready = false;

char line[96];
std::size_t line_len = 0;

// ---------- safe state ----------

void motorsOff() {
    if (!motors_ready) {
        for (int m = 0; m < 2; ++m) {
            pinMode(kMotorIn[m][0], OUTPUT);
            pinMode(kMotorIn[m][1], OUTPUT);
            digitalWrite(kMotorIn[m][0], LOW);
            digitalWrite(kMotorIn[m][1], LOW);
        }
        return;
    }
    for (int ch = 0; ch < 4; ++ch) ledcWrite(ch, 0);
}

void writeMotor(int m, float duty) {
    duty = bench::clampMotorDuty(duty);
    const float mag = std::fabs(duty);
    const std::uint32_t max_duty = (1U << board::kPwmResolutionBits) - 1U;
    const std::uint32_t d = static_cast<std::uint32_t>(mag * max_duty + 0.5f);
    ledcWrite(m * 2, duty > 0 ? d : 0);
    ledcWrite(m * 2 + 1, duty < 0 ? d : 0);
}

void beginMotors() {
    if (motors_ready) return;
    for (int m = 0; m < 2; ++m) {
        for (int k = 0; k < 2; ++k) {
            const int ch = m * 2 + k;
            pinMode(kMotorIn[m][k], OUTPUT);
            digitalWrite(kMotorIn[m][k], LOW);
            ledcSetup(ch, board::kPwmFrequencyHz, board::kPwmResolutionBits);
            ledcAttachPin(kMotorIn[m][k], ch);
            ledcWrite(ch, 0);
        }
    }
    motors_ready = true;
}

void beginEncoders() {
    if (encoders_ready) return;
    // Encoder outputs are conditioned with pull-ups on the motor side
    // (electrical design "モーターとエンコーダ"), same as bring-up firmware.
    ESP32Encoder::useInternalWeakPullResistors = puType::none;
    for (int m = 0; m < 2; ++m) {
        encoders[m].attachFullQuad(kEncPins[m][0], kEncPins[m][1]);
        encoders[m].setCount(0);
    }
    encoders_ready = true;
}

void servoWriteUs(int us) {
    const std::uint32_t max_duty = (1UL << kServoBits) - 1UL;
    ledcWrite(kServoChannel, static_cast<std::uint32_t>((static_cast<std::uint64_t>(us) * max_duty) / kServoPeriodUs));
}

void servoOff() {
    if (!servo_attached) {
        pinMode(board::kNeckServoPin, OUTPUT);
        digitalWrite(board::kNeckServoPin, LOW);
        return;
    }
    ledcWrite(kServoChannel, 0);
    ledcDetachPin(board::kNeckServoPin);
    pinMode(board::kNeckServoPin, OUTPUT);
    digitalWrite(board::kNeckServoPin, LOW);
    servo_attached = false;
}

void servoOn() {
    if (servo_attached) return;
    ledcSetup(kServoChannel, 50, kServoBits);
    ledcAttachPin(board::kNeckServoPin, kServoChannel);
    servo_attached = true;
}

void audioOff() {
    if (!audio_ready) return;
    i2s_zero_dma_buffer(kAudioPort);
    i2s_driver_uninstall(kAudioPort);
    audio_ready = false;
    const std::uint8_t pins[3] = {board::kI2sBclkPin, board::kI2sLrcPin, board::kI2sDinPin};
    for (auto p : pins) {
        pinMode(p, OUTPUT);
        digitalWrite(p, LOW);
    }
}

void tofOff() {
    for (auto p : board::kTofXshutPins) {
        pinMode(p, OUTPUT);
        digitalWrite(p, LOW);  // VL53L4CD held in shutdown
    }
}

void allOff() {
    motorsOff();
    servoOff();
    audioOff();
    tofOff();
}

bool keyPressed() {
    if (Serial.available() > 0) {
        while (Serial.available() > 0) Serial.read();
        return true;
    }
    return false;
}

// ---------- tests ----------

void testMotor(int m, float duty, std::uint32_t ms) {
    beginMotors();
    beginEncoders();
    duty = bench::clampMotorDuty(duty);
    ms = bench::clampMotorMs(ms);
    if (duty == 0.0f) duty = bench::kMotorDefaultDuty;
    encoders[m].setCount(0);
    const long long other_before = encoders[1 - m].getCount();
    Serial.printf("MOTOR %s duty=%.2f ms=%lu start (press any key to stop)\n", kMotorName[m], duty, (unsigned long)ms);
    const std::uint32_t t0 = millis();
    writeMotor(m, duty);
    bool aborted = false;
    while (millis() - t0 < ms) {
        if (keyPressed()) { aborted = true; break; }
        delay(5);
    }
    writeMotor(m, 0.0f);
    delay(300);  // let the shaft coast to rest before reading
    const long long delta = encoders[m].getCount();
    const long long other = encoders[1 - m].getCount() - other_before;
    motorsOff();
    Serial.printf("RESULT motor=%s duty=%.2f encoder_delta=%lld other_motor_delta=%lld direction=%s%s\n",
                  kMotorName[m], duty, delta, other, bench::encoderDirection(duty, delta),
                  aborted ? " aborted_by_key" : " auto_stopped");
}

void testEncoders(std::uint32_t ms) {
    beginEncoders();
    if (ms == 0 || ms > bench::kLiveMaxMs) ms = 5000;
    for (int m = 0; m < 2; ++m) encoders[m].setCount(0);
    Serial.printf("ENC: turn the wheels by hand for %lu ms (any key ends)\n", (unsigned long)ms);
    const std::uint32_t t0 = millis();
    while (millis() - t0 < ms) {
        if (keyPressed()) break;
        Serial.printf("enc A=%lld B=%lld\n", (long long)encoders[0].getCount(), (long long)encoders[1].getCount());
        delay(250);
    }
    Serial.println(F("ENC done"));
}

void servoRamp(float from_deg, float to_deg, std::uint32_t step_ms) {
    const int steps = 20;
    for (int i = 1; i <= steps; ++i) {
        const float a = from_deg + (to_deg - from_deg) * i / steps;
        servoWriteUs(bench::servoPulseUs(a));
        delay(step_ms);
        if (keyPressed()) return;
    }
}

void testServoCenter() {
    servoOn();
    servoWriteUs(bench::servoPulseUs(0.0f));
    Serial.printf("SERVO center %d us for 1500 ms\n", bench::servoPulseUs(0.0f));
    delay(1500);
    servoOff();
    Serial.println(F("RESULT servo=center pulses_off"));
}

void testServoSweep() {
    servoOn();
    servoWriteUs(bench::servoPulseUs(0.0f));
    Serial.printf("SERVO sweep 0 -> +%.0f -> -%.0f -> 0 deg (any key ends)\n",
                  bench::kServoBenchLimitDeg, bench::kServoBenchLimitDeg);
    delay(800);
    servoRamp(0.0f, bench::kServoBenchLimitDeg, 40);
    delay(300);
    servoRamp(bench::kServoBenchLimitDeg, -bench::kServoBenchLimitDeg, 40);
    delay(300);
    servoRamp(-bench::kServoBenchLimitDeg, 0.0f, 40);
    delay(500);
    servoOff();
    Serial.println(F("RESULT servo=sweep pulses_off"));
}

void testServoAngle(float deg) {
    const float limited = bench::clampServoDeg(deg);
    servoOn();
    servoWriteUs(bench::servoPulseUs(limited));
    Serial.printf("SERVO %.1f deg -> %d us for 1500 ms\n", limited, bench::servoPulseUs(limited));
    delay(1500);
    servoOff();
    Serial.println(F("RESULT servo=angle pulses_off"));
}

void beginImuSpi() {
    if (imu_spi_ready) return;
    SPI.begin(board::kImuSckPin, board::kImuMisoPin, board::kImuMosiPin, board::kImuCsPin);
    pinMode(board::kImuCsPin, OUTPUT);
    digitalWrite(board::kImuCsPin, HIGH);
    pinMode(board::kImuIntPin, INPUT);
    imu_spi_ready = true;
}

std::uint8_t readWhoAmI() {
    beginImuSpi();
    SPI.beginTransaction(SPISettings(1000000, MSBFIRST, SPI_MODE3));
    digitalWrite(board::kImuCsPin, LOW);
    SPI.transfer(kIcmWhoAmIReg | 0x80U);
    const std::uint8_t v = SPI.transfer(0x00);
    digitalWrite(board::kImuCsPin, HIGH);
    SPI.endTransaction();
    return v;
}

void testImuId() {
    const std::uint8_t v = readWhoAmI();
    Serial.printf("RESULT imu_who_am_i=0x%02X expected=0x%02X %s\n", v, kIcmWhoAmIExpected,
                  v == kIcmWhoAmIExpected ? "PASS" : "FAIL");
}

bool beginImu() {
    if (imu_ready) return true;
    beginImuSpi();
    if (imu.begin() < 0) return false;
    imu_ready = imu.setAccelFS(ICM42688::gpm4) >= 0 && imu.setGyroFS(ICM42688::dps500) >= 0
        && imu.setAccelODR(ICM42688::odr200) >= 0 && imu.setGyroODR(ICM42688::odr200) >= 0;
    return imu_ready;
}

void testImuLive(std::uint32_t ms) {
    testImuId();
    if (!beginImu()) {
        Serial.println(F("RESULT imu=FAIL init"));
        return;
    }
    if (ms == 0 || ms > bench::kLiveMaxMs) ms = 5000;
    Serial.printf("IMU live %lu ms (any key ends). Still and flat: |accel| ~1 g\n", (unsigned long)ms);
    const std::uint32_t t0 = millis();
    while (millis() - t0 < ms) {
        if (keyPressed()) break;
        imu.getAGT();
        Serial.printf("accel_g x=%.3f y=%.3f z=%.3f gyro_dps x=%.2f y=%.2f z=%.2f temp_c=%.1f\n",
                      imu.accX(), imu.accY(), imu.accZ(), imu.gyrX(), imu.gyrY(), imu.gyrZ(), imu.temp());
        delay(200);
    }
    Serial.println(F("IMU live done"));
}

void beginWire() {
    if (wire_ready) return;
    Wire.begin(board::kTofSdaPin, board::kTofSclPin);
    Wire.setClock(100000);
    wire_ready = true;
}

int scanBus(const char* label) {
    int found = 0;
    for (std::uint8_t addr = 0x08; addr <= 0x77; ++addr) {
        Wire.beginTransmission(addr);
        if (Wire.endTransmission() == 0) {
            Serial.printf("I2C %s: device at 0x%02X\n", label, addr);
            ++found;
        }
    }
    return found;
}

void testI2cScan() {
    beginWire();
    tofOff();
    delay(10);
    int total = scanBus("all-XSHUT-low");
    for (int i = 0; i < 3; ++i) {
        digitalWrite(board::kTofXshutPins[i], HIGH);
        delay(10);
        char label[24];
        std::snprintf(label, sizeof(label), "ToF%d-only", i);
        total += scanBus(label);
        digitalWrite(board::kTofXshutPins[i], LOW);
        delay(5);
    }
    tofOff();
    Serial.printf("RESULT i2c_scan devices_found=%d (VL53L4CD default address is 0x29; 0 expected if no ToF fitted)\n", total);
}

void testTof() {
    beginWire();
    Wire.setClock(400000);
    tofOff();
    delay(10);
    int ok = 0;
    for (int i = 0; i < 3; ++i) {
        digitalWrite(board::kTofXshutPins[i], HIGH);
        delay(10);
        tof[i].setBus(&Wire);
        tof[i].setTimeout(50);
        bool ready = tof[i].init();
        if (ready) {
            tof[i].setAddress(board::kTofAddresses[i]);
            ready = tof[i].setRangeTiming(20, 25);
        }
        if (!ready) {
            Serial.printf("RESULT tof%d=not_detected\n", i);
            continue;
        }
        tof[i].startContinuous();
        int good = 0;
        std::uint32_t sum = 0;
        const std::uint32_t t0 = millis();
        while (millis() - t0 < 1000) {
            if (tof[i].dataReady()) {
                const std::uint16_t mm = tof[i].read(false);
                if (!tof[i].timeoutOccurred() && tof[i].ranging_data.range_status == 0 && mm > 0) { ++good; sum += mm; }
            }
            delay(25);
        }
        tof[i].stopContinuous();
        ++ok;
        Serial.printf("RESULT tof%d=detected addr=0x%02X valid_samples=%d mean_mm=%lu\n", i,
                      board::kTofAddresses[i], good, (unsigned long)(good ? sum / good : 0));
    }
    tofOff();
    Wire.setClock(100000);
    Serial.printf("RESULT tof detected=%d/3\n", ok);
}

void testBattery() {
    constexpr int kSamples = 32;
    std::uint32_t sum = 0;
    for (int i = 0; i < kSamples; ++i) {
        sum += analogReadMilliVolts(board::kPackVoltageAdcPin);
        delay(2);
    }
    const float pin_mv = static_cast<float>(sum) / kSamples;
    const std::uint32_t pack_mv = bench::packMillivoltsFromPinMillivolts(pin_mv);
    const auto state = bench::classifyPack(pack_mv);
    Serial.printf("RESULT battery adc_pin_mv=%.0f divider_scale=%.4f pack_mv=%lu state=%s\n",
                  pin_mv, bench::kDividerScale, (unsigned long)pack_mv, bench::packStateName(state));
    if (state == bench::PackState::Absent) Serial.println(F("note: no pack voltage seen (normal on USB only with XT30 disconnected)"));
    if (state == bench::PackState::Warn) Serial.println(F("WARNING: pack <= 6.8 V, charge the cells soon"));
    if (state == bench::PackState::Stop) Serial.println(F("WARNING: pack <= 6.4 V, do not run; charge each cell with XTAR"));
    if (state == bench::PackState::Over) Serial.println(F("WARNING: pack > 8.6 V, check divider wiring before continuing"));
}

void testFault() {
    pinMode(board::kDriverFaultPin, INPUT);
    const int v = digitalRead(board::kDriverFaultPin);
    Serial.printf("RESULT drv8833_nfault=%d (%s)\n", v, v == HIGH ? "no fault / pulled up" : "LOW: fault or not pulled up");
}

bool beginAudio() {
    if (audio_ready) return true;
    i2s_config_t c{};
    c.mode = static_cast<i2s_mode_t>(I2S_MODE_MASTER | I2S_MODE_TX);
    c.sample_rate = kAudioRateHz;
    c.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
    c.channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT;
    c.communication_format = I2S_COMM_FORMAT_STAND_I2S;
    c.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
    c.dma_buf_count = 4;
    c.dma_buf_len = 128;
    c.tx_desc_auto_clear = true;
    if (i2s_driver_install(kAudioPort, &c, 0, nullptr) != ESP_OK) return false;
    i2s_pin_config_t p{};
    p.bck_io_num = board::kI2sBclkPin;
    p.ws_io_num = board::kI2sLrcPin;
    p.data_out_num = board::kI2sDinPin;
    p.data_in_num = I2S_PIN_NO_CHANGE;
    if (i2s_set_pin(kAudioPort, &p) != ESP_OK) {
        i2s_driver_uninstall(kAudioPort);
        return false;
    }
    audio_ready = true;
    return true;
}

void testTone(std::uint32_t hz, std::uint32_t ms) {
    hz = bench::clampToneHz(hz == 0 ? bench::kToneDefaultHz : hz);
    ms = bench::clampToneMs(ms);
    if (!beginAudio()) {
        Serial.println(F("RESULT tone=FAIL i2s init"));
        return;
    }
    Serial.printf("TONE %lu Hz %lu ms amplitude=%.2f (any key stops)\n", (unsigned long)hz, (unsigned long)ms, bench::kToneAmplitude);
    constexpr int kBlock = 128;
    std::int16_t buf[kBlock * 2];
    float phase = 0.0f;
    const float step = 2.0f * static_cast<float>(M_PI) * hz / kAudioRateHz;
    const std::int16_t amp = static_cast<std::int16_t>(bench::kToneAmplitude * 32767.0f);
    const std::uint32_t t0 = millis();
    while (millis() - t0 < ms) {
        for (int i = 0; i < kBlock; ++i) {
            const std::int16_t s = static_cast<std::int16_t>(amp * std::sin(phase));
            phase += step;
            if (phase > 2.0f * static_cast<float>(M_PI)) phase -= 2.0f * static_cast<float>(M_PI);
            buf[2 * i] = s;
            buf[2 * i + 1] = s;
        }
        std::size_t written = 0;
        i2s_write(kAudioPort, buf, sizeof(buf), &written, portMAX_DELAY);
        if (keyPressed()) break;
    }
    audioOff();
    Serial.println(F("RESULT tone=done audio_off"));
}

void printPins() {
    Serial.println(F("PINS body (differential2, board_config.h / electrical-design-2026-12-09)"));
    Serial.println(F("  motor A(left) IN1/IN2 GPIO4/5, motor B(right) IN1/IN2 GPIO6/7"));
    Serial.println(F("  encoder A GPIO8/9, encoder B GPIO10/11"));
    Serial.println(F("  servo GPIO12, I2S BCLK/LRC/DIN GPIO13/14/15, DRV8833 nFAULT GPIO17"));
    Serial.println(F("  pack ADC GPIO1 (100k/33k), IMU SCK/MOSI/MISO/CS/INT GPIO16/18/21/2/39"));
    Serial.println(F("  ToF XSHUT GPIO40/41/42, SDA/SCL GPIO47/48"));
}

void printMenu() {
    Serial.println(F("==== AIDA body bench test ===="));
    Serial.println(F("  menu                 show this menu"));
    Serial.println(F("  pins                 print pin map"));
    Serial.println(F("  off | stop           all outputs off (safe state)"));
    Serial.println(F("  ma [duty] [ms]       motor A low-duty spin (duty<=0.30, ms<=3000), negative duty = reverse"));
    Serial.println(F("  mb [duty] [ms]       motor B low-duty spin"));
    Serial.println(F("  enc [ms]             encoder counts while turning wheels by hand"));
    Serial.println(F("  sc                   servo centre (1500 us)"));
    Serial.println(F("  ss                   servo sweep within +-20 deg"));
    Serial.println(F("  sa <deg>             servo go to angle, limited to +-20 deg"));
    Serial.println(F("  imu                  ICM-42688 WHO_AM_I"));
    Serial.println(F("  imul [ms]            IMU live accel/gyro"));
    Serial.println(F("  i2c                  I2C scan on GPIO47/48"));
    Serial.println(F("  tof                  VL53L4CD read (optional; 1/18 demo is no-ToF)"));
    Serial.println(F("  bat                  pack voltage via 100k/33k divider"));
    Serial.println(F("  fault                DRV8833 nFAULT level"));
    Serial.println(F("  tone [hz] [ms]       speaker tone on MAX98357A (quiet, <=2000 ms)"));
    Serial.println(F("Mic is on the XIAO head: use the head bench-test firmware."));
}

void handle(char* cmd) {
    char* save = nullptr;
    char* tok = strtok_r(cmd, " ", &save);
    if (!tok) return;
    for (char* p = tok; *p; ++p) *p = static_cast<char>(std::tolower(static_cast<unsigned char>(*p)));
    const char* a1 = strtok_r(nullptr, " ", &save);
    const char* a2 = strtok_r(nullptr, " ", &save);
    const float f1 = a1 ? std::strtof(a1, nullptr) : 0.0f;
    const std::uint32_t u1 = a1 ? static_cast<std::uint32_t>(std::strtoul(a1, nullptr, 10)) : 0;
    const std::uint32_t u2 = a2 ? static_cast<std::uint32_t>(std::strtoul(a2, nullptr, 10)) : 0;

    if (!std::strcmp(tok, "menu") || !std::strcmp(tok, "help") || !std::strcmp(tok, "?")) printMenu();
    else if (!std::strcmp(tok, "pins")) printPins();
    else if (!std::strcmp(tok, "off") || !std::strcmp(tok, "stop")) { allOff(); Serial.println(F("RESULT all_off")); }
    else if (!std::strcmp(tok, "ma")) testMotor(0, a1 ? f1 : bench::kMotorDefaultDuty, u2);
    else if (!std::strcmp(tok, "mb")) testMotor(1, a1 ? f1 : bench::kMotorDefaultDuty, u2);
    else if (!std::strcmp(tok, "enc")) testEncoders(u1);
    else if (!std::strcmp(tok, "sc")) testServoCenter();
    else if (!std::strcmp(tok, "ss")) testServoSweep();
    else if (!std::strcmp(tok, "sa")) testServoAngle(f1);
    else if (!std::strcmp(tok, "imu")) testImuId();
    else if (!std::strcmp(tok, "imul")) testImuLive(u1);
    else if (!std::strcmp(tok, "i2c")) testI2cScan();
    else if (!std::strcmp(tok, "tof")) testTof();
    else if (!std::strcmp(tok, "bat")) testBattery();
    else if (!std::strcmp(tok, "fault")) testFault();
    else if (!std::strcmp(tok, "tone")) testTone(u1, u2);
    else Serial.println(F("unknown command; type menu"));
    allOff();
}

}  // namespace

void setup() {
    // Safe state before anything else: motor inputs low, servo and I2S low,
    // ToF held in shutdown.
    motorsOff();
    servoOff();
    const std::uint8_t audio_pins[3] = {board::kI2sBclkPin, board::kI2sLrcPin, board::kI2sDinPin};
    for (auto p : audio_pins) {
        pinMode(p, OUTPUT);
        digitalWrite(p, LOW);
    }
    tofOff();
    pinMode(board::kDriverFaultPin, INPUT);
    analogReadResolution(12);
    analogSetPinAttenuation(board::kPackVoltageAdcPin, ADC_11db);

    Serial.begin(115200);
    const std::uint32_t t0 = millis();
    while (!Serial && millis() - t0 < 3000) delay(10);
    delay(200);
    Serial.println(F("AIDA body bench test ready. All outputs OFF."));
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
