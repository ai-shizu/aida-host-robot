// Host tests for the body-side ESP-NOW head link receiver.
// Golden packets are produced by the head firmware codec
// (firmware/head/lib/aida_core), which the body build compiles directly.

#include <cstdint>
#include <cstring>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

#include "aida/camera_stream.h"
#include "aida/crc.h"
#include "aida/protocol.h"
#include "head_link_receiver.h"

namespace {

using namespace aida;
using namespace aida::body::head_link;
using protocol::MessageType;
using protocol::Role;

const MacAddress kHeadMac = {0x34, 0x85, 0x18, 0x01, 0x02, 0x03};
const MacAddress kOtherHeadMac = {0x34, 0x85, 0x18, 0x0A, 0x0B, 0x0C};
const MacAddress kBodyMac = {0xF0, 0xF5, 0xBD, 0x04, 0x05, 0x06};

int g_checks = 0;

void expect(bool condition, const std::string& message) {
    ++g_checks;
    if (!condition) {
        throw std::runtime_error(message);
    }
}

std::vector<std::uint8_t> head_packet(MessageType type,
                                     Role sender,
                                     std::uint16_t sequence,
                                     const std::uint8_t* payload,
                                     std::uint8_t payload_length,
                                     std::uint32_t timestamp_ms = 1234) {
    std::vector<std::uint8_t> out(protocol::kMaxEspNowPacketSize, 0);
    std::size_t length = 0;
    if (!protocol::encode_packet(type, sender, 0, sequence, timestamp_ms, payload, payload_length,
                                 out.data(), out.size(), &length)) {
        throw std::runtime_error("head encoder rejected test packet");
    }
    out.resize(length);
    return out;
}

std::vector<std::uint8_t> pairing_announce(const MacAddress& source,
                                          Role role,
                                          std::uint16_t sequence,
                                          const MacAddress* announced_mac = nullptr) {
    protocol::PairingAnnouncePayload announce;
    announce.role = role;
    announce.mac = announced_mac != nullptr ? *announced_mac : source;
    announce.nonce = 0xDEADBEEF;
    std::array<std::uint8_t, protocol::kPairingAnnouncePayloadSize> payload{};
    expect(protocol::encode_pairing_announce_payload(announce, payload.data(), payload.size()),
           "encode pairing announce");
    return head_packet(MessageType::kPairingAnnounce, role, sequence, payload.data(),
                       static_cast<std::uint8_t>(payload.size()));
}

std::vector<std::uint8_t> heartbeat(std::uint16_t sequence,
                                   Role sender = Role::kHeadCamera,
                                   std::uint32_t uptime_ms = 5000,
                                   protocol::NodeState node_state = protocol::NodeState::kReady) {
    protocol::HeartbeatPayload hb;
    hb.uptime_ms = uptime_ms;
    hb.battery_mv = 0;
    hb.node_state = node_state;
    hb.camera_state = 1;
    hb.face_state = protocol::FaceState::kNeutral;
    hb.error_count = 2;
    std::array<std::uint8_t, protocol::kHeartbeatPayloadSize> payload{};
    expect(protocol::encode_heartbeat_payload(hb, payload.data(), payload.size()), "encode heartbeat");
    return head_packet(MessageType::kHeartbeat, sender, sequence, payload.data(),
                       static_cast<std::uint8_t>(payload.size()));
}

ReceiveResult feed(HeadLinkReceiver& rx, const MacAddress& mac, const std::vector<std::uint8_t>& packet,
                   std::uint32_t now_ms) {
    return rx.on_receive(mac, packet.data(), packet.size(), now_ms);
}

void pair(HeadLinkReceiver& rx, std::uint32_t now_ms = 100) {
    expect(feed(rx, kHeadMac, pairing_announce(kHeadMac, Role::kHeadCamera, 1), now_ms) ==
               ReceiveResult::kPaired,
           "pairing announce pairs");
}

std::vector<std::uint8_t> make_frame(std::size_t size) {
    std::vector<std::uint8_t> frame(size);
    for (std::size_t i = 0; i < size; ++i) {
        frame[i] = static_cast<std::uint8_t>((i * 37 + 11) & 0xFF);
    }
    return frame;
}

// Mirrors camera_node: metadata first, then chunks at 1 ms pacing.
struct FramePackets {
    std::vector<std::uint8_t> metadata;
    std::vector<std::vector<std::uint8_t>> chunks;
    std::uint32_t crc32 = 0;
};

FramePackets camera_frame_packets(const std::vector<std::uint8_t>& frame,
                                 std::uint16_t frame_id,
                                 std::uint16_t first_sequence,
                                 std::size_t chunk_data = 200) {
    camera::FragmentedFrame fragmented;
    expect(camera::fragment_frame(frame.data(), frame.size(), frame_id, chunk_data, &fragmented) ==
               camera::FragmentStatus::kOk,
           "fragment frame");
    FramePackets packets;
    packets.crc32 = fragmented.crc32;
    protocol::CameraMetadataPayload metadata;
    metadata.frame_id = frame_id;
    metadata.width = 320;
    metadata.height = 240;
    metadata.total_size_bytes = fragmented.frame_size_bytes;
    metadata.total_chunks = fragmented.total_chunks;
    metadata.frame_crc32 = fragmented.crc32;
    metadata.capture_timestamp_ms = 4242;
    metadata.jpeg_quality = 12;
    metadata.frames_per_second = 3;
    std::array<std::uint8_t, protocol::kCameraMetadataPayloadSize> payload{};
    expect(protocol::encode_camera_metadata_payload(metadata, payload.data(), payload.size()),
           "encode metadata");
    packets.metadata = head_packet(MessageType::kCameraMetadata, Role::kHeadCamera, first_sequence,
                                   payload.data(), static_cast<std::uint8_t>(payload.size()));
    std::uint16_t sequence = static_cast<std::uint16_t>(first_sequence + 1);
    for (const auto& chunk : fragmented.chunks) {
        packets.chunks.push_back(head_packet(MessageType::kCameraChunk, Role::kHeadCamera, sequence++,
                                             chunk.data(), static_cast<std::uint8_t>(chunk.size())));
    }
    return packets;
}

// ---------------------------------------------------------------- golden bytes

void test_golden_heartbeat_bytes_match_wire_protocol() {
    const auto packet = heartbeat(0x0201, Role::kHeadCamera, 0x04030201);
    // 14-byte header + 10-byte heartbeat + 2-byte CRC.
    expect(packet.size() == 26, "heartbeat packet is 26 bytes");
    const std::vector<std::uint8_t> header = {
        0xDA, 0xA1,  // magic 0xA1DA little endian
        0x01,        // version
        0x05,        // heartbeat
        0x03,        // head camera
        0x00,        // flags
        0x01, 0x02,  // sequence
        0xD2, 0x04, 0x00, 0x00,  // timestamp 1234
        0x0A,        // payload length
        0x00,        // reserved
    };
    expect(std::equal(header.begin(), header.end(), packet.begin()), "golden header bytes");
    const std::vector<std::uint8_t> payload = {
        0x01, 0x02, 0x03, 0x04,  // uptime
        0x00, 0x00,              // battery mV
        0x02,                    // node ready
        0x01,                    // camera idle
        0x00,                    // neutral face
        0x02,                    // error count
    };
    expect(std::equal(payload.begin(), payload.end(), packet.begin() + 14), "golden heartbeat payload");
    const std::uint16_t crc = crc16_ccitt(packet.data(), packet.size() - 2, 0xFFFF);
    expect(packet[24] == (crc & 0xFF) && packet[25] == (crc >> 8), "CRC16 stored little endian");

    // CRC-16/CCITT-FALSE check value for "123456789" is 0x29B1.
    const std::uint8_t check[] = {'1', '2', '3', '4', '5', '6', '7', '8', '9'};
    expect(crc16_ccitt(check, sizeof(check), 0xFFFF) == 0x29B1, "CRC16-CCITT check value");
}

void test_body_decodes_every_head_encoded_message_type() {
    HeadLinkReceiver rx;
    pair(rx);
    expect(feed(rx, kHeadMac, heartbeat(2), 200) == ReceiveResult::kAccepted, "heartbeat accepted");
    expect(rx.last_heartbeat().uptime_ms == 5000 && rx.last_heartbeat().error_count == 2,
           "heartbeat fields decoded");

    protocol::AckPayload ack;
    ack.acked_sequence = 7;
    ack.acked_type = MessageType::kCameraControl;
    ack.status = protocol::AckStatus::kOk;
    ack.command_id = 42;
    std::array<std::uint8_t, protocol::kAckPayloadSize> ack_payload{};
    expect(protocol::encode_ack_payload(ack, ack_payload.data(), ack_payload.size()), "encode ack");
    expect(feed(rx, kHeadMac, head_packet(MessageType::kAck, Role::kHeadCamera, 3, ack_payload.data(),
                                          ack_payload.size()), 210) == ReceiveResult::kAccepted,
           "ack accepted");
    expect(rx.has_ack() && rx.last_ack().command_id == 42 &&
               rx.last_ack().acked_type == MessageType::kCameraControl,
           "ack fields decoded");

    std::array<std::uint8_t, protocol::kMaxPayloadSize> err{};
    const std::size_t err_len = protocol::encode_error_event_payload(
        protocol::ErrorSeverity::kWarning, 0x0203, Role::kHeadCamera, "capture failed", err.data(), err.size());
    expect(err_len > 0, "encode error event");
    expect(feed(rx, kHeadMac, head_packet(MessageType::kErrorEvent, Role::kHeadCamera, 4, err.data(),
                                          static_cast<std::uint8_t>(err_len)), 220) == ReceiveResult::kAccepted,
           "error event accepted");
    expect(rx.has_error_event() && rx.last_error_event().code == 0x0203, "error event decoded");

    protocol::FusionTargetPayload fusion;
    fusion.frame_id = 12;
    fusion.flags = protocol::kFusionFlagRangeValid | protocol::kFusionFlagGoalValid;
    fusion.bearing_cdeg = 1200;
    fusion.range_mm = 800;
    fusion.goal_forward_mm = 550;
    fusion.goal_left_mm = 0;
    fusion.goal_yaw_cdeg = 1200;
    fusion.valid_zone_count = 1;
    std::array<std::uint8_t, protocol::kFusionTargetPayloadSize> fusion_payload{};
    expect(protocol::encode_fusion_target_payload(fusion, fusion_payload.data(), fusion_payload.size()),
           "encode fusion target");
    expect(feed(rx, kHeadMac, head_packet(MessageType::kFusionTarget, Role::kHeadCamera, 5,
                                          fusion_payload.data(), fusion_payload.size()), 230) ==
               ReceiveResult::kAccepted,
           "fusion target accepted");
    expect(rx.has_fusion_target() && rx.fusion_target_count() == 1 && rx.metrics().fusion_targets == 1,
           "fusion target counted");
    protocol::FusionTargetPayload taken;
    expect(rx.take_fusion_target(&taken) && taken.frame_id == 12 && taken.range_mm == 800 &&
               taken.goal_forward_mm == 550,
           "fusion target delivered once with fields");
    expect(!rx.take_fusion_target(&taken), "fusion target is not delivered twice");
}

void test_body_outgoing_packets_decode_as_body_role_on_head() {
    HeadLinkReceiver rx;
    pair(rx);
    rx.tick(150);
    OutgoingPacket out;
    expect(rx.pop_outgoing(&out), "body queues heartbeat after pairing");
    expect(out.destination == kHeadMac, "body heartbeat targets head peer");
    protocol::DecodedPacket decoded;
    expect(protocol::decode_packet(out.data.data(), out.length, &decoded) == protocol::DecodeError::kNone,
           "head decoder accepts body packet");
    expect(decoded.sender == Role::kBody && decoded.type == MessageType::kHeartbeat,
           "body packet is body-role heartbeat (head latches body peer on it)");

    protocol::CameraControlPayload control;
    control.command_id = 9;
    control.action = protocol::CameraAction::kCaptureOnce;
    expect(rx.queue_camera_control(control, 160), "queue camera control");
    expect(rx.pop_outgoing(&out), "camera control dequeued");
    expect(protocol::decode_packet(out.data.data(), out.length, &decoded) == protocol::DecodeError::kNone,
           "head decoder accepts camera control");
    protocol::CameraControlPayload parsed;
    expect(decoded.type == MessageType::kCameraControl && decoded.sender == Role::kBody &&
               protocol::decode_camera_control_payload(decoded.payload.data(), decoded.payload_length, &parsed) &&
               parsed.command_id == 9 && parsed.action == protocol::CameraAction::kCaptureOnce,
           "camera control round trip");
    expect(decoded.sequence == 1, "transmit sequence increments");
}

// ------------------------------------------------------------- end to end

void test_pairing_heartbeat_camera_frame_end_to_end() {
    HeadLinkReceiver rx;
    expect(rx.state() == LinkState::kUnpaired, "starts unpaired");
    pair(rx, 100);
    expect(rx.state() == LinkState::kPaired && rx.has_head_peer() && rx.head_mac() == kHeadMac &&
               rx.head_role() == Role::kHeadCamera,
           "paired records head MAC and role");

    expect(feed(rx, kHeadMac, heartbeat(2, Role::kHeadCamera, 9000), 1000) == ReceiveResult::kAccepted,
           "heartbeat accepted");
    expect(rx.state() == LinkState::kActive && rx.last_heartbeat_ms() == 1000 &&
               rx.last_heartbeat().uptime_ms == 9000,
           "heartbeat makes link active and records time/uptime");

    const auto frame = make_frame(950);
    const auto packets = camera_frame_packets(frame, 5, 3);
    expect(packets.chunks.size() == 5, "950 bytes at 200 per chunk is 5 chunks");
    expect(feed(rx, kHeadMac, packets.metadata, 1100) == ReceiveResult::kAccepted, "metadata accepted");
    expect(rx.has_camera_metadata() && rx.last_camera_metadata().frame_id == 5 &&
               rx.last_camera_metadata().width == 320 && rx.last_camera_metadata().frame_crc32 == packets.crc32,
           "metadata fields recorded");
    ReceiveResult last = ReceiveResult::kAccepted;
    for (std::size_t i = 0; i < packets.chunks.size(); ++i) {
        last = feed(rx, kHeadMac, packets.chunks[i], 1101 + static_cast<std::uint32_t>(i));
    }
    expect(last == ReceiveResult::kFrameComplete, "last chunk completes frame");
    camera::ReceivedFrame received;
    expect(rx.take_frame(&received), "completed frame available");
    expect(received.frame_id == 5 && received.data == frame && received.crc32 == packets.crc32,
           "reassembled frame equals source");
    expect(!rx.take_frame(&received), "frame delivered once");
    expect(rx.metrics().camera_frames_completed == 1 && rx.metrics().lost_sequences == 0,
           "frame metrics");
}

void test_out_of_order_chunks_reassemble() {
    HeadLinkReceiver rx;
    pair(rx);
    feed(rx, kHeadMac, heartbeat(2), 1000);
    const auto frame = make_frame(700);
    const auto packets = camera_frame_packets(frame, 8, 3);
    feed(rx, kHeadMac, packets.metadata, 1100);
    const std::size_t order[] = {2, 0, 3, 1};
    ReceiveResult last = ReceiveResult::kAccepted;
    for (std::size_t index : order) {
        last = feed(rx, kHeadMac, packets.chunks[index], 1110);
    }
    expect(last == ReceiveResult::kFrameComplete, "out-of-order chunks complete");
    camera::ReceivedFrame received;
    expect(rx.take_frame(&received) && received.data == frame, "out-of-order frame matches");
    expect(rx.metrics().out_of_order_sequences > 0, "out-of-order sequences counted");
}

void test_duplicate_chunk_and_sequence_are_counted() {
    HeadLinkReceiver rx;
    pair(rx);
    feed(rx, kHeadMac, heartbeat(2), 1000);
    const auto frame = make_frame(450);
    const auto packets = camera_frame_packets(frame, 9, 3);
    feed(rx, kHeadMac, packets.metadata, 1100);
    feed(rx, kHeadMac, packets.chunks[0], 1101);
    expect(feed(rx, kHeadMac, packets.chunks[0], 1102) == ReceiveResult::kDuplicate,
           "duplicate chunk ignored");
    expect(rx.metrics().duplicate_sequences == 1, "duplicate sequence counted");
    feed(rx, kHeadMac, packets.chunks[1], 1103);
    expect(feed(rx, kHeadMac, packets.chunks[2], 1104) == ReceiveResult::kFrameComplete,
           "frame completes despite duplicate");
}

void test_sequence_gap_counts_lost_and_wraps() {
    HeadLinkReceiver rx;
    pair(rx, 100);  // announce sequence 1
    feed(rx, kHeadMac, heartbeat(2), 1000);
    feed(rx, kHeadMac, heartbeat(5), 2000);
    expect(rx.metrics().lost_sequences == 2, "gap of two sequences counted as lost");

    HeadLinkReceiver wrap;
    expect(feed(wrap, kHeadMac, pairing_announce(kHeadMac, Role::kHeadCamera, 0xFFFE), 100) ==
               ReceiveResult::kPaired, "pair near wrap");
    feed(wrap, kHeadMac, heartbeat(0xFFFF), 1000);
    feed(wrap, kHeadMac, heartbeat(0x0000), 2000);
    expect(wrap.metrics().lost_sequences == 0 && wrap.metrics().out_of_order_sequences == 0,
           "sequence wrap is in order");
}

// ------------------------------------------------------------- rejections

void test_corrupt_crc_bad_magic_version_truncated_rejected() {
    HeadLinkReceiver rx;
    pair(rx);
    feed(rx, kHeadMac, heartbeat(2), 1000);
    const auto good = heartbeat(3);

    auto bad_crc = good;
    bad_crc[16] ^= 0x01;
    expect(feed(rx, kHeadMac, bad_crc, 1100) == ReceiveResult::kRejectedDecode &&
               rx.last_decode_error() == protocol::DecodeError::kBadCrc,
           "corrupt CRC rejected");

    auto bad_magic = good;
    bad_magic[0] ^= 0xFF;
    expect(feed(rx, kHeadMac, bad_magic, 1100) == ReceiveResult::kRejectedDecode &&
               rx.last_decode_error() == protocol::DecodeError::kBadMagic,
           "bad magic rejected");

    auto bad_version = good;
    bad_version[2] = 2;
    expect(feed(rx, kHeadMac, bad_version, 1100) == ReceiveResult::kRejectedDecode &&
               rx.last_decode_error() == protocol::DecodeError::kUnsupportedVersion,
           "unsupported version rejected");

    std::vector<std::uint8_t> truncated(good.begin(), good.end() - 3);
    expect(feed(rx, kHeadMac, truncated, 1100) == ReceiveResult::kRejectedDecode, "truncated packet rejected");
    expect(rx.on_receive(kHeadMac, good.data(), 5, 1100) == ReceiveResult::kRejectedDecode &&
               rx.last_decode_error() == protocol::DecodeError::kTooShort,
           "short packet rejected");
    expect(rx.on_receive(kHeadMac, nullptr, 0, 1100) == ReceiveResult::kRejectedDecode, "null rejected");

    expect(rx.metrics().decode_errors == 6, "decode errors counted");
    expect(rx.state() == LinkState::kActive && rx.last_heartbeat_ms() == 1000,
           "rejected packets do not refresh link health");
}

void test_invalid_typed_payload_rejected() {
    HeadLinkReceiver rx;
    pair(rx);
    // Heartbeat payload with invalid node state 9, re-encoded with a valid CRC.
    auto packet = heartbeat(2);
    packet[14 + 6] = 9;
    const std::uint16_t crc = crc16_ccitt(packet.data(), packet.size() - 2, 0xFFFF);
    packet[packet.size() - 2] = static_cast<std::uint8_t>(crc & 0xFF);
    packet[packet.size() - 1] = static_cast<std::uint8_t>(crc >> 8);
    expect(feed(rx, kHeadMac, packet, 1000) == ReceiveResult::kRejectedPayload, "invalid heartbeat payload");
    expect(rx.state() == LinkState::kPaired && !rx.has_heartbeat(), "invalid heartbeat does not activate");

    // Heartbeat with wrong payload length but consistent envelope.
    const std::uint8_t short_payload[4] = {0, 0, 0, 0};
    expect(feed(rx, kHeadMac, head_packet(MessageType::kHeartbeat, Role::kHeadCamera, 3, short_payload, 4), 1000) ==
               ReceiveResult::kRejectedPayload,
           "heartbeat with wrong payload size rejected");
}

void test_unpaired_and_wrong_peer_rejected() {
    HeadLinkReceiver rx;
    expect(feed(rx, kHeadMac, heartbeat(1), 50) == ReceiveResult::kRejectedUnpaired,
           "heartbeat before pairing rejected");
    expect(!rx.has_head_peer(), "heartbeat alone does not pair");

    pair(rx);
    feed(rx, kHeadMac, heartbeat(2), 1000);
    expect(feed(rx, kOtherHeadMac, heartbeat(3), 1100) == ReceiveResult::kRejectedPeer,
           "heartbeat from other MAC rejected");
    expect(rx.last_heartbeat_ms() == 1000, "wrong peer does not refresh heartbeat");

    // Body-role sender (e.g. another body) is not a head.
    expect(feed(rx, kBodyMac, heartbeat(4, Role::kBody), 1200) == ReceiveResult::kRejectedSenderRole,
           "body role sender rejected");

    // Same MAC but different head role than latched.
    expect(feed(rx, kHeadMac, heartbeat(5, Role::kHeadDisplay), 1200) == ReceiveResult::kRejectedPeer,
           "role mismatch on latched MAC rejected");

    // A second head's announce does not steal a live link.
    expect(feed(rx, kOtherHeadMac, pairing_announce(kOtherHeadMac, Role::kHeadCamera, 1), 1300) ==
               ReceiveResult::kRejectedPeer,
           "second head cannot steal live link");
    expect(rx.head_mac() == kHeadMac, "latched head unchanged");
    expect(rx.metrics().rejected_peer == 3 && rx.metrics().rejected_unpaired == 1 &&
               rx.metrics().rejected_sender_role == 1,
           "rejection counters");
}

void test_pairing_announce_validation() {
    HeadLinkReceiver rx;
    expect(feed(rx, kHeadMac, pairing_announce(kHeadMac, Role::kHeadCamera, 1, &kOtherHeadMac), 100) ==
               ReceiveResult::kRejectedPairing,
           "announce whose payload MAC differs from source rejected");
    expect(feed(rx, kBodyMac, pairing_announce(kBodyMac, Role::kBody, 1), 100) ==
               ReceiveResult::kRejectedPairing,
           "body-role announce rejected");
    expect(!rx.has_head_peer(), "still unpaired");

    HeadLinkReceiver::Config pinned;
    pinned.pinned_head_mac = kOtherHeadMac;
    HeadLinkReceiver pinned_rx(pinned);
    expect(feed(pinned_rx, kHeadMac, pairing_announce(kHeadMac, Role::kHeadCamera, 1), 100) ==
               ReceiveResult::kRejectedPeer,
           "pinned head MAC rejects other head");
    expect(feed(pinned_rx, kOtherHeadMac, pairing_announce(kOtherHeadMac, Role::kHeadCamera, 1), 100) ==
               ReceiveResult::kPaired,
           "pinned head MAC accepts configured head");

    HeadLinkReceiver::Config camera_only;
    camera_only.accept_display_role = false;
    HeadLinkReceiver camera_rx(camera_only);
    expect(feed(camera_rx, kHeadMac, pairing_announce(kHeadMac, Role::kHeadDisplay, 1), 100) ==
               ReceiveResult::kRejectedPairing,
           "display role can be refused");

    HeadLinkReceiver display_rx;
    expect(feed(display_rx, kHeadMac, pairing_announce(kHeadMac, Role::kHeadDisplay, 1), 100) ==
               ReceiveResult::kPaired,
           "display role pairs by default");
}

// ------------------------------------------------------------- timeouts

void test_heartbeat_timeout_goes_stale_then_recovers() {
    HeadLinkReceiver rx;
    pair(rx, 100);
    feed(rx, kHeadMac, heartbeat(2), 1000);
    rx.tick(1000 + kDefaultStaleAfterMs - 1);
    expect(rx.state() == LinkState::kActive, "active before stale threshold");
    rx.tick(1000 + kDefaultStaleAfterMs);
    expect(rx.state() == LinkState::kStale, "stale after threshold");
    rx.tick(1000 + kDefaultTimeoutAfterMs - 1);
    expect(rx.state() == LinkState::kStale, "still stale before timeout");
    rx.tick(1000 + kDefaultTimeoutAfterMs);
    expect(rx.state() == LinkState::kTimeout && rx.has_head_peer(), "timeout keeps latched head");

    // Re-announce from the same head while timed out does not fake health.
    expect(feed(rx, kHeadMac, pairing_announce(kHeadMac, Role::kHeadCamera, 3), 8000) ==
               ReceiveResult::kAccepted,
           "same head re-announce accepted");
    expect(rx.state() == LinkState::kTimeout, "re-announce does not clear timeout");

    expect(feed(rx, kHeadMac, heartbeat(4), 8100) == ReceiveResult::kAccepted, "heartbeat after timeout");
    expect(rx.state() == LinkState::kActive, "heartbeat recovers link to active");
    expect(rx.metrics().stale_transitions == 1 && rx.metrics().timeout_transitions == 1,
           "transition counters");
}

void test_timeout_allows_replacement_head_and_millis_wrap() {
    HeadLinkReceiver rx;
    const std::uint32_t base = 0xFFFFF000u;  // close to millis() wrap
    pair(rx, base);
    feed(rx, kHeadMac, heartbeat(2), base + 500);
    rx.tick(base + 500 + kDefaultTimeoutAfterMs);
    expect(rx.state() == LinkState::kTimeout, "timeout across millis wrap");
    expect(feed(rx, kOtherHeadMac, pairing_announce(kOtherHeadMac, Role::kHeadCamera, 1), base + 8000) ==
               ReceiveResult::kPaired,
           "replacement head pairs after timeout");
    expect(rx.head_mac() == kOtherHeadMac && rx.state() == LinkState::kPaired && !rx.has_heartbeat(),
           "replacement resets health");
    expect(feed(rx, kHeadMac, heartbeat(3), base + 8100) == ReceiveResult::kRejectedPeer,
           "old head rejected after replacement");
}

void test_paired_without_heartbeat_times_out() {
    HeadLinkReceiver rx;
    pair(rx, 100);
    rx.tick(100 + kDefaultStaleAfterMs + 10);
    expect(rx.state() == LinkState::kPaired, "paired stays paired before timeout");
    rx.tick(100 + kDefaultTimeoutAfterMs);
    expect(rx.state() == LinkState::kTimeout, "paired without heartbeat times out");
}

void test_body_heartbeat_is_periodic_and_only_after_pairing() {
    HeadLinkReceiver rx;
    rx.tick(0);
    OutgoingPacket out;
    expect(!rx.pop_outgoing(&out), "no transmit before pairing");
    pair(rx, 100);
    rx.tick(100);
    expect(rx.pop_outgoing(&out), "first body heartbeat right after pairing");
    rx.tick(600);
    expect(!rx.pop_outgoing(&out), "no heartbeat before interval");
    rx.tick(1100);
    expect(rx.pop_outgoing(&out), "heartbeat after interval");
    protocol::DecodedPacket decoded;
    expect(protocol::decode_packet(out.data.data(), out.length, &decoded) == protocol::DecodeError::kNone &&
               decoded.sequence == 1,
           "second heartbeat increments sequence");
}

void test_incomplete_frame_expires() {
    HeadLinkReceiver rx;
    pair(rx);
    feed(rx, kHeadMac, heartbeat(2), 1000);
    const auto packets = camera_frame_packets(make_frame(900), 3, 3);
    feed(rx, kHeadMac, packets.metadata, 1100);
    feed(rx, kHeadMac, packets.chunks[0], 1101);
    rx.tick(1101 + 1000);
    expect(rx.metrics().camera_frames_expired == 0, "not expired at timeout boundary");
    rx.tick(1101 + 1001);
    expect(rx.metrics().camera_frames_expired == 1, "incomplete frame expires after 1 s");
}

void test_corrupt_frame_crc32_rejected() {
    HeadLinkReceiver rx;
    pair(rx);
    feed(rx, kHeadMac, heartbeat(2), 1000);
    auto packets = camera_frame_packets(make_frame(300), 4, 3);
    feed(rx, kHeadMac, packets.metadata, 1100);
    feed(rx, kHeadMac, packets.chunks[0], 1101);
    // Flip a JPEG byte inside the last chunk; envelope CRC is recomputed so only
    // the frame CRC32 catches it.
    auto& last = packets.chunks[1];
    last[14 + camera::kChunkHeaderSize] ^= 0x55;
    const std::uint16_t crc = crc16_ccitt(last.data(), last.size() - 2, 0xFFFF);
    last[last.size() - 2] = static_cast<std::uint8_t>(crc & 0xFF);
    last[last.size() - 1] = static_cast<std::uint8_t>(crc >> 8);
    expect(feed(rx, kHeadMac, last, 1102) == ReceiveResult::kRejectedPayload, "frame CRC32 mismatch rejected");
    camera::ReceivedFrame received;
    expect(!rx.take_frame(&received), "no frame delivered");
    expect(rx.metrics().camera_chunk_errors == 1, "chunk error counted");
}

struct TestCase {
    const char* name;
    void (*fn)();
};

}  // namespace

