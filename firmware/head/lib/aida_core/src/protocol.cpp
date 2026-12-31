#include "aida/protocol.h"

#include <cstring>

#include "aida/crc.h"

namespace aida::protocol {
namespace {

void write_u16(std::uint8_t* out, std::uint16_t value) {
    out[0] = static_cast<std::uint8_t>(value & 0xFFu);
    out[1] = static_cast<std::uint8_t>((value >> 8) & 0xFFu);
}

void write_u32(std::uint8_t* out, std::uint32_t value) {
    out[0] = static_cast<std::uint8_t>(value & 0xFFu);
    out[1] = static_cast<std::uint8_t>((value >> 8) & 0xFFu);
    out[2] = static_cast<std::uint8_t>((value >> 16) & 0xFFu);
    out[3] = static_cast<std::uint8_t>((value >> 24) & 0xFFu);
}

std::uint16_t read_u16(const std::uint8_t* data) {
    return static_cast<std::uint16_t>(data[0]) |
           static_cast<std::uint16_t>(static_cast<std::uint16_t>(data[1]) << 8);
}


void write_i16(std::uint8_t* out, std::int16_t value) {
    write_u16(out, static_cast<std::uint16_t>(value));
}

std::int16_t read_i16(const std::uint8_t* data) {
    return static_cast<std::int16_t>(read_u16(data));
}

std::uint32_t read_u32(const std::uint8_t* data) {
    return static_cast<std::uint32_t>(data[0]) |
           (static_cast<std::uint32_t>(data[1]) << 8) |
           (static_cast<std::uint32_t>(data[2]) << 16) |
           (static_cast<std::uint32_t>(data[3]) << 24);
}

bool exact_capacity(std::size_t capacity, std::size_t required) {
    return capacity >= required;
}

bool exact_length(std::size_t length, std::size_t required) {
    return length == required;
}

bool known_message_type(std::uint8_t value) {
    return value >= static_cast<std::uint8_t>(MessageType::kFaceCommand) &&
           value <= static_cast<std::uint8_t>(MessageType::kFusionTarget);
}

bool known_role(std::uint8_t value) {
    return value >= static_cast<std::uint8_t>(Role::kBody) &&
           value <= static_cast<std::uint8_t>(Role::kHeadCamera);
}

bool valid_face_state(std::uint8_t value) {
    return value <= static_cast<std::uint8_t>(FaceState::kSleepy);
}

bool valid_motion_cue(std::uint8_t value) {
    return value <= static_cast<std::uint8_t>(MotionCue::kRetreat);
}

bool valid_camera_action(std::uint8_t value) {
    return value <= static_cast<std::uint8_t>(CameraAction::kConfigure);
}

bool valid_camera_frame_size(std::uint8_t value) {
    return value <= static_cast<std::uint8_t>(CameraFrameSize::kVga);
}

bool valid_ack_status(std::uint8_t value) {
    return value <= static_cast<std::uint8_t>(AckStatus::kFailed);
}

bool valid_node_state(std::uint8_t value) {
    return value <= static_cast<std::uint8_t>(NodeState::kDegraded);
}

}  // namespace

const char* decode_error_name(DecodeError error) {
    switch (error) {
        case DecodeError::kNone:
            return "none";
        case DecodeError::kTooShort:
            return "too_short";
        case DecodeError::kOversized:
            return "oversized";
        case DecodeError::kBadMagic:
            return "bad_magic";
        case DecodeError::kUnsupportedVersion:
            return "unsupported_version";
        case DecodeError::kUnknownMessageType:
            return "unknown_message_type";
        case DecodeError::kLengthMismatch:
            return "length_mismatch";
        case DecodeError::kBadCrc:
            return "bad_crc";
        case DecodeError::kUnknownRole:
            return "unknown_role";
        case DecodeError::kInvalidFlags:
            return "invalid_flags";
    }
    return "unknown";
}

bool encode_packet(MessageType type,
                   Role sender,
                   std::uint8_t flags,
                   std::uint16_t sequence,
                   std::uint32_t timestamp_ms,
                   const std::uint8_t* payload,
                   std::uint8_t payload_length,
                   std::uint8_t* out,
                   std::size_t out_capacity,
                   std::size_t* out_length) {
    if (!known_message_type(static_cast<std::uint8_t>(type)) ||
        !known_role(static_cast<std::uint8_t>(sender)) ||
        payload_length > kMaxPayloadSize ||
        (payload_length > 0 && payload == nullptr) || out == nullptr ||
        (flags & ~kFlagAckRequested) != 0 ||
        out_capacity < kPacketOverhead + payload_length) {
        return false;
    }

    write_u16(out, kMagic);
    out[2] = kVersion;
    out[3] = static_cast<std::uint8_t>(type);
    out[4] = static_cast<std::uint8_t>(sender);
    out[5] = flags;
    write_u16(out + 6, sequence);
    write_u32(out + 8, timestamp_ms);
    out[12] = payload_length;
    out[13] = 0;

    if (payload_length > 0) {
        std::memcpy(out + kHeaderSize, payload, payload_length);
    }

    const std::size_t crc_offset = kHeaderSize + payload_length;
    const std::uint16_t crc = crc16_ccitt(out, crc_offset, 0xFFFFu);
    write_u16(out + crc_offset, crc);

    if (out_length != nullptr) {
        *out_length = kPacketOverhead + payload_length;
    }
    return true;
}

DecodeError decode_packet(const std::uint8_t* data,
                          std::size_t length,
                          DecodedPacket* out) {
    if (data == nullptr || out == nullptr || length < kPacketOverhead) {
        return DecodeError::kTooShort;
    }
    if (length > kMaxEspNowPacketSize) {
        return DecodeError::kOversized;
    }
    if (read_u16(data) != kMagic) {
        return DecodeError::kBadMagic;
    }
    if (data[2] != kVersion) {
        return DecodeError::kUnsupportedVersion;
    }
    if (!known_message_type(data[3])) {
        return DecodeError::kUnknownMessageType;
    }
    if (!known_role(data[4])) {
        return DecodeError::kUnknownRole;
    }
    if ((data[5] & ~kFlagAckRequested) != 0) {
        return DecodeError::kInvalidFlags;
    }
    if (length != kPacketOverhead + data[12]) {
        return DecodeError::kLengthMismatch;
    }

    const std::uint16_t actual_crc = crc16_ccitt(data, length - kCrcSize, 0xFFFFu);
    const std::uint16_t expected_crc = read_u16(data + length - kCrcSize);
    if (actual_crc != expected_crc) {
        return DecodeError::kBadCrc;
    }

    out->type = static_cast<MessageType>(data[3]);
    out->sender = static_cast<Role>(data[4]);
    out->flags = data[5];
    out->sequence = read_u16(data + 6);
    out->timestamp_ms = read_u32(data + 8);
    out->payload_length = data[12];
    if (out->payload_length > 0) {
        std::memcpy(out->payload.data(), data + kHeaderSize, out->payload_length);
    }
    return DecodeError::kNone;
}

bool encode_face_command_payload(const FaceCommandPayload& value, std::uint8_t* out, std::size_t capacity) {
    if (out == nullptr || !exact_capacity(capacity, kFaceCommandPayloadSize) ||
        !valid_face_state(static_cast<std::uint8_t>(value.state)) ||
        value.intensity_percent > 100) {
        return false;
    }
    write_u16(out, value.command_id);
    out[2] = static_cast<std::uint8_t>(value.state);
    out[3] = value.intensity_percent;
    out[4] = value.brightness;
    out[5] = value.blink_enabled ? 1 : 0;
    write_u16(out + 6, value.duration_ms);
    write_u16(out + 8, value.transition_ms);
    return true;
}

bool decode_face_command_payload(const std::uint8_t* data, std::size_t length, FaceCommandPayload* out) {
    if (data == nullptr || out == nullptr || !exact_length(length, kFaceCommandPayloadSize) ||
        !valid_face_state(data[2]) || data[3] > 100 || data[5] > 1) {
        return false;
    }
    out->command_id = read_u16(data);
    out->state = static_cast<FaceState>(data[2]);
    out->intensity_percent = data[3];
    out->brightness = data[4];
    out->blink_enabled = data[5] == 1;
    out->duration_ms = read_u16(data + 6);
    out->transition_ms = read_u16(data + 8);
    return true;
}

bool encode_motion_cue_payload(const MotionCuePayload& value, std::uint8_t* out, std::size_t capacity) {
    if (out == nullptr || !exact_capacity(capacity, kMotionCuePayloadSize) ||
        !valid_motion_cue(static_cast<std::uint8_t>(value.cue)) ||
        value.intensity_percent > 100) {
        return false;
    }
    write_u16(out, value.command_id);
    out[2] = static_cast<std::uint8_t>(value.cue);
    out[3] = value.intensity_percent;
    write_u16(out + 4, value.duration_ms);
    return true;
}

bool decode_motion_cue_payload(const std::uint8_t* data, std::size_t length, MotionCuePayload* out) {
    if (data == nullptr || out == nullptr || !exact_length(length, kMotionCuePayloadSize) ||
        !valid_motion_cue(data[2]) || data[3] > 100) {
        return false;
    }
    out->command_id = read_u16(data);
    out->cue = static_cast<MotionCue>(data[2]);
    out->intensity_percent = data[3];
    out->duration_ms = read_u16(data + 4);
    return true;
}

bool encode_camera_control_payload(const CameraControlPayload& value, std::uint8_t* out, std::size_t capacity) {
    if (out == nullptr || !exact_capacity(capacity, kCameraControlPayloadSize) ||
        !valid_camera_action(static_cast<std::uint8_t>(value.action)) ||
        !valid_camera_frame_size(static_cast<std::uint8_t>(value.frame_size)) ||
        value.jpeg_quality > 63 || value.frames_per_second > 30 ||
        value.max_chunk_data_bytes == 0 || value.max_chunk_data_bytes > kMaxPayloadSize) {
        return false;
    }
    write_u16(out, value.command_id);
    out[2] = static_cast<std::uint8_t>(value.action);
    out[3] = static_cast<std::uint8_t>(value.frame_size);
    out[4] = value.jpeg_quality;
    out[5] = value.frames_per_second;
    write_u16(out + 6, value.max_chunk_data_bytes);
    return true;
}

bool decode_camera_control_payload(const std::uint8_t* data, std::size_t length, CameraControlPayload* out) {
    if (data == nullptr || out == nullptr || !exact_length(length, kCameraControlPayloadSize) ||
        !valid_camera_action(data[2]) || !valid_camera_frame_size(data[3]) || data[4] > 63 ||
        data[5] > 30) {
        return false;
    }
    out->command_id = read_u16(data);
    out->action = static_cast<CameraAction>(data[2]);
    out->frame_size = static_cast<CameraFrameSize>(data[3]);
    out->jpeg_quality = data[4];
    out->frames_per_second = data[5];
    out->max_chunk_data_bytes = read_u16(data + 6);
    return out->max_chunk_data_bytes != 0 && out->max_chunk_data_bytes <= kMaxPayloadSize;
}

bool encode_ack_payload(const AckPayload& value, std::uint8_t* out, std::size_t capacity) {
    if (out == nullptr || !exact_capacity(capacity, kAckPayloadSize) ||
        !known_message_type(static_cast<std::uint8_t>(value.acked_type)) ||
        !valid_ack_status(static_cast<std::uint8_t>(value.status))) {
        return false;
    }
    write_u16(out, value.acked_sequence);
    out[2] = static_cast<std::uint8_t>(value.acked_type);
    out[3] = static_cast<std::uint8_t>(value.status);
    write_u16(out + 4, value.command_id);
    write_u16(out + 6, value.detail_code);
    return true;
}

bool decode_ack_payload(const std::uint8_t* data, std::size_t length, AckPayload* out) {
    if (data == nullptr || out == nullptr || !exact_length(length, kAckPayloadSize) ||
        !known_message_type(data[2]) || !valid_ack_status(data[3])) {
        return false;
    }
    out->acked_sequence = read_u16(data);
    out->acked_type = static_cast<MessageType>(data[2]);
    out->status = static_cast<AckStatus>(data[3]);
    out->command_id = read_u16(data + 4);
    out->detail_code = read_u16(data + 6);
    return true;
}

bool encode_heartbeat_payload(const HeartbeatPayload& value, std::uint8_t* out, std::size_t capacity) {
    if (out == nullptr || !exact_capacity(capacity, kHeartbeatPayloadSize) ||
        !valid_node_state(static_cast<std::uint8_t>(value.node_state)) ||
        !valid_face_state(static_cast<std::uint8_t>(value.face_state))) {
        return false;
    }
    write_u32(out, value.uptime_ms);
    write_u16(out + 4, value.battery_mv);
    out[6] = static_cast<std::uint8_t>(value.node_state);
    out[7] = value.camera_state;
    out[8] = static_cast<std::uint8_t>(value.face_state);
    out[9] = value.error_count;
    return true;
}

bool decode_heartbeat_payload(const std::uint8_t* data, std::size_t length, HeartbeatPayload* out) {
    if (data == nullptr || out == nullptr || !exact_length(length, kHeartbeatPayloadSize) ||
        !valid_node_state(data[6]) || !valid_face_state(data[8])) {
        return false;
    }
    out->uptime_ms = read_u32(data);
    out->battery_mv = read_u16(data + 4);
    out->node_state = static_cast<NodeState>(data[6]);
    out->camera_state = data[7];
    out->face_state = static_cast<FaceState>(data[8]);
    out->error_count = data[9];
    return true;
}

bool encode_imu_telemetry_payload(const ImuTelemetryPayload& value, std::uint8_t* out, std::size_t capacity) {
    if (out == nullptr || !exact_capacity(capacity, kImuTelemetryPayloadSize)) {
        return false;
    }
    write_u16(out, static_cast<std::uint16_t>(value.accel_mg_x));
    write_u16(out + 2, static_cast<std::uint16_t>(value.accel_mg_y));
    write_u16(out + 4, static_cast<std::uint16_t>(value.accel_mg_z));
    write_u16(out + 6, static_cast<std::uint16_t>(value.gyro_ddps_x));
    write_u16(out + 8, static_cast<std::uint16_t>(value.gyro_ddps_y));
    write_u16(out + 10, static_cast<std::uint16_t>(value.gyro_ddps_z));
    write_u16(out + 12, static_cast<std::uint16_t>(value.temperature_centi_c));
    return true;
}

bool decode_imu_telemetry_payload(const std::uint8_t* data, std::size_t length, ImuTelemetryPayload* out) {
    if (data == nullptr || out == nullptr || !exact_length(length, kImuTelemetryPayloadSize)) {
        return false;
    }
    out->accel_mg_x = static_cast<std::int16_t>(read_u16(data));
    out->accel_mg_y = static_cast<std::int16_t>(read_u16(data + 2));
    out->accel_mg_z = static_cast<std::int16_t>(read_u16(data + 4));
    out->gyro_ddps_x = static_cast<std::int16_t>(read_u16(data + 6));
    out->gyro_ddps_y = static_cast<std::int16_t>(read_u16(data + 8));
    out->gyro_ddps_z = static_cast<std::int16_t>(read_u16(data + 10));
    out->temperature_centi_c = static_cast<std::int16_t>(read_u16(data + 12));
    return true;
}

bool encode_camera_metadata_payload(const CameraMetadataPayload& value, std::uint8_t* out, std::size_t capacity) {
    if (out == nullptr || !exact_capacity(capacity, kCameraMetadataPayloadSize) ||
        value.format != CameraFrameFormat::kJpeg || value.total_size_bytes == 0 ||
        value.total_chunks == 0 || value.frames_per_second > 30 || value.jpeg_quality > 63) {
        return false;
    }
    write_u16(out, value.frame_id);
    write_u16(out + 2, value.width);
    write_u16(out + 4, value.height);
    out[6] = static_cast<std::uint8_t>(value.format);
    write_u32(out + 7, value.total_size_bytes);
    write_u16(out + 11, value.total_chunks);
    write_u32(out + 13, value.frame_crc32);
    write_u32(out + 17, value.capture_timestamp_ms);
    out[21] = value.jpeg_quality;
    out[22] = value.frames_per_second;
    return true;
}

bool decode_camera_metadata_payload(const std::uint8_t* data, std::size_t length, CameraMetadataPayload* out) {
    if (data == nullptr || out == nullptr || !exact_length(length, kCameraMetadataPayloadSize) ||
        data[6] != static_cast<std::uint8_t>(CameraFrameFormat::kJpeg)) {
        return false;
    }
    out->frame_id = read_u16(data);
    out->width = read_u16(data + 2);
    out->height = read_u16(data + 4);
    out->format = static_cast<CameraFrameFormat>(data[6]);
    out->total_size_bytes = read_u32(data + 7);
    out->total_chunks = read_u16(data + 11);
    out->frame_crc32 = read_u32(data + 13);
    out->capture_timestamp_ms = read_u32(data + 17);
    out->jpeg_quality = data[21];
    out->frames_per_second = data[22];
    return out->total_size_bytes != 0 && out->total_chunks != 0 &&
           out->jpeg_quality <= 63 && out->frames_per_second <= 30;
}

std::size_t encode_error_event_payload(ErrorSeverity severity,
                                       std::uint16_t code,
                                       Role origin,
                                       const char* message,
                                       std::uint8_t* out,
                                       std::size_t capacity) {
    if (out == nullptr || !known_role(static_cast<std::uint8_t>(origin)) ||
        static_cast<std::uint8_t>(severity) > static_cast<std::uint8_t>(ErrorSeverity::kFatal) ||
        capacity < 5) {
        return 0;
    }
    const std::size_t available = capacity - 5;
    std::size_t message_length = 0;
    if (message != nullptr) {
        while (message[message_length] != '\0' && message_length < available) {
            ++message_length;
        }
    }
    out[0] = static_cast<std::uint8_t>(severity);
    write_u16(out + 1, code);
    out[3] = static_cast<std::uint8_t>(origin);
    out[4] = static_cast<std::uint8_t>(message_length);
    if (message_length > 0) {
        std::memcpy(out + 5, message, message_length);
    }
    return 5 + message_length;
}

bool decode_error_event_payload(const std::uint8_t* data, std::size_t length, ErrorEventPayload* out) {
    if (data == nullptr || out == nullptr || length < 5 || length > kMaxPayloadSize ||
        static_cast<std::uint8_t>(data[0]) > static_cast<std::uint8_t>(ErrorSeverity::kFatal) ||
        !known_role(data[3]) || length != 5u + static_cast<std::size_t>(data[4])) {
        return false;
    }
    out->severity = static_cast<ErrorSeverity>(data[0]);
    out->code = read_u16(data + 1);
    out->origin = static_cast<Role>(data[3]);
    out->message_length = data[4];
    out->message.fill('\0');
    if (out->message_length > 0) {
        std::memcpy(out->message.data(), data + 5, out->message_length);
    }
    return true;
}

bool encode_pairing_announce_payload(const PairingAnnouncePayload& value, std::uint8_t* out, std::size_t capacity) {
    if (out == nullptr || !exact_capacity(capacity, kPairingAnnouncePayloadSize) ||
        !known_role(static_cast<std::uint8_t>(value.role)) ||
        value.protocol_min > kVersion || value.protocol_max < kVersion) {
        return false;
    }
    out[0] = static_cast<std::uint8_t>(value.role);
    out[1] = value.protocol_min;
    out[2] = value.protocol_max;
    write_u16(out + 3, value.capabilities);
    std::memcpy(out + 5, value.mac.data(), value.mac.size());
    write_u32(out + 11, value.nonce);
    return true;
}

bool decode_pairing_announce_payload(const std::uint8_t* data, std::size_t length, PairingAnnouncePayload* out) {
    if (data == nullptr || out == nullptr || !exact_length(length, kPairingAnnouncePayloadSize) ||
        !known_role(data[0])) {
        return false;
    }
    out->role = static_cast<Role>(data[0]);
    out->protocol_min = data[1];
    out->protocol_max = data[2];
    out->capabilities = read_u16(data + 3);
    std::memcpy(out->mac.data(), data + 5, out->mac.size());
    out->nonce = read_u32(data + 11);
    return out->protocol_min <= kVersion && out->protocol_max >= kVersion;
}


bool encode_fusion_target_payload(const FusionTargetPayload& value, std::uint8_t* out, std::size_t capacity) {
    if (out == nullptr || !exact_capacity(capacity, kFusionTargetPayloadSize) ||
        value.bearing_cdeg < -18000 || value.bearing_cdeg > 18000 ||
        value.elevation_cdeg < -9000 || value.elevation_cdeg > 9000 ||
        value.goal_yaw_cdeg < -18000 || value.goal_yaw_cdeg > 18000 ||
        (value.flags & ~(kFusionFlagRangeValid | kFusionFlagOutOfTofFov | kFusionFlagObstaclePresent |
                         kFusionFlagTableEdgePresent | kFusionFlagEdgeInGoalDirection | kFusionFlagGoalValid)) != 0 ||
        value.range_status > 2 || value.reserved != 0) {
        return false;
    }
    write_u16(out, value.frame_id);
    out[2] = value.flags;
    out[3] = value.range_status;
    write_i16(out + 4, value.bearing_cdeg);
    write_i16(out + 6, value.elevation_cdeg);
    write_u16(out + 8, value.range_mm);
    write_u16(out + 10, value.nearest_obstacle_mm);
    out[12] = value.obstacle_sector_mask;
    out[13] = value.table_edge_sector_mask;
    write_i16(out + 14, value.goal_forward_mm);
    write_i16(out + 16, value.goal_left_mm);
    write_i16(out + 18, value.goal_yaw_cdeg);
    out[20] = value.valid_zone_count;
    out[21] = value.reserved;
    return true;
}

bool decode_fusion_target_payload(const std::uint8_t* data, std::size_t length, FusionTargetPayload* out) {
    if (data == nullptr || out == nullptr || !exact_length(length, kFusionTargetPayloadSize)) {
        return false;
    }
    const std::uint8_t flags = data[2];
    if ((flags & ~(kFusionFlagRangeValid | kFusionFlagOutOfTofFov | kFusionFlagObstaclePresent |
                   kFusionFlagTableEdgePresent | kFusionFlagEdgeInGoalDirection | kFusionFlagGoalValid)) != 0 ||
        data[3] > 2 || data[21] != 0) {
        return false;
    }
    out->frame_id = read_u16(data);
    out->flags = flags;
    out->range_status = data[3];
    out->bearing_cdeg = read_i16(data + 4);
    out->elevation_cdeg = read_i16(data + 6);
    out->range_mm = read_u16(data + 8);
    out->nearest_obstacle_mm = read_u16(data + 10);
    out->obstacle_sector_mask = data[12];
    out->table_edge_sector_mask = data[13];
    out->goal_forward_mm = read_i16(data + 14);
    out->goal_left_mm = read_i16(data + 16);
    out->goal_yaw_cdeg = read_i16(data + 18);
    out->valid_zone_count = data[20];
    out->reserved = data[21];
    return out->bearing_cdeg >= -18000 && out->bearing_cdeg <= 18000 &&
           out->elevation_cdeg >= -9000 && out->elevation_cdeg <= 9000 &&
           out->goal_yaw_cdeg >= -18000 && out->goal_yaw_cdeg <= 18000;
}

}  // namespace aida::protocol
