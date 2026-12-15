#pragma once

#include <cstdint>
#include <memory>

#include "../core/audio_control.h"

namespace aida::body {

class ProductionPeripherals : public audio::AudioStreamEndpoint {
  public:
    ~ProductionPeripherals() override;

    bool begin();
    void service(std::uint32_t now_ms);

    bool enabled() const { return enabled_; }
    bool servoReady() const { return servo_ready_; }
    bool audioReady() const { return audio_ready_; }
    bool speechStorageReady() const { return speech_stream_ != nullptr; }
    const char* lastError() const { return last_error_; }

    bool writeNeckServoAngle(float angle_deg);
    void centerNeckServo();
    bool startTone(float frequency_hz, std::uint32_t duration_ms);
    void stopTone();

    bool beginSpeechStream(const audio::AudioStreamMetadata& metadata, audio::AudioStreamError* error = nullptr) override;
    bool writeSpeechChunk(const std::uint8_t* bytes, std::size_t length, audio::AudioStreamError* error = nullptr) override;
    bool finishSpeechStream(
        const audio::AudioStreamId& audio_id,
        std::uint32_t frame_count,
        std::uint32_t chunk_count,
        std::uint32_t crc32,
        audio::AudioStreamError* error = nullptr
    ) override;
    void abortSpeechStream() override;
    bool takeSpeechCompletion(audio::AudioPlaybackCompletion& completion);
    bool speechOutputActive() const;

    bool driverFaultActive() const;
    std::uint16_t packVoltageMv() const;

  private:
    bool beginServo();
    bool beginAudio();
    void writeServoPulse(int pulse_us);
    void serviceTone(std::uint32_t now_ms);
    void serviceSpeech();

    bool enabled_ = false;
    bool servo_ready_ = false;
    bool audio_ready_ = false;
    bool tone_active_ = false;
    std::uint32_t tone_started_ms_ = 0;
    std::uint32_t tone_duration_ms_ = 0;
    float tone_frequency_hz_ = 0.0f;
    float tone_phase_cycles_ = 0.0f;
    std::int16_t* speech_storage_ = nullptr;
    std::unique_ptr<audio::AudioStreamStore> speech_stream_;
    const char* last_error_ = nullptr;
};

}  // namespace aida::body
