#include "esp32_board_hal.h"

#include <SPI.h>
#include <Wire.h>

#include "board_config.h"

namespace aida::body {
namespace {

constexpr std::uint32_t kPwmMax = (1U << board::kPwmResolutionBits) - 1U;
constexpr std::uint32_t kTofStaleMs = 100;
constexpr std::uint32_t kImuIdentityCheckMs = 20;
constexpr std::uint8_t kIcm42688WhoAmIRegister = 0x75;
constexpr std::uint8_t kIcm42688ExpectedWhoAmI = 0x47;
constexpr float kGravityMetersPerSecond2 = 9.80665f;
constexpr float kDegreesToRadians = 3.14159265358979323846f / 180.0f;

float selectAxis(const float (&values)[3], int axis) {
    return values[axis];
}

}  // namespace

Esp32BoardHal::Esp32BoardHal()
    : imu_(SPI, board::kImuCsPin) {}

bool Esp32BoardHal::begin() {
    const bool motors = beginMotors();
    const bool encoders = beginEncoders();
    const bool imu = beginImu();
#if defined(AIDA_DISABLE_TOF_SAFETY)
    const bool tof = true;
#else
    const bool tof = beginTof();
#endif
    return motors && encoders && imu && tof;
}

std::uint32_t Esp32BoardHal::micros() {
    return ::micros();
}

bool Esp32BoardHal::beginMotors() {
    for (std::size_t index = 0; index < board::kActiveWheelCount; ++index) {
        const board::MotorPins pins = board::kMotorPins[index];
        pinMode(pins.in1, OUTPUT);
        pinMode(pins.in2, OUTPUT);
        digitalWrite(pins.in1, LOW);
        digitalWrite(pins.in2, LOW);
        ledcSetup(index * 2, board::kPwmFrequencyHz, board::kPwmResolutionBits);
        ledcSetup(index * 2 + 1, board::kPwmFrequencyHz, board::kPwmResolutionBits);
        ledcAttachPin(pins.in1, index * 2);
        ledcAttachPin(pins.in2, index * 2 + 1);
    }
    last_error_ = nullptr;
    return true;
}

bool Esp32BoardHal::beginEncoders() {
    ESP32Encoder::useInternalWeakPullResistors = puType::none;
    for (std::size_t index = 0; index < board::kActiveWheelCount; ++index) {
        const board::EncoderPins pins = board::kEncoderPins[index];
        encoders_[index].attachFullQuad(pins.a, pins.b);
        encoders_[index].setCount(0);
        if (!encoders_[index].isAttached()) {
            last_error_ = "encoder attach failed";
            encoders_ready_ = false;
            return false;
        }
    }
    encoders_ready_ = true;
    return true;
}

bool Esp32BoardHal::beginImu() {
    SPI.begin(board::kImuSckPin, board::kImuMisoPin, board::kImuMosiPin, board::kImuCsPin);
    pinMode(board::kImuIntPin, INPUT);
    if (imu_.begin() < 0) {
        last_error_ = "ICM42688 begin failed";
        imu_ready_ = false;
        return false;
    }
    bool ok = imu_.setAccelFS(ICM42688::gpm4) >= 0
        && imu_.setGyroFS(ICM42688::dps500) >= 0
        && imu_.setAccelODR(ICM42688::odr200) >= 0
        && imu_.setGyroODR(ICM42688::odr200) >= 0
        && imu_.setFilters(true, true) >= 0;
    if (!ok) {
        last_error_ = "ICM42688 configuration failed";
        imu_ready_ = false;
        return false;
    }
    imu_identity_valid_ = readImuWhoAmI() == kIcm42688ExpectedWhoAmI;
    imu_last_identity_check_ms_ = millis();
    if (!imu_identity_valid_) {
        last_error_ = "ICM42688 identity check failed";
        imu_ready_ = false;
        return false;
    }
    imu_ready_ = true;
    return true;
}

std::uint8_t Esp32BoardHal::readImuWhoAmI() {
    SPI.beginTransaction(SPISettings(1000000, MSBFIRST, SPI_MODE3));
    digitalWrite(board::kImuCsPin, LOW);
    SPI.transfer(kIcm42688WhoAmIRegister | 0x80U);
    const std::uint8_t value = SPI.transfer(0x00);
    digitalWrite(board::kImuCsPin, HIGH);
    SPI.endTransaction();
    return value;
}

bool Esp32BoardHal::beginTof() {
    Wire.begin(board::kTofSdaPin, board::kTofSclPin);
    Wire.setClock(400000);
    for (std::uint8_t pin : board::kTofXshutPins) {
        pinMode(pin, OUTPUT);
        digitalWrite(pin, LOW);
    }
    delay(10);

    bool all_ready = true;
    for (std::size_t index = 0; index < kTofCount; ++index) {
        digitalWrite(board::kTofXshutPins[index], HIGH);
        delay(10);
        tof_[index].setBus(&Wire);
        tof_[index].setTimeout(30);
        if (!tof_[index].init()) {
            all_ready = false;
            continue;
        }
        tof_[index].setAddress(board::kTofAddresses[index]);
        if (!tof_[index].setRangeTiming(20, 25)) {
            all_ready = false;
            continue;
        }
        tof_[index].startContinuous();
        tof_last_samples_[index] = {0, false};
        tof_last_update_ms_[index] = millis();
    }
    if (!all_ready) {
        last_error_ = "VL53L4CD initialization failed";
        tof_ready_ = false;
        return false;
    }
    tof_ready_ = true;
    return true;
}

bool Esp32BoardHal::readEncoderCounts(WheelArray<std::int64_t>& counts) {
    if (!encoders_ready_) {
        return false;
    }
    for (std::size_t index = 0; index < board::kActiveWheelCount; ++index) {
        counts[index] = encoders_[index].getCount();
    }
    return true;
}

bool Esp32BoardHal::readImu(ImuSample& sample) {
    const std::uint32_t now_ms = millis();
    if (now_ms - imu_last_identity_check_ms_ >= kImuIdentityCheckMs) {
        imu_last_identity_check_ms_ = now_ms;
        imu_identity_valid_ = readImuWhoAmI() == kIcm42688ExpectedWhoAmI;
    }
    if (!imu_ready_ || !imu_identity_valid_ || imu_.getAGT() < 0) {
        sample.valid = false;
        return false;
    }
    const float accel_g[3] = {imu_.accX(), imu_.accY(), imu_.accZ()};
    const float gyro_dps[3] = {imu_.gyrX(), imu_.gyrY(), imu_.gyrZ()};
    sample.accel_m_s2 = {
        selectAxis(accel_g, board::kImuAccelAxisX) * board::kImuAccelSignX * kGravityMetersPerSecond2,
        selectAxis(accel_g, board::kImuAccelAxisY) * board::kImuAccelSignY * kGravityMetersPerSecond2,
        selectAxis(accel_g, board::kImuAccelAxisZ) * board::kImuAccelSignZ * kGravityMetersPerSecond2,
    };
    sample.gyro_rad_s = {
        selectAxis(gyro_dps, board::kImuGyroAxisX) * board::kImuGyroSignX * kDegreesToRadians,
        selectAxis(gyro_dps, board::kImuGyroAxisY) * board::kImuGyroSignY * kDegreesToRadians,
        selectAxis(gyro_dps, board::kImuGyroAxisZ) * board::kImuGyroSignZ * kDegreesToRadians,
    };
    sample.valid = true;
    return true;
}

bool Esp32BoardHal::readTof(TofArray<TofSample>& samples) {
#if defined(AIDA_DISABLE_TOF_SAFETY)
    (void)samples;
    return false;
#else
    if (!tof_ready_) {
        return false;
    }
    const std::uint32_t now_ms = millis();
    bool any_fresh = false;
    for (std::size_t index = 0; index < kTofCount; ++index) {
        if (tof_[index].dataReady()) {
            const std::uint16_t range_mm = tof_[index].read(false);
            const bool valid = !tof_[index].timeoutOccurred()
                && tof_[index].ranging_data.range_status == 0
                && range_mm > 0;
            tof_last_samples_[index] = {range_mm, valid};
            tof_last_update_ms_[index] = now_ms;
        }
        const bool fresh = now_ms - tof_last_update_ms_[index] <= kTofStaleMs;
        samples[index] = tof_last_samples_[index];
        samples[index].valid = samples[index].valid && fresh;
        any_fresh = any_fresh || samples[index].valid;
    }
    return any_fresh;
#endif
}

void Esp32BoardHal::writePwm(std::uint8_t channel, float duty) {
    const float limited = clamp(duty, 0.0f, board::kMaxDuty);
    ledcWrite(channel, static_cast<std::uint32_t>(limited * kPwmMax + 0.5f));
}

void Esp32BoardHal::writeMotorDuty(const WheelArray<float>& duty) {
    for (std::size_t index = 0; index < board::kActiveWheelCount; ++index) {
        const float signed_duty = clamp(duty[index], -board::kMaxDuty, board::kMaxDuty)
            * board::kMotorDirectionSign[index];
        writePwm(index * 2, signed_duty > 0.0f ? signed_duty : 0.0f);
        writePwm(index * 2 + 1, signed_duty < 0.0f ? -signed_duty : 0.0f);
    }
}

void Esp32BoardHal::writeMotorBrake() {
    for (std::size_t index = 0; index < board::kActiveWheelCount; ++index) {
        ledcWrite(index * 2, kPwmMax);
        ledcWrite(index * 2 + 1, kPwmMax);
    }
}

}  // namespace aida::body
