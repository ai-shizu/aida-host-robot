#pragma once

#include <Arduino.h>
#include <ESP32Encoder.h>
#include <ICM42688.h>
#include <VL53L4CD.h>

#include "../core/board_hal.h"

namespace aida::body {

class Esp32BoardHal final : public BoardHal {
  public:
    Esp32BoardHal();

    bool begin() override;
    std::uint32_t micros() override;
    bool readEncoderCounts(WheelArray<std::int64_t>& counts) override;
    bool readImu(ImuSample& sample) override;
    bool readTof(TofArray<TofSample>& samples) override;
    void writeMotorDuty(const WheelArray<float>& duty) override;
    void writeMotorBrake() override;

    const char* lastError() const { return last_error_; }

  private:
    bool beginMotors();
    bool beginEncoders();
    bool beginImu();
    bool beginTof();
    std::uint8_t readImuWhoAmI();
    void writePwm(std::uint8_t channel, float duty);

    ESP32Encoder encoders_[kWheelCount];
    ICM42688 imu_;
    TofArray<VL53L4CD> tof_;
    TofArray<std::uint32_t> tof_last_update_ms_{};
    TofArray<TofSample> tof_last_samples_{};
    const char* last_error_ = "not initialized";
    std::uint32_t imu_last_identity_check_ms_ = 0;
    bool imu_identity_valid_ = false;
    bool encoders_ready_ = false;
    bool imu_ready_ = false;
    bool tof_ready_ = false;
};

}  // namespace aida::body
