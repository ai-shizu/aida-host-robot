#include "esp32_camera_bridge.h"

#if defined(ARDUINO)

#include <Arduino.h>

#include "aida/camera_stream.h"
#include "esp32_wifi_station.h"

#ifndef AIDA_BODY_CAMERA_BRIDGE
#define AIDA_BODY_CAMERA_BRIDGE 0
#endif
#ifndef AIDA_BODY_CAMERA_BRIDGE_UDP
#define AIDA_BODY_CAMERA_BRIDGE_UDP 0
#endif
#ifndef AIDA_BODY_CAMERA_WIFI_SSID
#ifdef AIDA_BODY_WIFI_SSID
#define AIDA_BODY_CAMERA_WIFI_SSID AIDA_BODY_WIFI_SSID
#else
#define AIDA_BODY_CAMERA_WIFI_SSID ""
#endif
#endif
#ifndef AIDA_BODY_CAMERA_WIFI_PASSWORD
#ifdef AIDA_BODY_WIFI_PASSWORD
#define AIDA_BODY_CAMERA_WIFI_PASSWORD AIDA_BODY_WIFI_PASSWORD
#else
#define AIDA_BODY_CAMERA_WIFI_PASSWORD ""
#endif
#endif
#ifndef AIDA_BODY_CAMERA_PC_HOST
#define AIDA_BODY_CAMERA_PC_HOST ""
#endif
#ifndef AIDA_BODY_CAMERA_PC_PORT
#define AIDA_BODY_CAMERA_PC_PORT 47020
#endif
#ifndef AIDA_BODY_CAMERA_CHUNK_PAYLOAD
#define AIDA_BODY_CAMERA_CHUNK_PAYLOAD 1200
#endif
#ifndef AIDA_BODY_CAMERA_STATUS_PERIOD_MS
#define AIDA_BODY_CAMERA_STATUS_PERIOD_MS 0
#endif

#if AIDA_BODY_CAMERA_BRIDGE_UDP
#include <WiFi.h>
#include <WiFiUdp.h>
#endif

namespace aida::body::camera_bridge {
namespace {

class NullSink : public DatagramSink {
public:
    bool send(const std::uint8_t*, std::size_t) override { return true; }
};

#if AIDA_BODY_CAMERA_BRIDGE_UDP
class UdpSink : public DatagramSink {
public:
    UdpSink(WiFiUDP* udp, const char* host, std::uint16_t port) : udp_(udp), host_(host), port_(port) {}
    bool send(const std::uint8_t* datagram, std::size_t length) override {
        if (udp_ == nullptr || WiFi.status() != WL_CONNECTED) {
            return false;
        }
        if (!udp_->beginPacket(host_, port_)) {
            return false;
        }
        const std::size_t written = udp_->write(datagram, length);
        return udp_->endPacket() == 1 && written == length;
    }

private:
    WiFiUDP* udp_;
    const char* host_;
    std::uint16_t port_;
};
#endif

}  // namespace

bool Esp32CameraBridge::begin() {
    enabled_ = AIDA_BODY_CAMERA_BRIDGE != 0;
    started_ = false;
    udp_started_ = false;
    if (!enabled_) {
        return false;
    }
    CameraBridgePacketizer::Config config;
    config.chunk_payload_bytes = static_cast<std::size_t>(AIDA_BODY_CAMERA_CHUNK_PAYLOAD);
    packetizer_ = CameraBridgePacketizer(config);
    started_ = true;

#if AIDA_BODY_CAMERA_BRIDGE_UDP
    const char* ssid = AIDA_BODY_CAMERA_WIFI_SSID;
    const char* host = AIDA_BODY_CAMERA_PC_HOST;
    if (ssid[0] != '\0' && host[0] != '\0') {
        beginAidaWifiStation(ssid, AIDA_BODY_CAMERA_WIFI_PASSWORD);
        udp_ = new WiFiUDP();
        udp_started_ = true;
    } else {
        last_error_ = "camera bridge Wi-Fi SSID or operator PC host not set";
    }
#endif
    return true;
}

void Esp32CameraBridge::service(head_link::HeadLinkReceiver& receiver, std::uint32_t now_ms) {
    if (!started_) {
        return;
    }
    camera::ReceivedFrame frame;
    if (receiver.take_frame(&frame)) {
        ++frames_taken_;
        FrameDescriptor descriptor;
        descriptor.frame_id = frame.frame_id;
        descriptor.format = frame.format == protocol::CameraFrameFormat::kJpeg ? FrameFormat::kJpeg
                                                                            : static_cast<FrameFormat>(0);
        descriptor.capture_timestamp_ms = now_ms;
        if (receiver.has_camera_metadata() && receiver.last_camera_metadata().frame_id == frame.frame_id) {
            const protocol::CameraMetadataPayload& meta = receiver.last_camera_metadata();
            descriptor.width = meta.width;
            descriptor.height = meta.height;
            descriptor.capture_timestamp_ms = meta.capture_timestamp_ms;
        }
        descriptor.has_expected_crc32 = true;
        descriptor.expected_crc32 = frame.crc32;
        descriptor.data = frame.data.data();
        descriptor.size = frame.data.size();

        bool sent = false;
#if AIDA_BODY_CAMERA_BRIDGE_UDP
        if (udp_started_) {
            UdpSink sink(static_cast<WiFiUDP*>(udp_), AIDA_BODY_CAMERA_PC_HOST,
                         static_cast<std::uint16_t>(AIDA_BODY_CAMERA_PC_PORT));
            sent = packetizer_.packetize(descriptor, next_packet_seq_, sink).status == PacketizeStatus::kOk;
        }
#endif
        if (!sent) {
            // Count the frame through the packetizer without transmitting.
            NullSink sink;
            packetizer_.packetize(descriptor, next_packet_seq_, sink);
            ++frames_not_sent_;
        }
    }

#if AIDA_BODY_CAMERA_STATUS_PERIOD_MS > 0
    if (static_cast<std::uint32_t>(now_ms - last_status_ms_) >= AIDA_BODY_CAMERA_STATUS_PERIOD_MS) {
        last_status_ms_ = now_ms;
        const CameraBridgePacketizer::Metrics& m = packetizer_.metrics();
        Serial.print(F("CAMBRIDGE taken="));
        Serial.print(frames_taken_);
        Serial.print(F(" forwarded="));
        Serial.print(m.frames_packetized - frames_not_sent_);
        Serial.print(F(" not_sent="));
        Serial.print(frames_not_sent_);
        Serial.print(F(" rejected="));
        Serial.print(m.frames_rejected);
        Serial.print(F(" datagrams="));
        Serial.print(m.datagrams_sent);
        Serial.print(F(" send_fail="));
        Serial.println(m.send_failures);
    }
#endif
}

}  // namespace aida::body::camera_bridge

#else  // !ARDUINO: host builds never touch Wi-Fi.

namespace aida::body::camera_bridge {

bool Esp32CameraBridge::begin() {
    last_error_ = "not an Arduino build";
    return false;
}

void Esp32CameraBridge::service(head_link::HeadLinkReceiver&, std::uint32_t) {}

}  // namespace aida::body::camera_bridge

#endif  // ARDUINO
