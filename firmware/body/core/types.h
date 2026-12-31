#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

namespace aida::body {

inline constexpr std::size_t kWheelCount = 4;
inline constexpr std::size_t kTofCount = 3;

template <typename T>
using WheelArray = std::array<T, kWheelCount>;

template <typename T>
using TofArray = std::array<T, kTofCount>;

enum class WheelIndex : std::size_t {
    XPositive = 0,
    XNegative = 1,
    YPositive = 2,
    YNegative = 3,
};

enum class DriveLayout {
    Cross4,
    Differential2,
};

inline constexpr std::size_t activeWheelCount(DriveLayout layout) {
    return layout == DriveLayout::Differential2 ? 2U : 4U;
}

struct Vec2 {
    float x = 0.0f;
    float y = 0.0f;
};

struct Vec3 {
    float x = 0.0f;
    float y = 0.0f;
    float z = 0.0f;
};

inline Vec2 operator+(Vec2 lhs, Vec2 rhs) {
    return {lhs.x + rhs.x, lhs.y + rhs.y};
}

inline Vec2 operator-(Vec2 lhs, Vec2 rhs) {
    return {lhs.x - rhs.x, lhs.y - rhs.y};
}

inline Vec2 operator*(Vec2 value, float scale) {
    return {value.x * scale, value.y * scale};
}

inline Vec2 operator/(Vec2 value, float scale) {
    return {value.x / scale, value.y / scale};
}

inline float dot(Vec2 lhs, Vec2 rhs) {
    return lhs.x * rhs.x + lhs.y * rhs.y;
}

inline float squaredNorm(Vec2 value) {
    return dot(value, value);
}

float norm(Vec2 value);
Vec2 clamped(Vec2 value, float min_component, float max_component);
float clamp(float value, float minimum, float maximum);
float approach(float current, float target, float max_delta);

constexpr float kPi = 3.14159265358979323846f;

inline float degreesToRadians(float degrees) {
    return degrees * (kPi / 180.0f);
}

inline float radiansToDegrees(float radians) {
    return radians * (180.0f / kPi);
}

inline constexpr float kDefaultTurnYawRateDps = 60.0f;

enum class RobotAction {
    Hold,
    Approach,
    TurnTo,
    Retreat,
    Nod,
    Deny,
    Joy,
    Prompt,
};

struct MotionCommand {
    RobotAction action = RobotAction::Hold;
    float intensity = 0.5f;
    std::uint32_t duration_ms = 700;
    Vec2 linear;
    float head_yaw_rate_dps = 0.0f;
    bool keep_face_direction = true;
};

struct ImuSample {
    Vec3 accel_m_s2;
    Vec3 gyro_rad_s;
    bool valid = false;
};

struct TofSample {
    std::uint16_t range_mm = 0;
    bool valid = false;
};

struct SensorFrame {
    std::uint32_t timestamp_us = 0;
    ImuSample imu;
    TofArray<TofSample> tof{};
    WheelArray<float> wheel_speed_rad_s{};
    bool encoders_valid = false;
};

enum class DriveState {
    Ready,
    ManualVelocity,
    MotionPrimitive,
    YawBench,
    WheelBench,
    TractionLimited,
    EdgeBraking,
    EdgeHold,
    FaultStopped,
    EmergencyStop,
    RlPolicy,
};

enum class TofSafetyState {
    Clear,
    Braking,
    Hold,
};

struct TofSafetyStatus {
    TofSafetyState state = TofSafetyState::Clear;
    bool edge_detected = false;
    bool override_active = false;
};

struct CommandStatus {
    Vec2 normalized_velocity;
    float yaw_rate_dps = 0.0f;
    bool active = false;
};

struct HeadRetentionStatus {
    bool startup_active = false;
    bool centering_enabled = true;
    float torque_scale = 0.0f;
    float torque_limit_nm = 0.0f;
    float acceleration_limit_m_s2 = 0.0f;
    float speed_limit_m_s = 0.0f;
};

struct NeckServoStatus {
    float target_angle_deg = 0.0f;
    float commanded_angle_deg = 0.0f;
    float head_goal_yaw_deg = 0.0f;
    float chassis_yaw_deg = 0.0f;
    bool motion_active = false;
    bool enabled = false;
};

// Software safety guard used only when ToF safety is disabled
// (TofSafetyConfig::enabled == false, build flag AIDA_DISABLE_TOF_SAFETY).
struct NoTofGuardConfig {
    // Commanded translation and yaw are scaled by this factor (0..1).
    float velocity_scale = 0.5f;
    // Travel bound: distance from the guard origin (encoder odometry).
    float travel_radius_m = 0.15f;
    // ACTION duration cap in this mode (existing hard max is 5000 ms).
    std::uint32_t max_action_duration_ms = 3000;
    // YAWBENCH / WHEELBENCH duration cap in this mode.
    std::uint32_t max_bench_duration_ms = 2000;
};

struct ControlOutput {
    WheelArray<float> target_wheel_speed_rad_s{};
    WheelArray<float> measured_wheel_speed_rad_s{};
    WheelArray<float> motor_duty{};
    Vec2 reference_position_m;
    Vec2 reference_velocity_m_s;
    Vec2 estimated_position_m;
    Vec2 estimated_velocity_m_s;
    Vec2 torque_nm;
    float roll_rad = 0.0f;
    float pitch_rad = 0.0f;
    float yaw_rate_rad_s = 0.0f;
    float slip_severity = 0.0f;
    DriveState drive_state = DriveState::Ready;
    TofSafetyStatus tof;
    CommandStatus command;
    HeadRetentionStatus head_retention;
    NeckServoStatus neck_servo;
    bool motion_active = false;
    bool brake_requested = false;
    // True while the no-ToF travel bound is latched (cleared only by RESET).
    bool no_tof_bound_latched = false;
};

}  // namespace aida::body
