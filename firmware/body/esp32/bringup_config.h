#pragma once

#include <array>
#include <cstdint>

namespace aida::body::bringup {

inline constexpr std::size_t kDriveWheelCount = 2;
inline constexpr std::size_t kTofCount = 3;

struct MotorPins {
    std::uint8_t in1;
    std::uint8_t in2;
};

struct EncoderPins {
    std::uint8_t a;
    std::uint8_t b;
};

// Provisional two-wheel differential-cart pinout. Keep this file as the single
// place updated when Hard Bot freezes the final wiring harness.
inline constexpr std::array<const char*, kDriveWheelCount> kWheelLabels{"left", "right"};
inline constexpr std::array<MotorPins, kDriveWheelCount> kMotorPins{{
    {4, 5},
    {6, 7},
}};
inline constexpr std::array<EncoderPins, kDriveWheelCount> kEncoderPins{{
    {8, 9},
    {10, 11},
}};
inline constexpr std::array<float, kDriveWheelCount> kMotorDirectionSign{1.0f, 1.0f};
inline constexpr std::array<float, kDriveWheelCount> kEncoderDirectionSign{1.0f, 1.0f};
inline constexpr float kEncoderCountsPerOutputRevolution = 1400.0f;

inline constexpr std::uint8_t kNeckServoPin = 15;
inline constexpr int kNeckServoCenterPulseUs = 1500;
inline constexpr int kNeckServoZeroOffsetPulseUs = 0;
inline constexpr int kNeckServoMinPulseUs = 500;
inline constexpr int kNeckServoMaxPulseUs = 2400;
inline constexpr float kNeckServoPulseUsPerDegree = 10.0f;
inline constexpr float kNeckServoMinAngleDeg = -60.0f;
inline constexpr float kNeckServoMaxAngleDeg = 60.0f;
inline constexpr int kNeckServoDirectionSign = 1;

inline constexpr std::uint8_t kImuSckPin = 35;
inline constexpr std::uint8_t kImuMisoPin = 37;
inline constexpr std::uint8_t kImuMosiPin = 36;
inline constexpr std::uint8_t kImuCsPin = 38;
inline constexpr std::uint8_t kImuIntPin = 39;
inline constexpr int kImuAccelAxisX = 0;
inline constexpr int kImuAccelAxisY = 1;
inline constexpr int kImuAccelAxisZ = 2;
inline constexpr int kImuAccelSignX = 1;
inline constexpr int kImuAccelSignY = 1;
inline constexpr int kImuAccelSignZ = 1;
inline constexpr int kImuGyroAxisX = 0;
inline constexpr int kImuGyroAxisY = 1;
inline constexpr int kImuGyroAxisZ = 2;
inline constexpr int kImuGyroSignX = 1;
inline constexpr int kImuGyroSignY = 1;
inline constexpr int kImuGyroSignZ = 1;

inline constexpr std::uint8_t kTofSdaPin = 47;
inline constexpr std::uint8_t kTofSclPin = 48;
inline constexpr std::array<std::uint8_t, kTofCount> kTofXshutPins{40, 41, 42};
inline constexpr std::array<std::uint8_t, kTofCount> kTofAddresses{0x30, 0x31, 0x32};
inline constexpr std::array<const char*, kTofCount> kTofLabels{"front", "left", "right"};

inline constexpr std::uint32_t kPwmFrequencyHz = 25000;
inline constexpr std::uint8_t kPwmResolutionBits = 10;
inline constexpr float kMaxDuty = 0.35f;

}  // namespace aida::body::bringup
