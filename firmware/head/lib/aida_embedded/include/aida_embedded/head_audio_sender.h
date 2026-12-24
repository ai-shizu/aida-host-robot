#pragma once

// XIAO ESP32S3 Sense PDM microphone capture and Wi-Fi UDP sender for the head audio
// frames defined in docs/head-audio-protocol.md. Compiled only into the opt-in
// xiao_camera_audio PlatformIO environment (AIDA_HEAD_AUDIO_SENDER=1).
//
// Battery safety (head LiPo, continuous discharge limit): audio streaming is stopped at
// boot, starts only on an explicit command, and stops automatically after
// AIDA_HEAD_AUDIO_MAX_STREAM_MS.
//
// Wi-Fi credentials and the operator PC address come from build flags. The defaults are
// empty placeholders, so the node never joins a network unless they are provided.

#include <cstddef>
#include <cstdint>

#ifndef AIDA_HEAD_AUDIO_WIFI_SSID
#define AIDA_HEAD_AUDIO_WIFI_SSID ""
#endif
#ifndef AIDA_HEAD_AUDIO_WIFI_PASSWORD
#define AIDA_HEAD_AUDIO_WIFI_PASSWORD ""
#endif
#ifndef AIDA_HEAD_AUDIO_TARGET_HOST
#define AIDA_HEAD_AUDIO_TARGET_HOST ""
#endif
#ifndef AIDA_HEAD_AUDIO_TARGET_PORT
#define AIDA_HEAD_AUDIO_TARGET_PORT 47000
#endif
#ifndef AIDA_HEAD_AUDIO_MAX_STREAM_MS
#define AIDA_HEAD_AUDIO_MAX_STREAM_MS 10000
#endif
#ifndef AIDA_HEAD_AUDIO_FRAME_SAMPLES
#define AIDA_HEAD_AUDIO_FRAME_SAMPLES 320
#endif
#ifndef AIDA_HEAD_AUDIO_AUTOSTART
#define AIDA_HEAD_AUDIO_AUTOSTART 0
#endif
#ifndef AIDA_HEAD_AUDIO_SERIAL_CONTROL
#define AIDA_HEAD_AUDIO_SERIAL_CONTROL 1
#endif

namespace aida::embedded {

class HeadAudioSender {
public:
    // Prepares state only. Does not start Wi-Fi, the microphone, or streaming.
    void begin();
    // Call from loop(). Reads serial commands, services Wi-Fi, captures and sends audio.
    void loop(std::uint32_t now_ms);

    // Explicit control. start() is refused when configuration is missing.
    bool start(std::uint32_t now_ms);
    bool stop(std::uint32_t now_ms);

    bool streaming() const;
    bool configured() const;
    void print_status() const;

    std::uint32_t frames_sent() const;
    std::uint32_t send_failures() const;
    std::uint32_t capture_errors() const;
};

}  // namespace aida::embedded
