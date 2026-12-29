// Pure logic for the AIDA bench-test firmware. No Arduino dependency, so the
// same header is compiled by the host unit tests (firmware/bench_test/test).
#pragma once

#include <cmath>
#include <cstdint>

namespace aida::bench {

// Pack divider from docs/electrical-design-2026-12-09.md "パック電圧監視":
// 100 kOhm from the 2S bus, 33 kOhm to GND, midpoint on GPIO1.
inline constexpr float kDividerTopOhm = 100000.0f;
inline constexpr float kDividerBottomOhm = 33000.0f;
inline constexpr float kDividerScale = (kDividerTopOhm + kDividerBottomOhm) / kDividerBottomOhm;

// Thresholds from the same section: warn at 6.8 V, stop at 6.4 V.
inline constexpr std::uint32_t kPackWarnMv = 6800;
inline constexpr std::uint32_t kPackStopMv = 6400;
// Below this the divider midpoint is treated as "no pack connected" (USB only).
inline constexpr std::uint32_t kPackAbsentMv = 3000;
// 2S Li-ion full charge is 8.4 V; anything clearly above means a wiring or
// divider fault rather than a charged pack.
inline constexpr std::uint32_t kPackOverMv = 8600;

enum class PackState { Absent, Stop, Warn, Ok, Over };

inline std::uint32_t packMillivoltsFromPinMillivolts(float pin_mv) {
    if (!(pin_mv > 0.0f)) {
        return 0;
    }
    return static_cast<std::uint32_t>(pin_mv * kDividerScale + 0.5f);
}

inline PackState classifyPack(std::uint32_t pack_mv) {
    if (pack_mv < kPackAbsentMv) return PackState::Absent;
    if (pack_mv <= kPackStopMv) return PackState::Stop;
    if (pack_mv <= kPackWarnMv) return PackState::Warn;
    if (pack_mv > kPackOverMv) return PackState::Over;
    return PackState::Ok;
}

inline const char* packStateName(PackState s) {
    switch (s) {
        case PackState::Absent: return "NO_PACK";
        case PackState::Stop: return "STOP";
        case PackState::Warn: return "WARN";
        case PackState::Ok: return "OK";
        case PackState::Over: return "OVER";
    }
    return "?";
}

// Motor bench limits. The existing bring-up firmware caps duty at 0.35
// (firmware/body/esp32/bringup_config.h kMaxDuty); the bench test stays lower.
inline constexpr float kMotorDefaultDuty = 0.20f;
inline constexpr float kMotorMaxDuty = 0.30f;
inline constexpr std::uint32_t kMotorDefaultMs = 1000;
inline constexpr std::uint32_t kMotorMaxMs = 3000;

inline float clampMotorDuty(float duty) {
    if (!std::isfinite(duty)) return 0.0f;
    if (duty > kMotorMaxDuty) return kMotorMaxDuty;
    if (duty < -kMotorMaxDuty) return -kMotorMaxDuty;
    return duty;
}

inline std::uint32_t clampMotorMs(std::uint32_t ms) {
    if (ms == 0) return kMotorDefaultMs;
    return ms > kMotorMaxMs ? kMotorMaxMs : ms;
}

// Encoder direction relative to the commanded sign. "none" when the shaft
// barely moved (fewer than kEncoderMinCounts counts).
inline constexpr long long kEncoderMinCounts = 20;

inline const char* encoderDirection(float commanded_duty, long long delta) {
    const long long mag = delta < 0 ? -delta : delta;
    if (mag < kEncoderMinCounts) return "none";
    const bool same = (commanded_duty >= 0.0f) == (delta > 0);
    return same ? "same_as_command" : "opposite_to_command";
}

// Neck servo HS-5065MG: 1500 us centre, 10 us/deg, design range +-60 deg
// (board_config.h). The bench sweep is limited to +-20 deg.
inline constexpr int kServoCenterUs = 1500;
inline constexpr float kServoUsPerDeg = 10.0f;
inline constexpr float kServoBenchLimitDeg = 20.0f;

inline float clampServoDeg(float deg) {
    if (!std::isfinite(deg)) return 0.0f;
    if (deg > kServoBenchLimitDeg) return kServoBenchLimitDeg;
    if (deg < -kServoBenchLimitDeg) return -kServoBenchLimitDeg;
    return deg;
}

inline int servoPulseUs(float deg) {
    return kServoCenterUs + static_cast<int>(std::lround(clampServoDeg(deg) * kServoUsPerDeg));
}

// Speaker tone limits: short and quiet by default.
inline constexpr std::uint32_t kToneDefaultHz = 1000;
inline constexpr std::uint32_t kToneMaxMs = 2000;
inline constexpr float kToneAmplitude = 0.10f;  // fraction of full scale

inline std::uint32_t clampToneHz(std::uint32_t hz) {
    if (hz < 100) return 100;
    return hz > 4000 ? 4000 : hz;
}

inline std::uint32_t clampToneMs(std::uint32_t ms) {
    if (ms == 0) return 500;
    return ms > kToneMaxMs ? kToneMaxMs : ms;
}

// Live readouts stop after this long even without a key press.
inline constexpr std::uint32_t kLiveMaxMs = 10000;

}  // namespace aida::bench
