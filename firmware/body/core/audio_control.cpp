#include "audio_control.h"

#include <ArduinoJson.h>

#include <cstdio>
#include <cstring>

namespace aida::body::audio {
namespace {

bool isWhitespace(char value) {
    return value == ' ' || value == '\t' || value == '\r' || value == '\n';
}

bool singleObjectConsumesInput(const char* text, std::size_t length) {
    bool in_string = false;
    bool escaped = false;
    std::size_t end = 0;
    for (std::size_t index = 0; index < length; ++index) {
        const char value = text[index];
        if (in_string) {
            if (escaped) {
                escaped = false;
            } else if (value == '\\') {
                escaped = true;
            } else if (value == '"') {
                in_string = false;
            }
            continue;
        }
        if (value == '"') {
            in_string = true;
        } else if (value == '}') {
            end = index + 1U;
            break;
        }
    }
    if (end == 0) {
        return false;
    }
    for (std::size_t index = end; index < length; ++index) {
        if (!isWhitespace(text[index])) {
            return false;
        }
    }
    return true;
}

bool failParse(AudioControlError error, AudioControlError* out) {
    if (out != nullptr) {
        *out = error;
    }
    return false;
}

bool isKey(const char* key, const char* expected) {
    return std::strcmp(key, expected) == 0;
}

bool startKeyAllowed(const char* key) {
    return isKey(key, "type") || isKey(key, "audio_id") || isKey(key, "sample_rate_hz") ||
        isKey(key, "channels") || isKey(key, "sample_format") || isKey(key, "frame_count") ||
        isKey(key, "chunk_count") || isKey(key, "chunk_frames") || isKey(key, "gain") ||
        isKey(key, "crc32");
}

bool endKeyAllowed(const char* key) {
    return isKey(key, "type") || isKey(key, "audio_id") || isKey(key, "frame_count") ||
        isKey(key, "chunk_count") || isKey(key, "crc32");
}

bool keysAllowed(JsonObjectConst object, bool start_message) {
    for (JsonPairConst pair : object) {
        const char* key = pair.key().c_str();
        if (key == nullptr || !(start_message ? startKeyAllowed(key) : endKeyAllowed(key))) {
            return false;
        }
    }
    return true;
}

bool requiredFieldsPresent(JsonObjectConst object, bool start_message) {
    static constexpr const char* kStartFields[] = {
        "audio_id",
        "sample_rate_hz",
        "channels",
        "sample_format",
        "frame_count",
        "chunk_count",
        "chunk_frames",
        "gain",
        "crc32",
    };
    static constexpr const char* kEndFields[] = {
        "audio_id",
        "frame_count",
        "chunk_count",
        "crc32",
    };
    if (start_message) {
        for (const char* key : kStartFields) {
            if (object[key].isNull()) {
                return false;
            }
        }
        return true;
    }
    for (const char* key : kEndFields) {
        if (object[key].isNull()) {
            return false;
        }
    }
    return true;
}

bool readU32(JsonObjectConst object, const char* key, std::uint32_t& out) {
    JsonVariantConst value = object[key];
    if (!value.is<std::uint32_t>()) {
        return false;
    }
    out = value.as<std::uint32_t>();
    return true;
}

bool readSharedFields(JsonObjectConst object, AudioStreamId& audio_id, std::uint32_t& frame_count, std::uint32_t& chunk_count, std::uint32_t& crc32) {
    const char* id_text = object["audio_id"].as<const char*>();
    if (!makeAudioStreamId(id_text, audio_id)) {
        return false;
    }
    if (!readU32(object, "frame_count", frame_count) || !readU32(object, "chunk_count", chunk_count)) {
        return false;
    }
    const char* crc32_text = object["crc32"].as<const char*>();
    return parseCrc32Hex(crc32_text, crc32);
}

bool populateStart(JsonObjectConst object, AudioControlMessage& out, AudioControlError* error) {
    makeAudioStreamId(object["audio_id"].as<const char*>(), out.start.audio_id);
    if (!keysAllowed(object, true)) {
        return failParse(AudioControlError::kMalformed, error);
    }
    if (!requiredFieldsPresent(object, true)) {
        return failParse(AudioControlError::kMissingField, error);
    }
    std::uint32_t channels = 0;
    if (!readSharedFields(object, out.start.audio_id, out.start.frame_count, out.start.chunk_count, out.start.crc32) ||
        !readU32(object, "sample_rate_hz", out.start.sample_rate_hz) ||
        !readU32(object, "channels", channels) ||
        !readU32(object, "chunk_frames", out.start.chunk_frames) ||
        channels > 0xffU) {
        return failParse(AudioControlError::kInvalidFieldType, error);
    }
    const char* sample_format = object["sample_format"].as<const char*>();
    if (sample_format == nullptr || std::strcmp(sample_format, "pcm_s16le") != 0) {
        return failParse(AudioControlError::kInvalidFieldType, error);
    }
    JsonVariantConst gain = object["gain"];
    if (!gain.is<float>()) {
        return failParse(AudioControlError::kInvalidFieldType, error);
    }
    out.start.channels = static_cast<std::uint8_t>(channels);
    out.start.sample_format = AudioSampleFormat::kS16Le;
    out.start.gain = gain.as<float>();
    return true;
}

bool populateEnd(JsonObjectConst object, AudioControlMessage& out, AudioControlError* error) {
    makeAudioStreamId(object["audio_id"].as<const char*>(), out.end.audio_id);
    if (!keysAllowed(object, false)) {
        return failParse(AudioControlError::kMalformed, error);
    }
    if (!requiredFieldsPresent(object, false)) {
        return failParse(AudioControlError::kMissingField, error);
    }
    if (!readSharedFields(object, out.end.audio_id, out.end.frame_count, out.end.chunk_count, out.end.crc32)) {
        return failParse(AudioControlError::kInvalidFieldType, error);
    }
    return true;
}

}  // namespace

const char* audioControlErrorDetail(AudioControlError error) {
    switch (error) {
        case AudioControlError::kNone:
            return "no audio control error";
        case AudioControlError::kTooLarge:
            return "audio control message size is invalid";
        case AudioControlError::kMalformed:
            return "audio control message is malformed";
        case AudioControlError::kMissingField:
            return "audio control message is missing a required field";
        case AudioControlError::kInvalidFieldType:
            return "audio control message field is invalid";
        case AudioControlError::kUnsupportedType:
            return "audio control message type is unsupported";
    }
    return "unknown audio control error";
}

bool parseAudioControlMessage(const char* text, std::size_t length, AudioControlMessage& out, AudioControlError* error) {
    out = {};
    if (error != nullptr) {
        *error = AudioControlError::kNone;
    }
    if (text == nullptr || length == 0 || length > kMaxAudioControlMessageBytes) {
        return failParse(AudioControlError::kTooLarge, error);
    }
    if (!singleObjectConsumesInput(text, length)) {
        return failParse(AudioControlError::kMalformed, error);
    }

    JsonDocument document;
    if (deserializeJson(document, text, length) != DeserializationError::Ok || !document.is<JsonObjectConst>()) {
        return failParse(AudioControlError::kMalformed, error);
    }
    JsonObjectConst object = document.as<JsonObjectConst>();
    JsonVariantConst type = object["type"];
    if (type.isNull()) {
        return failParse(AudioControlError::kMissingField, error);
    }
    const char* type_text = type.as<const char*>();
    if (type_text == nullptr) {
        return failParse(AudioControlError::kInvalidFieldType, error);
    }
    if (std::strcmp(type_text, "audio.start") == 0) {
        out.type = AudioControlType::kStart;
        return populateStart(object, out, error);
    }
    if (std::strcmp(type_text, "audio.end") == 0) {
        out.type = AudioControlType::kEnd;
        return populateEnd(object, out, error);
    }
    return failParse(AudioControlError::kUnsupportedType, error);
}

std::size_t formatAudioStatusMessage(const AudioStatusMessage& status, char* out, std::size_t capacity) {
    if (out == nullptr || capacity == 0) {
        return 0;
    }
    int length = 0;
    switch (status.type) {
        case AudioStatusType::kAccepted:
            length = std::snprintf(
                out,
                capacity,
                "{\"type\":\"audio.accepted\",\"audio_id\":\"%s\"}",
                status.audio_id.bytes.data()
            );
            break;
        case AudioStatusType::kCompleted:
            length = std::snprintf(
                out,
                capacity,
                "{\"type\":\"audio.completed\",\"audio_id\":\"%s\",\"frames_played\":%lu,\"underrun_count\":%lu}",
                status.audio_id.bytes.data(),
                static_cast<unsigned long>(status.frames_played),
                static_cast<unsigned long>(status.underrun_count)
            );
            break;
        case AudioStatusType::kError:
            length = std::snprintf(
                out,
                capacity,
                "{\"type\":\"audio.error\",\"audio_id\":\"%s\",\"detail\":\"%s\"}",
                status.audio_id.bytes.data(),
                status.detail != nullptr ? status.detail : "unknown audio error"
            );
            break;
    }
    if (length <= 0 || static_cast<std::size_t>(length) >= capacity) {
        out[0] = '\0';
        return 0;
    }
    return static_cast<std::size_t>(length);
}

AudioStreamReceiver::AudioStreamReceiver(AudioStreamEndpoint& endpoint) : endpoint_(endpoint) {}

bool AudioStreamReceiver::writeError(AudioStatusMessage* status, const AudioStreamId& audio_id, AudioStreamError error) {
    if (status == nullptr || audio_id.length == 0) {
        return false;
    }
    status->type = AudioStatusType::kError;
    status->audio_id = audio_id;
    status->frames_played = 0;
    status->underrun_count = 0;
    status->detail = audioStreamErrorDetail(error);
    return true;
}

void AudioStreamReceiver::clearActive() {
    active_ = false;
    rejected_ = false;
    active_audio_id_ = {};
}

bool AudioStreamReceiver::handleStart(const AudioStreamMetadata& metadata, AudioStatusMessage* status) {
    active_ = true;
    rejected_ = false;
    active_audio_id_ = metadata.audio_id;

    AudioStreamError error = AudioStreamError::kNone;
    if (endpoint_.beginSpeechStream(metadata, &error)) {
        return false;
    }
    endpoint_.abortSpeechStream();
    rejected_ = true;
    return writeError(status, active_audio_id_, error);
}

bool AudioStreamReceiver::handleBinary(const std::uint8_t* bytes, std::size_t length, AudioStatusMessage* status) {
    if (!active_) {
        return writeError(status, AudioStreamId{}, AudioStreamError::kUnexpectedChunk);
    }
    if (rejected_) {
        return false;
    }

    AudioStreamError error = AudioStreamError::kNone;
    if (endpoint_.writeSpeechChunk(bytes, length, &error)) {
        return false;
    }
    rejected_ = true;
    return writeError(status, active_audio_id_, error);
}

bool AudioStreamReceiver::handleEnd(const AudioStreamEnd& end, AudioStatusMessage* status) {
    if (!active_) {
        return writeError(status, end.audio_id, AudioStreamError::kUnexpectedEnd);
    }
    if (rejected_) {
        clearActive();
        return false;
    }

    AudioStreamError error = AudioStreamError::kNone;
    const bool finished = endpoint_.finishSpeechStream(
        end.audio_id,
        end.frame_count,
        end.chunk_count,
        end.crc32,
        &error
    );
    const AudioStreamId audio_id = active_audio_id_;
    clearActive();
    if (!finished) {
        return writeError(status, end.audio_id, error);
    }
    if (status == nullptr) {
        return false;
    }
    status->type = AudioStatusType::kAccepted;
    status->audio_id = audio_id;
    status->frames_played = 0;
    status->underrun_count = 0;
    status->detail = "";
    return true;
}

void AudioStreamReceiver::handleDisconnect() {
    endpoint_.abortSpeechStream();
    clearActive();
}

}  // namespace aida::body::audio
