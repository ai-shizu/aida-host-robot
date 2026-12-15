#include "audio_stream.h"

#include <algorithm>
#include <cmath>
#include <cstring>

namespace aida::body::audio {
namespace {

std::uint32_t crc32Update(std::uint32_t crc, const std::uint8_t* bytes, std::size_t length) {
    for (std::size_t index = 0; index < length; ++index) {
        crc ^= bytes[index];
        for (int bit = 0; bit < 8; ++bit) {
            crc = (crc >> 1U) ^ (0xedb88320U & (0U - (crc & 1U)));
        }
    }
    return crc;
}

std::int16_t renderSample(std::int16_t sample, float gain) {
    const float scaled = static_cast<float>(sample) * gain;
    const long rounded = std::lround(scaled);
    if (rounded > 32767L) {
        return 32767;
    }
    if (rounded < -32768L) {
        return -32768;
    }
    return static_cast<std::int16_t>(rounded);
}

bool validAudioIdChar(char value) {
    return (value >= 'a' && value <= 'z') ||
        (value >= 'A' && value <= 'Z') ||
        (value >= '0' && value <= '9') ||
        value == '-' || value == '_';
}

bool validAudioId(const AudioStreamId& audio_id) {
    if (audio_id.length == 0 || audio_id.length > kMaxAudioIdLength) {
        return false;
    }
    for (std::size_t index = 0; index < audio_id.length; ++index) {
        if (!validAudioIdChar(audio_id.bytes[index])) {
            return false;
        }
    }
    return true;
}

}  // namespace

bool makeAudioStreamId(const char* text, AudioStreamId& out) {
    out = {};
    if (text == nullptr) {
        return false;
    }
    const std::size_t length = std::strlen(text);
    if (length == 0 || length > kMaxAudioIdLength) {
        return false;
    }
    for (std::size_t index = 0; index < length; ++index) {
        if (!validAudioIdChar(text[index])) {
            return false;
        }
    }
    std::memcpy(out.bytes.data(), text, length);
    out.bytes[length] = '\0';
    out.length = static_cast<std::uint8_t>(length);
    return true;
}

bool audioStreamIdEquals(const AudioStreamId& left, const AudioStreamId& right) {
    return left.length == right.length &&
        std::memcmp(left.bytes.data(), right.bytes.data(), left.length) == 0;
}

const char* audioStreamErrorDetail(AudioStreamError error) {
    switch (error) {
        case AudioStreamError::kNone: return "none";
        case AudioStreamError::kInvalidAudioId: return "invalid audio_id";
        case AudioStreamError::kInvalidSampleRate: return "sample_rate_hz must be 16000";
        case AudioStreamError::kInvalidChannels: return "channels must be 1";
        case AudioStreamError::kInvalidSampleFormat: return "sample_format must be pcm_s16le";
        case AudioStreamError::kInvalidFrameCount: return "frame_count outside 1..320000";
        case AudioStreamError::kInvalidChunkCount: return "chunk_count does not match frame_count";
        case AudioStreamError::kInvalidChunkFrames: return "chunk_frames must be 1024";
        case AudioStreamError::kInvalidGain: return "gain outside 0..1";
        case AudioStreamError::kStorageTooSmall: return "speech storage too small";
        case AudioStreamError::kUnexpectedChunk: return "binary chunk without active audio.start";
        case AudioStreamError::kChunkSizeMismatch: return "binary chunk size mismatch";
        case AudioStreamError::kUnexpectedEnd: return "audio.end without active audio.start";
        case AudioStreamError::kEndAudioIdMismatch: return "audio.end audio_id differs from audio.start";
        case AudioStreamError::kIncompleteStream: return "audio.end before all chunks";
        case AudioStreamError::kEndCountMismatch: return "audio.end counts differ from audio.start";
        case AudioStreamError::kCrcMismatch: return "crc32 mismatch";
    }
    return "unknown audio error";
}

std::uint32_t crc32Ieee(const std::uint8_t* bytes, std::size_t length) {
    return crc32Update(0xffffffffU, bytes, length) ^ 0xffffffffU;
}

bool parseCrc32Hex(const char* text, std::uint32_t& out) {
    out = 0;
    if (text == nullptr || std::strlen(text) != 8U) {
        return false;
    }
    for (std::size_t index = 0; index < 8U; ++index) {
        const char value = text[index];
        std::uint32_t digit = 0;
        if (value >= '0' && value <= '9') {
            digit = static_cast<std::uint32_t>(value - '0');
        } else if (value >= 'a' && value <= 'f') {
            digit = static_cast<std::uint32_t>(value - 'a') + 10U;
        } else {
            out = 0;
            return false;
        }
        out = (out << 4U) | digit;
    }
    return true;
}

AudioStreamStore::AudioStreamStore(std::int16_t* storage, std::size_t capacity_frames)
    : storage_(storage), capacity_frames_(storage == nullptr ? 0 : capacity_frames) {}

bool AudioStreamStore::begin(const AudioStreamMetadata& metadata, AudioStreamError* error) {
    AudioStreamError validation = AudioStreamError::kNone;
    if (!validAudioId(metadata.audio_id)) {
        validation = AudioStreamError::kInvalidAudioId;
    } else if (metadata.sample_rate_hz != kSampleRateHz) {
        validation = AudioStreamError::kInvalidSampleRate;
    } else if (metadata.channels != kChannels) {
        validation = AudioStreamError::kInvalidChannels;
    } else if (metadata.sample_format != AudioSampleFormat::kS16Le) {
        validation = AudioStreamError::kInvalidSampleFormat;
    } else if (metadata.frame_count == 0 || metadata.frame_count > kMaxFrames) {
        validation = AudioStreamError::kInvalidFrameCount;
    } else if (metadata.chunk_frames != kChunkFrames) {
        validation = AudioStreamError::kInvalidChunkFrames;
    } else if (!std::isfinite(metadata.gain) || metadata.gain < 0.0f || metadata.gain > kMaxGain) {
        validation = AudioStreamError::kInvalidGain;
    } else {
        const std::uint32_t expected_chunks = (metadata.frame_count + metadata.chunk_frames - 1U) / metadata.chunk_frames;
        if (metadata.chunk_count != expected_chunks) {
            validation = AudioStreamError::kInvalidChunkCount;
        } else if (metadata.frame_count > capacity_frames_) {
            validation = AudioStreamError::kStorageTooSmall;
        }
    }

    if (validation != AudioStreamError::kNone) {
        last_error_ = validation;
        if (error != nullptr) {
            *error = validation;
        }
        return false;
    }

    metadata_ = metadata;
    write_frame_ = 0;
    chunks_written_ = 0;
    crc_state_ = 0xffffffffU;
    playback_frame_ = 0;
    underrun_count_ = 0;
    completion_pending_ = false;
    completion_ = {};
    last_error_ = AudioStreamError::kNone;
    state_ = AudioStreamState::kReceiving;
    if (error != nullptr) {
        *error = AudioStreamError::kNone;
    }
    return true;
}

bool AudioStreamStore::writeChunk(const std::uint8_t* bytes, std::size_t length, AudioStreamError* error) {
    if (state_ != AudioStreamState::kReceiving || chunks_written_ >= metadata_.chunk_count) {
        return fail(AudioStreamError::kUnexpectedChunk, error);
    }

    const bool final_chunk = chunks_written_ + 1U == metadata_.chunk_count;
    const std::uint32_t expected_frames = final_chunk
        ? metadata_.frame_count - write_frame_
        : metadata_.chunk_frames;
    if (bytes == nullptr || length == 0 || (length % 2U) != 0 || length != static_cast<std::size_t>(expected_frames) * 2U) {
        return fail(AudioStreamError::kChunkSizeMismatch, error);
    }

    crc_state_ = crc32Update(crc_state_, bytes, length);
    const std::size_t frame_count = length / 2U;
    for (std::size_t index = 0; index < frame_count; ++index) {
        const std::uint16_t low = bytes[index * 2U];
        const std::uint16_t high = bytes[index * 2U + 1U];
        const std::uint16_t raw = static_cast<std::uint16_t>(low | (high << 8U));
        const std::int32_t signed_value = raw >= 0x8000U
            ? static_cast<std::int32_t>(raw) - 0x10000
            : static_cast<std::int32_t>(raw);
        storage_[write_frame_ + index] = static_cast<std::int16_t>(signed_value);
    }
    write_frame_ += static_cast<std::uint32_t>(frame_count);
    ++chunks_written_;
    if (error != nullptr) {
        *error = AudioStreamError::kNone;
    }
    return true;
}

bool AudioStreamStore::finish(
    const AudioStreamId& audio_id,
    std::uint32_t frame_count,
    std::uint32_t chunk_count,
    std::uint32_t crc32,
    AudioStreamError* error
) {
    if (state_ != AudioStreamState::kReceiving) {
        return fail(AudioStreamError::kUnexpectedEnd, error);
    }
    if (!audioStreamIdEquals(audio_id, metadata_.audio_id)) {
        return fail(AudioStreamError::kEndAudioIdMismatch, error);
    }
    if (write_frame_ != metadata_.frame_count || chunks_written_ != metadata_.chunk_count) {
        return fail(AudioStreamError::kIncompleteStream, error);
    }
    if (frame_count != metadata_.frame_count || chunk_count != metadata_.chunk_count) {
        return fail(AudioStreamError::kEndCountMismatch, error);
    }
    const std::uint32_t actual_crc = crc_state_ ^ 0xffffffffU;
    if (crc32 != metadata_.crc32 || actual_crc != metadata_.crc32) {
        return fail(AudioStreamError::kCrcMismatch, error);
    }

    playback_frame_ = 0;
    underrun_count_ = 0;
    completion_pending_ = false;
    completion_ = {};
    last_error_ = AudioStreamError::kNone;
    state_ = AudioStreamState::kReady;
    if (error != nullptr) {
        *error = AudioStreamError::kNone;
    }
    return true;
}

void AudioStreamStore::abort() {
    if (state_ == AudioStreamState::kReceiving) {
        clearStream();
    }
}

bool AudioStreamStore::startPlayback() {
    if (state_ != AudioStreamState::kReady) {
        return false;
    }
    state_ = AudioStreamState::kPlaying;
    return true;
}

std::size_t AudioStreamStore::peekStereo(std::int16_t* stereo_frames, std::size_t max_frames) {
    if (state_ != AudioStreamState::kPlaying || stereo_frames == nullptr || max_frames == 0) {
        return 0;
    }
    if (playback_frame_ >= metadata_.frame_count) {
        ++underrun_count_;
        return 0;
    }

    const std::size_t available = metadata_.frame_count - playback_frame_;
    const std::size_t frames = std::min(max_frames, available);
    for (std::size_t index = 0; index < frames; ++index) {
        const std::int16_t sample = renderSample(storage_[playback_frame_ + index], metadata_.gain);
        stereo_frames[index * 2U] = sample;
        stereo_frames[index * 2U + 1U] = sample;
    }
    return frames;
}

void AudioStreamStore::consume(std::size_t frames) {
    if (state_ != AudioStreamState::kPlaying || frames == 0) {
        return;
    }
    const std::size_t remaining = metadata_.frame_count - playback_frame_;
    const std::size_t consumed = std::min(frames, remaining);
    playback_frame_ += static_cast<std::uint32_t>(consumed);
    if (playback_frame_ != metadata_.frame_count) {
        return;
    }

    completion_.audio_id = metadata_.audio_id;
    completion_.frames_played = metadata_.frame_count;
    completion_.underrun_count = underrun_count_;
    completion_pending_ = true;
    state_ = AudioStreamState::kIdle;
}

bool AudioStreamStore::takeCompletion(AudioPlaybackCompletion* completion) {
    if (!completion_pending_ || completion == nullptr) {
        return false;
    }
    *completion = completion_;
    completion_pending_ = false;
    completion_ = {};
    return true;
}

bool AudioStreamStore::fail(AudioStreamError error, AudioStreamError* out) {
    last_error_ = error;
    state_ = AudioStreamState::kIdle;
    if (out != nullptr) {
        *out = error;
    }
    return false;
}

void AudioStreamStore::clearStream() {
    metadata_ = {};
    state_ = AudioStreamState::kIdle;
    write_frame_ = 0;
    chunks_written_ = 0;
    crc_state_ = 0xffffffffU;
    playback_frame_ = 0;
    underrun_count_ = 0;
}

}  // namespace aida::body::audio
