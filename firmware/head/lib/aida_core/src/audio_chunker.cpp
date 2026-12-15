#include "aida/audio_chunker.h"

#include <algorithm>
#include <cstring>

namespace aida::audio {

std::size_t AudioChunkConfig::chunk_bytes() const {
    if (sample_rate_hz == 0 || chunk_duration_ms == 0) {
        return 0;
    }
    const std::uint64_t sample_ticks = static_cast<std::uint64_t>(sample_rate_hz) * chunk_duration_ms;
    if (sample_ticks % 1000 != 0) {
        return 0;
    }
    const std::uint64_t bytes = (sample_ticks / 1000) * kBytesPerSample * kChannelCount;
    if (bytes == 0 || bytes > kChunkStorageBytes) {
        return 0;
    }
    return static_cast<std::size_t>(bytes);
}

bool AudioChunkConfig::valid() const {
    const std::size_t bytes = chunk_bytes();
    return bytes != 0 && bytes % kBytesPerSample == 0 && bytes <= kMaxWireChunkBytes;
}

PcmChunker::PcmChunker(AudioChunkConfig config) : config_(config), chunk_bytes_(config.chunk_bytes()) {}

bool PcmChunker::valid() const {
    return config_.valid() && chunk_bytes_ != 0;
}

void PcmChunker::reset() {
    pending_size_ = 0;
    pending_timestamp_ms_ = 0;
    next_sequence_ = 0;
    stats_ = AudioChunkingStats{};
}

std::uint32_t PcmChunker::timestamp_at_offset(std::uint32_t first_sample_timestamp_ms,
                                               std::size_t byte_offset) const {
    const std::uint64_t samples = byte_offset / kBytesPerSample;
    const std::uint64_t elapsed_ms = (samples * 1000) / config_.sample_rate_hz;
    return first_sample_timestamp_ms + static_cast<std::uint32_t>(elapsed_ms);
}

AudioAppendResult PcmChunker::append(const std::uint8_t* data,
                                     std::size_t length,
                                     std::uint32_t first_sample_timestamp_ms,
                                     AudioChunk* completed) {
    AudioAppendResult result;
    if (!valid() || completed == nullptr || (data == nullptr && length != 0) ||
        length % kBytesPerSample != 0 || length > chunk_bytes_) {
        result.dropped_bytes = length;
        stats_.invalid_input_bytes += length;
        stats_.dropped_bytes += length;
        return result;
    }

    result.accepted = true;
    stats_.input_bytes += length;
    std::size_t offset = 0;
    while (offset < length) {
        if (pending_size_ == 0) {
            pending_timestamp_ms_ = timestamp_at_offset(first_sample_timestamp_ms, offset);
        }
        const std::size_t copy_bytes = std::min(chunk_bytes_ - pending_size_, length - offset);
        std::memcpy(pending_.data() + pending_size_, data + offset, copy_bytes);
        pending_size_ += copy_bytes;
        offset += copy_bytes;

        if (pending_size_ != chunk_bytes_) {
            continue;
        }
        completed->sequence = next_sequence_++;
        completed->first_sample_timestamp_ms = pending_timestamp_ms_;
        completed->length_bytes = chunk_bytes_;
        completed->final = false;
        std::memcpy(completed->data.data(), pending_.data(), chunk_bytes_);
        ++stats_.chunks_produced;
        result.chunk_ready = true;
        pending_size_ = 0;
    }
    return result;
}

bool PcmChunker::finish(AudioChunk* out) {
    if (!valid() || out == nullptr || pending_size_ == 0) {
        return false;
    }
    out->sequence = next_sequence_++;
    out->first_sample_timestamp_ms = pending_timestamp_ms_;
    out->length_bytes = pending_size_;
    out->final = true;
    std::memcpy(out->data.data(), pending_.data(), pending_size_);
    pending_size_ = 0;
    ++stats_.chunks_produced;
    return true;
}

void PcmChunker::note_output_drop(std::size_t bytes) {
    if (bytes == 0) {
        return;
    }
    ++stats_.chunks_dropped;
    stats_.dropped_bytes += bytes;
}

const AudioChunkConfig& PcmChunker::config() const {
    return config_;
}

const AudioChunkingStats& PcmChunker::stats() const {
    return stats_;
}

std::uint32_t PcmChunker::next_sequence() const {
    return next_sequence_;
}

std::size_t PcmChunker::pending_bytes() const {
    return pending_size_;
}

}  // namespace aida::audio
