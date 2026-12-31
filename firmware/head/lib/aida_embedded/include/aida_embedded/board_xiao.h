#pragma once

#include <cstdint>

namespace aida::boards::xiao {

inline constexpr int kCameraXclkPin = 10;
inline constexpr int kCameraSiodPin = 40;
inline constexpr int kCameraSiocPin = 39;
inline constexpr int kCameraY9Pin = 48;
inline constexpr int kCameraY8Pin = 11;
inline constexpr int kCameraY7Pin = 12;
inline constexpr int kCameraY6Pin = 14;
inline constexpr int kCameraY5Pin = 16;
inline constexpr int kCameraY4Pin = 18;
inline constexpr int kCameraY3Pin = 17;
inline constexpr int kCameraY2Pin = 15;
inline constexpr int kCameraVsyncPin = 38;
inline constexpr int kCameraHrefPin = 47;
inline constexpr int kCameraPclkPin = 13;
inline constexpr int kCameraPowerPin = -1;
inline constexpr int kCameraResetPin = -1;
inline constexpr int kStatusLedPin = 21;
// Sense expansion board PDM microphone (Seeed wiki: CLK GPIO42, DATA GPIO41).
inline constexpr int kMicPdmClockPin = 42;
inline constexpr int kMicPdmDataPin = 41;
inline constexpr int kVl53l5cxI2cSdaPin = 5;
inline constexpr int kVl53l5cxI2cSclPin = 6;
inline constexpr int kVl53l5cxI2cBusIndex = 1;
inline constexpr std::uint8_t kVl53l5cxI2cAddress = 0x29;

}  // namespace aida::boards::xiao
