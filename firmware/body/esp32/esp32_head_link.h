#pragma once

// ESP32-S3 ESP-NOW adapter for the body-side head link receiver.
//
// The link is opt-in: it only starts when -DAIDA_BODY_HEAD_LINK=1 is set and
// both AIDA_ESP_NOW_PMK and AIDA_ESP_NOW_LMK are provided as 32 hexadecimal
// characters (build environment or firmware/head/secrets.env, never committed).
// Without those, begin() leaves the radio untouched and the existing motor,
// IMU, servo and serial telemetry behaviour is unchanged.
//
// Build flags (all optional):
//   AIDA_BODY_HEAD_LINK=1            enable the link
//   AIDA_ESP_NOW_PMK / _LMK          16-byte keys as 32 hex chars (same as head)
//   AIDA_ESP_NOW_CHANNEL            Wi-Fi channel, default 1 (same as head)
//   AIDA_HEAD_MAC                   "aa:bb:cc:dd:ee:ff" to pin the head peer
//   AIDA_HEAD_LINK_STATUS_PERIOD_MS periodic "HEADLINK ..." serial line, 0 = off

#include <cstdint>

#include "../core/head_link_receiver.h"

namespace aida::body::head_link {

class Esp32HeadLink {
public:
    // Returns true when the link is enabled and ESP-NOW started.
    bool begin();
    // Drains received packets, advances timeouts, sends queued packets.
    void service(std::uint32_t now_ms);

    bool enabled() const { return enabled_; }
    bool started() const { return started_; }
    const char* lastError() const { return last_error_; }
    HeadLinkReceiver& receiver() { return receiver_; }
    const HeadLinkReceiver& receiver() const { return receiver_; }
    MacAddress ownMac() const { return own_mac_; }

private:
    HeadLinkReceiver receiver_;
    bool enabled_ = false;
    bool started_ = false;
    const char* last_error_ = nullptr;
    MacAddress own_mac_{};
    std::array<std::uint8_t, 16> lmk_{};
    MacAddress added_head_peer_{};
    bool head_peer_added_ = false;
    std::uint32_t last_status_ms_ = 0;
    void* receive_queue_ = nullptr;
};

}  // namespace aida::body::head_link
