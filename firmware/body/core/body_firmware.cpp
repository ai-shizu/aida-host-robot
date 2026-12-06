#include "body_firmware.h"

namespace aida::body {

BodyFirmware::BodyFirmware(BoardHal& hal, BodyController& controller, BodyFirmwareConfig config)
    : hal_(hal), controller_(controller), config_(config), encoder_odometry_(config.encoder) {}

bool BodyFirmware::begin() {
    controller_.reset();
    encoder_odometry_.reset();
    wheel_speed_rad_s_.fill(0.0f);
    last_frame_ = {};
    last_time_us_ = 0;
    has_time_ = false;
    return hal_.begin();
}

ControlOutput BodyFirmware::update() {
    const std::uint32_t now_us = hal_.micros();
    float dt_s = config_.nominal_dt_s;
    if (has_time_) {
        dt_s = static_cast<float>(now_us - last_time_us_) * 1.0e-6f;
    }
    last_time_us_ = now_us;
    has_time_ = true;

    SensorFrame frame;
    frame.timestamp_us = now_us;
    frame.imu.valid = false;
    frame.encoders_valid = false;

    WheelArray<std::int64_t> counts{};
    if (hal_.readEncoderCounts(counts)) {
        frame.encoders_valid = encoder_odometry_.update(counts, dt_s, wheel_speed_rad_s_);
    }
    frame.wheel_speed_rad_s = wheel_speed_rad_s_;

    ImuSample imu;
    if (hal_.readImu(imu)) {
        frame.imu = imu;
    }

    TofArray<TofSample> tof{};
    if (hal_.readTof(tof)) {
        frame.tof = tof;
    }

    last_frame_ = frame;
    ControlOutput output = controller_.update(frame, dt_s);
    hal_.writeMotorDuty(output.motor_duty);
    if (output.brake_requested) {
        hal_.writeMotorBrake();
    }
    return output;
}

}  // namespace aida::body
