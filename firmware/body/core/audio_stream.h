#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

namespace aida::body::audio {

inline constexpr std::uint32_t kSampleRateHz = 16000;
inline constexpr std::uint8_t kChannels = 1;
inline constexpr std::uint32_t kChunkFrames = 1024;
inline constexpr std::uint32_t kMaxFrames = 320000;
inline constexpr std::size_t kMaxAudioIdLength = 64;
inline constexpr float kMaxGain = 1.0f;

enum class AudioSampleFormat {
    kS16Le,
};

enum class AudioStreamError {
    kNone,
    kInvalidAudioId,
    kInvalidSampleRate,
    kInvalidChannels,
    kInvalidSampleFormat,
    kInvalidFrameCount,
    kInvalidChunkCount,
    kInvalidChunkFrames,
    kInvalidGain,
    kStorageTooSmall,
    kUnexpectedChunk,
    kChunkSizeMismatch,
    kUnexpectedEnd,
    kEndAudioIdMismatch,
    kIncompleteStream,
    kEndCountMismatch,
    kCrcMismatch,
};

enum class AudioStreamState {
    kIdle,
    kReceiving,
    kReady,
    kPlaying,
};

struct AudioStreamId {
    std::array<char, kMaxAudioIdLength + 1> bytes{};
    std::uint8_t length = 0;
};

struct AudioStreamMetadata {
    AudioStreamId audio_id;
    std::uint32_t sample_rate_hz = kSampleRateHz;
    std::uint8_t channels = kChannels;
    AudioSampleFormat sample_format = AudioSampleFormat::kS16Le;
    std::uint32_t frame_count = 0;
    std::uint32_t chunk_count = 0;
    std::uint32_t chunk_frames = kChunkFrames;
    float gain = 1.0f;
    std::uint32_t crc32 = 0;
};

struct AudioStreamEnd {
    AudioStreamId audio_id;
    std::uint32_t frame_count = 0;
    std::uint32_t chunk_count = 0;
    std::uint32_t crc32 = 0;
};

struct AudioPlaybackCompletion {
    AudioStreamId audio_id;
    std::uint32_t frames_played = 0;
    std::uint32_t underrun_count = 0;
};

bool makeAudioStreamId(const char* text, AudioStreamId& out);
bool audioStreamIdEquals(const AudioStreamId& left, const AudioStreamId& right);
const char* audioStreamErrorDetail(AudioStreamError error);
std::uint32_t crc32Ieee(const std::uint8_t* bytes, std::size_t length);
bool parseCrc32Hex(const char* text, std::uint32_t& out);

class AudioStreamStore {
  public:
    AudioStreamStore(std::int16_t* storage, std::size_t capacity_frames);

    bool begin(const AudioStreamMetadata& metadata, AudioStreamError* error = nullptr);
    bool writeChunk(const std::uint8_t* bytes, std::size_t length, AudioStreamError* error = nullptr);
    bool finish(
        const AudioStreamId& audio_id,
        std::uint32_t frame_count,
        std::uint32_t chunk_count,
        std::uint32_t crc32,
        AudioStreamError* error = nullptr
    );
    void abort();

    bool startPlayback();
    std::size_t peekStereo(std::int16_t* stereo_frames, std::size_t max_frames);
    void consume(std::size_t frames);
    bool takeCompletion(AudioPlaybackCompletion* completion);

    AudioStreamState state() const { return state_; }
    AudioStreamError lastError() const { return last_error_; }
    AudioStreamMetadata metadata() const { return metadata_; }
    std::size_t playbackPositionFrames() const { return playback_frame_; }
    std::size_t writtenFrames() const { return write_frame_; }
    std::uint32_t underrunCount() const { return underrun_count_; }

  private:
    bool fail(AudioStreamError error, AudioStreamError* out);
    void clearStream();

    std::int16_t* storage_ = nullptr;
    std::size_t capacity_frames_ = 0;
    AudioStreamMetadata metadata_{};
    AudioStreamState state_ = AudioStreamState::kIdle;
    AudioStreamError last_error_ = AudioStreamError::kNone;
    std::uint32_t write_frame_ = 0;
    std::uint32_t chunks_written_ = 0;
    std::uint32_t crc_state_ = 0xffffffffU;
    std::uint32_t playback_frame_ = 0;
    std::uint32_t underrun_count_ = 0;
    bool completion_pending_ = false;
    AudioPlaybackCompletion completion_{};
};

}  // namespace aida::body::audio
