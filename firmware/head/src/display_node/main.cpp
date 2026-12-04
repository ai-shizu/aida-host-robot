#include <Arduino.h>
#include <Wire.h>

#include <array>
#include <algorithm>
#include <cstdio>

#include "aida/face_model.h"
#include "aida/protocol.h"
#include "aida_embedded/board_waveshare.h"
#include "aida_embedded/espnow_link.h"
#include "aida_display/face_renderer.h"
#include "aida_display/lgfx_waveshare.h"
#include "aida_display/qmi8658.h"

using aida::embedded::EspNowLink;
using aida::embedded::ReceivedPacket;
using aida::embedded::FaceRenderer;
using aida::embedded::Qmi8658;
using aida::embedded::WaveshareRoundDisplay;
using aida::face::FaceModel;
using namespace aida::protocol;
namespace boards = aida::boards;

namespace {

constexpr std::uint32_t kRenderIntervalMs = 50;
constexpr std::uint32_t kHeartbeatIntervalMs = 1000;
constexpr std::uint32_t kImuIntervalMs = 100;

WaveshareRoundDisplay display;
FaceRenderer renderer(&display);
FaceModel face_model;
EspNowLink espnow_link(Role::kHeadDisplay);
Qmi8658 imu;

bool display_ready = false;
std::uint8_t error_count = 0;
std::uint32_t last_render_ms = 0;
std::uint32_t last_heartbeat_ms = 0;
std::uint32_t last_imu_ms = 0;

void count_error() {
    if (error_count < 255) {
        ++error_count;
    }
}

void send_error_event(ErrorSeverity severity, std::uint16_t code, const char* message) {
    std::array<std::uint8_t, kMaxPayloadSize> payload{};
    const std::size_t length = encode_error_event_payload(
        severity, code, Role::kHeadDisplay, message, payload.data(), payload.size());
    if (length > 0) {
        espnow_link.send_to_body(MessageType::kErrorEvent, 0, payload.data(), static_cast<std::uint8_t>(length));
    }
    count_error();
}

void send_ack(const DecodedPacket& packet, AckStatus status, std::uint16_t command_id) {
    AckPayload ack;
    ack.acked_sequence = packet.sequence;
    ack.acked_type = packet.type;
    ack.status = status;
    ack.command_id = command_id;

    std::array<std::uint8_t, kAckPayloadSize> payload{};
    if (encode_ack_payload(ack, payload.data(), payload.size())) {
        espnow_link.send_to_body(MessageType::kAck, 0, payload.data(), payload.size());
    }
}

void handle_face_command(const DecodedPacket& packet) {
    FaceCommandPayload command;
    if (!decode_face_command_payload(packet.payload.data(), packet.payload_length, &command)) {
        send_ack(packet, AckStatus::kInvalid, 0);
        send_error_event(ErrorSeverity::kWarning, 0x0101, "invalid face command");
        return;
    }
    face_model.apply_command(command, millis());
    send_ack(packet, AckStatus::kOk, command.command_id);
}

void handle_motion_cue(const DecodedPacket& packet) {
    MotionCuePayload cue;
    if (!decode_motion_cue_payload(packet.payload.data(), packet.payload_length, &cue)) {
        send_ack(packet, AckStatus::kInvalid, 0);
        send_error_event(ErrorSeverity::kWarning, 0x0102, "invalid motion cue");
        return;
    }
    face_model.apply_command(aida::face::face_command_for_motion_cue(cue), millis());
    send_ack(packet, AckStatus::kOk, cue.command_id);
}

bool from_body_peer(const ReceivedPacket& received) {
    return espnow_link.has_body_peer() && received.mac == espnow_link.body_mac();
}

void handle_packet(const ReceivedPacket& received) {
    DecodedPacket packet;
    if (decode_packet(received.data.data(), received.length, &packet) != DecodeError::kNone) {
        send_error_event(ErrorSeverity::kWarning, 0x0100, "invalid packet");
        return;
    }
    if ((packet.type == MessageType::kFaceCommand || packet.type == MessageType::kMotionCue ||
         packet.type == MessageType::kCameraControl) &&
        !from_body_peer(received)) {
        return;
    }

    switch (packet.type) {
        case MessageType::kFaceCommand:
            handle_face_command(packet);
            break;
        case MessageType::kMotionCue:
            handle_motion_cue(packet);
            break;
        case MessageType::kPairingAnnounce:
        case MessageType::kHeartbeat:
        case MessageType::kAck:
        case MessageType::kCameraMetadata:
        case MessageType::kCameraChunk:
        case MessageType::kImuTelemetry:
        case MessageType::kErrorEvent:
            break;
        case MessageType::kCameraControl:
            send_ack(packet, AckStatus::kUnsupported, 0);
            break;
    }
}

std::uint16_t battery_mv() {
    const std::uint32_t pin_mv = analogReadMilliVolts(boards::waveshare::kBatteryAdcPin);
    return static_cast<std::uint16_t>(std::min<std::uint32_t>(pin_mv * 3, 65535));
}

void send_heartbeat(std::uint32_t now_ms) {
    HeartbeatPayload heartbeat;
    heartbeat.uptime_ms = now_ms;
    heartbeat.battery_mv = battery_mv();
    heartbeat.node_state = !display_ready || !imu.available() ? NodeState::kDegraded
                           : espnow_link.has_body_peer()          ? NodeState::kReady
                                                           : NodeState::kPairing;
    heartbeat.camera_state = 0;
    heartbeat.face_state = face_model.target_state();
    heartbeat.error_count = error_count;

    std::array<std::uint8_t, kHeartbeatPayloadSize> payload{};
    if (encode_heartbeat_payload(heartbeat, payload.data(), payload.size())) {
        espnow_link.send_to_body(MessageType::kHeartbeat, 0, payload.data(), payload.size());
    }
}

void send_imu_telemetry() {
    ImuTelemetryPayload sample;
    if (!imu.read(&sample)) {
        return;
    }
    std::array<std::uint8_t, kImuTelemetryPayloadSize> payload{};
    if (encode_imu_telemetry_payload(sample, payload.data(), payload.size())) {
        espnow_link.send_to_body(MessageType::kImuTelemetry, 0, payload.data(), payload.size());
    }
}

}  // namespace

