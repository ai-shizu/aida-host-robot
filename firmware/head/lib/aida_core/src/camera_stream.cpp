#include "aida/camera_stream.h"

#include <algorithm>
#include <cstring>

#include "aida/crc.h"

namespace aida::camera {
namespace {

constexpr std::size_t kMaxFragmentFrameSize = 1024 * 1024;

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

std::uint32_t read_u32(const std::uint8_t* data) {
    return static_cast<std::uint32_t>(data[0]) |
           (static_cast<std::uint32_t>(data[1]) << 8) |
           (static_cast<std::uint32_t>(data[2]) << 16) |
           (static_cast<std::uint32_t>(data[3]) << 24);
}

bool valid_chunk_geometry(std::uint16_t chunk_index,
                          std::uint16_t total_chunks,
                          std::uint32_t chunk_offset,
                          std::uint32_t total_size_bytes,
                          std::size_t data_length) {
    if (total_chunks == 0 || chunk_index >= total_chunks || total_size_bytes == 0 ||
        data_length == 0 || data_length > kMaxChunkDataSize || total_chunks > total_size_bytes) {
        return false;
    }
    if (chunk_offset >= total_size_bytes || data_length > total_size_bytes - chunk_offset) {
        return false;
    }
    return true;
}

}  // namespace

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
                                 std::size_t capacity) {
    if (format != protocol::CameraFrameFormat::kJpeg || data == nullptr || out == nullptr ||
        capacity < kChunkHeaderSize + data_length ||
        !valid_chunk_geometry(chunk_index, total_chunks, chunk_offset, total_size_bytes, data_length)) {
        return false;
    }

    write_u16(out, frame_id);
    out[2] = static_cast<std::uint8_t>(format);
    out[3] = 0;
    write_u16(out + 4, chunk_index);
    write_u16(out + 6, total_chunks);
    write_u32(out + 8, chunk_offset);
    write_u32(out + 12, total_size_bytes);
    write_u32(out + 16, frame_crc32);
    std::memcpy(out + kChunkHeaderSize, data, data_length);
    return true;
}

bool decode_camera_chunk_payload(const std::uint8_t* payload,
                                 std::size_t payload_length,
                                 CameraChunkView* out) {
    if (payload == nullptr || out == nullptr || payload_length <= kChunkHeaderSize ||
        payload_length > protocol::kMaxPayloadSize) {
        return false;
    }

    CameraChunkView decoded;
    decoded.frame_id = read_u16(payload);
    decoded.format = static_cast<protocol::CameraFrameFormat>(payload[2]);
    decoded.flags = payload[3];
    decoded.chunk_index = read_u16(payload + 4);
    decoded.total_chunks = read_u16(payload + 6);
    decoded.chunk_offset = read_u32(payload + 8);
    decoded.total_size_bytes = read_u32(payload + 12);
    decoded.frame_crc32 = read_u32(payload + 16);
    decoded.data = payload + kChunkHeaderSize;
    decoded.data_length = payload_length - kChunkHeaderSize;

    if (decoded.format != protocol::CameraFrameFormat::kJpeg ||
        !valid_chunk_geometry(decoded.chunk_index,
                              decoded.total_chunks,
                              decoded.chunk_offset,
                              decoded.total_size_bytes,
                              decoded.data_length)) {
        return false;
    }

    *out = decoded;
    return true;
}

FragmentStatus fragment_frame(const std::uint8_t* frame,
                              std::size_t frame_length,
                              std::uint16_t frame_id,
                              std::size_t max_chunk_data_bytes,
                              FragmentedFrame* out) {
    if (out == nullptr) {
        return FragmentStatus::kInvalidChunkSize;
    }
    out->chunks.clear();
    out->total_chunks = 0;
    out->frame_size_bytes = 0;
    out->crc32 = 0;

    if (frame == nullptr || frame_length == 0) {
        return FragmentStatus::kEmptyFrame;
    }
    if (frame_length > kMaxFragmentFrameSize) {
        return FragmentStatus::kTooLarge;
    }
    if (max_chunk_data_bytes == 0 || max_chunk_data_bytes > kMaxChunkDataSize) {
        return FragmentStatus::kInvalidChunkSize;
    }

    const std::size_t total_chunks = (frame_length + max_chunk_data_bytes - 1) / max_chunk_data_bytes;
    if (total_chunks > 0xFFFFu) {
        return FragmentStatus::kTooManyChunks;
    }

    const std::uint32_t crc32 = crc32_ieee(frame, frame_length);
    out->chunks.reserve(total_chunks);
    for (std::size_t index = 0; index < total_chunks; ++index) {
        const std::size_t offset = index * max_chunk_data_bytes;
        const std::size_t length = std::min(max_chunk_data_bytes, frame_length - offset);
        std::vector<std::uint8_t> chunk(kChunkHeaderSize + length);
        if (!encode_camera_chunk_payload(frame_id,
                                         protocol::CameraFrameFormat::kJpeg,
                                         static_cast<std::uint16_t>(index),
                                         static_cast<std::uint16_t>(total_chunks),
                                         static_cast<std::uint32_t>(offset),
                                         static_cast<std::uint32_t>(frame_length),
                                         crc32,
                                         frame + offset,
                                         length,
                                         chunk.data(),
                                         chunk.size())) {
            out->chunks.clear();
            return FragmentStatus::kInvalidChunkSize;
        }
        out->chunks.push_back(std::move(chunk));
    }

    out->crc32 = crc32;
    out->frame_size_bytes = static_cast<std::uint32_t>(frame_length);
    out->total_chunks = static_cast<std::uint16_t>(total_chunks);
    return FragmentStatus::kOk;
}

