#pragma once

#include <cstdint>

namespace aida::boards::waveshare {

inline constexpr int kBatteryAdcPin = 1;
inline constexpr int kLcdBacklightPin = 2;
inline constexpr int kTouchInterruptPin = 5;
inline constexpr int kI2cSdaPin = 6;
inline constexpr int kI2cSclPin = 7;
inline constexpr int kLcdDcPin = 8;
inline constexpr int kLcdCsPin = 9;
inline constexpr int kLcdClkPin = 10;
inline constexpr int kLcdMosiPin = 11;
inline constexpr int kLcdMisoPin = 12;
inline constexpr int kTouchResetPin = 13;
inline constexpr int kLcdResetPin = 14;

inline constexpr int kExpansionGpio15 = 15;
inline constexpr int kExpansionGpio16 = 16;
inline constexpr int kExpansionGpio17 = 17;
inline constexpr int kExpansionGpio18 = 18;
inline constexpr int kExpansionGpio21 = 21;
inline constexpr int kExpansionGpio33 = 33;

inline constexpr std::uint8_t kQmi8658AddressLow = 0x6A;
inline constexpr std::uint8_t kQmi8658AddressHigh = 0x6B;

inline constexpr int kLcdWidth = 240;
inline constexpr int kLcdHeight = 240;

}  // namespace aida::boards::waveshare
