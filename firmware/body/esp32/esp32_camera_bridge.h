#pragma once

// ESP32-S3 adapter that forwards completed head camera frames from the body
// ESP-NOW head-link receiver to the operator PC over UDP (ACAM datagrams).
//
// Opt-in hook: it is compiled only into PlatformIO env esp32-s3-camera-bridge
// and does nothing unless -DAIDA_BODY_CAMERA_BRIDGE=1. service() takes completed
// frames out of HeadLinkReceiver::take_frame(), so enable it only when no other
// consumer reads those frames.
//
// UDP sending needs the body to be on Wi-Fi as a station. Set
// -DAIDA_BODY_CAMERA_BRIDGE_UDP=1 and provide AIDA_BODY_CAMERA_WIFI_SSID /
// AIDA_BODY_CAMERA_WIFI_PASSWORD and AIDA_BODY_CAMERA_PC_HOST (operator PC IPv4)
// from the build environment (never committed). Without them frames are still
// taken and counted but not sent. Wi-Fi STA and ESP-NOW share one radio channel;
// coexistence with the head link is not verified on hardware.
//
// Build flags (all optional):
//   AIDA_BODY_CAMERA_BRIDGE=1          enable the adapter
//   AIDA_BODY_CAMERA_BRIDGE_UDP=1      join Wi-Fi and send UDP
//   AIDA_BODY_CAMERA_WIFI_SSID / _PASSWORD
//   AIDA_BODY_CAMERA_PC_HOST           operator PC IPv4 address, e.g. "192.168.4.2"
//   AIDA_BODY_CAMERA_PC_PORT           UDP port (default 47020)
//   AIDA_BODY_CAMERA_CHUNK_PAYLOAD     payload bytes per datagram (default 1200)
//   AIDA_BODY_CAMERA_STATUS_PERIOD_MS  periodic "CAMBRIDGE ..." serial line, 0 = off

#include <cstdint>

#include "../core/camera_bridge_packetizer.h"
#include "../core/head_link_receiver.h"

namespace aida::body::camera_bridge {

class Esp32CameraBridge {
public:
    bool begin();
    // Forwards at most one completed frame per call.
    void service(head_link::HeadLinkReceiver& receiver, std::uint32_t now_ms);

    bool enabled() const { return enabled_; }
    bool started() const { return started_; }
    bool udpStarted() const { return udp_started_; }
    const char* lastError() const { return last_error_; }
    const CameraBridgePacketizer::Metrics& metrics() const { return packetizer_.metrics(); }
    std::uint32_t framesTaken() const { return frames_taken_; }
    std::uint32_t framesNotSent() const { return frames_not_sent_; }

private:
    CameraBridgePacketizer packetizer_;
    std::uint32_t next_packet_seq_ = 0;
    std::uint32_t frames_taken_ = 0;
    std::uint32_t frames_not_sent_ = 0;
    bool enabled_ = false;
    bool started_ = false;
    bool udp_started_ = false;
    const char* last_error_ = nullptr;
    std::uint32_t last_status_ms_ = 0;
    void* udp_ = nullptr;
};

}  // namespace aida::body::camera_bridge
