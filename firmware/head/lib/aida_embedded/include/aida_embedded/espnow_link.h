#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

#include "aida/protocol.h"

#ifndef AIDA_BODY_MAC
#define AIDA_BODY_MAC ""
#endif

#ifndef AIDA_ESP_NOW_CHANNEL
#define AIDA_ESP_NOW_CHANNEL 1
#endif

namespace aida::embedded {

struct ReceivedPacket {
    std::array<std::uint8_t, 6> mac{};
    std::array<std::uint8_t, protocol::kMaxEspNowPacketSize> data{};
    std::size_t length = 0;
};

class EspNowLink {
public:
    explicit EspNowLink(protocol::Role role);

    bool begin();
    void loop(std::uint32_t now_ms);
    bool poll(ReceivedPacket* out);

    bool send_to_body(protocol::MessageType type,
                      std::uint8_t flags,
                      const std::uint8_t* payload,
                      std::uint8_t payload_length);
    bool send_broadcast(protocol::MessageType type,
                        std::uint8_t flags,
                        const std::uint8_t* payload,
                        std::uint8_t payload_length);

    bool has_body_peer() const;
    std::array<std::uint8_t, 6> body_mac() const;
    std::array<std::uint8_t, 6> own_mac() const;
    std::uint32_t dropped_receive_count() const;

    static bool parse_mac(const char* text, std::array<std::uint8_t, 6>* out);

private:
    friend void espnow_receive_callback_bridge(const std::uint8_t* mac, const std::uint8_t* data, int length);

    bool send_to_mac(const std::array<std::uint8_t, 6>& mac,
                     protocol::MessageType type,
                     std::uint8_t flags,
                     const std::uint8_t* payload,
                     std::uint8_t payload_length);
    bool add_peer(const std::array<std::uint8_t, 6>& mac);
    void latch_body_peer(const std::array<std::uint8_t, 6>& mac);
    void on_receive(const std::uint8_t* mac, const std::uint8_t* data, int length);
    bool send_pairing_announce(std::uint32_t now_ms);

    protocol::Role role_;
    std::uint16_t sequence_ = 0;
    bool began_ = false;
    bool body_peer_latched_ = false;
    std::array<std::uint8_t, 6> body_mac_{};
    std::array<std::uint8_t, 6> own_mac_{};
    std::array<std::uint8_t, 16> local_master_key_{};
    std::uint32_t last_pairing_ms_ = 0;
    std::uint32_t dropped_receive_count_ = 0;
    void* receive_queue_ = nullptr;
};

}  // namespace aida::embedded
