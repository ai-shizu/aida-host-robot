#pragma once

// ESP32-S3 adapter for body TTS playback on the MAX98357A I2S amplifier.
//
// Opt-in: nothing happens unless -DAIDA_BODY_TTS_AUDIO=1 (PlatformIO env
// esp32-s3-tts-audio). The adapter does not install its own I2S driver. It
// writes to the I2S port that production_peripherals.cpp configures
// (I2S_NUM_0, 16 kHz, 16-bit, I2S_CHANNEL_FMT_RIGHT_LEFT, BCLK/LRC/DIN from
// board::kI2sBclkPin / kI2sLrcPin / kI2sDinPin), and only on the production
// differential2 layout where those pins are free and the peripherals are enabled.
//
// UDP receive path (optional): define AIDA_BODY_TTS_UDP=1 and provide
// AIDA_BODY_TTS_WIFI_SSID / AIDA_BODY_TTS_WIFI_PASSWORD from the build
// environment (never committed). Without them the UDP socket is not opened and
// frames can still be fed through feed().
//
// Build flags (all optional):
//   AIDA_BODY_TTS_AUDIO=1           enable the adapter
//   AIDA_BODY_TTS_UDP=1             enable Wi-Fi UDP receive
//   AIDA_BODY_TTS_WIFI_SSID         Wi-Fi SSID (default "")
//   AIDA_BODY_TTS_WIFI_PASSWORD     Wi-Fi password (default "")
//   AIDA_BODY_TTS_UDP_PORT          UDP port (default 47010)
//   AIDA_BODY_TTS_GAIN_Q15          output gain, 32768 = unity (default 32768)
//   AIDA_BODY_TTS_STATUS_PERIOD_MS  periodic "TTS ..." serial line, 0 = off

#include <cstddef>
#include <cstdint>

#include "../core/tts_audio_player.h"

namespace aida::body::tts {

class Esp32TtsAudio {
public:
    // audio_ready: ProductionPeripherals::audioReady() after begin().
    bool begin(bool audio_ready);
    // Receives pending UDP frames, applies timeouts, renders one block to I2S.
    void service(std::uint32_t now_ms);

    // Feeds one datagram (e.g. from another transport or a test).
    ReceiveResult feed(const std::uint8_t* data, std::size_t length, std::uint32_t now_ms);
    bool stop(std::uint32_t now_ms);

    bool enabled() const { return enabled_; }
    bool started() const { return started_; }
    bool udpStarted() const { return udp_started_; }
    const char* lastError() const { return last_error_; }
    TtsAudioPlayer& player() { return player_; }
    const TtsAudioPlayer& player() const { return player_; }
    std::uint32_t oversizeDropped() const { return oversize_dropped_; }

private:
    TtsAudioPlayer player_;
    bool enabled_ = false;
    bool started_ = false;
    bool udp_started_ = false;
    bool owns_output_ = false;
    const char* last_error_ = nullptr;
    std::uint32_t last_status_ms_ = 0;
    std::uint32_t oversize_dropped_ = 0;
    void* udp_ = nullptr;
};

}  // namespace aida::body::tts
