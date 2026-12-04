#include "aida_embedded/espnow_link.h"

#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_system.h>
#include <esp_wifi.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>

#include <cstring>

#ifndef AIDA_ESP_NOW_PHY_RATE
#define AIDA_ESP_NOW_PHY_RATE WIFI_PHY_RATE_11M_L
#endif

#ifndef AIDA_ESP_NOW_PMK
#define AIDA_ESP_NOW_PMK ""
#endif

#ifndef AIDA_ESP_NOW_LMK
#define AIDA_ESP_NOW_LMK ""
#endif

namespace aida::embedded {
namespace {

constexpr std::size_t kReceiveQueueLength = 8;
constexpr std::uint32_t kPairingIntervalMs = 2000;
constexpr std::size_t kEspNowKeyLength = 16;
constexpr std::size_t kEspNowKeyHexLength = 32;

struct QueueItem {
    std::array<std::uint8_t, 6> mac{};
    std::array<std::uint8_t, protocol::kMaxEspNowPacketSize> data{};
    std::uint8_t length = 0;
};

EspNowLink* active_link = nullptr;

int hex_value(char character) {
    if (character >= '0' && character <= '9') {
        return character - '0';
    }
    if (character >= 'a' && character <= 'f') {
        return character - 'a' + 10;
    }
    if (character >= 'A' && character <= 'F') {
        return character - 'A' + 10;
    }
    return -1;
}

std::array<std::uint8_t, 6> broadcast_mac() {
    return {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
}

bool parse_key(const char* text, std::array<std::uint8_t, kEspNowKeyLength>* out) {
    if (text == nullptr || out == nullptr || std::strlen(text) != kEspNowKeyHexLength) {
        return false;
    }
    std::array<std::uint8_t, kEspNowKeyLength> parsed{};
    for (std::size_t index = 0; index < parsed.size(); ++index) {
        const int high = hex_value(text[index * 2]);
        const int low = hex_value(text[index * 2 + 1]);
        if (high < 0 || low < 0) {
            return false;
        }
        parsed[index] = static_cast<std::uint8_t>((high << 4) | low);
    }
    *out = parsed;
    return true;
}

}  // namespace

void espnow_receive_callback_bridge(const std::uint8_t* mac, const std::uint8_t* data, int length) {
    if (active_link != nullptr) {
        active_link->on_receive(mac, data, length);
    }
}

EspNowLink::EspNowLink(protocol::Role role) : role_(role) {}

bool EspNowLink::parse_mac(const char* text, std::array<std::uint8_t, 6>* out) {
    if (text == nullptr || out == nullptr || std::strlen(text) != 17) {
        return false;
    }
    std::array<std::uint8_t, 6> parsed{};
    for (std::size_t index = 0; index < parsed.size(); ++index) {
        const int high = hex_value(text[index * 3]);
        const int low = hex_value(text[index * 3 + 1]);
        if (high < 0 || low < 0) {
            return false;
        }
        if (index < parsed.size() - 1 && text[index * 3 + 2] != ':') {
            return false;
        }
        parsed[index] = static_cast<std::uint8_t>((high << 4) | low);
    }
    *out = parsed;
    return true;
}

bool EspNowLink::begin() {
    if (began_) {
        return true;
    }

    receive_queue_ = xQueueCreate(kReceiveQueueLength, sizeof(QueueItem));
    if (receive_queue_ == nullptr) {
        return false;
    }

    WiFi.persistent(false);
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    WiFi.disconnect();
    esp_wifi_set_channel(AIDA_ESP_NOW_CHANNEL, WIFI_SECOND_CHAN_NONE);
    if (esp_now_init() != ESP_OK) {
        return false;
    }
    std::array<std::uint8_t, kEspNowKeyLength> primary_master_key{};
    if (!parse_key(AIDA_ESP_NOW_PMK, &primary_master_key) ||
        !parse_key(AIDA_ESP_NOW_LMK, &local_master_key_)) {
        return false;
    }
    if (esp_now_set_pmk(primary_master_key.data()) != ESP_OK) {
        return false;
    }
    if (esp_wifi_config_espnow_rate(WIFI_IF_STA, AIDA_ESP_NOW_PHY_RATE) != ESP_OK) {
        return false;
    }
    esp_now_register_recv_cb(espnow_receive_callback_bridge);
    active_link = this;

    if (esp_wifi_get_mac(WIFI_IF_STA, own_mac_.data()) != ESP_OK) {
        own_mac_.fill(0);
    }

    add_peer(broadcast_mac());
    std::array<std::uint8_t, 6> configured_body{};
    if (parse_mac(AIDA_BODY_MAC, &configured_body)) {
        latch_body_peer(configured_body);
    }

    began_ = true;
    return true;
}

void EspNowLink::loop(std::uint32_t now_ms) {
    if (!began_ || body_peer_latched_) {
        return;
    }
    if (last_pairing_ms_ != 0 && static_cast<std::uint32_t>(now_ms - last_pairing_ms_) < kPairingIntervalMs) {
        return;
    }
    if (send_pairing_announce(now_ms)) {
        last_pairing_ms_ = now_ms;
    }
}

bool EspNowLink::poll(ReceivedPacket* out) {
    if (out == nullptr || receive_queue_ == nullptr) {
        return false;
    }
    QueueItem item;
    if (xQueueReceive(static_cast<QueueHandle_t>(receive_queue_), &item, 0) != pdTRUE) {
        return false;
    }

    out->mac = item.mac;
    out->length = item.length;
    out->data = item.data;

    protocol::DecodedPacket decoded;
    if (protocol::decode_packet(item.data.data(), item.length, &decoded) == protocol::DecodeError::kNone &&
        decoded.sender == protocol::Role::kBody) {
        latch_body_peer(item.mac);
    }
    return true;
}

bool EspNowLink::send_to_body(protocol::MessageType type,
                              std::uint8_t flags,
                              const std::uint8_t* payload,
                              std::uint8_t payload_length) {
    if (body_peer_latched_) {
        return send_to_mac(body_mac_, type, flags, payload, payload_length);
    }
    return send_broadcast(type, flags, payload, payload_length);
}

bool EspNowLink::send_broadcast(protocol::MessageType type,
                                std::uint8_t flags,
                                const std::uint8_t* payload,
                                std::uint8_t payload_length) {
    return send_to_mac(broadcast_mac(), type, flags, payload, payload_length);
}

bool EspNowLink::send_to_mac(const std::array<std::uint8_t, 6>& mac,
                             protocol::MessageType type,
                             std::uint8_t flags,
                             const std::uint8_t* payload,
                             std::uint8_t payload_length) {
    if (!began_) {
        return false;
    }
    std::array<std::uint8_t, protocol::kMaxEspNowPacketSize> packet{};
    std::size_t packet_length = 0;
    if (!protocol::encode_packet(type,
                                 role_,
                                 flags,
                                 sequence_++,
                                 millis(),
                                 payload,
                                 payload_length,
                                 packet.data(),
                                 packet.size(),
                                 &packet_length)) {
        return false;
    }
    return esp_now_send(mac.data(), packet.data(), packet_length) == ESP_OK;
}

bool EspNowLink::add_peer(const std::array<std::uint8_t, 6>& mac) {
    if (esp_now_is_peer_exist(mac.data())) {
        return true;
    }
    esp_now_peer_info_t peer{};
    std::memcpy(peer.peer_addr, mac.data(), mac.size());
    peer.channel = 0;
    peer.ifidx = WIFI_IF_STA;
    peer.encrypt = mac != broadcast_mac();
    if (peer.encrypt) {
        std::memcpy(peer.lmk, local_master_key_.data(), local_master_key_.size());
    }
    return esp_now_add_peer(&peer) == ESP_OK;
}

void EspNowLink::latch_body_peer(const std::array<std::uint8_t, 6>& mac) {
    if (body_peer_latched_ || mac == broadcast_mac() || mac == own_mac_) {
        return;
    }
    std::array<std::uint8_t, 6> configured_body{};
    if (parse_mac(AIDA_BODY_MAC, &configured_body) && mac != configured_body) {
        return;
    }
    if (!add_peer(mac)) {
        return;
    }
    body_mac_ = mac;
    body_peer_latched_ = true;
}

void EspNowLink::on_receive(const std::uint8_t* mac, const std::uint8_t* data, int length) {
    if (mac == nullptr || data == nullptr || length <= 0 ||
        length > static_cast<int>(protocol::kMaxEspNowPacketSize) || receive_queue_ == nullptr) {
        return;
    }
    QueueItem item;
    std::memcpy(item.mac.data(), mac, item.mac.size());
    std::memcpy(item.data.data(), data, length);
    item.length = static_cast<std::uint8_t>(length);
    if (xQueueSend(static_cast<QueueHandle_t>(receive_queue_), &item, 0) != pdTRUE) {
        ++dropped_receive_count_;
    }
}

bool EspNowLink::send_pairing_announce(std::uint32_t now_ms) {
    protocol::PairingAnnouncePayload announce;
    announce.role = role_;
    announce.protocol_min = protocol::kVersion;
    announce.protocol_max = protocol::kVersion;
    announce.capabilities = 0;
    announce.mac = own_mac_;
    announce.nonce = esp_random() ^ now_ms;

    std::array<std::uint8_t, protocol::kPairingAnnouncePayloadSize> payload{};
    if (!protocol::encode_pairing_announce_payload(announce, payload.data(), payload.size())) {
        return false;
    }
    return send_broadcast(protocol::MessageType::kPairingAnnounce, 0, payload.data(), payload.size());
}

bool EspNowLink::has_body_peer() const {
    return body_peer_latched_;
}

std::array<std::uint8_t, 6> EspNowLink::body_mac() const {
    return body_mac_;
}

std::array<std::uint8_t, 6> EspNowLink::own_mac() const {
    return own_mac_;
}

std::uint32_t EspNowLink::dropped_receive_count() const {
    return dropped_receive_count_;
}

}  // namespace aida::embedded
