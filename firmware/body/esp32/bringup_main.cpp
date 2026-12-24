#include <Arduino.h>
#include <ESP32Encoder.h>
#include <ICM42688.h>
#include <SPI.h>
#include <VL53L4CD.h>
#include <Wire.h>

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "../../common/bringup_report.h"
#include "bringup_config.h"
#include "esp32_head_link.h"

namespace {

using aida::body::bringup::kDriveWheelCount;
using aida::body::bringup::kTofCount;

constexpr long long kEncoderMotionThresholdCounts = 20;
constexpr std::uint32_t kMaxTestDurationMs = 5000;
constexpr std::uint8_t kServoLedcChannel = 7;
constexpr std::uint32_t kServoPwmFrequencyHz = 50;
constexpr std::uint8_t kServoPwmResolutionBits = 14;
constexpr std::uint32_t kServoPeriodUs = 20000;
constexpr std::uint8_t kIcm42688WhoAmIRegister = 0x75;
constexpr std::uint8_t kIcm42688ExpectedWhoAmI = 0x47;

std::array<ESP32Encoder, kDriveWheelCount> encoders;
std::array<VL53L4CD, kTofCount> tof;
std::array<bool, kTofCount> tof_ready{};
ICM42688 imu(SPI, aida::body::bringup::kImuCsPin);
bool motors_ready = false;
bool encoders_ready = false;
bool imu_ready = false;
bool tof_initialized = false;
bool servo_ready = false;
char serial_line[96];
std::size_t serial_length = 0;

const char* signed_config_value(int sign) {
    return sign < 0 ? "-1" : "+1";
}

void print_line(const char* line) {
    Serial.println(line);
}

void print_result(const aida::bringup::BringupResult& result) {
    char line[256];
    if (aida::bringup::format_bringup_result(result, line, sizeof(line))) {
        print_line(line);
    }
}

void print_calibration_hint(const char* test, const char* key, const char* value, const char* evidence) {
    char line[256];
    if (aida::bringup::format_calibration_hint("body", test, key, value, evidence, line, sizeof(line))) {
        print_line(line);
    }
}

float clamped(float value, float minimum, float maximum) {
    return value < minimum ? minimum : (value > maximum ? maximum : value);
}

void write_servo_pulse(int pulse_us) {
    const int clamped_pulse = static_cast<int>(clamped(
        static_cast<float>(pulse_us),
        static_cast<float>(aida::body::bringup::kNeckServoMinPulseUs),
        static_cast<float>(aida::body::bringup::kNeckServoMaxPulseUs)
    ));
    const std::uint32_t max_duty = (1UL << kServoPwmResolutionBits) - 1UL;
    const std::uint32_t duty = static_cast<std::uint32_t>(
        (static_cast<std::uint64_t>(clamped_pulse) * max_duty) / kServoPeriodUs
    );
    ledcWrite(kServoLedcChannel, duty);
}

int neck_center_pulse_us() {
    return aida::body::bringup::kNeckServoCenterPulseUs + aida::body::bringup::kNeckServoZeroOffsetPulseUs;
}

bool begin_motors() {
    if (motors_ready) {
        return true;
    }
    for (std::size_t index = 0; index < kDriveWheelCount; ++index) {
        const auto pins = aida::body::bringup::kMotorPins[index];
        pinMode(pins.in1, OUTPUT);
        pinMode(pins.in2, OUTPUT);
        digitalWrite(pins.in1, LOW);
        digitalWrite(pins.in2, LOW);
        ledcSetup(index * 2, aida::body::bringup::kPwmFrequencyHz, aida::body::bringup::kPwmResolutionBits);
        ledcSetup(index * 2 + 1, aida::body::bringup::kPwmFrequencyHz, aida::body::bringup::kPwmResolutionBits);
        ledcAttachPin(pins.in1, index * 2);
        ledcAttachPin(pins.in2, index * 2 + 1);
    }
    motors_ready = true;
    return true;
}

bool begin_encoders() {
    if (encoders_ready) {
        return true;
    }
    ESP32Encoder::useInternalWeakPullResistors = puType::none;
    for (std::size_t index = 0; index < kDriveWheelCount; ++index) {
        const auto pins = aida::body::bringup::kEncoderPins[index];
        encoders[index].attachFullQuad(pins.a, pins.b);
        encoders[index].setCount(0);
        if (!encoders[index].isAttached()) {
            Serial.println(F("error encoder attach failed"));
            return false;
        }
    }
    encoders_ready = true;
    return true;
}

bool begin_imu() {
    if (imu_ready) {
        return true;
    }
    SPI.begin(
        aida::body::bringup::kImuSckPin,
        aida::body::bringup::kImuMisoPin,
        aida::body::bringup::kImuMosiPin,
        aida::body::bringup::kImuCsPin
    );
    pinMode(aida::body::bringup::kImuIntPin, INPUT);
    if (imu.begin() < 0) {
        Serial.println(F("error ICM42688 begin failed"));
        return false;
    }
    const bool configured = imu.setAccelFS(ICM42688::gpm4) >= 0
        && imu.setGyroFS(ICM42688::dps500) >= 0
        && imu.setAccelODR(ICM42688::odr200) >= 0
        && imu.setGyroODR(ICM42688::odr200) >= 0
        && imu.setFilters(true, true) >= 0;
    if (!configured) {
        Serial.println(F("error ICM42688 configuration failed"));
        return false;
    }
    imu_ready = true;
    return true;
}

std::uint8_t read_imu_whoami() {
    SPI.beginTransaction(SPISettings(1000000, MSBFIRST, SPI_MODE3));
    digitalWrite(aida::body::bringup::kImuCsPin, LOW);
    SPI.transfer(kIcm42688WhoAmIRegister | 0x80U);
    const std::uint8_t value = SPI.transfer(0x00);
    digitalWrite(aida::body::bringup::kImuCsPin, HIGH);
    SPI.endTransaction();
    return value;
}

bool begin_tof() {
    if (tof_initialized) {
        return true;
    }
    Wire.begin(aida::body::bringup::kTofSdaPin, aida::body::bringup::kTofSclPin);
    Wire.setClock(400000);
    for (std::uint8_t pin : aida::body::bringup::kTofXshutPins) {
        pinMode(pin, OUTPUT);
        digitalWrite(pin, LOW);
    }
    delay(10);
    for (std::size_t index = 0; index < kTofCount; ++index) {
        digitalWrite(aida::body::bringup::kTofXshutPins[index], HIGH);
        delay(10);
        tof[index].setBus(&Wire);
        tof[index].setTimeout(30);
        tof_ready[index] = tof[index].init();
        if (tof_ready[index]) {
            tof[index].setAddress(aida::body::bringup::kTofAddresses[index]);
            tof_ready[index] = tof[index].setRangeTiming(20, 25);
        }
        if (tof_ready[index]) {
            tof[index].startContinuous();
        }
    }
    tof_initialized = true;
    return true;
}

bool begin_servo() {
    if (servo_ready) {
        return true;
    }
    if (ledcSetup(kServoLedcChannel, kServoPwmFrequencyHz, kServoPwmResolutionBits) != kServoPwmFrequencyHz) {
        Serial.println(F("error servo pwm init failed"));
        return false;
    }
    ledcAttachPin(aida::body::bringup::kNeckServoPin, kServoLedcChannel);
    write_servo_pulse(neck_center_pulse_us());
    servo_ready = true;
    return true;
}

void write_pwm_channel(std::uint8_t channel, float duty) {
    constexpr float kPwmMax = static_cast<float>((1U << aida::body::bringup::kPwmResolutionBits) - 1U);
    const float limited = clamped(duty, 0.0f, aida::body::bringup::kMaxDuty);
    ledcWrite(channel, static_cast<std::uint32_t>(limited * kPwmMax + 0.5f));
}

void write_motor(std::size_t index, float duty) {
    const float signed_duty = clamped(duty, -aida::body::bringup::kMaxDuty, aida::body::bringup::kMaxDuty)
        * aida::body::bringup::kMotorDirectionSign[index];
    write_pwm_channel(static_cast<std::uint8_t>(index * 2), signed_duty > 0.0f ? signed_duty : 0.0f);
    write_pwm_channel(static_cast<std::uint8_t>(index * 2 + 1), signed_duty < 0.0f ? -signed_duty : 0.0f);
}

void stop_motors() {
    if (!motors_ready) {
        return;
    }
    for (std::size_t index = 0; index < kDriveWheelCount; ++index) {
        write_motor(index, 0.0f);
    }
}

long long encoder_count(std::size_t index) {
    return static_cast<long long>(encoders[index].getCount());
}

bool parse_wheel_index(const char* text, std::size_t* index) {
    if (text == nullptr || index == nullptr) {
        return false;
    }
    if (std::strcmp(text, "left") == 0 || std::strcmp(text, "l") == 0) {
        *index = 0;
        return true;
    }
    if (std::strcmp(text, "right") == 0 || std::strcmp(text, "r") == 0) {
        *index = 1;
        return true;
    }
    const unsigned long value = std::strtoul(text, nullptr, 10);
    if (value >= kDriveWheelCount) {
        return false;
    }
    *index = static_cast<std::size_t>(value);
    return true;
}

std::uint32_t parse_duration(const char* text, std::uint32_t fallback) {
    if (text == nullptr) {
        return fallback;
    }
    return static_cast<std::uint32_t>(std::min<unsigned long>(
        std::strtoul(text, nullptr, 10),
        static_cast<unsigned long>(kMaxTestDurationMs)
    ));
}

bool completed_line_is_stop() {
    serial_line[serial_length] = '\0';
    char* start = serial_line;
    while (std::isspace(static_cast<unsigned char>(*start))) {
        ++start;
    }
    char* end = start + std::strlen(start);
    while (end > start && std::isspace(static_cast<unsigned char>(*(end - 1)))) {
        --end;
    }
    *end = '\0';
    for (char* cursor = start; *cursor != '\0'; ++cursor) {
        *cursor = static_cast<char>(std::tolower(static_cast<unsigned char>(*cursor)));
    }
    return std::strcmp(start, "stop") == 0;
}

bool poll_serial_stop() {
    bool stop_requested = false;
    while (Serial.available() > 0) {
        const char value = static_cast<char>(Serial.read());
        if (value == '\r') {
            continue;
        }
        if (value == '\n') {
            stop_requested = stop_requested || completed_line_is_stop();
            serial_length = 0;
            continue;
        }
        if (serial_length + 1 >= sizeof(serial_line)) {
            serial_length = 0;
            continue;
        }
        serial_line[serial_length++] = value;
    }
    return stop_requested;
}

bool wait_or_stop(std::uint32_t duration_ms) {
    const std::uint32_t started_ms = millis();
    while (static_cast<std::uint32_t>(millis() - started_ms) < duration_ms) {
        if (poll_serial_stop()) {
            Serial.println(F("ok stop"));
            return true;
        }
        delay(10);
    }
    return false;
}

void print_help() {
    Serial.println(F("commands: PINS | MOTOR <left|right|0|1> [duty] [ms] | ENCODER <left|right|0|1> [ms] | IMU [ms] | TOF <0|1|2|all> | SERVO [deg] [ms] | STOP | HELP"));
}

void print_pins() {
    for (std::size_t index = 0; index < kDriveWheelCount; ++index) {
        Serial.print(F("BRINGUP_PIN node=body wheel="));
        Serial.print(aida::body::bringup::kWheelLabels[index]);
        Serial.print(F(" motor_in="));
        Serial.print(aida::body::bringup::kMotorPins[index].in1);
        Serial.print(',');
        Serial.print(aida::body::bringup::kMotorPins[index].in2);
        Serial.print(F(" encoder_ab="));
        Serial.print(aida::body::bringup::kEncoderPins[index].a);
        Serial.print(',');
        Serial.println(aida::body::bringup::kEncoderPins[index].b);
    }
    Serial.print(F("BRINGUP_PIN node=body neck_servo gpio="));
    Serial.println(aida::body::bringup::kNeckServoPin);
    Serial.print(F("BRINGUP_PIN node=body imu spi_sck_miso_mosi_cs_int="));
    Serial.print(aida::body::bringup::kImuSckPin);
    Serial.print(',');
    Serial.print(aida::body::bringup::kImuMisoPin);
    Serial.print(',');
    Serial.print(aida::body::bringup::kImuMosiPin);
    Serial.print(',');
    Serial.print(aida::body::bringup::kImuCsPin);
    Serial.print(',');
    Serial.println(aida::body::bringup::kImuIntPin);
    Serial.print(F("BRINGUP_PIN node=body tof i2c_sda_scl="));
    Serial.print(aida::body::bringup::kTofSdaPin);
    Serial.print(',');
    Serial.print(aida::body::bringup::kTofSclPin);
    Serial.print(F(" xshut="));
    for (std::size_t index = 0; index < kTofCount; ++index) {
        if (index != 0) Serial.print(',');
        Serial.print(aida::body::bringup::kTofXshutPins[index]);
    }
    Serial.println();
}

void run_motor_test(std::size_t index, float duty, std::uint32_t duration_ms) {
    if (!begin_motors() || !begin_encoders()) {
        print_result({"body", "motor", static_cast<int>(index), aida::bringup::WiringStatus::kFail, 0, 0,
                      aida::bringup::DirectionStatus::kNotApplicable, "", "", "init_failed"});
        return;
    }
    duration_ms = std::max<std::uint32_t>(200, duration_ms);
    const long long start = encoder_count(index);
    write_motor(index, duty);
    wait_or_stop(duration_ms);
    write_motor(index, 0.0f);
    delay(50);
    const long long delta = encoder_count(index) - start;
    const int measured_sign = aida::bringup::sign_from_delta(delta, kEncoderMotionThresholdCounts);
    const int configured_sign = aida::body::bringup::kEncoderDirectionSign[index] < 0.0f ? -1 : 1;

    char detail[96];
    std::snprintf(detail, sizeof(detail), "encoder_delta=%+lld,duty=%+.2f", delta, static_cast<double>(duty));
    char calibration_key[64];
    std::snprintf(calibration_key, sizeof(calibration_key), "kEncoderDirectionSign[%u]", static_cast<unsigned>(index));
    print_result({"body", "motor", static_cast<int>(index), aida::bringup::wiring_from_delta(delta, kEncoderMotionThresholdCounts),
                  measured_sign, configured_sign, aida::bringup::direction_from_signs(measured_sign, configured_sign),
                  calibration_key, signed_config_value(measured_sign == 0 ? configured_sign : measured_sign), detail});

    std::snprintf(calibration_key, sizeof(calibration_key), "kMotorDirectionSign[%u]", static_cast<unsigned>(index));
    print_calibration_hint("motor", calibration_key, signed_config_value(configured_sign), "visual_positive_rotation_required");
    print_calibration_hint("motor", "kEncoderCountsPerOutputRevolution", "1400", "measure_one_output_revolution");
}

void run_encoder_test(std::size_t index, std::uint32_t duration_ms) {
    if (!begin_encoders()) {
        print_result({"body", "encoder", static_cast<int>(index), aida::bringup::WiringStatus::kFail, 0, 0,
                      aida::bringup::DirectionStatus::kNotApplicable, "", "", "init_failed"});
        return;
    }
    Serial.print(F("BRINGUP_PROMPT rotate "));
    Serial.print(aida::body::bringup::kWheelLabels[index]);
    Serial.println(F(" wheel positive by hand now"));
    const long long start = encoder_count(index);
    delay(duration_ms);
    const long long delta = encoder_count(index) - start;
    const int measured_sign = aida::bringup::sign_from_delta(delta, kEncoderMotionThresholdCounts);
    const int configured_sign = aida::body::bringup::kEncoderDirectionSign[index] < 0.0f ? -1 : 1;
    char detail[80];
    std::snprintf(detail, sizeof(detail), "encoder_delta=%+lld", delta);
    char calibration_key[64];
    std::snprintf(calibration_key, sizeof(calibration_key), "kEncoderDirectionSign[%u]", static_cast<unsigned>(index));
    print_result({"body", "encoder", static_cast<int>(index), aida::bringup::wiring_from_delta(delta, kEncoderMotionThresholdCounts),
                  measured_sign, configured_sign, aida::bringup::direction_from_signs(measured_sign, configured_sign),
                  calibration_key, signed_config_value(measured_sign == 0 ? configured_sign : measured_sign), detail});
}

void run_imu_test(std::uint32_t duration_ms) {
    if (!begin_imu()) {
        print_result({"body", "imu", -1, aida::bringup::WiringStatus::kFail, 0, 0,
                      aida::bringup::DirectionStatus::kNotApplicable, "", "", "init_failed"});
        return;
    }
    const std::uint8_t whoami = read_imu_whoami();
    std::array<float, 3> accel_sum{};
    std::array<float, 3> gyro_sum{};
    std::array<float, 3> gyro_peak{};
    unsigned samples = 0;
    const std::uint32_t started_ms = millis();
    while (static_cast<std::uint32_t>(millis() - started_ms) < duration_ms) {
        if (imu.getAGT() >= 0) {
            const std::array<float, 3> accel{imu.accX(), imu.accY(), imu.accZ()};
            const std::array<float, 3> gyro{imu.gyrX(), imu.gyrY(), imu.gyrZ()};
            for (std::size_t axis = 0; axis < 3; ++axis) {
                accel_sum[axis] += accel[axis];
                gyro_sum[axis] += gyro[axis];
                if (std::fabs(gyro[axis]) > std::fabs(gyro_peak[axis])) {
                    gyro_peak[axis] = gyro[axis];
                }
            }
            ++samples;
        }
        delay(10);
    }
    if (samples == 0) {
        print_result({"body", "imu", -1, aida::bringup::WiringStatus::kFail, 0, 0,
                      aida::bringup::DirectionStatus::kNotApplicable, "", "", "no_samples"});
        return;
    }
    std::array<float, 3> accel_mean{};
    std::array<float, 3> gyro_mean{};
    for (std::size_t axis = 0; axis < 3; ++axis) {
        accel_mean[axis] = accel_sum[axis] / samples;
        gyro_mean[axis] = gyro_sum[axis] / samples;
    }
    Serial.print(F("BRINGUP_SAMPLE test=imu accel_raw_g="));
    Serial.print(accel_mean[0], 4);
    Serial.print(',');
    Serial.print(accel_mean[1], 4);
    Serial.print(',');
    Serial.print(accel_mean[2], 4);
    Serial.print(F(" gyro_mean_dps="));
    Serial.print(gyro_mean[0], 3);
    Serial.print(',');
    Serial.print(gyro_mean[1], 3);
    Serial.print(',');
    Serial.print(gyro_mean[2], 3);
    Serial.print(F(" gyro_peak_dps="));
    Serial.print(gyro_peak[0], 1);
    Serial.print(',');
    Serial.print(gyro_peak[1], 1);
    Serial.print(',');
    Serial.println(gyro_peak[2], 1);

    const aida::bringup::AxisSelection gravity = aida::bringup::dominant_axis(accel_mean, 0.65f);
    const float gravity_mg = gravity.magnitude * 1000.0f;
    const bool wiring_ok = whoami == kIcm42688ExpectedWhoAmI && gravity.valid && gravity_mg > 800.0f && gravity_mg < 1200.0f;
    const bool z_matches = gravity.valid && gravity.axis == aida::body::bringup::kImuAccelAxisZ
        && gravity.sign == aida::body::bringup::kImuAccelSignZ;
    char detail[112];
    std::snprintf(
        detail,
        sizeof(detail),
        "whoami=0x%02x,gravity_mg=%.0f,dominant_axis=%d",
        static_cast<unsigned>(whoami),
        static_cast<double>(gravity_mg),
        gravity.axis
    );
    char axis_value[8];
    std::snprintf(axis_value, sizeof(axis_value), "%d", aida::body::bringup::kImuAccelAxisZ);
    print_result({"body", "imu", -1, wiring_ok ? aida::bringup::WiringStatus::kOk : aida::bringup::WiringStatus::kFail,
                  gravity.sign, aida::body::bringup::kImuAccelSignZ,
                  z_matches ? aida::bringup::DirectionStatus::kMatch : aida::bringup::DirectionStatus::kMismatch,
                  "kImuAccelAxisZ", axis_value, detail});

    char value[16];
    std::snprintf(value, sizeof(value), "%d", gravity.valid ? gravity.axis : -1);
    print_calibration_hint("imu", "kImuAccelAxisZ", value, "gravity_dominant_axis_when_level");
    print_calibration_hint("imu", "kImuAccelSignZ", signed_config_value(gravity.sign == 0 ? 1 : gravity.sign), "up_is_positive_z");
    print_calibration_hint("imu", "kImuGyroAxisZ", "match_accel_z_after_yaw_rotation", "rotate_body_positive_yaw");
}

void run_tof_test_one(std::size_t index) {
    if (!begin_tof()) {
        return;
    }
    if (!tof_ready[index]) {
        print_result({"body", "tof", static_cast<int>(index), aida::bringup::WiringStatus::kFail, 0, 0,
                      aida::bringup::DirectionStatus::kNotApplicable, "kTofAddresses", "", "init_failed"});
        return;
    }
    std::uint16_t range_mm = 0;
    bool valid = false;
    unsigned status = 255;
    const std::uint32_t started_ms = millis();
    while (static_cast<std::uint32_t>(millis() - started_ms) < 700) {
        if (tof[index].dataReady()) {
            range_mm = tof[index].read(false);
            status = tof[index].ranging_data.range_status;
            valid = !tof[index].timeoutOccurred() && status == 0 && range_mm > 0;
            if (valid) {
                break;
            }
        }
        delay(10);
    }
    char detail[96];
    std::snprintf(detail, sizeof(detail), "label=%s,range_mm=%u,range_status=%u",
                  aida::body::bringup::kTofLabels[index], static_cast<unsigned>(range_mm), status);
    char key[64];
    std::snprintf(key, sizeof(key), "kTofAddresses[%u]", static_cast<unsigned>(index));
    char value[16];
    std::snprintf(value, sizeof(value), "0x%02x", static_cast<unsigned>(aida::body::bringup::kTofAddresses[index]));
    print_result({"body", "tof", static_cast<int>(index), valid ? aida::bringup::WiringStatus::kOk : aida::bringup::WiringStatus::kFail,
                  0, 0, aida::bringup::DirectionStatus::kNotApplicable, key, value, detail});
    print_calibration_hint("tof", "edge_trigger_mm", "measure_table_edge", "record_table_and_edge_distances");
}

void run_servo_test(float angle_deg, std::uint32_t hold_ms) {
    if (!begin_servo()) {
        print_result({"body", "neck_servo", -1, aida::bringup::WiringStatus::kFail, 0, 0,
                      aida::bringup::DirectionStatus::kNotApplicable, "", "", "init_failed"});
        return;
    }
    const int pulse = aida::bringup::servo_pulse_us_for_angle(
        angle_deg,
        aida::body::bringup::kNeckServoMinAngleDeg,
        aida::body::bringup::kNeckServoMaxAngleDeg,
        aida::body::bringup::kNeckServoCenterPulseUs,
        aida::body::bringup::kNeckServoPulseUsPerDegree,
        aida::body::bringup::kNeckServoDirectionSign,
        aida::body::bringup::kNeckServoZeroOffsetPulseUs
    );
    write_servo_pulse(neck_center_pulse_us());
    const bool stopped_before_motion = wait_or_stop(300);
    if (!stopped_before_motion) {
        write_servo_pulse(pulse);
        wait_or_stop(std::max<std::uint32_t>(300, hold_ms));
    }
    write_servo_pulse(neck_center_pulse_us());

    char detail[96];
    std::snprintf(detail, sizeof(detail), "commanded_deg=%+.1f,pulse_us=%d", static_cast<double>(angle_deg), pulse);
    print_result({"body", "neck_servo", -1, aida::bringup::WiringStatus::kObserve,
                  0, aida::body::bringup::kNeckServoDirectionSign, aida::bringup::DirectionStatus::kObserve,
                  "kNeckServoDirectionSign", signed_config_value(aida::body::bringup::kNeckServoDirectionSign), detail});
    print_calibration_hint("neck_servo", "kNeckServoZeroOffsetPulseUs", "measure_center_error_us", "command_SERVO_0_and_compare_center");
    print_calibration_hint("neck_servo", "kNeckServoPulseUsPerDegree", "measure_us_per_degree", "compare_plus_and_minus_30deg");
}

void handle_serial_line(char* line) {
    for (char* cursor = line; *cursor != '\0'; ++cursor) {
        *cursor = static_cast<char>(std::tolower(static_cast<unsigned char>(*cursor)));
    }
    char* command = std::strtok(line, " \t");
    if (command == nullptr) {
        return;
    }

    if (std::strcmp(command, "pins") == 0) {
        print_pins();
        return;
    }
    if (std::strcmp(command, "motor") == 0) {
        std::size_t index = 0;
        if (!parse_wheel_index(std::strtok(nullptr, " \t"), &index)) {
            Serial.println(F("error usage: MOTOR <left|right|0|1> [duty] [ms]"));
            return;
        }
        const char* duty_text = std::strtok(nullptr, " \t");
        const float duty = duty_text == nullptr ? 0.20f : clamped(static_cast<float>(std::atof(duty_text)), -0.35f, 0.35f);
        run_motor_test(index, duty, parse_duration(std::strtok(nullptr, " \t"), 800));
        return;
    }
    if (std::strcmp(command, "encoder") == 0) {
        std::size_t index = 0;
        if (!parse_wheel_index(std::strtok(nullptr, " \t"), &index)) {
            Serial.println(F("error usage: ENCODER <left|right|0|1> [ms]"));
            return;
        }
        run_encoder_test(index, parse_duration(std::strtok(nullptr, " \t"), 2000));
        return;
    }
    if (std::strcmp(command, "imu") == 0) {
        run_imu_test(parse_duration(std::strtok(nullptr, " \t"), 1500));
        return;
    }
    if (std::strcmp(command, "tof") == 0) {
        const char* index_text = std::strtok(nullptr, " \t");
        if (index_text == nullptr || std::strcmp(index_text, "all") == 0) {
            for (std::size_t index = 0; index < kTofCount; ++index) {
                run_tof_test_one(index);
            }
            return;
        }
        const unsigned long index = std::strtoul(index_text, nullptr, 10);
        if (index >= kTofCount) {
            Serial.println(F("error usage: TOF <0|1|2|all>"));
            return;
        }
        run_tof_test_one(static_cast<std::size_t>(index));
        return;
    }
    if (std::strcmp(command, "servo") == 0) {
        const char* angle_text = std::strtok(nullptr, " \t");
        const float angle = angle_text == nullptr ? 25.0f : clamped(
            static_cast<float>(std::atof(angle_text)),
            aida::body::bringup::kNeckServoMinAngleDeg,
            aida::body::bringup::kNeckServoMaxAngleDeg
        );
        run_servo_test(angle, parse_duration(std::strtok(nullptr, " \t"), 700));
        return;
    }
    if (std::strcmp(command, "stop") == 0) {
        stop_motors();
        if (begin_servo()) {
            write_servo_pulse(neck_center_pulse_us());
        }
        Serial.println(F("ok stop"));
        return;
    }
    if (std::strcmp(command, "help") == 0) {
        print_help();
        return;
    }
    Serial.println(F("error unknown command"));
    print_help();
}

void process_serial() {
    while (Serial.available() > 0) {
        const char value = static_cast<char>(Serial.read());
        if (value == '\r') {
            continue;
        }
        if (value == '\n') {
            serial_line[serial_length] = '\0';
            handle_serial_line(serial_line);
            serial_length = 0;
            continue;
        }
        if (serial_length + 1 >= sizeof(serial_line)) {
            serial_length = 0;
            continue;
        }
        serial_line[serial_length++] = value;
    }
}

}  // namespace

namespace {
aida::body::head_link::Esp32HeadLink head_link;
}  // namespace

void setup() {
    Serial.begin(115200);
    delay(200);
    Serial.println(F("aida body bringup ready"));
    if (head_link.begin()) {
        Serial.println(F("head link ready"));
    } else if (head_link.enabled()) {
        Serial.print(F("warn head link not started: "));
        Serial.println(head_link.lastError() != nullptr ? head_link.lastError() : "unknown");
    }
    Serial.println(F("warning remove the shell and keep wheels clear before MOTOR tests"));
    print_help();
}

void loop() {
    process_serial();
    head_link.service(millis());
    delay(2);
}
