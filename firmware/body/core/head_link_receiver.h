#pragma once

// Body-side ESP-NOW peer for the AIDA head nodes (XIAO camera node and the
// legacy display node). Arduino-independent C++17 core.
//
// The wire format is protocol version 1 from firmware/head/docs/wire-protocol.md.
// The body build compiles the head codec itself (firmware/head/lib/aida_core:
// protocol.cpp, crc.cpp, camera_stream.cpp) instead of re-implementing it, so
// framing, CRC16-CCITT and camera chunk reassembly cannot drift between the
// two firmwares.

#include <array>
#include <cstddef>
#include <cstdint>
#include <deque>

#include "aida/camera_stream.h"
#include "aida/protocol.h"

namespace aida::body::head_link {

using MacAddress = std::array<std::uint8_t, 6>;

constexpr MacAddress kBroadcastMac = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

// Head nodes send one heartbeat per second and a pairing announce every 2 s.
constexpr std::uint32_t kDefaultStaleAfterMs = 2500;
constexpr std::uint32_t kDefaultTimeoutAfterMs = 6000;
constexpr std::uint32_t kDefaultHeartbeatIntervalMs = 1000;

enum class LinkState : std::uint8_t {
    kUnpaired = 0,  // no head peer latched
    kPaired,        // head peer latched, no heartbeat received yet
    kActive,        // heartbeat received within stale_after_ms
    kStale,         // no heartbeat for stale_after_ms
    kTimeout,       // no heartbeat for timeout_after_ms
};

const char* link_state_name(LinkState state);

enum class ReceiveResult : std::uint8_t {
    kAccepted = 0,
    kPaired,             // pairing announce accepted, head peer latched
    kFrameComplete,      // camera chunk completed a frame
    kDuplicate,          // duplicate packet sequence or duplicate camera chunk
    kRejectedDecode,     // envelope rejected by protocol::decode_packet
    kRejectedPayload,    // payload failed typed decode or frame geometry checks
    kRejectedSenderRole, // sender is not a head role
    kRejectedPeer,       // source MAC is not the latched head peer (or pinned MAC)
    kRejectedUnpaired,   // head data arrived before any head peer was latched
    kRejectedPairing,    // pairing announce failed pairing rules
    kIgnoredType,        // valid packet of a type the body does not consume
};

const char* receive_result_name(ReceiveResult result);

struct OutgoingPacket {
    MacAddress destination{};
    std::array<std::uint8_t, protocol::kMaxEspNowPacketSize> data{};
    std::size_t length = 0;
};

struct LinkMetrics {
    std::uint32_t received_packets = 0;
    std::uint32_t accepted_packets = 0;
    std::uint32_t decode_errors = 0;
    std::uint32_t payload_errors = 0;
    std::uint32_t rejected_sender_role = 0;
    std::uint32_t rejected_peer = 0;
    std::uint32_t rejected_unpaired = 0;
    std::uint32_t rejected_pairing = 0;
    std::uint32_t duplicate_sequences = 0;
    std::uint32_t out_of_order_sequences = 0;
    std::uint32_t lost_sequences = 0;
    std::uint32_t heartbeats = 0;
    std::uint32_t missed_heartbeats = 0;
    std::uint32_t pairing_announces = 0;
    std::uint32_t camera_metadata = 0;
    std::uint32_t camera_chunks = 0;
    std::uint32_t camera_chunk_errors = 0;
    std::uint32_t camera_frames_completed = 0;
    std::uint32_t camera_frames_expired = 0;
    std::uint32_t fusion_targets = 0;
    std::uint32_t stale_transitions = 0;
    std::uint32_t timeout_transitions = 0;
    std::uint32_t sent_packets = 0;
    std::uint32_t send_failures = 0;
    std::uint32_t transmit_queue_overflows = 0;
};

class HeadLinkReceiver {
public:
    struct Config {
        // All-zero means any head may pair. Otherwise only this head MAC latches.
        MacAddress pinned_head_mac{};
        bool accept_display_role = true;
        std::uint32_t stale_after_ms = kDefaultStaleAfterMs;
        std::uint32_t timeout_after_ms = kDefaultTimeoutAfterMs;
        std::uint32_t heartbeat_interval_ms = kDefaultHeartbeatIntervalMs;
        camera::CameraFrameReassembler::Config reassembly{};
    };

    HeadLinkReceiver();
    explicit HeadLinkReceiver(Config config);

