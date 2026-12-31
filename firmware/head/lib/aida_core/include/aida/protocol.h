#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

namespace aida::protocol {

constexpr std::size_t kMaxEspNowPacketSize = 250;
constexpr std::size_t kHeaderSize = 14;
constexpr std::size_t kCrcSize = 2;
constexpr std::size_t kPacketOverhead = kHeaderSize + kCrcSize;
constexpr std::size_t kMaxPayloadSize = kMaxEspNowPacketSize - kPacketOverhead;
constexpr std::uint16_t kMagic = 0xA1DA;
constexpr std::uint8_t kVersion = 1;
constexpr std::uint8_t kFlagAckRequested = 0x01;

enum class Role : std::uint8_t {
    kUnknown = 0,
    kBody = 1,
    kHeadDisplay = 2,
    kHeadCamera = 3,
};

enum class MessageType : std::uint8_t {
    kFaceCommand = 0x01,
    kMotionCue = 0x02,
    kCameraControl = 0x03,
    kAck = 0x04,
    kHeartbeat = 0x05,
    kImuTelemetry = 0x06,
    kCameraMetadata = 0x07,
    kCameraChunk = 0x08,
    kErrorEvent = 0x09,
    kPairingAnnounce = 0x0A,
    kFusionTarget = 0x0B,
};

enum class DecodeError : std::uint8_t {
    kNone = 0,
    kTooShort,
    kOversized,
    kBadMagic,
    kUnsupportedVersion,
    kUnknownMessageType,
    kLengthMismatch,
    kBadCrc,
    kUnknownRole,
    kInvalidFlags,
};

struct DecodedPacket {
    MessageType type = MessageType::kHeartbeat;
    Role sender = Role::kUnknown;
    std::uint8_t flags = 0;
    std::uint16_t sequence = 0;
    std::uint32_t timestamp_ms = 0;
    std::array<std::uint8_t, kMaxPayloadSize> payload{};
    std::uint8_t payload_length = 0;
};

const char* decode_error_name(DecodeError error);

bool encode_packet(MessageType type,
                   Role sender,
                   std::uint8_t flags,
                   std::uint16_t sequence,
                   std::uint32_t timestamp_ms,
                   const std::uint8_t* payload,
                   std::uint8_t payload_length,
                   std::uint8_t* out,
                   std::size_t out_capacity,
                   std::size_t* out_length);

DecodeError decode_packet(const std::uint8_t* data,
                          std::size_t length,
                          DecodedPacket* out);

enum class FaceState : std::uint8_t {
    kNeutral = 0,
    kHappy = 1,
    kAttentive = 2,
    kConcerned = 3,
    kSleepy = 4,
};

struct FaceCommandPayload {
    std::uint16_t command_id = 0;
    FaceState state = FaceState::kNeutral;
    std::uint8_t intensity_percent = 100;
    std::uint8_t brightness = 200;
    bool blink_enabled = true;
    std::uint16_t duration_ms = 0;
    std::uint16_t transition_ms = 250;
};

enum class MotionCue : std::uint8_t {
    kNod = 0,
    kDeny = 1,
    kJoy = 2,
    kPrompt = 3,
    kRetreat = 4,
};

struct MotionCuePayload {
    std::uint16_t command_id = 0;
    MotionCue cue = MotionCue::kNod;
    std::uint8_t intensity_percent = 100;
    std::uint16_t duration_ms = 800;
};

enum class CameraAction : std::uint8_t {
    kStop = 0,
    kStart = 1,
    kCaptureOnce = 2,
    kConfigure = 3,
};

enum class CameraFrameSize : std::uint8_t {
    kQvga = 0,
    kCif = 1,
    kVga = 2,
};

struct CameraControlPayload {
    std::uint16_t command_id = 0;
    CameraAction action = CameraAction::kConfigure;
    CameraFrameSize frame_size = CameraFrameSize::kQvga;
    std::uint8_t jpeg_quality = 12;
    std::uint8_t frames_per_second = 3;
    std::uint16_t max_chunk_data_bytes = 200;
};

enum class AckStatus : std::uint8_t {
    kOk = 0,
    kUnsupported = 1,
    kInvalid = 2,
    kBusy = 3,
    kFailed = 4,
};

struct AckPayload {
    std::uint16_t acked_sequence = 0;
    MessageType acked_type = MessageType::kHeartbeat;
    AckStatus status = AckStatus::kOk;
    std::uint16_t command_id = 0;
    std::uint16_t detail_code = 0;
};

enum class NodeState : std::uint8_t {
    kBooting = 0,
    kPairing = 1,
    kReady = 2,
    kDegraded = 3,
};

struct HeartbeatPayload {
    std::uint32_t uptime_ms = 0;
    std::uint16_t battery_mv = 0;
    NodeState node_state = NodeState::kBooting;
    std::uint8_t camera_state = 0;
    FaceState face_state = FaceState::kNeutral;
    std::uint8_t error_count = 0;
};

struct ImuTelemetryPayload {
    std::int16_t accel_mg_x = 0;
    std::int16_t accel_mg_y = 0;
    std::int16_t accel_mg_z = 0;
    std::int16_t gyro_ddps_x = 0;
    std::int16_t gyro_ddps_y = 0;
    std::int16_t gyro_ddps_z = 0;
    std::int16_t temperature_centi_c = 0;
};

enum class CameraFrameFormat : std::uint8_t {
    kJpeg = 1,
};

struct CameraMetadataPayload {
    std::uint16_t frame_id = 0;
    std::uint16_t width = 0;
    std::uint16_t height = 0;
    CameraFrameFormat format = CameraFrameFormat::kJpeg;
    std::uint32_t total_size_bytes = 0;
    std::uint16_t total_chunks = 0;
    std::uint32_t frame_crc32 = 0;
    std::uint32_t capture_timestamp_ms = 0;
    std::uint8_t jpeg_quality = 0;
    std::uint8_t frames_per_second = 0;
};

enum class ErrorSeverity : std::uint8_t {
    kInfo = 0,
    kWarning = 1,
    kError = 2,
    kFatal = 3,
};


struct ErrorEventPayload {
    ErrorSeverity severity = ErrorSeverity::kInfo;
    std::uint16_t code = 0;
    Role origin = Role::kUnknown;
    std::uint8_t message_length = 0;
    std::array<char, kMaxPayloadSize - 4> message{};
};


// Compact camera x ToF fusion summary sent by the head camera node.  Angles
// are centidegrees.  Bearing and goal yaw are positive toward robot left.
// goal_forward/mm and goal_left/mm use the body frame (+X forward, +Y left).
struct FusionTargetPayload {
    std::uint16_t frame_id = 0;
    std::uint8_t flags = 0;
    std::uint8_t range_status = 0;
    std::int16_t bearing_cdeg = 0;
    std::int16_t elevation_cdeg = 0;
    std::uint16_t range_mm = 0;
    std::uint16_t nearest_obstacle_mm = 0;
    std::uint8_t obstacle_sector_mask = 0;
    std::uint8_t table_edge_sector_mask = 0;
    std::int16_t goal_forward_mm = 0;
    std::int16_t goal_left_mm = 0;
    std::int16_t goal_yaw_cdeg = 0;
    std::uint8_t valid_zone_count = 0;
    std::uint8_t reserved = 0;
};

constexpr std::uint8_t kFusionFlagRangeValid = 0x01;
constexpr std::uint8_t kFusionFlagOutOfTofFov = 0x02;
constexpr std::uint8_t kFusionFlagObstaclePresent = 0x04;
constexpr std::uint8_t kFusionFlagTableEdgePresent = 0x08;
constexpr std::uint8_t kFusionFlagEdgeInGoalDirection = 0x10;
constexpr std::uint8_t kFusionFlagGoalValid = 0x20;

struct PairingAnnouncePayload {
    Role role = Role::kUnknown;
    std::uint8_t protocol_min = kVersion;
    std::uint8_t protocol_max = kVersion;
    std::uint16_t capabilities = 0;
    std::array<std::uint8_t, 6> mac{};
    std::uint32_t nonce = 0;
};

constexpr std::size_t kFaceCommandPayloadSize = 10;
constexpr std::size_t kMotionCuePayloadSize = 6;
constexpr std::size_t kCameraControlPayloadSize = 8;
constexpr std::size_t kAckPayloadSize = 8;
constexpr std::size_t kHeartbeatPayloadSize = 10;
constexpr std::size_t kImuTelemetryPayloadSize = 14;
constexpr std::size_t kCameraMetadataPayloadSize = 23;
constexpr std::size_t kPairingAnnouncePayloadSize = 15;
constexpr std::size_t kFusionTargetPayloadSize = 22;

bool encode_face_command_payload(const FaceCommandPayload& value, std::uint8_t* out, std::size_t capacity);
bool decode_face_command_payload(const std::uint8_t* data, std::size_t length, FaceCommandPayload* out);

bool encode_motion_cue_payload(const MotionCuePayload& value, std::uint8_t* out, std::size_t capacity);
bool decode_motion_cue_payload(const std::uint8_t* data, std::size_t length, MotionCuePayload* out);

bool encode_camera_control_payload(const CameraControlPayload& value, std::uint8_t* out, std::size_t capacity);
bool decode_camera_control_payload(const std::uint8_t* data, std::size_t length, CameraControlPayload* out);

bool encode_ack_payload(const AckPayload& value, std::uint8_t* out, std::size_t capacity);
bool decode_ack_payload(const std::uint8_t* data, std::size_t length, AckPayload* out);

bool encode_heartbeat_payload(const HeartbeatPayload& value, std::uint8_t* out, std::size_t capacity);
bool decode_heartbeat_payload(const std::uint8_t* data, std::size_t length, HeartbeatPayload* out);

bool encode_imu_telemetry_payload(const ImuTelemetryPayload& value, std::uint8_t* out, std::size_t capacity);
bool decode_imu_telemetry_payload(const std::uint8_t* data, std::size_t length, ImuTelemetryPayload* out);

bool encode_camera_metadata_payload(const CameraMetadataPayload& value, std::uint8_t* out, std::size_t capacity);
bool decode_camera_metadata_payload(const std::uint8_t* data, std::size_t length, CameraMetadataPayload* out);

std::size_t encode_error_event_payload(ErrorSeverity severity,
                                       std::uint16_t code,
                                       Role origin,
                                       const char* message,
                                       std::uint8_t* out,
                                       std::size_t capacity);

bool decode_error_event_payload(const std::uint8_t* data, std::size_t length, ErrorEventPayload* out);

bool encode_pairing_announce_payload(const PairingAnnouncePayload& value, std::uint8_t* out, std::size_t capacity);
bool decode_pairing_announce_payload(const std::uint8_t* data, std::size_t length, PairingAnnouncePayload* out);

bool encode_fusion_target_payload(const FusionTargetPayload& value, std::uint8_t* out, std::size_t capacity);
bool decode_fusion_target_payload(const std::uint8_t* data, std::size_t length, FusionTargetPayload* out);

}  // namespace aida::protocol
