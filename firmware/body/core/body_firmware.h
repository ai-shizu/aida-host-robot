#pragma once

#include "board_hal.h"
#include "body_controller.h"
#include "encoder_odometry.h"

namespace aida::body {

struct BodyFirmwareConfig {
    float nominal_dt_s = 0.005f;
    EncoderOdometryConfig encoder;
};

class BodyFirmware {
  public:
    BodyFirmware(BoardHal& hal, BodyController& controller, BodyFirmwareConfig config = {});

    bool begin();
    ControlOutput update();

  private:
    BoardHal& hal_;
    BodyController& controller_;
    BodyFirmwareConfig config_;
    EncoderOdometry encoder_odometry_;
    WheelArray<float> wheel_speed_rad_s_{};
    std::uint32_t last_time_us_ = 0;
    bool has_time_ = false;
};

}  // namespace aida::body