CameraFrameReassembler::CameraFrameReassembler() : CameraFrameReassembler(Config{}) {}

CameraFrameReassembler::CameraFrameReassembler(Config config) : config_(config) {
    if (config_.max_frame_size_bytes == 0) {
        config_.max_frame_size_bytes = 96 * 1024;
    }
    if (config_.max_chunks == 0) {
        config_.max_chunks = 1;
    }
    if (config_.timeout_ms == 0) {
        config_.timeout_ms = 1;
    }
}

void CameraFrameReassembler::reset() {
    active_ = false;
    complete_ = false;
    frame_id_ = 0;
    format_ = protocol::CameraFrameFormat::kJpeg;
    total_size_bytes_ = 0;
    total_chunks_ = 0;
    frame_crc32_ = 0;
    first_seen_ms_ = 0;
    last_seen_ms_ = 0;
    received_bytes_ = 0;
    received_chunks_ = 0;
    buffer_.clear();
    segments_.clear();
}

bool CameraFrameReassembler::parameters_match(const CameraChunkView& chunk) const {
    return chunk.frame_id == frame_id_ && chunk.format == format_ &&
           chunk.total_size_bytes == total_size_bytes_ && chunk.total_chunks == total_chunks_ &&
           chunk.frame_crc32 == frame_crc32_;
}

bool CameraFrameReassembler::overlaps_existing(const CameraChunkView& chunk) const {
    const std::uint32_t begin = chunk.chunk_offset;
    const std::uint32_t end = begin + static_cast<std::uint32_t>(chunk.data_length);
    for (std::size_t index = 0; index < segments_.size(); ++index) {
        if (!segments_[index].received || index == chunk.chunk_index) {
            continue;
        }
        const std::uint32_t other_begin = segments_[index].offset;
        const std::uint32_t other_end = other_begin + segments_[index].length;
        if (begin < other_end && other_begin < end) {
            return true;
        }
    }
    return false;
}

IngestResult CameraFrameReassembler::ingest(const std::uint8_t* chunk_payload,
                                            std::size_t payload_length,
                                            std::uint32_t now_ms) {
    CameraChunkView chunk;
    if (!decode_camera_chunk_payload(chunk_payload, payload_length, &chunk)) {
        return {IngestStatus::kInvalid, false};
    }

    if (chunk.total_size_bytes > config_.max_frame_size_bytes || chunk.total_chunks > config_.max_chunks) {
        return {IngestStatus::kTooLarge, false};
    }

    if (active_ && chunk.frame_id != frame_id_) {
        reset();
    }

    if (!active_) {
        active_ = true;
        complete_ = false;
        frame_id_ = chunk.frame_id;
        format_ = chunk.format;
        total_size_bytes_ = chunk.total_size_bytes;
        total_chunks_ = chunk.total_chunks;
        frame_crc32_ = chunk.frame_crc32;
        first_seen_ms_ = now_ms;
        last_seen_ms_ = now_ms;
        received_bytes_ = 0;
        received_chunks_ = 0;
        buffer_.assign(total_size_bytes_, 0);
        segments_.assign(total_chunks_, Segment{});
    } else if (!parameters_match(chunk)) {
        return {IngestStatus::kInconsistent, false};
    }

    Segment& segment = segments_[chunk.chunk_index];
    if (segment.received) {
        if (segment.offset == chunk.chunk_offset && segment.length == chunk.data_length) {
            return {IngestStatus::kDuplicate, complete_};
        }
        return {IngestStatus::kInconsistent, false};
    }
    if (overlaps_existing(chunk)) {
        return {IngestStatus::kInconsistent, false};
    }

    std::memcpy(buffer_.data() + chunk.chunk_offset, chunk.data, chunk.data_length);
    segment.offset = chunk.chunk_offset;
    segment.length = static_cast<std::uint32_t>(chunk.data_length);
    segment.received = true;
    ++received_chunks_;
    received_bytes_ += static_cast<std::uint32_t>(chunk.data_length);
    last_seen_ms_ = now_ms;

    if (received_chunks_ != total_chunks_) {
        return {IngestStatus::kAccepted, false};
    }
    if (received_bytes_ != total_size_bytes_) {
        reset();
        return {IngestStatus::kInconsistent, false};
    }

    const std::uint32_t actual_crc32 = crc32_ieee(buffer_.data(), buffer_.size());
    if (actual_crc32 != frame_crc32_) {
        reset();
        return {IngestStatus::kChecksumFailed, false};
    }

    complete_ = true;
    return {IngestStatus::kCompleted, true};
}

bool CameraFrameReassembler::take_frame(ReceivedFrame* out) {
    if (out == nullptr || !complete_) {
        return false;
    }
    out->frame_id = frame_id_;
    out->format = format_;
    out->crc32 = frame_crc32_;
    out->data = std::move(buffer_);
    reset();
    return true;
}

bool CameraFrameReassembler::expire_incomplete(std::uint32_t now_ms) {
    if (!active_ || complete_) {
        return false;
    }
    if (static_cast<std::uint32_t>(now_ms - last_seen_ms_) <= config_.timeout_ms) {
        return false;
    }
    reset();
    return true;
}

bool CameraFrameReassembler::active() const {
    return active_;
}

}  // namespace aida::camera
