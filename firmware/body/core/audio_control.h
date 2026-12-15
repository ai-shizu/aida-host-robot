#pragma once

#include <cstddef>
#include <cstdint>

#include "audio_stream.h"

namespace aida::body::audio {

inline constexpr std::size_t kMaxAudioControlMessageBytes = 512;
inline constexpr std::size_t kMaxAudioStatusMessageBytes = 256;

enum class AudioControlType {
    kNone,
    kStart,
    kEnd,
};

enum class AudioControlError {
    kNone,
    kTooLarge,
    kMalformed,
    kMissingField,
    kInvalidFieldType,
    kUnsupportedType,
};

struct AudioControlMessage {
    AudioControlType type = AudioControlType::kNone;
    AudioStreamMetadata start;
    AudioStreamEnd end;
};

const char* audioControlErrorDetail(AudioControlError error);
bool parseAudioControlMessage(
    const char* text,
    std::size_t length,
    AudioControlMessage& out,
    AudioControlError* error = nullptr
);

enum class AudioStatusType {
    kAccepted,
    kCompleted,
    kError,
};

struct AudioStatusMessage {
    AudioStatusType type = AudioStatusType::kError;
    AudioStreamId audio_id;
    std::uint32_t frames_played = 0;
    std::uint32_t underrun_count = 0;
    const char* detail = "";
};

std::size_t formatAudioStatusMessage(const AudioStatusMessage& status, char* out, std::size_t capacity);

class AudioStreamEndpoint {
  public:
    virtual ~AudioStreamEndpoint() = default;

    virtual bool beginSpeechStream(const AudioStreamMetadata& metadata, AudioStreamError* error) = 0;
    virtual bool writeSpeechChunk(const std::uint8_t* bytes, std::size_t length, AudioStreamError* error) = 0;
    virtual bool finishSpeechStream(
        const AudioStreamId& audio_id,
        std::uint32_t frame_count,
        std::uint32_t chunk_count,
        std::uint32_t crc32,
        AudioStreamError* error
    ) = 0;
    virtual void abortSpeechStream() = 0;
};

class AudioStreamReceiver {
  public:
    explicit AudioStreamReceiver(AudioStreamEndpoint& endpoint);

    bool handleStart(const AudioStreamMetadata& metadata, AudioStatusMessage* status);
    bool handleBinary(const std::uint8_t* bytes, std::size_t length, AudioStatusMessage* status);
    bool handleEnd(const AudioStreamEnd& end, AudioStatusMessage* status);
    void handleDisconnect();

  private:
    bool writeError(AudioStatusMessage* status, const AudioStreamId& audio_id, AudioStreamError error);
    void clearActive();

    AudioStreamEndpoint& endpoint_;
    bool active_ = false;
    bool rejected_ = false;
    AudioStreamId active_audio_id_;
};

}  // namespace aida::body::audio
