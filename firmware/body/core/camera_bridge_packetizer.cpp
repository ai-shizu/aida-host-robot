#include "camera_bridge_packetizer.h"

namespace aida::body::camera_bridge {

namespace {

std::uint16_t read_u16(const std::uint8_t* p) {
    return static_cast<std::uint16_t>(p[0] | (static_cast<std::uint16_t>(p[1]) << 8));
}

std::uint32_t read_u32(const std::uint8_t* p) {
    return static_cast<std::uint32_t>(p[0]) | (static_cast<std::uint32_t>(p[1]) << 8) |
           (static_cast<std::uint32_t>(p[2]) << 16) | (static_cast<std::uint32_t>(p[3]) << 24);
}

void write_u16(std::uint8_t* p, std::uint16_t v) {
    p[0] = static_cast<std::uint8_t>(v & 0xFF);
    p[1] = static_cast<std::uint8_t>(v >> 8);
}

void write_u32(std::uint8_t* p, std::uint32_t v) {
    p[0] = static_cast<std::uint8_t>(v & 0xFF);
    p[1] = static_cast<std::uint8_t>((v >> 8) & 0xFF);
    p[2] = static_cast<std::uint8_t>((v >> 16) & 0xFF);
    p[3] = static_cast<std::uint8_t>((v >> 24) & 0xFF);
}

bool known_format(std::uint8_t value) {
    return value == static_cast<std::uint8_t>(FrameFormat::kJpeg);
}

}  // namespace

std::uint16_t crc16_ccitt_false(const std::uint8_t* data, std::size_t length) {
    std::uint16_t crc = 0xFFFF;
    for (std::size_t i = 0; i < length; ++i) {
        crc ^= static_cast<std::uint16_t>(data[i]) << 8;
        for (int bit = 0; bit < 8; ++bit) {
            if ((crc & 0x8000u) != 0) {
                crc = static_cast<std::uint16_t>((crc << 1) ^ 0x1021u);
            } else {
                crc = static_cast<std::uint16_t>(crc << 1);
            }
        }
    }
    return crc;
}

std::uint32_t crc32_ieee(const std::uint8_t* data, std::size_t length) {
    std::uint32_t crc = 0xFFFFFFFFu;
    for (std::size_t i = 0; i < length; ++i) {
        crc ^= data[i];
        for (int bit = 0; bit < 8; ++bit) {
            const std::uint32_t mask = static_cast<std::uint32_t>(-(static_cast<std::int32_t>(crc & 1u)));
            crc = (crc >> 1) ^ (0xEDB88320u & mask);
        }
    }
    return crc ^ 0xFFFFFFFFu;
}

const char* decode_status_name(DecodeStatus status) {
    switch (status) {
        case DecodeStatus::kOk: return "ok";
        case DecodeStatus::kTooShort: return "too_short";
        case DecodeStatus::kBadMagic: return "bad_magic";
        case DecodeStatus::kBadVersion: return "bad_version";
        case DecodeStatus::kBadType: return "bad_type";
        case DecodeStatus::kReservedBits: return "reserved_bits";
        case DecodeStatus::kLengthMismatch: return "length_mismatch";
        case DecodeStatus::kCrcMismatch: return "crc_mismatch";
        case DecodeStatus::kBadFormat: return "bad_format";
        case DecodeStatus::kBadGeometry: return "bad_geometry";
    }
    return "unknown";
}

const char* packetize_status_name(PacketizeStatus status) {
    switch (status) {
        case PacketizeStatus::kOk: return "ok";
        case PacketizeStatus::kEmptyFrame: return "empty_frame";
        case PacketizeStatus::kTooLarge: return "too_large";
        case PacketizeStatus::kBadFormat: return "bad_format";
        case PacketizeStatus::kBadChunkSize: return "bad_chunk_size";
        case PacketizeStatus::kCrcMismatch: return "crc_mismatch";
        case PacketizeStatus::kSendFailed: return "send_failed";
    }
    return "unknown";
}

DecodeStatus decode_chunk(const std::uint8_t* data, std::size_t length, DecodedChunk* out) {
    if (data == nullptr || out == nullptr || length < kHeaderSize + kCrcSize) {
        return DecodeStatus::kTooShort;
    }
    for (std::size_t i = 0; i < kMagic.size(); ++i) {
        if (data[i] != kMagic[i]) {
            return DecodeStatus::kBadMagic;
        }
    }
    if (data[4] != kProtocolVersion) {
        return DecodeStatus::kBadVersion;
    }
    if (data[5] != static_cast<std::uint8_t>(ChunkType::kFrameChunk)) {
        return DecodeStatus::kBadType;
    }
    const std::uint8_t flags = data[6];
    if ((flags & ~kKnownFlagsMask) != 0) {
        return DecodeStatus::kReservedBits;
    }
    const std::uint16_t payload_len = read_u16(data + 14);
    if (payload_len == 0 || payload_len > kMaxChunkPayload ||
        length != kHeaderSize + payload_len + kCrcSize) {
        return DecodeStatus::kLengthMismatch;
    }
    const std::uint16_t received_crc = read_u16(data + kHeaderSize + payload_len);
    if (crc16_ccitt_false(data, kHeaderSize + payload_len) != received_crc) {
        return DecodeStatus::kCrcMismatch;
    }
    if (!known_format(data[7])) {
        return DecodeStatus::kBadFormat;
    }

    ChunkHeader header;
    header.type = ChunkType::kFrameChunk;
    header.flags = flags;
    header.format = static_cast<FrameFormat>(data[7]);
    header.frame_id = read_u16(data + 8);
    header.chunk_index = read_u16(data + 10);
    header.chunk_count = read_u16(data + 12);
    header.payload_len = payload_len;
    header.chunk_offset = read_u32(data + 16);
    header.frame_size = read_u32(data + 20);
    header.frame_crc32 = read_u32(data + 24);
    header.capture_timestamp_ms = read_u32(data + 28);
    header.width = read_u16(data + 32);
    header.height = read_u16(data + 34);
    header.packet_seq = read_u32(data + 36);

    // Geometry: chunk_count >= 1, index < count, offset inside the frame, the
    // payload stays inside the frame, first/last flags agree with the index.
    if (header.chunk_count == 0 || header.chunk_index >= header.chunk_count || header.frame_size == 0 ||
        header.frame_size > kMaxFrameBytes || header.chunk_offset > header.frame_size ||
        payload_len > header.frame_size - header.chunk_offset || header.chunk_count > header.frame_size) {
        return DecodeStatus::kBadGeometry;
    }
    const bool first = header.chunk_index == 0;
    const bool last = header.chunk_index + 1 == header.chunk_count;
    if (((flags & kFlagFirstChunk) != 0) != first || ((flags & kFlagLastChunk) != 0) != last) {
        return DecodeStatus::kBadGeometry;
    }
    if (first && header.chunk_offset != 0) {
        return DecodeStatus::kBadGeometry;
    }
    if (last && header.chunk_offset + payload_len != header.frame_size) {
        return DecodeStatus::kBadGeometry;
    }
    if (!first && header.chunk_offset == 0) {
        return DecodeStatus::kBadGeometry;
    }

    out->header = header;
    out->payload = data + kHeaderSize;
    out->payload_length = payload_len;
    return DecodeStatus::kOk;
}

std::size_t encode_chunk(const ChunkHeader& header,
                         const std::uint8_t* payload,
                         std::size_t payload_length,
                         std::uint8_t* out,
                         std::size_t out_capacity) {
    if (out == nullptr || payload == nullptr || payload_length == 0 || payload_length > kMaxChunkPayload) {
        return 0;
    }
    const std::size_t total = kHeaderSize + payload_length + kCrcSize;
    if (out_capacity < total) {
        return 0;
    }
    if (header.chunk_count == 0 || header.chunk_index >= header.chunk_count || header.frame_size == 0 ||
        header.frame_size > kMaxFrameBytes || header.chunk_offset > header.frame_size ||
        payload_length > header.frame_size - header.chunk_offset || !known_format(static_cast<std::uint8_t>(header.format))) {
        return 0;
    }
    for (std::size_t i = 0; i < kMagic.size(); ++i) {
        out[i] = kMagic[i];
    }
    out[4] = kProtocolVersion;
    out[5] = static_cast<std::uint8_t>(ChunkType::kFrameChunk);
    std::uint8_t flags = 0;
    if (header.chunk_index == 0) {
        flags |= kFlagFirstChunk;
    }
    if (header.chunk_index + 1 == header.chunk_count) {
        flags |= kFlagLastChunk;
    }
    out[6] = flags;
    out[7] = static_cast<std::uint8_t>(header.format);
    write_u16(out + 8, header.frame_id);
    write_u16(out + 10, header.chunk_index);
    write_u16(out + 12, header.chunk_count);
    write_u16(out + 14, static_cast<std::uint16_t>(payload_length));
    write_u32(out + 16, header.chunk_offset);
    write_u32(out + 20, header.frame_size);
    write_u32(out + 24, header.frame_crc32);
    write_u32(out + 28, header.capture_timestamp_ms);
    write_u16(out + 32, header.width);
    write_u16(out + 34, header.height);
    write_u32(out + 36, header.packet_seq);
    for (std::size_t i = 0; i < payload_length; ++i) {
        out[kHeaderSize + i] = payload[i];
    }
    write_u16(out + kHeaderSize + payload_length, crc16_ccitt_false(out, kHeaderSize + payload_length));
    return total;
}

CameraBridgePacketizer::CameraBridgePacketizer() : CameraBridgePacketizer(Config{}) {}

CameraBridgePacketizer::CameraBridgePacketizer(Config config) : config_(config) {
    if (config_.max_frame_bytes == 0 || config_.max_frame_bytes > kMaxFrameBytes) {
        config_.max_frame_bytes = kMaxFrameBytes;
    }
}

std::uint16_t CameraBridgePacketizer::chunk_count_for(std::size_t frame_size) const {
    if (frame_size == 0 || frame_size > config_.max_frame_bytes ||
        config_.chunk_payload_bytes < kMinChunkPayload || config_.chunk_payload_bytes > kMaxChunkPayload) {
        return 0;
    }
    const std::size_t count = (frame_size + config_.chunk_payload_bytes - 1) / config_.chunk_payload_bytes;
    if (count > 0xFFFFu) {
        return 0;
    }
    return static_cast<std::uint16_t>(count);
}

PacketizeResult CameraBridgePacketizer::packetize(const FrameDescriptor& frame,
                                                 std::uint32_t& next_packet_seq,
                                                 DatagramSink& sink) {
    PacketizeResult result;
    auto reject = [&](PacketizeStatus status) {
        result.status = status;
        ++metrics_.frames_rejected;
        if (status == PacketizeStatus::kCrcMismatch) {
            ++metrics_.crc_mismatches;
        }
        return result;
    };

    if (config_.chunk_payload_bytes < kMinChunkPayload || config_.chunk_payload_bytes > kMaxChunkPayload) {
        return reject(PacketizeStatus::kBadChunkSize);
    }
    if (frame.data == nullptr || frame.size == 0) {
        return reject(PacketizeStatus::kEmptyFrame);
    }
    if (frame.size > config_.max_frame_bytes) {
        return reject(PacketizeStatus::kTooLarge);
    }
    if (frame.format != FrameFormat::kJpeg) {
        return reject(PacketizeStatus::kBadFormat);
    }
    const std::uint32_t crc = crc32_ieee(frame.data, frame.size);
    result.frame_crc32 = crc;
    if (frame.has_expected_crc32 && frame.expected_crc32 != crc) {
        return reject(PacketizeStatus::kCrcMismatch);
    }

    const std::uint16_t count = chunk_count_for(frame.size);
    result.chunks_total = count;
    for (std::uint16_t index = 0; index < count; ++index) {
        const std::size_t offset = static_cast<std::size_t>(index) * config_.chunk_payload_bytes;
        std::size_t length = frame.size - offset;
        if (length > config_.chunk_payload_bytes) {
            length = config_.chunk_payload_bytes;
        }
        ChunkHeader header;
        header.format = frame.format;
        header.frame_id = frame.frame_id;
        header.chunk_index = index;
        header.chunk_count = count;
        header.packet_seq = next_packet_seq;
        header.chunk_offset = static_cast<std::uint32_t>(offset);
        header.frame_size = static_cast<std::uint32_t>(frame.size);
        header.frame_crc32 = crc;
        header.capture_timestamp_ms = frame.capture_timestamp_ms;
        header.width = frame.width;
        header.height = frame.height;
        const std::size_t encoded =
            encode_chunk(header, frame.data + offset, length, buffer_.data(), buffer_.size());
        next_packet_seq = next_packet_seq + 1;
        if (encoded == 0 || !sink.send(buffer_.data(), encoded)) {
            ++metrics_.send_failures;
            result.status = PacketizeStatus::kSendFailed;
            return result;
        }
        ++result.chunks_sent;
        ++metrics_.datagrams_sent;
        metrics_.bytes_sent += static_cast<std::uint32_t>(encoded);
    }
    ++metrics_.frames_packetized;
    result.status = PacketizeStatus::kOk;
    return result;
}

}  // namespace aida::body::camera_bridge