int main() {
    const TestCase tests[] = {
        {"golden heartbeat bytes match wire protocol", test_golden_heartbeat_bytes_match_wire_protocol},
        {"body decodes every head encoded message type", test_body_decodes_every_head_encoded_message_type},
        {"body outgoing packets decode as body role on head", test_body_outgoing_packets_decode_as_body_role_on_head},
        {"pairing heartbeat camera frame end to end", test_pairing_heartbeat_camera_frame_end_to_end},
        {"out of order chunks reassemble", test_out_of_order_chunks_reassemble},
        {"duplicate chunk and sequence are counted", test_duplicate_chunk_and_sequence_are_counted},
        {"sequence gap counts lost and wraps", test_sequence_gap_counts_lost_and_wraps},
        {"corrupt crc bad magic version truncated rejected", test_corrupt_crc_bad_magic_version_truncated_rejected},
        {"invalid typed payload rejected", test_invalid_typed_payload_rejected},
        {"unpaired and wrong peer rejected", test_unpaired_and_wrong_peer_rejected},
        {"pairing announce validation", test_pairing_announce_validation},
        {"heartbeat timeout goes stale then recovers", test_heartbeat_timeout_goes_stale_then_recovers},
        {"timeout allows replacement head and millis wrap", test_timeout_allows_replacement_head_and_millis_wrap},
        {"paired without heartbeat times out", test_paired_without_heartbeat_times_out},
        {"body heartbeat is periodic and only after pairing", test_body_heartbeat_is_periodic_and_only_after_pairing},
        {"incomplete frame expires", test_incomplete_frame_expires},
        {"corrupt frame crc32 rejected", test_corrupt_frame_crc32_rejected},
    };
    int failures = 0;
    for (const auto& test : tests) {
        try {
            test.fn();
            std::cout << "PASS: " << test.name << '\n';
        } catch (const std::exception& error) {
            ++failures;
            std::cout << "FAIL: " << test.name << ": " << error.what() << '\n';
        }
    }
    const std::size_t count = sizeof(tests) / sizeof(tests[0]);
    std::cout << (count - static_cast<std::size_t>(failures)) << '/' << count << " head link tests passed ("
              << g_checks << " checks)\n";
    return failures == 0 ? 0 : 1;
}
