#pragma once

#include <cstddef>
#include <cstdint>
#include <vector>

#include "aida/protocol.h"

namespace aida::camera {

constexpr std::size_t kChunkHeaderSize = 20;
constexpr std::size_t kMaxChunkDataSize = protocol::kMaxPayloadSize - kChunkHeaderSize;

struct CameraChunkView {
    std::uint16_t frame_id = 0;
    protocol::CameraFrameFormat format = protocol::CameraFrameFormat::kJpeg;
    std::uint8_t flags = 0;
    std::uint16_t chunk_index = 0;
    std::uint16_t total_chunks = 0;
    std::uint32_t chunk_offset = 0;
    std::uint32_t total_size_bytes = 0;
    std::uint32_t frame_crc32 = 0;
    const std::uint8_t* data = nullptr;
    std::size_t data_length = 0;
};

bool encode_camera_chunk_payload(std::uint16_t frame_id,
                                 protocol::CameraFrameFormat format,
                                 std::uint16_t chunk_index,
                                 std::uint16_t total_chunks,
                                 std::uint32_t chunk_offset,
                                 std::uint32_t total_size_bytes,
                                 std::uint32_t frame_crc32,
                                 const std::uint8_t* data,
                                 std::size_t data_length,
                                 std::uint8_t* out,
                                 std::size_t capacity);

bool decode_camera_chunk_payload(const std::uint8_t* payload,
                                 std::size_t payload_length,
                                 CameraChunkView* out);

enum class FragmentStatus : std::uint8_t {
    kOk = 0,
    kEmptyFrame,
    kTooLarge,
    kInvalidChunkSize,
    kTooManyChunks,
};

struct FragmentedFrame {
    std::uint32_t crc32 = 0;
    std::uint32_t frame_size_bytes = 0;
    std::uint16_t total_chunks = 0;
    std::vector<std::vector<std::uint8_t>> chunks;
};

FragmentStatus fragment_frame(const std::uint8_t* frame,
                              std::size_t frame_length,
                              std::uint16_t frame_id,
                              std::size_t max_chunk_data_bytes,
                              FragmentedFrame* out);

struct ReceivedFrame {
    std::uint16_t frame_id = 0;
    protocol::CameraFrameFormat format = protocol::CameraFrameFormat::kJpeg;
    std::uint32_t crc32 = 0;
    std::vector<std::uint8_t> data;
};

enum class IngestStatus : std::uint8_t {
    kAccepted = 0,
    kDuplicate,
    kCompleted,
    kInvalid,
    kInconsistent,
    kTooLarge,
    kChecksumFailed,
};

struct IngestResult {
    IngestStatus status = IngestStatus::kInvalid;
    bool frame_ready = false;
};

class CameraFrameReassembler {
public:
    struct Config {
        std::uint32_t max_frame_size_bytes = 96 * 1024;
        std::uint16_t max_chunks = 512;
        std::uint32_t timeout_ms = 1000;
    };

    CameraFrameReassembler();
    explicit CameraFrameReassembler(Config config);

    IngestResult ingest(const std::uint8_t* chunk_payload,
                        std::size_t payload_length,
                        std::uint32_t now_ms);

    bool take_frame(ReceivedFrame* out);
    bool expire_incomplete(std::uint32_t now_ms);
    bool active() const;

private:
    struct Segment {
        std::uint32_t offset = 0;
        std::uint32_t length = 0;
        bool received = false;
    };

    void reset();
    bool parameters_match(const CameraChunkView& chunk) const;
    bool overlaps_existing(const CameraChunkView& chunk) const;

    Config config_;
    bool active_ = false;
    bool complete_ = false;
    std::uint16_t frame_id_ = 0;
    protocol::CameraFrameFormat format_ = protocol::CameraFrameFormat::kJpeg;
    std::uint32_t total_size_bytes_ = 0;
    std::uint16_t total_chunks_ = 0;
    std::uint32_t frame_crc32_ = 0;
    std::uint32_t first_seen_ms_ = 0;
    std::uint32_t last_seen_ms_ = 0;
    std::uint32_t received_bytes_ = 0;
    std::uint16_t received_chunks_ = 0;
    std::vector<std::uint8_t> buffer_;
    std::vector<Segment> segments_;
};

}  // namespace aida::camera
