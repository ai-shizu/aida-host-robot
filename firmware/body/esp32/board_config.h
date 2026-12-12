#pragma once

#include <cstdint>

#include "../core/types.h"

namespace aida::body::board {

struct MotorPins {
    std::uint8_t in1;
    std::uint8_t in2;
};

struct EncoderPins {
    std::uint8_t a;
    std::uint8_t b;
};

inline constexpr WheelArray<MotorPins> kMotorPins{{
    {4, 5},
    {6, 7},
    {15, 16},
    {17, 18},
}};

inline constexpr WheelArray<EncoderPins> kEncoderPins{{
    {8, 9},
    {10, 11},
    {12, 13},
    {14, 21},
}};

inline constexpr WheelArray<float> kMotorDirectionSign{1.0f, 1.0f, 1.0f, 1.0f};
inline constexpr WheelArray<float> kEncoderDirectionSign{1.0f, 1.0f, 1.0f, 1.0f};

#if defined(AIDA_DRIVE_LAYOUT_DIFFERENTIAL2)
inline constexpr DriveLayout kDriveLayout = DriveLayout::Differential2;
#else
inline constexpr DriveLayout kDriveLayout = DriveLayout::Cross4;
#endif
inline constexpr std::size_t kActiveWheelCount = activeWheelCount(kDriveLayout);

#if defined(AIDA_DRIVE_LAYOUT_DIFFERENTIAL2)
// Production N8R8 wiring. GPIO33-37 are octal-PSRAM pins and GPIO38 is the
// DevKit RGB LED, so the production IMU uses the free differential-drive pins.
inline constexpr std::uint8_t kImuSckPin = 16;
inline constexpr std::uint8_t kImuMisoPin = 21;
inline constexpr std::uint8_t kImuMosiPin = 18;
inline constexpr std::uint8_t kImuCsPin = 2;
#else
// Cross4 prototype wiring. The production pins above overlap cross4 motors
// and encoders, so the prototype keeps its original harness.
inline constexpr std::uint8_t kImuSckPin = 35;
inline constexpr std::uint8_t kImuMisoPin = 37;
inline constexpr std::uint8_t kImuMosiPin = 36;
inline constexpr std::uint8_t kImuCsPin = 38;
#endif
inline constexpr std::uint8_t kImuIntPin = 39;

inline constexpr int kImuAccelAxisX = 0;
inline constexpr int kImuAccelAxisY = 1;
inline constexpr int kImuAccelAxisZ = 2;
inline constexpr float kImuAccelSignX = 1.0f;
inline constexpr float kImuAccelSignY = 1.0f;
inline constexpr float kImuAccelSignZ = 1.0f;
inline constexpr int kImuGyroAxisX = 0;
inline constexpr int kImuGyroAxisY = 1;
inline constexpr int kImuGyroAxisZ = 2;
inline constexpr float kImuGyroSignX = 1.0f;
inline constexpr float kImuGyroSignY = 1.0f;
inline constexpr float kImuGyroSignZ = 1.0f;

static_assert(kImuAccelAxisX >= 0 && kImuAccelAxisX < 3);
static_assert(kImuAccelAxisY >= 0 && kImuAccelAxisY < 3);
static_assert(kImuAccelAxisZ >= 0 && kImuAccelAxisZ < 3);
static_assert(kImuGyroAxisX >= 0 && kImuGyroAxisX < 3);
static_assert(kImuGyroAxisY >= 0 && kImuGyroAxisY < 3);
static_assert(kImuGyroAxisZ >= 0 && kImuGyroAxisZ < 3);

inline constexpr std::uint8_t kTofSdaPin = 47;
inline constexpr std::uint8_t kTofSclPin = 48;
inline constexpr TofArray<std::uint8_t> kTofXshutPins{40, 41, 42};
inline constexpr TofArray<std::uint8_t> kTofAddresses{0x30, 0x31, 0x32};

inline constexpr std::uint8_t kNeckServoPin = 12;
inline constexpr int kNeckServoCenterPulseUs = 1500;
inline constexpr int kNeckServoZeroOffsetPulseUs = 0;
inline constexpr int kNeckServoMinPulseUs = 500;
inline constexpr int kNeckServoMaxPulseUs = 2400;
inline constexpr float kNeckServoPulseUsPerDegree = 10.0f;
inline constexpr float kNeckServoMinAngleDeg = -60.0f;
inline constexpr float kNeckServoMaxAngleDeg = 60.0f;
inline constexpr int kNeckServoDirectionSign = 1;
inline constexpr float kNeckServoMaxRateDps = 286.0f;
inline constexpr float kNeckServoMaxHeadYawRateDps = 180.0f;
inline constexpr float kNeckServoDenyAmplitudeDeg = 20.0f;
inline constexpr float kNeckServoDenyCycles = 2.0f;

inline constexpr std::uint8_t kI2sBclkPin = 13;
inline constexpr std::uint8_t kI2sLrcPin = 14;
inline constexpr std::uint8_t kI2sDinPin = 15;
inline constexpr std::uint8_t kDriverFaultPin = 17;
inline constexpr std::uint8_t kPackVoltageAdcPin = 1;
inline constexpr float kPackVoltageDividerScale = (100.0f + 33.0f) / 33.0f;
inline constexpr std::uint16_t kPackWarnMv = 6800;
inline constexpr std::uint16_t kPackStopMv = 6400;
inline constexpr bool kProductionPeripheralsEnabled = kDriveLayout == DriveLayout::Differential2;

inline constexpr std::uint32_t kPwmFrequencyHz = 25000;
inline constexpr std::uint8_t kPwmResolutionBits = 10;
inline constexpr float kMaxDuty = 0.75f;
inline constexpr std::uint32_t kControlPeriodUs = 5000;
inline constexpr std::uint32_t kTelemetryPeriodMs = 100;
inline constexpr float kEncoderCountsPerOutputRevolution = 1400.0f;
inline constexpr float kYawRateToWheelDelta = 0.0f;

inline constexpr float kHeadRetentionStartupTimeS = 10.0f;
inline constexpr float kHeadRetentionTorqueRampS = 10.0f;
inline constexpr float kHeadRetentionAccelerationLimitMps2 = 0.002f;
inline constexpr float kHeadRetentionSpeedLimitMps = 0.01f;
inline constexpr float kHeadRetentionTorqueLimitNm = 0.0005f;
inline constexpr float kHeadRetentionPositionGainScale = 0.0f;
inline constexpr float kHeadRetentionVelocityGainScale = 0.0f;
inline constexpr float kHeadRetentionTiltGainScale = 0.05f;
inline constexpr float kHeadRetentionTiltRateGainScale = 0.05f;
inline constexpr float kHeadRetentionCenteringXGainMpsPerRad = 0.1f;
inline constexpr float kHeadRetentionCenteringYGainMpsPerRad = 0.1f;
inline constexpr float kHeadRetentionReleaseTimeS = 3.0f;
inline constexpr float kHeadRetentionOperationAccelerationLimitMps2 = 0.06f;
inline constexpr float kHeadRetentionOperationSpeedLimitMps = 0.055f;
inline constexpr float kHeadRetentionOperationTorqueLimitNm = 0.005f;

}  // namespace aida::body::board
