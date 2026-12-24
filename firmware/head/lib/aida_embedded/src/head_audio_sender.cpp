#include "aida_embedded/head_audio_sender.h"

#if defined(ARDUINO) && defined(AIDA_HEAD_AUDIO_SENDER)

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <driver/i2s.h>
#include <esp_wifi.h>

#include <cstring>

#include "aida/head_audio_protocol.h"
#include "aida_embedded/board_xiao.h"

namespace aida::embedded {
namespace {

namespace audio = aida::head_audio;
namespace boards = aida::boards;

constexpr i2s_port_t kMicPort = I2S_NUM_0;  // PDM is supported on I2S0 only
constexpr std::size_t kReadChunkSamples = 160;  // 10 ms
constexpr std::uint32_t kReadTimeoutMs = 5;
constexpr std::uint32_t kWifiRetryIntervalMs = 5000;
constexpr std::uint32_t kMaxConsecutiveReadErrors = 20;
constexpr std::size_t kSerialLineMax = 48;
constexpr std::size_t kFrameBufferBytes = audio::kMaxUdpDatagramBytes;

bool mic_running = false;
bool udp_open = false;
bool wifi_connect_started = false;
std::uint32_t last_wifi_attempt_ms = 0;
std::uint32_t consecutive_read_errors = 0;
WiFiUDP udp;
audio::StreamController controller;
audio::FrameAssembler assembler;
std::uint8_t frame_buffer[kFrameBufferBytes];
char serial_line[kSerialLineMax + 1];
std::size_t serial_length = 0;
bool serial_overflow = false;
std::uint32_t frames_sent_total = 0;
std::uint32_t send_failures_total = 0;
std::uint32_t capture_errors_total = 0;

bool non_empty(const char* text) {
    return text != nullptr && text[0] != '\0';
}

bool start_microphone() {
    if (mic_running) {
        return true;
    }
    i2s_config_t config{};
    config.mode = static_cast<i2s_mode_t>(I2S_MODE_MASTER | I2S_MODE_RX | I2S_MODE_PDM);
    config.sample_rate = audio::kSampleRateHz;
    config.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
    config.channel_format = I2S_CHANNEL_FMT_ONLY_LEFT;
    config.communication_format = I2S_COMM_FORMAT_STAND_I2S;
    config.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
    config.dma_buf_count = 4;
    config.dma_buf_len = static_cast<int>(kReadChunkSamples);
    config.use_apll = false;
    config.tx_desc_auto_clear = false;
    config.fixed_mclk = 0;
    if (i2s_driver_install(kMicPort, &config, 0, nullptr) != ESP_OK) {
        return false;
    }
    i2s_pin_config_t pins{};
    pins.mck_io_num = I2S_PIN_NO_CHANGE;
    pins.bck_io_num = I2S_PIN_NO_CHANGE;
    pins.ws_io_num = boards::xiao::kMicPdmClockPin;   // PDM CLK
    pins.data_out_num = I2S_PIN_NO_CHANGE;
    pins.data_in_num = boards::xiao::kMicPdmDataPin;  // PDM DATA
    if (i2s_set_pin(kMicPort, &pins) != ESP_OK ||
        i2s_set_clk(kMicPort, audio::kSampleRateHz, I2S_BITS_PER_SAMPLE_16BIT, I2S_CHANNEL_MONO) != ESP_OK) {
        i2s_driver_uninstall(kMicPort);
        return false;
    }
    mic_running = true;
    return true;
}

void stop_microphone() {
    if (mic_running) {
        i2s_driver_uninstall(kMicPort);
        mic_running = false;
    }
}

void ensure_wifi(std::uint32_t now_ms) {
    if (!non_empty(AIDA_HEAD_AUDIO_WIFI_SSID) || WiFi.status() == WL_CONNECTED) {
        return;
    }
    if (wifi_connect_started && static_cast<std::uint32_t>(now_ms - last_wifi_attempt_ms) < kWifiRetryIntervalMs) {
        return;
    }
    wifi_connect_started = true;
    last_wifi_attempt_ms = now_ms;
    WiFi.begin(AIDA_HEAD_AUDIO_WIFI_SSID, AIDA_HEAD_AUDIO_WIFI_PASSWORD);
}

bool ensure_udp() {
    if (udp_open) {
        return true;
    }
    udp_open = udp.begin(0) == 1;
    return udp_open;
}

bool send_frame(std::uint8_t flags, const std::int16_t* samples, std::size_t sample_count, std::uint32_t now_ms) {
    std::size_t length = 0;
    const audio::EncodeStatus status = audio::encode_frame(
        controller.take_sequence(), now_ms, flags, samples, sample_count, frame_buffer, sizeof(frame_buffer), &length);
    if (status != audio::EncodeStatus::kOk) {
        ++send_failures_total;
        return false;
    }
    if (WiFi.status() != WL_CONNECTED || !ensure_udp()) {
        ++send_failures_total;
        return false;
    }
    if (!udp.beginPacket(AIDA_HEAD_AUDIO_TARGET_HOST, static_cast<std::uint16_t>(AIDA_HEAD_AUDIO_TARGET_PORT))) {
        ++send_failures_total;
        return false;
    }
    udp.write(frame_buffer, length);
    if (udp.endPacket() != 1) {
        ++send_failures_total;
        return false;
    }
    ++frames_sent_total;
    return true;
}

void send_pending_end_of_stream(std::uint32_t now_ms) {
    if (controller.take_end_of_stream()) {
        // Send any partial frame first so the tail of the audio is not lost.
        if (assembler.pending() > 0) {
            send_frame(0, assembler.data(), assembler.pending(), now_ms);
        }
        assembler.reset();
        send_frame(audio::kFlagEndOfStream, nullptr, 0, now_ms);
        stop_microphone();
        Serial.printf("AUDIO_STREAM stopped reason=%s frames_sent=%lu send_failures=%lu\n",
                      audio::stop_reason_name(controller.last_stop_reason()),
                      static_cast<unsigned long>(frames_sent_total),
                      static_cast<unsigned long>(send_failures_total));
    }
}

void handle_command(audio::AudioCommand command, std::uint32_t now_ms) {
    HeadAudioSender sender_view;
    switch (command) {
        case audio::AudioCommand::kStart:
            if (sender_view.start(now_ms)) {
                Serial.println("AUDIO_STREAM started");
            } else if (controller.streaming()) {
                Serial.println("AUDIO_STREAM already streaming");
            } else {
                Serial.println("AUDIO_STREAM start refused: Wi-Fi SSID or target host not configured, or mic init failed");
            }
            break;
        case audio::AudioCommand::kStop:
            Serial.println(sender_view.stop(now_ms) ? "AUDIO_STREAM stop requested" : "AUDIO_STREAM not streaming");
            break;
        case audio::AudioCommand::kStatus:
            sender_view.print_status();
            break;
        case audio::AudioCommand::kNone:
            break;
        case audio::AudioCommand::kUnknown:
            Serial.println("AUDIO_STREAM unknown command (use: audio start | audio stop | audio status)");
            break;
    }
}

void poll_serial(std::uint32_t now_ms) {
#if AIDA_HEAD_AUDIO_SERIAL_CONTROL
    while (Serial.available() > 0) {
        const int c = Serial.read();
        if (c < 0) {
            break;
        }
        if (c == '\n' || c == '\r') {
            if (serial_length > 0 && !serial_overflow) {
                serial_line[serial_length] = '\0';
                handle_command(audio::parse_audio_command(serial_line), now_ms);
            }
            serial_length = 0;
            serial_overflow = false;
            continue;
        }
        if (serial_length < kSerialLineMax) {
            serial_line[serial_length++] = static_cast<char>(c);
        } else {
            serial_overflow = true;
        }
    }
#else
    (void)now_ms;
#endif
}

}  // namespace

void HeadAudioSender::begin() {
    audio::StreamConfig config;
    config.max_stream_ms = AIDA_HEAD_AUDIO_MAX_STREAM_MS;
    config.frame_samples = AIDA_HEAD_AUDIO_FRAME_SAMPLES;
    controller = audio::StreamController(config);
    assembler = audio::FrameAssembler(controller.frame_samples());
    Serial.printf("AUDIO_STREAM boot stopped configured=%d max_stream_ms=%lu frame_samples=%u target_port=%u\n",
                  configured() ? 1 : 0,
                  static_cast<unsigned long>(controller.max_stream_ms()),
                  static_cast<unsigned>(controller.frame_samples()),
                  static_cast<unsigned>(AIDA_HEAD_AUDIO_TARGET_PORT));
#if AIDA_HEAD_AUDIO_AUTOSTART
    // Bench-only option. Production keeps streaming stopped at boot.
    start(millis());
#endif
}

bool HeadAudioSender::configured() const {
    return non_empty(AIDA_HEAD_AUDIO_WIFI_SSID) && non_empty(AIDA_HEAD_AUDIO_TARGET_HOST);
}

bool HeadAudioSender::start(std::uint32_t now_ms) {
    if (controller.streaming()) {
        return false;
    }
    if (!configured()) {
        return false;
    }
    if (!start_microphone()) {
        ++capture_errors_total;
        Serial.println("AUDIO_STREAM mic init failed");
        return false;
    }
    assembler.reset();
    consecutive_read_errors = 0;
    ensure_wifi(now_ms);
    controller.start(now_ms);
    return true;
}

bool HeadAudioSender::stop(std::uint32_t now_ms) {
    return controller.stop(now_ms);
}

bool HeadAudioSender::streaming() const {
    return controller.streaming();
}

void HeadAudioSender::loop(std::uint32_t now_ms) {
    poll_serial(now_ms);

    if (controller.streaming()) {
        ensure_wifi(now_ms);
        controller.poll(now_ms);
    }

    if (controller.streaming() && mic_running) {
        std::int16_t chunk[kReadChunkSamples];
        std::size_t bytes_read = 0;
        const esp_err_t result =
            i2s_read(kMicPort, chunk, sizeof(chunk), &bytes_read, pdMS_TO_TICKS(kReadTimeoutMs));
        if (result != ESP_OK) {
            ++consecutive_read_errors;
            ++capture_errors_total;
            if (consecutive_read_errors >= kMaxConsecutiveReadErrors) {
                controller.fail(now_ms);
            }
        } else {
            consecutive_read_errors = 0;
            std::size_t offset = 0;
            std::size_t remaining = bytes_read / sizeof(std::int16_t);
            while (remaining > 0 && controller.streaming()) {
                const std::size_t used = assembler.push(chunk + offset, remaining);
                offset += used;
                remaining -= used;
                if (assembler.complete()) {
                    send_frame(0, assembler.data(), assembler.pending(), millis());
                    assembler.reset();
                }
                if (used == 0) {
                    break;
                }
            }
        }
        controller.poll(millis());
    }

    send_pending_end_of_stream(millis());
}

void HeadAudioSender::print_status() const {
    Serial.printf(
        "AUDIO_STREAM streaming=%d configured=%d wifi_connected=%d seq=%lu elapsed_ms=%lu last_stop=%s "
        "frames_sent=%lu send_failures=%lu capture_errors=%lu\n",
        controller.streaming() ? 1 : 0,
        configured() ? 1 : 0,
        WiFi.status() == WL_CONNECTED ? 1 : 0,
        static_cast<unsigned long>(controller.sequence()),
        static_cast<unsigned long>(controller.elapsed_ms(millis())),
        audio::stop_reason_name(controller.last_stop_reason()),
        static_cast<unsigned long>(frames_sent_total),
        static_cast<unsigned long>(send_failures_total),
        static_cast<unsigned long>(capture_errors_total));
}

std::uint32_t HeadAudioSender::frames_sent() const {
    return frames_sent_total;
}

std::uint32_t HeadAudioSender::send_failures() const {
    return send_failures_total;
}

std::uint32_t HeadAudioSender::capture_errors() const {
    return capture_errors_total;
}

}  // namespace aida::embedded

#endif  // ARDUINO && AIDA_HEAD_AUDIO_SENDER
