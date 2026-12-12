#pragma once

#include <cstdint>

namespace aida::body {

class ProductionPeripherals {
  public:
    bool begin();
    void service(std::uint32_t now_ms);

    bool enabled() const { return enabled_; }
    bool servoReady() const { return servo_ready_; }
    bool audioReady() const { return audio_ready_; }
    const char* lastError() const { return last_error_; }

    bool writeNeckServoAngle(float angle_deg);
    void centerNeckServo();
    bool startTone(float frequency_hz, std::uint32_t duration_ms);
    void stopTone();

    bool driverFaultActive() const;
    std::uint16_t packVoltageMv() const;

  private:
    bool beginServo();
    bool beginAudio();
    void writeServoPulse(int pulse_us);
    void serviceTone(std::uint32_t now_ms);

    bool enabled_ = false;
    bool servo_ready_ = false;
    bool audio_ready_ = false;
    bool tone_active_ = false;
    std::uint32_t tone_started_ms_ = 0;
    std::uint32_t tone_duration_ms_ = 0;
    float tone_frequency_hz_ = 0.0f;
    float tone_phase_cycles_ = 0.0f;
    const char* last_error_ = nullptr;
};

}  // namespace aida::body
