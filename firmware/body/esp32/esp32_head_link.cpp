#include "esp32_head_link.h"

#if defined(ARDUINO)

#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>

#include <array>
#include <cstring>

#ifndef AIDA_BODY_HEAD_LINK
#define AIDA_BODY_HEAD_LINK 0
#endif
#ifndef AIDA_ESP_NOW_PMK
#define AIDA_ESP_NOW_PMK ""
#endif
#ifndef AIDA_ESP_NOW_LMK
#define AIDA_ESP_NOW_LMK ""
#endif
#ifndef AIDA_ESP_NOW_CHANNEL
#define AIDA_ESP_NOW_CHANNEL 1
#endif
#ifndef AIDA_HEAD_MAC
#define AIDA_HEAD_MAC ""
#endif
#ifndef AIDA_HEAD_LINK_STATUS_PERIOD_MS
#define AIDA_HEAD_LINK_STATUS_PERIOD_MS 0
#endif

namespace aida::body::head_link {
namespace {

constexpr std::size_t kReceiveQueueLength = 16;
constexpr std::size_t kKeyLength = 16;
constexpr std::size_t kKeyHexLength = 32;
constexpr int kMaxPacketsPerService = 16;

struct QueueItem {
    MacAddress mac{};
    std::array<std::uint8_t, protocol::kMaxEspNowPacketSize> data{};
    std::uint8_t length = 0;
};

QueueHandle_t receive_queue_handle = nullptr;
volatile std::uint32_t dropped_in_callback = 0;

void receive_callback(const std::uint8_t* mac, const std::uint8_t* data, int length) {
    if (mac == nullptr || data == nullptr || length <= 0 ||
        length > static_cast<int>(protocol::kMaxEspNowPacketSize) || receive_queue_handle == nullptr) {
        return;
    }
    QueueItem item;
    std::memcpy(item.mac.data(), mac, item.mac.size());
    std::memcpy(item.data.data(), data, static_cast<std::size_t>(length));
    item.length = static_cast<std::uint8_t>(length);
    if (xQueueSend(receive_queue_handle, &item, 0) != pdTRUE) {
        dropped_in_callback = dropped_in_callback + 1;
    }
}

int hex_value(char character) {
    if (character >= '0' && character <= '9') return character - '0';
    if (character >= 'a' && character <= 'f') return character - 'a' + 10;
    if (character >= 'A' && character <= 'F') return character - 'A' + 10;
    return -1;
}

bool parse_key(const char* text, std::array<std::uint8_t, kKeyLength>* out) {
    if (text == nullptr || std::strlen(text) != kKeyHexLength) {
        return false;
    }
    for (std::size_t index = 0; index < kKeyLength; ++index) {
        const int high = hex_value(text[index * 2]);
        const int low = hex_value(text[index * 2 + 1]);
        if (high < 0 || low < 0) {
            return false;
        }
        (*out)[index] = static_cast<std::uint8_t>((high << 4) | low);
    }
    return true;
}

bool parse_mac(const char* text, MacAddress* out) {
    if (text == nullptr || std::strlen(text) != 17) {
        return false;
    }
    for (std::size_t index = 0; index < out->size(); ++index) {
        const int high = hex_value(text[index * 3]);
        const int low = hex_value(text[index * 3 + 1]);
        if (high < 0 || low < 0) {
            return false;
        }
        if (index + 1 < out->size() && text[index * 3 + 2] != ':') {
            return false;
        }
        (*out)[index] = static_cast<std::uint8_t>((high << 4) | low);
    }
    return true;
}

#if AIDA_HEAD_LINK_STATUS_PERIOD_MS > 0
void print_mac(const MacAddress& mac) {
    for (std::size_t index = 0; index < mac.size(); ++index) {
        if (index != 0) Serial.print(':');
        if (mac[index] < 0x10) Serial.print('0');
        Serial.print(mac[index], HEX);
    }
}
#endif

}  // namespace

bool Esp32HeadLink::begin() {
    enabled_ = AIDA_BODY_HEAD_LINK != 0;
    if (!enabled_) {
        last_error_ = "disabled";
        return false;
    }

    std::array<std::uint8_t, kKeyLength> pmk{};
    std::array<std::uint8_t, kKeyLength> lmk{};
    if (!parse_key(AIDA_ESP_NOW_PMK, &pmk) || !parse_key(AIDA_ESP_NOW_LMK, &lmk)) {
        last_error_ = "AIDA_ESP_NOW_PMK/LMK missing or not 32 hex characters";
        return false;
    }

    HeadLinkReceiver::Config config;
    MacAddress pinned{};
    if (parse_mac(AIDA_HEAD_MAC, &pinned)) {
        config.pinned_head_mac = pinned;
    }
    receiver_ = HeadLinkReceiver(config);

    receive_queue_handle = xQueueCreate(kReceiveQueueLength, sizeof(QueueItem));
    if (receive_queue_handle == nullptr) {
        last_error_ = "receive queue allocation failed";
        return false;
    }
    receive_queue_ = receive_queue_handle;

    WiFi.persistent(false);
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    WiFi.disconnect();
    if (esp_wifi_set_channel(AIDA_ESP_NOW_CHANNEL, WIFI_SECOND_CHAN_NONE) != ESP_OK) {
        last_error_ = "esp_wifi_set_channel failed";
        return false;
    }
    if (esp_now_init() != ESP_OK) {
        last_error_ = "esp_now_init failed";
        return false;
    }
    if (esp_now_set_pmk(pmk.data()) != ESP_OK) {
        last_error_ = "esp_now_set_pmk failed";
        return false;
    }
    esp_now_register_recv_cb(receive_callback);

    // Broadcast peer receives the unencrypted pairing announces.
    esp_now_peer_info_t broadcast{};
    std::memcpy(broadcast.peer_addr, kBroadcastMac.data(), kBroadcastMac.size());
    broadcast.channel = 0;
    broadcast.ifidx = WIFI_IF_STA;
    broadcast.encrypt = false;
    if (!esp_now_is_peer_exist(kBroadcastMac.data()) && esp_now_add_peer(&broadcast) != ESP_OK) {
        last_error_ = "broadcast peer add failed";
        return false;
    }

    if (esp_wifi_get_mac(WIFI_IF_STA, own_mac_.data()) != ESP_OK) {
        own_mac_.fill(0);
    }
    // Keep the LMK for later peer registration.
    std::memcpy(lmk_.data(), lmk.data(), lmk.size());
    started_ = true;
    last_error_ = nullptr;
    return true;
}

void Esp32HeadLink::service(std::uint32_t now_ms) {
    if (!started_) {
        return;
    }
    QueueItem item;
    for (int count = 0; count < kMaxPacketsPerService; ++count) {
        if (xQueueReceive(receive_queue_handle, &item, 0) != pdTRUE) {
            break;
        }
        receiver_.on_receive(item.mac, item.data.data(), item.length, now_ms);
    }
    receiver_.tick(now_ms);

    if (receiver_.has_head_peer() && (!head_peer_added_ || added_head_peer_ != receiver_.head_mac())) {
        const MacAddress head = receiver_.head_mac();
        if (head_peer_added_ && esp_now_is_peer_exist(added_head_peer_.data())) {
            esp_now_del_peer(added_head_peer_.data());
        }
        esp_now_peer_info_t peer{};
        std::memcpy(peer.peer_addr, head.data(), head.size());
        peer.channel = 0;
        peer.ifidx = WIFI_IF_STA;
        peer.encrypt = true;
        std::memcpy(peer.lmk, lmk_.data(), lmk_.size());
        if (esp_now_is_peer_exist(head.data()) || esp_now_add_peer(&peer) == ESP_OK) {
            added_head_peer_ = head;
            head_peer_added_ = true;
        }
    }

    OutgoingPacket packet;
    while (receiver_.pop_outgoing(&packet)) {
        const bool ok = head_peer_added_ && packet.destination == added_head_peer_ &&
                        esp_now_send(packet.destination.data(), packet.data.data(), packet.length) == ESP_OK;
        receiver_.note_send_result(ok);
    }

#if AIDA_HEAD_LINK_STATUS_PERIOD_MS > 0
    if (static_cast<std::uint32_t>(now_ms - last_status_ms_) >= AIDA_HEAD_LINK_STATUS_PERIOD_MS) {
        last_status_ms_ = now_ms;
        const LinkMetrics& m = receiver_.metrics();
        Serial.print(F("HEADLINK state="));
        Serial.print(link_state_name(receiver_.state()));
        Serial.print(F(" head="));
        print_mac(receiver_.head_mac());
        Serial.print(F(" own="));
        print_mac(own_mac_);
        Serial.print(F(" rx="));
        Serial.print(m.received_packets);
        Serial.print(F(" ok="));
        Serial.print(m.accepted_packets);
        Serial.print(F(" hb="));
        Serial.print(m.heartbeats);
        Serial.print(F(" frames="));
        Serial.print(m.camera_frames_completed);
        Serial.print(F(" decode_err="));
        Serial.print(m.decode_errors);
        Serial.print(F(" peer_rej="));
        Serial.print(m.rejected_peer);
        Serial.print(F(" qdrop="));
        Serial.println(dropped_in_callback);
    }
#endif
}

}  // namespace aida::body::head_link

#else  // !ARDUINO: host builds never touch the radio.

namespace aida::body::head_link {

bool Esp32HeadLink::begin() {
    last_error_ = "not an Arduino build";
    return false;
}

void Esp32HeadLink::service(std::uint32_t) {}

}  // namespace aida::body::head_link

#endif  // ARDUINO
