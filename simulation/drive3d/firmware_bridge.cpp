// C ABI bridge used by the host-side 3D simulator to execute the real body controller.
#include "body_controller.h"

#include <algorithm>
#include <cstdint>

namespace {

using aida::body::BodyController;
using aida::body::MotionCommand;
using aida::body::RobotAction;
using aida::body::SensorFrame;
using aida::body::TofSample;

BodyController* asController(void* handle) {
    return static_cast<BodyController*>(handle);
}

}  // namespace

extern "C" {

void* aida_body_controller_create(
    float max_speed_m_s,
    float normal_acceleration_m_s2,
    float head_retention_startup_time_s,
    float head_retention_torque_ramp_s,
    float head_retention_acceleration_limit_m_s2,
    float head_retention_speed_limit_m_s,
    float head_retention_torque_limit_nm,
    float head_retention_position_gain_scale,
    float head_retention_velocity_gain_scale,
    float head_retention_tilt_gain_scale,
    float head_retention_tilt_rate_gain_scale,
    float head_retention_centering_x_gain_m_s_per_rad,
    float head_retention_centering_y_gain_m_s_per_rad,
    float head_retention_tilt_damping_x_gain_m_per_rad,
    float head_retention_tilt_damping_y_gain_m_per_rad,
    float head_retention_release_time_s,
    float head_retention_operation_acceleration_limit_m_s2,
    float head_retention_operation_speed_limit_m_s,
    float head_retention_operation_torque_limit_nm,
    int drive_layout
) {
    aida::body::BodyControllerConfig config;
    config.drive.layout = drive_layout == static_cast<int>(aida::body::DriveLayout::Differential2)
        ? aida::body::DriveLayout::Differential2
        : aida::body::DriveLayout::Cross4;
    config.max_speed_m_s = max_speed_m_s;
    config.normal_acceleration_m_s2 = normal_acceleration_m_s2;
    config.head_retention_startup_time_s = head_retention_startup_time_s;
    config.head_retention_torque_ramp_s = head_retention_torque_ramp_s;
    config.head_retention_acceleration_limit_m_s2 = head_retention_acceleration_limit_m_s2;
    config.head_retention_speed_limit_m_s = head_retention_speed_limit_m_s;
    config.head_retention_torque_limit_nm = head_retention_torque_limit_nm;
    config.head_retention_position_gain_scale = head_retention_position_gain_scale;
    config.head_retention_velocity_gain_scale = head_retention_velocity_gain_scale;
    config.head_retention_tilt_gain_scale = head_retention_tilt_gain_scale;
    config.head_retention_tilt_rate_gain_scale = head_retention_tilt_rate_gain_scale;
    config.head_retention_centering_x_gain_m_s_per_rad = head_retention_centering_x_gain_m_s_per_rad;
    config.head_retention_centering_y_gain_m_s_per_rad = head_retention_centering_y_gain_m_s_per_rad;
    config.head_retention_tilt_damping_x_gain_m_per_rad = head_retention_tilt_damping_x_gain_m_per_rad;
    config.head_retention_tilt_damping_y_gain_m_per_rad = head_retention_tilt_damping_y_gain_m_per_rad;
    config.head_retention_release_time_s = head_retention_release_time_s;
    config.head_retention_operation_acceleration_limit_m_s2 = head_retention_operation_acceleration_limit_m_s2;
    config.head_retention_operation_speed_limit_m_s = head_retention_operation_speed_limit_m_s;
    config.head_retention_operation_torque_limit_nm = head_retention_operation_torque_limit_nm;
    return new BodyController(config);
}

void* aida_body_controller_create_without_encoder_stall_fault(
    float max_speed_m_s,
    float normal_acceleration_m_s2,
    float head_retention_startup_time_s,
    float head_retention_torque_ramp_s,
    float head_retention_acceleration_limit_m_s2,
    float head_retention_speed_limit_m_s,
    float head_retention_torque_limit_nm,
    float head_retention_position_gain_scale,
    float head_retention_velocity_gain_scale,
    float head_retention_tilt_gain_scale,
    float head_retention_tilt_rate_gain_scale,
    float head_retention_centering_x_gain_m_s_per_rad,
    float head_retention_centering_y_gain_m_s_per_rad,
    float head_retention_tilt_damping_x_gain_m_per_rad,
    float head_retention_tilt_damping_y_gain_m_per_rad,
    float head_retention_release_time_s,
    float head_retention_operation_acceleration_limit_m_s2,
    float head_retention_operation_speed_limit_m_s,
    float head_retention_operation_torque_limit_nm,
    int drive_layout
) {
    aida::body::BodyControllerConfig config;
    config.drive.layout = drive_layout == static_cast<int>(aida::body::DriveLayout::Differential2)
        ? aida::body::DriveLayout::Differential2
        : aida::body::DriveLayout::Cross4;
    config.max_speed_m_s = max_speed_m_s;
    config.normal_acceleration_m_s2 = normal_acceleration_m_s2;
    config.head_retention_startup_time_s = head_retention_startup_time_s;
    config.head_retention_torque_ramp_s = head_retention_torque_ramp_s;
    config.head_retention_acceleration_limit_m_s2 = head_retention_acceleration_limit_m_s2;
    config.head_retention_speed_limit_m_s = head_retention_speed_limit_m_s;
    config.head_retention_torque_limit_nm = head_retention_torque_limit_nm;
    config.head_retention_position_gain_scale = head_retention_position_gain_scale;
    config.head_retention_velocity_gain_scale = head_retention_velocity_gain_scale;
    config.head_retention_tilt_gain_scale = head_retention_tilt_gain_scale;
    config.head_retention_tilt_rate_gain_scale = head_retention_tilt_rate_gain_scale;
    config.head_retention_centering_x_gain_m_s_per_rad = head_retention_centering_x_gain_m_s_per_rad;
    config.head_retention_centering_y_gain_m_s_per_rad = head_retention_centering_y_gain_m_s_per_rad;
    config.head_retention_tilt_damping_x_gain_m_per_rad = head_retention_tilt_damping_x_gain_m_per_rad;
    config.head_retention_tilt_damping_y_gain_m_per_rad = head_retention_tilt_damping_y_gain_m_per_rad;
    config.head_retention_release_time_s = head_retention_release_time_s;
    config.head_retention_operation_acceleration_limit_m_s2 = head_retention_operation_acceleration_limit_m_s2;
    config.head_retention_operation_speed_limit_m_s = head_retention_operation_speed_limit_m_s;
    config.head_retention_operation_torque_limit_nm = head_retention_operation_torque_limit_nm;
    config.encoder_stall_fault_time_s = 1.0e9f;
    return new BodyController(config);
}

void aida_body_controller_destroy(void* handle) {
    delete asController(handle);
}

void aida_body_controller_reset(void* handle) {
    asController(handle)->reset();
}

void aida_body_controller_set_velocity(void* handle, float x, float y) {
    asController(handle)->setVelocityCommand({x, y});
}

void aida_body_controller_set_velocity_yaw(void* handle, float x, float y, float yaw_rate_dps) {
    asController(handle)->setVelocityCommand({x, y}, yaw_rate_dps);
}

int aida_body_controller_start_motion(
    void* handle,
    int action,
    float intensity,
    std::uint32_t duration_ms,
    float linear_x,
    float linear_y,
    float head_yaw_rate_dps,
    int keep_face_direction,
    std::uint32_t now_us
) {
    if (action < 0 || action > static_cast<int>(RobotAction::Prompt)) {
        return 0;
    }
    MotionCommand command;
    command.action = static_cast<RobotAction>(action);
    command.intensity = intensity;
    command.duration_ms = duration_ms;
    command.linear = {linear_x, linear_y};
    command.head_yaw_rate_dps = head_yaw_rate_dps;
    command.keep_face_direction = keep_face_direction != 0;
    return asController(handle)->startMotion(command, now_us) ? 1 : 0;
}

void aida_body_controller_stop_motion(void* handle) {
    asController(handle)->stopMotion();
}

void aida_body_controller_update(
    void* handle,
    std::uint32_t timestamp_us,
    float accel_x,
    float accel_y,
    float accel_z,
    float gyro_x,
    float gyro_y,
    float gyro_z,
    int imu_valid,
    float wheel_0,
    float wheel_1,
    float wheel_2,
    float wheel_3,
    int encoders_valid,
    float dt_s,
    float* output
) {
    SensorFrame frame;
    frame.timestamp_us = timestamp_us;
    frame.imu.accel_m_s2 = {accel_x, accel_y, accel_z};
    frame.imu.gyro_rad_s = {gyro_x, gyro_y, gyro_z};
    frame.imu.valid = imu_valid != 0;
    for (TofSample& sample : frame.tof) {
        sample.range_mm = 80;
        sample.valid = true;
    }
    frame.wheel_speed_rad_s = {wheel_0, wheel_1, wheel_2, wheel_3};
    frame.encoders_valid = encoders_valid != 0;

    const aida::body::ControlOutput result = asController(handle)->update(frame, dt_s);
    for (std::size_t index = 0; index < aida::body::kWheelCount; ++index) {
        output[index] = result.target_wheel_speed_rad_s[index];
        output[4 + index] = result.motor_duty[index];
    }
    output[8] = result.reference_position_m.x;
    output[9] = result.reference_position_m.y;
    output[10] = result.reference_velocity_m_s.x;
    output[11] = result.reference_velocity_m_s.y;
    output[12] = result.estimated_position_m.x;
    output[13] = result.estimated_position_m.y;
    output[14] = result.estimated_velocity_m_s.x;
    output[15] = result.estimated_velocity_m_s.y;
    output[16] = result.torque_nm.x;
    output[17] = result.torque_nm.y;
    output[18] = result.roll_rad;
    output[19] = result.pitch_rad;
    output[20] = result.slip_severity;
    output[21] = static_cast<float>(result.drive_state);
    output[22] = static_cast<float>(result.tof.state);
    output[23] = result.tof.edge_detected ? 1.0f : 0.0f;
    output[24] = result.tof.override_active ? 1.0f : 0.0f;
    output[25] = result.motion_active ? 1.0f : 0.0f;
    output[26] = result.brake_requested ? 1.0f : 0.0f;
}

}  // extern "C"
