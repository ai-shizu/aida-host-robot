#include "esp32_tts_audio.h"

#if defined(ARDUINO)

#include <Arduino.h>
#include <driver/i2s.h>

#include "board_config.h"
#include "esp32_wifi_station.h"

#ifndef AIDA_BODY_TTS_AUDIO
#define AIDA_BODY_TTS_AUDIO 0
#endif
#ifndef AIDA_BODY_TTS_UDP
#define AIDA_BODY_TTS_UDP 0
#endif
#ifndef AIDA_BODY_TTS_WIFI_SSID
#ifdef AIDA_BODY_WIFI_SSID
#define AIDA_BODY_TTS_WIFI_SSID AIDA_BODY_WIFI_SSID
#else
#define AIDA_BODY_TTS_WIFI_SSID ""
#endif
#endif
#ifndef AIDA_BODY_TTS_WIFI_PASSWORD
#ifdef AIDA_BODY_WIFI_PASSWORD
#define AIDA_BODY_TTS_WIFI_PASSWORD AIDA_BODY_WIFI_PASSWORD
#else
#define AIDA_BODY_TTS_WIFI_PASSWORD ""
#endif
#endif
#ifndef AIDA_BODY_TTS_UDP_PORT
#define AIDA_BODY_TTS_UDP_PORT 47010
#endif
#ifndef AIDA_BODY_TTS_GAIN_Q15
#define AIDA_BODY_TTS_GAIN_Q15 32768
#endif
#ifndef AIDA_BODY_TTS_STATUS_PERIOD_MS
#define AIDA_BODY_TTS_STATUS_PERIOD_MS 0
#endif

#if AIDA_BODY_TTS_UDP
#include <WiFi.h>
#include <WiFiUdp.h>
#endif

namespace aida::body::tts {
namespace {

// Same I2S port and block size as production_peripherals.cpp tone playback.
constexpr i2s_port_t kAudioPort = I2S_NUM_0;
constexpr std::size_t kFramesPerWrite = 96;
constexpr int kMaxPacketsPerService = 8;

}  // namespace

bool Esp32TtsAudio::begin(bool audio_ready) {
    enabled_ = AIDA_BODY_TTS_AUDIO != 0;
    started_ = false;
    udp_started_ = false;
    if (!enabled_) {
        return false;
    }
    if (board::kDriveLayout != DriveLayout::Differential2) {
        // On the cross4 prototype GPIO13/14/15 belong to motors and encoders.
        last_error_ = "tts audio requires the differential2 production layout";
        return false;
    }
    if (!audio_ready) {
        last_error_ = "i2s audio not initialised by production peripherals";
        return false;
    }
    TtsAudioPlayer::Config config;
    config.gain_q15 = static_cast<std::uint16_t>(AIDA_BODY_TTS_GAIN_Q15);
    player_ = TtsAudioPlayer(config);
    started_ = true;

#if AIDA_BODY_TTS_UDP
    const char* ssid = AIDA_BODY_TTS_WIFI_SSID;
    if (ssid[0] != '\0') {
        beginAidaWifiStation(ssid, AIDA_BODY_TTS_WIFI_PASSWORD);
        auto* udp = new WiFiUDP();
        udp_ = udp;
        if (udp->begin(static_cast<std::uint16_t>(AIDA_BODY_TTS_UDP_PORT))) {
            udp_started_ = true;
        } else {
            last_error_ = "udp bind failed";
        }
    } else {
        last_error_ = "wifi ssid not configured; udp receive disabled";
    }
#endif
    return true;
}

ReceiveResult Esp32TtsAudio::feed(const std::uint8_t* data, std::size_t length, std::uint32_t now_ms) {
    return player_.on_frame(data, length, now_ms);
}

bool Esp32TtsAudio::stop(std::uint32_t now_ms) {
    return player_.stop(now_ms);
}

void Esp32TtsAudio::service(std::uint32_t now_ms) {
    if (!started_) {
        return;
    }

#if AIDA_BODY_TTS_UDP
    if (udp_started_) {
        auto* udp = static_cast<WiFiUDP*>(udp_);
        std::uint8_t datagram[kMaxFrameBytes];
        for (int i = 0; i < kMaxPacketsPerService; ++i) {
            const int packet_size = udp->parsePacket();
            if (packet_size <= 0) {
                break;
            }
            if (packet_size > static_cast<int>(sizeof(datagram))) {
                // Too large to be a valid frame: drain and drop it.
                while (udp->available() > 0) {
                    udp->read(datagram, sizeof(datagram));
                }
                ++oversize_dropped_;
                continue;
            }
            const int read = udp->read(datagram, sizeof(datagram));
            if (read > 0) {
                player_.on_frame(datagram, static_cast<std::size_t>(read), now_ms);
            }
        }
    }
#endif

    player_.tick(now_ms);

    // While a TONE command plays, production_peripherals.cpp writes the port.
    // Only take over the output while an utterance is active or just finished.
    const bool active = player_.is_active();
    if (!active && !owns_output_) {
        return;
    }
    std::int16_t stereo[kFramesPerWrite * 2];
    player_.render_stereo(stereo, kFramesPerWrite, now_ms);
    std::size_t bytes_written = 0;
    i2s_write(kAudioPort, stereo, sizeof(stereo), &bytes_written, 0);
    // After the utterance ends, write one last block (silence or ramp tail) and release.
    owns_output_ = player_.is_active();

#if AIDA_BODY_TTS_STATUS_PERIOD_MS > 0
    if (static_cast<std::uint32_t>(now_ms - last_status_ms_) >= AIDA_BODY_TTS_STATUS_PERIOD_MS) {
        last_status_ms_ = now_ms;
        const PlayerMetrics& m = player_.metrics();
        Serial.printf("TTS state=%s utt=%u rx=%u drop=%u crc=%u underrun=%u done=%u stopped=%u udp=%d\n",
                      player_state_name(player_.state()), static_cast<unsigned>(player_.utterance_id()),
                      static_cast<unsigned>(m.frames_received), static_cast<unsigned>(m.frames_dropped),
                      static_cast<unsigned>(m.crc_errors), static_cast<unsigned>(m.underruns),
                      static_cast<unsigned>(m.utterances_completed),
                      static_cast<unsigned>(m.utterances_interrupted), udp_started_ ? 1 : 0);
    }
#else
    (void)last_status_ms_;
#endif
}

}  // namespace aida::body::tts

#endif  // ARDUINO
