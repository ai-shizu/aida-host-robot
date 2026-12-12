#include "production_peripherals.h"

#include <Arduino.h>
#include <driver/i2s.h>

#include <algorithm>
#include <cmath>
#include <cstdlib>

#include "../../common/bringup_report.h"
#include "board_config.h"

namespace aida::body {
namespace {

constexpr std::uint8_t kServoLedcChannel = 7;
constexpr std::uint32_t kServoPwmFrequencyHz = 50;
constexpr std::uint8_t kServoPwmResolutionBits = 14;
constexpr std::uint32_t kServoPeriodUs = 20000;
constexpr std::uint32_t kServoMaxDuty = (1U << kServoPwmResolutionBits) - 1U;

constexpr i2s_port_t kAudioPort = I2S_NUM_0;
constexpr std::uint32_t kAudioSampleRateHz = audio::kSampleRateHz;
constexpr std::size_t kAudioFramesPerWrite = 96;
constexpr std::size_t kSpeechBufferBytes = audio::kMaxFrames * sizeof(std::int16_t);
constexpr float kAudioAmplitude = 0.18f;
constexpr std::int16_t kAudioFullScale = 32767;

float clampFloat(float value, float minimum, float maximum) {
    return std::min(std::max(value, minimum), maximum);
}

}  // namespace

ProductionPeripherals::~ProductionPeripherals() {
    std::free(speech_storage_);
}

bool ProductionPeripherals::begin() {
    enabled_ = board::kProductionPeripheralsEnabled;
    if (!enabled_) {
        return true;
    }

    pinMode(board::kDriverFaultPin, INPUT);
    analogReadResolution(12);
    analogSetPinAttenuation(board::kPackVoltageAdcPin, ADC_11db);

    const bool servo = beginServo();
    const bool audio = beginAudio();
    return servo && audio;
}

bool ProductionPeripherals::beginServo() {
    if (ledcSetup(kServoLedcChannel, kServoPwmFrequencyHz, kServoPwmResolutionBits) != kServoPwmFrequencyHz) {
        last_error_ = "servo pwm init failed";
        servo_ready_ = false;
        return false;
    }
    ledcAttachPin(board::kNeckServoPin, kServoLedcChannel);
    servo_ready_ = true;
    centerNeckServo();
    return true;
}

bool ProductionPeripherals::beginAudio() {
    i2s_config_t config{};
    config.mode = static_cast<i2s_mode_t>(I2S_MODE_MASTER | I2S_MODE_TX);
    config.sample_rate = kAudioSampleRateHz;
    config.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
    config.channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT;
    config.communication_format = I2S_COMM_FORMAT_STAND_I2S;
    config.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
    config.dma_buf_count = 4;
    config.dma_buf_len = 128;
    config.use_apll = false;
    config.tx_desc_auto_clear = true;
    config.fixed_mclk = 0;

    if (i2s_driver_install(kAudioPort, &config, 0, nullptr) != ESP_OK) {
        last_error_ = "i2s driver install failed";
        audio_ready_ = false;
        return false;
    }

    i2s_pin_config_t pins{};
    pins.bck_io_num = board::kI2sBclkPin;
    pins.ws_io_num = board::kI2sLrcPin;
    pins.data_out_num = board::kI2sDinPin;
    pins.data_in_num = I2S_PIN_NO_CHANGE;
    if (i2s_set_pin(kAudioPort, &pins) != ESP_OK || i2s_set_clk(kAudioPort, kAudioSampleRateHz, I2S_BITS_PER_SAMPLE_16BIT, I2S_CHANNEL_STEREO) != ESP_OK) {
        i2s_driver_uninstall(kAudioPort);
        last_error_ = "i2s pin configuration failed";
        audio_ready_ = false;
        return false;
    }
    i2s_zero_dma_buffer(kAudioPort);
    audio_ready_ = true;

    void* speech_memory = nullptr;
    if (psramFound()) {
        speech_memory = ps_malloc(kSpeechBufferBytes);
    }
    if (speech_memory == nullptr) {
        speech_memory = std::malloc(kSpeechBufferBytes);
    }
    if (speech_memory == nullptr) {
        last_error_ = "speech buffer allocation failed";
        return false;
    }
    speech_storage_ = static_cast<std::int16_t*>(speech_memory);
    speech_stream_.reset(new audio::AudioStreamStore(speech_storage_, audio::kMaxFrames));
    return true;
}

void ProductionPeripherals::service(std::uint32_t now_ms) {
    if (!enabled_) {
        return;
    }
    if (speechOutputActive()) {
        serviceSpeech();
        return;
    }
    if (tone_active_) {
        serviceTone(now_ms);
    }
}

void ProductionPeripherals::writeServoPulse(int pulse_us) {
    if (!servo_ready_) {
        return;
    }
    const int clamped_pulse = std::min(std::max(pulse_us, board::kNeckServoMinPulseUs), board::kNeckServoMaxPulseUs);
    const std::uint32_t duty = (static_cast<std::uint32_t>(clamped_pulse) * kServoMaxDuty) / kServoPeriodUs;
    ledcWrite(kServoLedcChannel, duty);
}

bool ProductionPeripherals::writeNeckServoAngle(float angle_deg) {
    if (!servo_ready_) {
        return false;
    }
    const int pulse = aida::bringup::servo_pulse_us_for_angle(
        angle_deg,
        board::kNeckServoMinAngleDeg,
        board::kNeckServoMaxAngleDeg,
        board::kNeckServoCenterPulseUs,
        board::kNeckServoPulseUsPerDegree,
        board::kNeckServoDirectionSign,
        board::kNeckServoZeroOffsetPulseUs
    );
    writeServoPulse(pulse);
    return true;
}

void ProductionPeripherals::centerNeckServo() {
    writeServoPulse(board::kNeckServoCenterPulseUs + board::kNeckServoZeroOffsetPulseUs);
}

bool ProductionPeripherals::startTone(float frequency_hz, std::uint32_t duration_ms) {
    const bool speech_busy = speech_stream_ != nullptr && speech_stream_->state() != audio::AudioStreamState::kIdle;
    if (!audio_ready_ || speech_busy || duration_ms == 0 || duration_ms > 2000) {
        return false;
    }
    tone_frequency_hz_ = clampFloat(frequency_hz, 20.0f, 5000.0f);
    tone_duration_ms_ = duration_ms;
    tone_started_ms_ = millis();
    tone_phase_cycles_ = 0.0f;
    tone_active_ = true;
    return true;
}

void ProductionPeripherals::stopTone() {
    tone_active_ = false;
    if (audio_ready_) {
        i2s_zero_dma_buffer(kAudioPort);
    }
}

bool ProductionPeripherals::beginSpeechStream(const audio::AudioStreamMetadata& metadata, audio::AudioStreamError* error) {
    if (speech_stream_ == nullptr) {
        if (error != nullptr) {
            *error = audio::AudioStreamError::kStorageTooSmall;
        }
        return false;
    }
    return speech_stream_->begin(metadata, error);
}

bool ProductionPeripherals::writeSpeechChunk(const std::uint8_t* bytes, std::size_t length, audio::AudioStreamError* error) {
    if (speech_stream_ == nullptr) {
        if (error != nullptr) {
            *error = audio::AudioStreamError::kStorageTooSmall;
        }
        return false;
    }
    return speech_stream_->writeChunk(bytes, length, error);
}

bool ProductionPeripherals::finishSpeechStream(
    const audio::AudioStreamId& audio_id,
    std::uint32_t frame_count,
    std::uint32_t chunk_count,
    std::uint32_t crc32,
    audio::AudioStreamError* error
) {
    if (speech_stream_ == nullptr) {
        if (error != nullptr) {
            *error = audio::AudioStreamError::kStorageTooSmall;
        }
        return false;
    }
    const bool finished = speech_stream_->finish(audio_id, frame_count, chunk_count, crc32, error);
    if (finished && tone_active_) {
        stopTone();
    }
    return finished;
}

void ProductionPeripherals::abortSpeechStream() {
    if (speech_stream_ != nullptr) {
        speech_stream_->abort();
    }
}

bool ProductionPeripherals::takeSpeechCompletion(audio::AudioPlaybackCompletion& completion) {
    return speech_stream_ != nullptr && speech_stream_->takeCompletion(&completion);
}

bool ProductionPeripherals::speechOutputActive() const {
    if (speech_stream_ == nullptr) {
        return false;
    }
    const audio::AudioStreamState state = speech_stream_->state();
    return state == audio::AudioStreamState::kReady || state == audio::AudioStreamState::kPlaying;
}

void ProductionPeripherals::serviceSpeech() {
    if (!audio_ready_ || speech_stream_ == nullptr) {
        return;
    }
    if (speech_stream_->state() == audio::AudioStreamState::kReady) {
        speech_stream_->startPlayback();
    }
    if (speech_stream_->state() != audio::AudioStreamState::kPlaying) {
        return;
    }

    std::int16_t samples[kAudioFramesPerWrite * 2];
    const std::size_t frames = speech_stream_->peekStereo(samples, kAudioFramesPerWrite);
    if (frames == 0) {
        return;
    }
    std::size_t bytes_written = 0;
    i2s_write(kAudioPort, samples, frames * 4U, &bytes_written, 0);
    speech_stream_->consume(bytes_written / 4U);
}

void ProductionPeripherals::serviceTone(std::uint32_t now_ms) {
    const std::uint32_t elapsed_ms = now_ms - tone_started_ms_;
    if (elapsed_ms >= tone_duration_ms_) {
        stopTone();
        return;
    }

    std::int16_t samples[kAudioFramesPerWrite * 2];
    const float phase_step = tone_frequency_hz_ / static_cast<float>(kAudioSampleRateHz);
    for (std::size_t frame = 0; frame < kAudioFramesPerWrite; ++frame) {
        const float value = std::sin(2.0f * static_cast<float>(M_PI) * tone_phase_cycles_) * kAudioAmplitude;
        const std::int16_t sample = static_cast<std::int16_t>(value * kAudioFullScale);
        samples[frame * 2] = sample;
        samples[frame * 2 + 1] = sample;
        tone_phase_cycles_ += phase_step;
        if (tone_phase_cycles_ >= 1.0f) {
            tone_phase_cycles_ -= 1.0f;
        }
    }

    std::size_t bytes_written = 0;
    i2s_write(kAudioPort, samples, sizeof(samples), &bytes_written, 0);
}

bool ProductionPeripherals::driverFaultActive() const {
    if (!enabled_) {
        return false;
    }
    return digitalRead(board::kDriverFaultPin) == LOW;
}

std::uint16_t ProductionPeripherals::packVoltageMv() const {
    if (!enabled_) {
        return 0;
    }
    const float pin_mv = static_cast<float>(analogReadMilliVolts(board::kPackVoltageAdcPin));
    return static_cast<std::uint16_t>(std::min(65535.0f, pin_mv * board::kPackVoltageDividerScale + 0.5f));
}

}  // namespace aida::body