    // Handles one received ESP-NOW packet from source_mac.
    ReceiveResult on_receive(const MacAddress& source_mac,
                             const std::uint8_t* data,
                             std::size_t length,
                             std::uint32_t now_ms);

    // Advances timeouts and queues the periodic body heartbeat once paired.
    void tick(std::uint32_t now_ms);

    // Queues a camera control command for the latched head peer.
    bool queue_camera_control(const protocol::CameraControlPayload& control, std::uint32_t now_ms);

    bool pop_outgoing(OutgoingPacket* out);
    void note_send_result(bool ok);

    LinkState state() const { return state_; }
    bool has_head_peer() const { return has_head_peer_; }
    MacAddress head_mac() const { return head_mac_; }
    protocol::Role head_role() const { return head_role_; }

    bool has_heartbeat() const { return has_heartbeat_; }
    std::uint32_t last_heartbeat_ms() const { return last_heartbeat_ms_; }
    const protocol::HeartbeatPayload& last_heartbeat() const { return last_heartbeat_; }

    bool has_camera_metadata() const { return has_camera_metadata_; }
    const protocol::CameraMetadataPayload& last_camera_metadata() const { return last_camera_metadata_; }
    bool take_frame(camera::ReceivedFrame* out);

    bool has_ack() const { return has_ack_; }
    const protocol::AckPayload& last_ack() const { return last_ack_; }
    std::uint32_t ack_count() const { return ack_count_; }

    bool has_error_event() const { return has_error_event_; }
    const protocol::ErrorEventPayload& last_error_event() const { return last_error_event_; }

    bool has_imu_telemetry() const { return has_imu_telemetry_; }
    const protocol::ImuTelemetryPayload& last_imu_telemetry() const { return last_imu_telemetry_; }

    bool has_fusion_target() const { return has_fusion_target_; }
    const protocol::FusionTargetPayload& last_fusion_target() const { return last_fusion_target_; }
    std::uint32_t fusion_target_count() const { return fusion_target_count_; }
    bool take_fusion_target(protocol::FusionTargetPayload* out);

    const LinkMetrics& metrics() const { return metrics_; }
    protocol::DecodeError last_decode_error() const { return last_decode_error_; }

private:
    ReceiveResult handle_pairing_announce(const MacAddress& source_mac,
                                          const protocol::DecodedPacket& packet,
                                          std::uint32_t now_ms);
    ReceiveResult handle_paired_packet(const protocol::DecodedPacket& packet, std::uint32_t now_ms);
    void latch_head_peer(const MacAddress& mac, protocol::Role role, std::uint32_t now_ms);
    void track_sequence(std::uint16_t sequence);
    void set_state(LinkState next);
    bool queue_packet(const MacAddress& destination,
                      protocol::MessageType type,
                      const std::uint8_t* payload,
                      std::uint8_t payload_length,
                      std::uint32_t now_ms);
    bool role_allowed(protocol::Role role) const;

    Config config_;
    LinkState state_ = LinkState::kUnpaired;
    bool has_head_peer_ = false;
    MacAddress head_mac_{};
    protocol::Role head_role_ = protocol::Role::kUnknown;
    std::uint32_t paired_at_ms_ = 0;

    bool has_sequence_ = false;
    std::uint16_t last_sequence_ = 0;

    bool has_heartbeat_ = false;
    std::uint32_t last_heartbeat_ms_ = 0;
    protocol::HeartbeatPayload last_heartbeat_{};

    bool has_camera_metadata_ = false;
    protocol::CameraMetadataPayload last_camera_metadata_{};
    camera::CameraFrameReassembler reassembler_;
    camera::ReceivedFrame completed_frame_{};
    bool frame_available_ = false;

    bool has_ack_ = false;
    protocol::AckPayload last_ack_{};
    std::uint32_t ack_count_ = 0;

    bool has_error_event_ = false;
    protocol::ErrorEventPayload last_error_event_{};

    bool has_imu_telemetry_ = false;
    protocol::ImuTelemetryPayload last_imu_telemetry_{};
    protocol::FusionTargetPayload last_fusion_target_{};
    bool has_fusion_target_ = false;
    bool fusion_target_unread_ = false;
    std::uint32_t fusion_target_count_ = 0;

    bool heartbeat_tx_started_ = false;
    std::uint32_t last_heartbeat_tx_ms_ = 0;
    std::uint16_t tx_sequence_ = 0;
    std::deque<OutgoingPacket> outgoing_;

    LinkMetrics metrics_{};
    protocol::DecodeError last_decode_error_ = protocol::DecodeError::kNone;
};

}  // namespace aida::body::head_link
