#include "head_link_receiver.h"

#include <algorithm>

namespace aida::body::head_link {
namespace {

constexpr std::size_t kMaxQueuedOutgoing = 8;

bool is_zero_mac(const MacAddress& mac) {
    return std::all_of(mac.begin(), mac.end(), [](std::uint8_t value) { return value == 0; });
}

bool is_head_role(protocol::Role role) {
    return role == protocol::Role::kHeadCamera || role == protocol::Role::kHeadDisplay;
}

// Signed distance from `from` to `to` on the uint16 sequence ring.
std::int32_t sequence_delta(std::uint16_t from, std::uint16_t to) {
    return static_cast<std::int16_t>(static_cast<std::uint16_t>(to - from));
}

}  // namespace

const char* link_state_name(LinkState state) {
    switch (state) {
        case LinkState::kUnpaired:
            return "unpaired";
        case LinkState::kPaired:
            return "paired";
        case LinkState::kActive:
            return "active";
        case LinkState::kStale:
            return "stale";
        case LinkState::kTimeout:
            return "timeout";
    }
    return "unknown";
}

const char* receive_result_name(ReceiveResult result) {
    switch (result) {
        case ReceiveResult::kAccepted:
            return "accepted";
        case ReceiveResult::kPaired:
            return "paired";
        case ReceiveResult::kFrameComplete:
            return "frame_complete";
        case ReceiveResult::kDuplicate:
            return "duplicate";
        case ReceiveResult::kRejectedDecode:
            return "rejected_decode";
        case ReceiveResult::kRejectedPayload:
            return "rejected_payload";
        case ReceiveResult::kRejectedSenderRole:
            return "rejected_sender_role";
        case ReceiveResult::kRejectedPeer:
            return "rejected_peer";
        case ReceiveResult::kRejectedUnpaired:
            return "rejected_unpaired";
        case ReceiveResult::kRejectedPairing:
            return "rejected_pairing";
        case ReceiveResult::kIgnoredType:
            return "ignored_type";
    }
    return "unknown";
}

HeadLinkReceiver::HeadLinkReceiver() : HeadLinkReceiver(Config{}) {}

HeadLinkReceiver::HeadLinkReceiver(Config config)
    : config_(config), reassembler_(config.reassembly) {
    if (config_.stale_after_ms == 0) {
        config_.stale_after_ms = kDefaultStaleAfterMs;
    }
    if (config_.timeout_after_ms <= config_.stale_after_ms) {
        config_.timeout_after_ms = std::max(kDefaultTimeoutAfterMs, config_.stale_after_ms + 1);
    }
    if (config_.heartbeat_interval_ms == 0) {
        config_.heartbeat_interval_ms = kDefaultHeartbeatIntervalMs;
    }
}

bool HeadLinkReceiver::role_allowed(protocol::Role role) const {
    if (role == protocol::Role::kHeadCamera) {
        return true;
    }
    return role == protocol::Role::kHeadDisplay && config_.accept_display_role;
}

void HeadLinkReceiver::set_state(LinkState next) {
    if (next == state_) {
        return;
    }
    if (next == LinkState::kStale) {
        ++metrics_.stale_transitions;
    } else if (next == LinkState::kTimeout) {
        ++metrics_.timeout_transitions;
    }
    state_ = next;
}

void HeadLinkReceiver::latch_head_peer(const MacAddress& mac, protocol::Role role, std::uint32_t now_ms) {
    has_head_peer_ = true;
    head_mac_ = mac;
    head_role_ = role;
    paired_at_ms_ = now_ms;
    has_sequence_ = false;
    has_heartbeat_ = false;
    heartbeat_tx_started_ = false;
    set_state(LinkState::kPaired);
}

void HeadLinkReceiver::track_sequence(std::uint16_t sequence) {
    if (!has_sequence_) {
        has_sequence_ = true;
        last_sequence_ = sequence;
        return;
    }
    const std::int32_t delta = sequence_delta(last_sequence_, sequence);
    if (delta == 0) {
        ++metrics_.duplicate_sequences;
        return;
    }
    if (delta < 0) {
        ++metrics_.out_of_order_sequences;
        return;
    }
    if (delta > 1) {
        metrics_.lost_sequences += static_cast<std::uint32_t>(delta - 1);
    }
    last_sequence_ = sequence;
}

ReceiveResult HeadLinkReceiver::handle_pairing_announce(const MacAddress& source_mac,
                                                        const protocol::DecodedPacket& packet,
                                                        std::uint32_t now_ms) {
    protocol::PairingAnnouncePayload announce;
    if (!protocol::decode_pairing_announce_payload(packet.payload.data(), packet.payload_length, &announce)) {
        ++metrics_.rejected_pairing;
        return ReceiveResult::kRejectedPairing;
    }
    // The announced role must agree with the envelope sender role, and the
    // announced MAC must be the radio source, so a relayed or spoofed announce
    // cannot latch a different peer.
    if (!is_head_role(packet.sender) || announce.role != packet.sender || !role_allowed(announce.role) ||
        announce.mac != source_mac || is_zero_mac(source_mac) || source_mac == kBroadcastMac) {
        ++metrics_.rejected_pairing;
        return ReceiveResult::kRejectedPairing;
    }
    if (!is_zero_mac(config_.pinned_head_mac) && source_mac != config_.pinned_head_mac) {
        ++metrics_.rejected_peer;
        return ReceiveResult::kRejectedPeer;
    }

    ++metrics_.pairing_announces;
    if (has_head_peer_ && source_mac == head_mac_) {
        // Periodic re-announce from the latched head. It does not refresh link
        // health; only heartbeats do.
        track_sequence(packet.sequence);
        ++metrics_.accepted_packets;
        return ReceiveResult::kAccepted;
    }
    if (has_head_peer_ && state_ != LinkState::kTimeout) {
        // Another head while the current link is still alive: keep the latch.
        ++metrics_.rejected_peer;
        return ReceiveResult::kRejectedPeer;
    }

    latch_head_peer(source_mac, announce.role, now_ms);
    track_sequence(packet.sequence);
    ++metrics_.accepted_packets;
    return ReceiveResult::kPaired;
}

ReceiveResult HeadLinkReceiver::handle_paired_packet(const protocol::DecodedPacket& packet,
                                                     std::uint32_t now_ms) {
    const std::uint8_t* payload = packet.payload.data();
    const std::size_t length = packet.payload_length;

    switch (packet.type) {
        case protocol::MessageType::kHeartbeat: {
            protocol::HeartbeatPayload heartbeat;
            if (!protocol::decode_heartbeat_payload(payload, length, &heartbeat)) {
                ++metrics_.payload_errors;
                return ReceiveResult::kRejectedPayload;
            }
            track_sequence(packet.sequence);
            last_heartbeat_ = heartbeat;
            last_heartbeat_ms_ = now_ms;
            has_heartbeat_ = true;
            ++metrics_.heartbeats;
            ++metrics_.accepted_packets;
            set_state(LinkState::kActive);
            return ReceiveResult::kAccepted;
        }
        case protocol::MessageType::kCameraMetadata: {
            protocol::CameraMetadataPayload metadata;
            if (!protocol::decode_camera_metadata_payload(payload, length, &metadata)) {
                ++metrics_.payload_errors;
                return ReceiveResult::kRejectedPayload;
            }
            track_sequence(packet.sequence);
            last_camera_metadata_ = metadata;
            has_camera_metadata_ = true;
            ++metrics_.camera_metadata;
            ++metrics_.accepted_packets;
            return ReceiveResult::kAccepted;
        }
        case protocol::MessageType::kCameraChunk: {
            const camera::IngestResult ingest = reassembler_.ingest(payload, length, now_ms);
            ++metrics_.camera_chunks;
            if (ingest.status == camera::IngestStatus::kInvalid ||
                ingest.status == camera::IngestStatus::kInconsistent ||
                ingest.status == camera::IngestStatus::kTooLarge ||
                ingest.status == camera::IngestStatus::kChecksumFailed) {
                ++metrics_.camera_chunk_errors;
                ++metrics_.payload_errors;
                return ReceiveResult::kRejectedPayload;
            }
            track_sequence(packet.sequence);
            ++metrics_.accepted_packets;
            if (ingest.status == camera::IngestStatus::kDuplicate) {
                return ReceiveResult::kDuplicate;
            }
            if (ingest.frame_ready && reassembler_.take_frame(&completed_frame_)) {
                frame_available_ = true;
                ++metrics_.camera_frames_completed;
                return ReceiveResult::kFrameComplete;
            }
            return ReceiveResult::kAccepted;
        }
        case protocol::MessageType::kAck: {
            protocol::AckPayload ack;
            if (!protocol::decode_ack_payload(payload, length, &ack)) {
                ++metrics_.payload_errors;
                return ReceiveResult::kRejectedPayload;
            }
            track_sequence(packet.sequence);
            last_ack_ = ack;
            has_ack_ = true;
            ++ack_count_;
            ++metrics_.accepted_packets;
            return ReceiveResult::kAccepted;
        }
        case protocol::MessageType::kErrorEvent: {
            protocol::ErrorEventPayload event;
            if (!protocol::decode_error_event_payload(payload, length, &event)) {
                ++metrics_.payload_errors;
                return ReceiveResult::kRejectedPayload;
            }
            track_sequence(packet.sequence);
            last_error_event_ = event;
            has_error_event_ = true;
            ++metrics_.accepted_packets;
            return ReceiveResult::kAccepted;
        }
        case protocol::MessageType::kImuTelemetry: {
            protocol::ImuTelemetryPayload imu;
            if (!protocol::decode_imu_telemetry_payload(payload, length, &imu)) {
                ++metrics_.payload_errors;
                return ReceiveResult::kRejectedPayload;
            }
            track_sequence(packet.sequence);
            last_imu_telemetry_ = imu;
            has_imu_telemetry_ = true;
            ++metrics_.accepted_packets;
            return ReceiveResult::kAccepted;
        }
        case protocol::MessageType::kFusionTarget: {
            protocol::FusionTargetPayload target;
            if (!protocol::decode_fusion_target_payload(payload, length, &target)) {
                ++metrics_.payload_errors;
                return ReceiveResult::kRejectedPayload;
            }
            track_sequence(packet.sequence);
            last_fusion_target_ = target;
            has_fusion_target_ = true;
            fusion_target_unread_ = true;
            ++fusion_target_count_;
            ++metrics_.fusion_targets;
            ++metrics_.accepted_packets;
            return ReceiveResult::kAccepted;
        }
        case protocol::MessageType::kPairingAnnounce:
        case protocol::MessageType::kFaceCommand:
        case protocol::MessageType::kMotionCue:
        case protocol::MessageType::kCameraControl:
            break;
    }
    track_sequence(packet.sequence);
    return ReceiveResult::kIgnoredType;
}

ReceiveResult HeadLinkReceiver::on_receive(const MacAddress& source_mac,
                                          const std::uint8_t* data,
                                          std::size_t length,
                                          std::uint32_t now_ms) {
    ++metrics_.received_packets;
    protocol::DecodedPacket packet;
    const protocol::DecodeError error = protocol::decode_packet(data, length, &packet);
    if (error != protocol::DecodeError::kNone) {
        ++metrics_.decode_errors;
        last_decode_error_ = error;
        return ReceiveResult::kRejectedDecode;
    }

    if (packet.type == protocol::MessageType::kPairingAnnounce) {
        return handle_pairing_announce(source_mac, packet, now_ms);
    }

    if (!is_head_role(packet.sender) || !role_allowed(packet.sender)) {
        ++metrics_.rejected_sender_role;
        return ReceiveResult::kRejectedSenderRole;
    }
    if (!has_head_peer_) {
        ++metrics_.rejected_unpaired;
        return ReceiveResult::kRejectedUnpaired;
    }
    if (source_mac != head_mac_ || packet.sender != head_role_) {
        ++metrics_.rejected_peer;
        return ReceiveResult::kRejectedPeer;
    }
    return handle_paired_packet(packet, now_ms);
}

void HeadLinkReceiver::tick(std::uint32_t now_ms) {
    if (reassembler_.expire_incomplete(now_ms)) {
        ++metrics_.camera_frames_expired;
    }
    if (!has_head_peer_) {
        return;
    }

    const std::uint32_t reference_ms = has_heartbeat_ ? last_heartbeat_ms_ : paired_at_ms_;
    const std::uint32_t age_ms = static_cast<std::uint32_t>(now_ms - reference_ms);
    if (age_ms >= config_.timeout_after_ms) {
        set_state(LinkState::kTimeout);
    } else if (has_heartbeat_ && age_ms >= config_.stale_after_ms) {
        set_state(LinkState::kStale);
    }

    if (has_heartbeat_) {
        const std::uint32_t expected = age_ms / config_.heartbeat_interval_ms;
        if (expected > 1) {
            metrics_.missed_heartbeats = std::max(metrics_.missed_heartbeats, expected - 1);
        }
    }

    // The head latches the first valid version 1 packet from a body-role sender
    // as its encrypted unicast peer (wire-protocol.md, pairing announce). The
    // periodic body heartbeat is that packet, and it keeps flowing after the
    // head reboots and starts broadcasting again.
    if (!heartbeat_tx_started_ ||
        static_cast<std::uint32_t>(now_ms - last_heartbeat_tx_ms_) >= config_.heartbeat_interval_ms) {
        protocol::HeartbeatPayload heartbeat;
        heartbeat.uptime_ms = now_ms;
        heartbeat.battery_mv = 0;
        heartbeat.node_state = state_ == LinkState::kActive ? protocol::NodeState::kReady
                                                            : protocol::NodeState::kPairing;
        heartbeat.camera_state = 0;
        heartbeat.face_state = protocol::FaceState::kNeutral;
        heartbeat.error_count = static_cast<std::uint8_t>(std::min<std::uint32_t>(metrics_.decode_errors, 255));
        std::array<std::uint8_t, protocol::kHeartbeatPayloadSize> payload{};
        if (protocol::encode_heartbeat_payload(heartbeat, payload.data(), payload.size()) &&
            queue_packet(head_mac_, protocol::MessageType::kHeartbeat, payload.data(),
                         static_cast<std::uint8_t>(payload.size()), now_ms)) {
            heartbeat_tx_started_ = true;
            last_heartbeat_tx_ms_ = now_ms;
        }
    }
}

bool HeadLinkReceiver::queue_packet(const MacAddress& destination,
                                    protocol::MessageType type,
                                    const std::uint8_t* payload,
                                    std::uint8_t payload_length,
                                    std::uint32_t now_ms) {
    if (outgoing_.size() >= kMaxQueuedOutgoing) {
        ++metrics_.transmit_queue_overflows;
        return false;
    }
    OutgoingPacket packet;
    packet.destination = destination;
    if (!protocol::encode_packet(type, protocol::Role::kBody, 0, tx_sequence_, now_ms, payload,
                                 payload_length, packet.data.data(), packet.data.size(), &packet.length)) {
        return false;
    }
    ++tx_sequence_;
    outgoing_.push_back(packet);
    return true;
}

bool HeadLinkReceiver::queue_camera_control(const protocol::CameraControlPayload& control,
                                           std::uint32_t now_ms) {
    if (!has_head_peer_) {
        return false;
    }
    std::array<std::uint8_t, protocol::kCameraControlPayloadSize> payload{};
    if (!protocol::encode_camera_control_payload(control, payload.data(), payload.size())) {
        return false;
    }
    return queue_packet(head_mac_, protocol::MessageType::kCameraControl, payload.data(),
                        static_cast<std::uint8_t>(payload.size()), now_ms);
}

bool HeadLinkReceiver::pop_outgoing(OutgoingPacket* out) {
    if (out == nullptr || outgoing_.empty()) {
        return false;
    }
    *out = outgoing_.front();
    outgoing_.pop_front();
    return true;
}

void HeadLinkReceiver::note_send_result(bool ok) {
    if (ok) {
        ++metrics_.sent_packets;
    } else {
        ++metrics_.send_failures;
    }
}


bool HeadLinkReceiver::take_fusion_target(protocol::FusionTargetPayload* out) {
    if (out == nullptr || !fusion_target_unread_) {
        return false;
    }
    *out = last_fusion_target_;
    fusion_target_unread_ = false;
    return true;
}

bool HeadLinkReceiver::take_frame(camera::ReceivedFrame* out) {
    if (out == nullptr || !frame_available_) {
        return false;
    }
    *out = std::move(completed_frame_);
    completed_frame_ = camera::ReceivedFrame{};
    frame_available_ = false;
    return true;
}

}  // namespace aida::body::head_link
