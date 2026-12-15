#pragma once

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <optional>

#include <WebSocketsClient.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>

#include "../core/audio_control.h"
#include "../core/network_backoff.h"
#include "production_peripherals.h"

namespace aida::body {

class TimeValidatingWebSocketsClient final : public WebSocketsClient {
  public:
    void loop();

  private:
    bool peerCertificateTimeValid() const;
};

class BodyAudioNetwork {
  public:
    bool begin(ProductionPeripherals* peripherals);
    void service();

    bool enabled() const { return enabled_; }
    bool connected() const { return connected_.load(); }

  private:
    enum class InboundType : std::uint8_t {
        kText,
        kBinary,
        kDisconnected,
    };

    struct TextPayload {
        char bytes[audio::kMaxAudioControlMessageBytes];
        std::uint16_t length = 0;
    };

    struct BinaryPayload {
        std::uint8_t bytes[audio::kChunkFrames * 2U];
        std::uint16_t length = 0;
    };

    struct InboundEvent {
        InboundType type = InboundType::kDisconnected;
        TextPayload text;
        BinaryPayload binary;
    };

    struct OutboundEvent {
        audio::AudioStatusType type = audio::AudioStatusType::kError;
        audio::AudioStreamId audio_id;
        std::uint32_t frames_played = 0;
        std::uint32_t underrun_count = 0;
        char detail[80]{};
    };

    static void taskEntry(void* parameter);

    void taskMain();
    void configureWebSocket();
    void handleWebSocketEvent(WStype_t type, std::uint8_t* payload, std::size_t length);
    void handleInboundEvent(const InboundEvent& event);
    void handleControlMessage(const char* text, std::size_t length);
    void enqueueInbound(const InboundEvent& event);
    void enqueueStatus(const audio::AudioStatusMessage& status);
    void enqueueError(const audio::AudioStreamId& audio_id, const char* detail);
    void drainOutbound();
    void sendOutbound(const OutboundEvent& event);

    ProductionPeripherals* peripherals_ = nullptr;
    QueueHandle_t inbound_queue_ = nullptr;
    QueueHandle_t outbound_queue_ = nullptr;
    TimeValidatingWebSocketsClient web_socket_;
    std::optional<audio::AudioStreamReceiver> receiver_;
    std::atomic<bool> connected_{false};
    bool enabled_ = false;
    audio::WebSocketReconnectSchedule websocket_schedule_;
    char path_[128]{};
};

}  // namespace aida::body