void setup() {
    Serial.begin(115200);
    analogReadResolution(12);
    pinMode(boards::waveshare::kBatteryAdcPin, INPUT);

    display_ready = renderer.begin();
    imu.begin(Wire,
              boards::waveshare::kI2cSdaPin,
              boards::waveshare::kI2cSclPin,
              boards::waveshare::kQmi8658AddressHigh);

    if (!espnow_link.begin()) {
        count_error();
    } else {
        if (!display_ready) {
            send_error_event(ErrorSeverity::kError, 0x0103, "display init failed");
        }
        if (!imu.available()) {
            send_error_event(ErrorSeverity::kWarning, 0x0104, "imu unavailable");
        }
    }
}

void loop() {
    const std::uint32_t now_ms = millis();
    espnow_link.loop(now_ms);

    ReceivedPacket received;
    while (espnow_link.poll(&received)) {
        handle_packet(received);
    }

    const std::uint32_t loop_now_ms = millis();
    if (display_ready && static_cast<std::uint32_t>(loop_now_ms - last_render_ms) >= kRenderIntervalMs) {
        renderer.render(face_model.update(loop_now_ms));
        last_render_ms = loop_now_ms;
    } else {
        face_model.update(loop_now_ms);
    }

    if (static_cast<std::uint32_t>(loop_now_ms - last_heartbeat_ms) >= kHeartbeatIntervalMs) {
        send_heartbeat(loop_now_ms);
        last_heartbeat_ms = loop_now_ms;
    }

    if (imu.available() && static_cast<std::uint32_t>(now_ms - last_imu_ms) >= kImuIntervalMs) {
        send_imu_telemetry();
        last_imu_ms = now_ms;
    }

    delay(1);
}
