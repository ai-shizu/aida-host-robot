#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

namespace aida::audio {

constexpr std::uint32_t kSampleRateHz = 16000;
constexpr std::uint32_t kChunkDurationMs = 250;
constexpr std::size_t kBytesPerSample = 2;
constexpr std::size_t kChannelCount = 1;
constexpr std::size_t kMaxWireChunkBytes = 16384;
constexpr std::size_t kChunkStorageBytes = 8000;

struct AudioChunkConfig {
    std::uint32_t sample_rate_hz = kSampleRateHz;
    std::uint32_t chunk_duration_ms = kChunkDurationMs;

    std::size_t chunk_bytes() const;
    bool valid() const;
};

struct AudioChunk {
    std::uint32_t sequence = 0;
    std::uint32_t first_sample_timestamp_ms = 0;
    std::size_t length_bytes = 0;
    bool final = false;
    std::array<std::uint8_t, kChunkStorageBytes> data{};
};

struct AudioChunkingStats {
    std::uint64_t input_bytes = 0;
    std::uint64_t invalid_input_bytes = 0;
    std::uint64_t dropped_bytes = 0;
    std::uint32_t chunks_produced = 0;
    std::uint32_t chunks_dropped = 0;
};

struct AudioAppendResult {
    bool accepted = false;
    bool chunk_ready = false;
    std::size_t dropped_bytes = 0;
};

class PcmChunker {
public:
    explicit PcmChunker(AudioChunkConfig config = {});

    bool valid() const;
    void reset();

    AudioAppendResult append(const std::uint8_t* data,
                             std::size_t length,
                             std::uint32_t first_sample_timestamp_ms,
                             AudioChunk* completed);
    bool finish(AudioChunk* out);
    void note_output_drop(std::size_t bytes);

    const AudioChunkConfig& config() const;
    const AudioChunkingStats& stats() const;
    std::uint32_t next_sequence() const;
    std::size_t pending_bytes() const;

private:
    std::uint32_t timestamp_at_offset(std::uint32_t first_sample_timestamp_ms, std::size_t byte_offset) const;

    AudioChunkConfig config_;
    std::size_t chunk_bytes_ = 0;
    std::array<std::uint8_t, kChunkStorageBytes> pending_{};
    std::size_t pending_size_ = 0;
    std::uint32_t pending_timestamp_ms_ = 0;
    std::uint32_t next_sequence_ = 0;
    AudioChunkingStats stats_;
};

}  // namespace aida::audio
