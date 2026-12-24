#include "aida/head_audio_protocol.h"

#include <cstring>

#include "aida/crc.h"

namespace aida::head_audio {
namespace {

void write_u16_le(std::uint8_t* out, std::uint16_t value) {
    out[0] = static_cast<std::uint8_t>(value & 0xFFu);
    out[1] = static_cast<std::uint8_t>((value >> 8) & 0xFFu);
}

void write_u32_le(std::uint8_t* out, std::uint32_t value) {
    out[0] = static_cast<std::uint8_t>(value & 0xFFu);
    out[1] = static_cast<std::uint8_t>((value >> 8) & 0xFFu);
    out[2] = static_cast<std::uint8_t>((value >> 16) & 0xFFu);
    out[3] = static_cast<std::uint8_t>((value >> 24) & 0xFFu);
}

std::uint16_t read_u16_le(const std::uint8_t* in) {
    return static_cast<std::uint16_t>(static_cast<std::uint16_t>(in[0]) |
                                     static_cast<std::uint16_t>(static_cast<std::uint16_t>(in[1]) << 8));
}

std::uint32_t read_u32_le(const std::uint8_t* in) {
    return static_cast<std::uint32_t>(in[0]) | (static_cast<std::uint32_t>(in[1]) << 8) |
           (static_cast<std::uint32_t>(in[2]) << 16) | (static_cast<std::uint32_t>(in[3]) << 24);
}

char lower(char c) {
    return (c >= 'A' && c <= 'Z') ? static_cast<char>(c - 'A' + 'a') : c;
}

bool is_space(char c) {
    return c == ' ' || c == '\t' || c == '\r' || c == '\n';
}

// Compares the next whitespace-delimited word at *pos (case-insensitive) and advances *pos.
bool take_word(const char* line, std::size_t* pos, const char* word) {
    std::size_t i = *pos;
    while (line[i] != '\0' && is_space(line[i])) {
        ++i;
    }
    std::size_t j = 0;
    while (word[j] != '\0' && line[i] != '\0' && lower(line[i]) == word[j]) {
        ++i;
        ++j;
    }
    if (word[j] != '\0') {
        return false;
    }
    if (line[i] != '\0' && !is_space(line[i])) {
        return false;
    }
    *pos = i;
    return true;
}

bool at_end(const char* line, std::size_t pos) {
    while (line[pos] != '\0') {
        if (!is_space(line[pos])) {
            return false;
        }
        ++pos;
    }
    return true;
}

}  // namespace

const char* encode_status_name(EncodeStatus status) {
    switch (status) {
        case EncodeStatus::kOk:
            return "ok";
        case EncodeStatus::kNullOutput:
            return "null_output";
        case EncodeStatus::kNullSamples:
            return "null_samples";
        case EncodeStatus::kInvalidSampleCount:
            return "invalid_sample_count";
        case EncodeStatus::kBufferTooSmall:
            return "buffer_too_small";
    }
    return "unknown";
}

std::size_t encoded_frame_size(std::size_t sample_count) {
    if (sample_count > kMaxSamplesPerFrame) {
        return 0;
    }
    return kFrameOverhead + sample_count * kBytesPerSample;
}

EncodeStatus encode_frame(std::uint32_t sequence,
                          std::uint32_t timestamp_ms,
                          std::uint8_t flags,
                          const std::int16_t* samples,
                          std::size_t sample_count,
                          std::uint8_t* out,
                          std::size_t out_capacity,
                          std::size_t* out_length) {
    if (out_length != nullptr) {
        *out_length = 0;
    }
    if (out == nullptr) {
        return EncodeStatus::kNullOutput;
    }
    if (sample_count > kMaxSamplesPerFrame) {
        return EncodeStatus::kInvalidSampleCount;
    }
    if (samples == nullptr && sample_count > 0) {
        return EncodeStatus::kNullSamples;
    }
    const std::size_t payload_bytes = sample_count * kBytesPerSample;
    const std::size_t frame_bytes = kFrameOverhead + payload_bytes;
    if (out_capacity < frame_bytes) {
        return EncodeStatus::kBufferTooSmall;
    }

    std::memcpy(out, kMagic, sizeof(kMagic));
    out[4] = kVersion;
    out[5] = static_cast<std::uint8_t>(flags & kFlagEndOfStream);
    write_u32_le(out + 6, sequence);
    write_u32_le(out + 10, timestamp_ms);
    write_u32_le(out + 14, kSampleRateHz);
    out[18] = kChannels;
    out[19] = kBitsPerSample;
    write_u16_le(out + 20, static_cast<std::uint16_t>(payload_bytes));
    write_u16_le(out + 22, 0);
    for (std::size_t i = 0; i < sample_count; ++i) {
        write_u16_le(out + kHeaderSize + i * kBytesPerSample, static_cast<std::uint16_t>(samples[i]));
    }
    const std::uint32_t crc = crc32_ieee(out, kHeaderSize + payload_bytes);
    write_u32_le(out + kHeaderSize + payload_bytes, crc);
    if (out_length != nullptr) {
        *out_length = frame_bytes;
    }
    return EncodeStatus::kOk;
}

bool decode_frame(const std::uint8_t* data, std::size_t length, DecodedFrame* out) {
    if (data == nullptr || out == nullptr || length < kFrameOverhead) {
        return false;
    }
    if (std::memcmp(data, kMagic, sizeof(kMagic)) != 0 || data[4] != kVersion) {
        return false;
    }
    const std::uint16_t payload_length = read_u16_le(data + 20);
    if (length != kFrameOverhead + payload_length) {
        return false;
    }
    const std::uint32_t stored_crc = read_u32_le(data + kHeaderSize + payload_length);
    if (crc32_ieee(data, kHeaderSize + payload_length) != stored_crc) {
        return false;
    }
    out->version = data[4];
    out->flags = data[5];
    out->sequence = read_u32_le(data + 6);
    out->timestamp_ms = read_u32_le(data + 10);
    out->sample_rate = read_u32_le(data + 14);
    out->channels = data[18];
    out->bits_per_sample = data[19];
    out->payload_length = payload_length;
    out->payload = data + kHeaderSize;
    return true;
}

const char* stop_reason_name(StopReason reason) {
    switch (reason) {
        case StopReason::kNone:
            return "none";
        case StopReason::kExplicitStop:
            return "explicit_stop";
        case StopReason::kSafetyTimeout:
            return "safety_timeout";
        case StopReason::kCaptureError:
            return "capture_error";
    }
    return "unknown";
}

StreamController::StreamController(const StreamConfig& config) : config_(config) {
    if (config_.frame_samples == 0) {
        config_.frame_samples = 1;
    }
    if (config_.frame_samples > kMaxSamplesPerDatagram) {
        config_.frame_samples = kMaxSamplesPerDatagram;
    }
}

bool StreamController::start(std::uint32_t now_ms) {
    if (streaming_) {
        return false;
    }
    streaming_ = true;
    end_of_stream_pending_ = false;
    sequence_ = 0;
    started_ms_ = now_ms;
    last_stop_reason_ = StopReason::kNone;
    ++sessions_started_;
    return true;
}

bool StreamController::finish(StopReason reason) {
    if (!streaming_) {
        return false;
    }
    streaming_ = false;
    end_of_stream_pending_ = true;
    last_stop_reason_ = reason;
    return true;
}

bool StreamController::stop(std::uint32_t) {
    return finish(StopReason::kExplicitStop);
}

bool StreamController::fail(std::uint32_t) {
    return finish(StopReason::kCaptureError);
}

bool StreamController::poll(std::uint32_t now_ms) {
    if (!streaming_ || config_.max_stream_ms == 0) {
        return false;
    }
    if (static_cast<std::uint32_t>(now_ms - started_ms_) >= config_.max_stream_ms) {
        return finish(StopReason::kSafetyTimeout);
    }
    return false;
}

std::uint32_t StreamController::take_sequence() {
    const std::uint32_t current = sequence_;
    sequence_ = sequence_ + 1u;  // uint32 wrap is well defined
    return current;
}

std::uint32_t StreamController::elapsed_ms(std::uint32_t now_ms) const {
    return streaming_ ? static_cast<std::uint32_t>(now_ms - started_ms_) : 0u;
}

bool StreamController::take_end_of_stream() {
    if (!end_of_stream_pending_) {
        return false;
    }
    end_of_stream_pending_ = false;
    return true;
}

FrameAssembler::FrameAssembler(std::size_t frame_samples) : frame_samples_(frame_samples) {
    if (frame_samples_ == 0) {
        frame_samples_ = 1;
    }
    if (frame_samples_ > kMaxSamplesPerDatagram) {
        frame_samples_ = kMaxSamplesPerDatagram;
    }
}

std::size_t FrameAssembler::push(const std::int16_t* samples, std::size_t count) {
    if (samples == nullptr || count == 0 || complete()) {
        return 0;
    }
    const std::size_t room = frame_samples_ - count_;
    const std::size_t take = count < room ? count : room;
    std::memcpy(buffer_ + count_, samples, take * sizeof(std::int16_t));
    count_ += take;
    return take;
}

AudioCommand parse_audio_command(const char* line) {
    if (line == nullptr) {
        return AudioCommand::kNone;
    }
    std::size_t pos = 0;
    while (line[pos] != '\0' && is_space(line[pos])) {
        ++pos;
    }
    if (line[pos] == '\0') {
        return AudioCommand::kNone;
    }
    if (!take_word(line, &pos, "audio")) {
        return AudioCommand::kUnknown;
    }
    AudioCommand command = AudioCommand::kUnknown;
    if (take_word(line, &pos, "start")) {
        command = AudioCommand::kStart;
    } else if (take_word(line, &pos, "stop")) {
        command = AudioCommand::kStop;
    } else if (take_word(line, &pos, "status")) {
        command = AudioCommand::kStatus;
    } else {
        return AudioCommand::kUnknown;
    }
    return at_end(line, pos) ? command : AudioCommand::kUnknown;
}

}  // namespace aida::head_audio
