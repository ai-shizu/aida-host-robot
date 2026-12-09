#pragma once

#include <array>
#include <cmath>
#include <cstddef>
#include <cstdio>

namespace aida::bringup {

enum class WiringStatus {
    kOk,
    kFail,
    kObserve,
    kNotApplicable,
};

enum class DirectionStatus {
    kMatch,
    kMismatch,
    kObserve,
    kNotApplicable,
};

struct BringupResult {
    const char* node = "";
    const char* test = "";
    int index = -1;
    WiringStatus wiring = WiringStatus::kNotApplicable;
    int measured_sign = 0;
    int configured_sign = 0;
    DirectionStatus direction = DirectionStatus::kNotApplicable;
    const char* calibration_key = "";
    const char* calibration_value = "";
    const char* detail = "";
};

struct AxisSelection {
    int axis = -1;
    int sign = 0;
    float magnitude = 0.0f;
    bool valid = false;
};

inline const char* wiring_name(WiringStatus status) {
    switch (status) {
        case WiringStatus::kOk: return "ok";
        case WiringStatus::kFail: return "fail";
        case WiringStatus::kObserve: return "observe";
        case WiringStatus::kNotApplicable: return "na";
    }
    return "na";
}

inline const char* direction_name(DirectionStatus status) {
    switch (status) {
        case DirectionStatus::kMatch: return "match";
        case DirectionStatus::kMismatch: return "mismatch";
        case DirectionStatus::kObserve: return "observe";
        case DirectionStatus::kNotApplicable: return "na";
    }
    return "na";
}

inline const char* sign_name(int sign) {
    if (sign > 0) return "+";
    if (sign < 0) return "-";
    return "0";
}

inline int sign_from_delta(long long delta, long long minimum_counts) {
    if (delta >= minimum_counts) return 1;
    if (delta <= -minimum_counts) return -1;
    return 0;
}

inline WiringStatus wiring_from_delta(long long delta, long long minimum_counts) {
    return sign_from_delta(delta, minimum_counts) == 0 ? WiringStatus::kFail : WiringStatus::kOk;
}

inline DirectionStatus direction_from_signs(int measured_sign, int configured_sign) {
    if (measured_sign == 0 || configured_sign == 0) return DirectionStatus::kObserve;
    return measured_sign * configured_sign > 0 ? DirectionStatus::kMatch : DirectionStatus::kMismatch;
}

inline AxisSelection dominant_axis(const std::array<float, 3>& values, float minimum_magnitude) {
    AxisSelection selection;
    for (int axis = 0; axis < 3; ++axis) {
        const float magnitude = std::fabs(values[static_cast<std::size_t>(axis)]);
        if (magnitude > selection.magnitude) {
            selection.axis = axis;
            selection.magnitude = magnitude;
        }
    }
    if (selection.axis >= 0 && selection.magnitude >= minimum_magnitude) {
        selection.sign = values[static_cast<std::size_t>(selection.axis)] > 0.0f ? 1 : -1;
        selection.valid = true;
    }
    return selection;
}

inline float clamp_float(float value, float minimum, float maximum) {
    return value < minimum ? minimum : (value > maximum ? maximum : value);
}

inline int servo_pulse_us_for_angle(float angle_deg,
                                    float min_angle_deg,
                                    float max_angle_deg,
                                    int center_pulse_us,
                                    float pulse_us_per_degree,
                                    int direction_sign,
                                    int zero_offset_pulse_us) {
    const float clamped_angle = clamp_float(angle_deg, min_angle_deg, max_angle_deg);
    const int sign = direction_sign < 0 ? -1 : 1;
    const float pulse = static_cast<float>(center_pulse_us + zero_offset_pulse_us)
        + static_cast<float>(sign) * clamped_angle * pulse_us_per_degree;
    return static_cast<int>(pulse + (pulse >= 0.0f ? 0.5f : -0.5f));
}

inline bool format_bringup_result(const BringupResult& result, char* out, std::size_t capacity) {
    if (out == nullptr || capacity == 0) {
        return false;
    }
    const int written = std::snprintf(
        out,
        capacity,
        "BRINGUP_RESULT node=%s test=%s index=%d wiring=%s measured_sign=%s configured_sign=%s direction=%s calibration_key=%s calibration_value=%s detail=%s",
        result.node,
        result.test,
        result.index,
        wiring_name(result.wiring),
        sign_name(result.measured_sign),
        sign_name(result.configured_sign),
        direction_name(result.direction),
        result.calibration_key,
        result.calibration_value,
        result.detail
    );
    return written > 0 && static_cast<std::size_t>(written) < capacity;
}

inline bool format_calibration_hint(const char* node,
                                    const char* test,
                                    const char* key,
                                    const char* value,
                                    const char* evidence,
                                    char* out,
                                    std::size_t capacity) {
    if (out == nullptr || capacity == 0) {
        return false;
    }
    const int written = std::snprintf(
        out,
        capacity,
        "BRINGUP_CAL node=%s test=%s key=%s value=%s evidence=%s",
        node,
        test,
        key,
        value,
        evidence
    );
    return written > 0 && static_cast<std::size_t>(written) < capacity;
}

}  // namespace aida::bringup
