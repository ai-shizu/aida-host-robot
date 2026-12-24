#pragma once

// Body -> operator PC camera frame bridge packetizer (UDP, magic "ACAM").
// Arduino-independent C++17. Wire format: docs/camera-bridge-protocol.md.
//
// The body ESP-NOW head-link receiver (Sprint 10, head_link_receiver) reassembles
// and CRC32-checks JPEG frames from the XIAO camera node. This module splits one
// such completed frame into self-describing UDP datagrams of at most
// kHeaderSize + max_chunk_payload + kCrcSize bytes, each protected by
// CRC-16/CCITT-FALSE and carrying the frame's IEEE CRC32 so the operator PC can
// reassemble out-of-order or lossy datagrams and verify the whole frame.
//
// No dynamic allocation: callers provide the output buffer for each datagram.

#include <array>
#include <cstddef>
#include <cstdint>

namespace aida::body::camera_bridge {

constexpr std::array<std::uint8_t, 4> kMagic = {0x41, 0x43, 0x41, 0x4D};  // "ACAM"
constexpr std::uint8_t kProtocolVersion = 1;
constexpr std::size_t kHeaderSize = 40;
constexpr std::size_t kCrcSize = 2;
constexpr std::size_t kMinChunkPayload = 64;
constexpr std::size_t kDefaultChunkPayload = 1200;  // datagram 1238 bytes, below Ethernet MTU
constexpr std::size_t kMaxChunkPayload = 1400;
constexpr std::size_t kMaxDatagramSize = kHeaderSize + kMaxChunkPayload + kCrcSize;
constexpr std::uint32_t kMaxFrameBytes = 96 * 1024;  // same limit as the head-link reassembler
constexpr std::uint16_t kDefaultUdpPort = 47020;     // AIDA audio 47000, ATTS 47010

constexpr std::uint8_t kFlagFirstChunk = 0x01;
constexpr std::uint8_t kFlagLastChunk = 0x02;
constexpr std::uint8_t kKnownFlagsMask = 0x03;

enum class ChunkType : std::uint8_t {
    kFrameChunk = 1,
};

enum class FrameFormat : std::uint8_t {
    kJpeg = 1,  // same value as protocol::CameraFrameFormat::kJpeg
};

// CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF). "123456789" -> 0x29B1.
std::uint16_t crc16_ccitt_false(const std::uint8_t* data, std::size_t length);
// IEEE CRC32 (zlib compatible). "123456789" -> 0xCBF43926.
std::uint32_t crc32_ieee(const std::uint8_t* data, std::size_t length);

struct FrameDescriptor {
    std::uint16_t frame_id = 0;       // head camera frame id (uint16, wraps)
    FrameFormat format = FrameFormat::kJpeg;
    std::uint16_t width = 0;          // 0 = unknown (no camera metadata received)
    std::uint16_t height = 0;
    std::uint32_t capture_timestamp_ms = 0;  // head capture time, or body time if unknown
    bool has_expected_crc32 = false;  // true when the frame came from the head-link reassembler
    std::uint32_t expected_crc32 = 0;
    const std::uint8_t* data = nullptr;
    std::size_t size = 0;
};

struct ChunkHeader {
    ChunkType type = ChunkType::kFrameChunk;
    std::uint8_t flags = 0;
    FrameFormat format = FrameFormat::kJpeg;
    std::uint16_t frame_id = 0;
    std::uint16_t chunk_index = 0;
    std::uint16_t chunk_count = 0;
    std::uint32_t packet_seq = 0;  // datagram counter across all frames, wraps at 2^32
    std::uint32_t chunk_offset = 0;
    std::uint32_t frame_size = 0;
    std::uint32_t frame_crc32 = 0;
    std::uint32_t capture_timestamp_ms = 0;
    std::uint16_t width = 0;
    std::uint16_t height = 0;
    std::uint16_t payload_len = 0;
};

enum class DecodeStatus : std::uint8_t {
    kOk = 0,
    kTooShort,
    kBadMagic,
    kBadVersion,
    kBadType,
    kReservedBits,
    kLengthMismatch,
    kCrcMismatch,
    kBadFormat,
    kBadGeometry,
};

const char* decode_status_name(DecodeStatus status);

struct DecodedChunk {
    ChunkHeader header{};
    const std::uint8_t* payload = nullptr;  // points into the input datagram
    std::size_t payload_length = 0;
};

// Validates one datagram (1 datagram = 1 chunk). Never reads outside [data, data + length).
DecodeStatus decode_chunk(const std::uint8_t* data, std::size_t length, DecodedChunk* out);

// Encodes one chunk. Returns the datagram length or 0 on invalid arguments.
std::size_t encode_chunk(const ChunkHeader& header,
                         const std::uint8_t* payload,
                         std::size_t payload_length,
                         std::uint8_t* out,
                         std::size_t out_capacity);

enum class PacketizeStatus : std::uint8_t {
    kOk = 0,
    kEmptyFrame,
    kTooLarge,
    kBadFormat,
    kBadChunkSize,
    kCrcMismatch,   // frame bytes do not match expected_crc32
    kSendFailed,    // sink rejected a datagram
};

const char* packetize_status_name(PacketizeStatus status);

// Receives each encoded datagram in chunk order. Return false to abort.
class DatagramSink {
public:
    virtual ~DatagramSink() = default;
    virtual bool send(const std::uint8_t* datagram, std::size_t length) = 0;
};

struct PacketizeResult {
    PacketizeStatus status = PacketizeStatus::kOk;
    std::uint16_t chunks_total = 0;
    std::uint16_t chunks_sent = 0;
    std::uint32_t frame_crc32 = 0;
};

class CameraBridgePacketizer {
public:
    struct Config {
        std::size_t chunk_payload_bytes = kDefaultChunkPayload;
        std::uint32_t max_frame_bytes = kMaxFrameBytes;
    };

    CameraBridgePacketizer();
    explicit CameraBridgePacketizer(Config config);

    const Config& config() const { return config_; }

    // Number of chunks a frame of frame_size bytes splits into (0 if invalid).
    std::uint16_t chunk_count_for(std::size_t frame_size) const;

    // Splits frame into datagrams and hands each to sink. next_packet_seq is the
    // sender's datagram counter; it advances by chunks_sent even on send failure
    // so a lost datagram shows up as a sequence gap at the receiver.
    PacketizeResult packetize(const FrameDescriptor& frame, std::uint32_t& next_packet_seq, DatagramSink& sink);

    struct Metrics {
        std::uint32_t frames_packetized = 0;
        std::uint32_t frames_rejected = 0;
        std::uint32_t crc_mismatches = 0;
        std::uint32_t datagrams_sent = 0;
        std::uint32_t send_failures = 0;
        std::uint32_t bytes_sent = 0;
    };
    const Metrics& metrics() const { return metrics_; }

private:
    Config config_;
    Metrics metrics_{};
    std::array<std::uint8_t, kMaxDatagramSize> buffer_{};
};

}  // namespace aida::body::camera_bridge
