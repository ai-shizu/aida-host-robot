#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

#include "audio_control.h"
#include "network_backoff.h"
#include "network_config.h"

namespace {

using namespace aida::body::audio;

void expect(bool condition, const std::string& message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

void run(const std::string& name, void (*test)()) {
    test();
    std::cout << "PASS " << name << '\n';
}

const std::uint8_t kGoldenPcm[] = {
    0x00, 0x00, 0xe8, 0x03, 0x18, 0xfc, 0xff, 0x7f, 0x00, 0x80,
    0x39, 0x30, 0xc7, 0xcf, 0x01, 0x00, 0xff, 0xff, 0x00, 0x00,
};
constexpr std::uint32_t kGoldenCrc32 = 0x14693f5cU;

constexpr const char* kGoldenStartJson =
    "{\"type\":\"audio.start\",\"audio_id\":\"golden-vector\",\"sample_rate_hz\":16000,\"channels\":1,\"sample_format\":\"pcm_s16le\",\"frame_count\":10,\"chunk_count\":1,\"chunk_frames\":1024,\"gain\":0.8,\"crc32\":\"14693f5c\"}";
constexpr const char* kGoldenEndJson =
    "{\"type\":\"audio.end\",\"audio_id\":\"golden-vector\",\"frame_count\":10,\"chunk_count\":1,\"crc32\":\"14693f5c\"}";
constexpr const char* kDummyCaCert =
    "-----BEGIN CERTIFICATE-----\n"
    "dummy-ca-certificate\n"
    "-----END CERTIFICATE-----\n";

class StoreEndpoint final : public AudioStreamEndpoint {
  public:
    StoreEndpoint(std::int16_t* storage, std::size_t capacity) : store_(storage, capacity) {}

    bool beginSpeechStream(const AudioStreamMetadata& metadata, AudioStreamError* error) override {
        return store_.begin(metadata, error);
    }

    bool writeSpeechChunk(const std::uint8_t* bytes, std::size_t length, AudioStreamError* error) override {
        return store_.writeChunk(bytes, length, error);
    }

    bool finishSpeechStream(
        const AudioStreamId& audio_id,
        std::uint32_t frame_count,
        std::uint32_t chunk_count,
        std::uint32_t crc32,
        AudioStreamError* error
    ) override {
        return store_.finish(audio_id, frame_count, chunk_count, crc32, error);
    }

    void abortSpeechStream() override {
        store_.abort();
    }

    AudioStreamStore& store() { return store_; }

  private:
    AudioStreamStore store_;
};

bool parseText(const char* text, AudioControlMessage& message, AudioControlError* error = nullptr) {
    return parseAudioControlMessage(text, std::strlen(text), message, error);
}

void test_exact_server_start_and_end_json_parse() {
    AudioControlMessage message;
    AudioControlError error = AudioControlError::kNone;
    expect(parseText(kGoldenStartJson, message, &error), "exact server audio.start json parses");
    expect(error == AudioControlError::kNone, "exact server audio.start has no parse error");
    expect(message.type == AudioControlType::kStart, "audio.start type is recognized");
    expect(message.start.audio_id.length == 13, "audio id length is exact");
    expect(std::strcmp(message.start.audio_id.bytes.data(), "golden-vector") == 0, "audio id is exact");
    expect(message.start.sample_rate_hz == 16000, "sample rate is exact");
    expect(message.start.channels == 1, "channel count is exact");
    expect(message.start.sample_format == AudioSampleFormat::kS16Le, "sample format is exact");
    expect(message.start.frame_count == 10, "frame count is exact");
    expect(message.start.chunk_count == 1, "chunk count is exact");
    expect(message.start.chunk_frames == 1024, "chunk frames are exact");
    expect(std::fabs(message.start.gain - 0.8f) < 0.0001f, "gain is exact");
    expect(message.start.crc32 == kGoldenCrc32, "crc32 is exact");

    expect(parseText(kGoldenEndJson, message, &error), "exact server audio.end json parses");
    expect(message.type == AudioControlType::kEnd, "audio.end type is recognized");
    expect(std::strcmp(message.end.audio_id.bytes.data(), "golden-vector") == 0, "end audio id is exact");
    expect(message.end.frame_count == 10, "end frame count is exact");
    expect(message.end.chunk_count == 1, "end chunk count is exact");
    expect(message.end.crc32 == kGoldenCrc32, "end crc32 is exact");
}

void test_control_parser_accepts_json_key_order_and_whitespace() {
    constexpr const char* reordered =
        " { \"crc32\":\"14693f5c\", \"gain\":1.0, \"chunk_frames\":1024, \"chunk_count\":1, \"frame_count\":10, \"sample_format\":\"pcm_s16le\", \"channels\":1, \"sample_rate_hz\":16000, \"audio_id\":\"golden-vector\", \"type\":\"audio.start\" } ";
    AudioControlMessage message;
    expect(parseText(reordered, message), "key order and whitespace do not change parsing");
    expect(message.type == AudioControlType::kStart, "reordered start type is recognized");
    expect(message.start.gain == 1.0f, "integer-valued gain number is accepted as a number");
}

void test_control_parser_rejects_malformed_contract_shapes() {
    AudioControlMessage message;
    AudioControlError error = AudioControlError::kNone;
    const char* malformed[] = {
        "{\"type\":\"audio.start\",\"audio_id\":\"golden-vector\",\"sample_rate_hz\":16000,\"channels\":1,\"sample_format\":\"s16le\",\"frame_count\":10,\"chunk_count\":1,\"chunk_frames\":1024,\"gain\":0.8,\"crc32\":\"14693f5c\"}",
        "{\"type\":\"audio.start\",\"audio_id\":\"golden-vector\",\"sample_rate_hz\":16000,\"channels\":1,\"sample_format\":\"pcm_s16le\",\"frame_count\":10,\"chunk_count\":1,\"chunk_frames\":1024,\"gain\":0.8}",
        "{\"type\":\"audio.end\",\"audio_id\":\"golden-vector\",\"frame_count\":10,\"chunk_count\":1,\"crc32\":\"14693F5C\"}",
        "{\"type\":\"audio.end\",\"audio_id\":null,\"frame_count\":10,\"chunk_count\":1,\"crc32\":\"14693f5c\"}",
        "{\"type\":\"audio.end\",\"audio_id\":\"golden-vector\",\"frame_count\":\"10\",\"chunk_count\":1,\"crc32\":\"14693f5c\"}",
        "{\"type\":\"audio.end\",\"audio_id\":\"golden-vector\",\"frame_count\":10.0,\"chunk_count\":1,\"crc32\":\"14693f5c\"}",
        "{\"type\":\"audio.end\",\"audio_id\":\"golden-vector\",\"frame_count\":1e0,\"chunk_count\":1,\"crc32\":\"14693f5c\"}",
        "{\"type\":\"audio.end\",\"audio_id\":\"golden-vector\",\"frame_count\":true,\"chunk_count\":1,\"crc32\":\"14693f5c\"}",
        "{\"type\":\"audio.end\",\"audio_id\":\"golden-vector\",\"frame_count\":10,\"chunk_count\":1,\"crc32\":\"14693f5c\",\"extra\":1}",
        "{\"type\":\"audio.end\",\"audio_id\":\"golden-vector\",\"frame_count\":10,\"chunk_count\":1,\"crc32\":\"14693f5c\"",
        "{\"type\":\"audio.end\",\"audio_id\":\"golden-vector\",\"frame_count\":10,\"chunk_count\":1,\"crc32\":\"14693f5c\"} trailing",
        "{\"type\":\"audio.end\",\"audio_id\":\"golden-vector\",\"frame_count\":10,\"chunk_count\":1,\"crc32\":\"14693f5c\"}{}",
        "{\"type\":\"audio.other\",\"audio_id\":\"golden-vector\"}",
    };
    for (const char* text : malformed) {
        expect(!parseText(text, message, &error), "malformed control json is rejected");
        expect(error != AudioControlError::kNone, "malformed control json has a visible error");
    }

    const std::string oversized(kMaxAudioControlMessageBytes + 1U, ' ');
    expect(!parseAudioControlMessage(oversized.data(), oversized.size(), message, &error), "oversized control json is rejected");
    expect(error == AudioControlError::kTooLarge, "oversized control error is visible");
}

void test_control_parser_preserves_valid_audio_id_for_error_status() {
    constexpr const char* missing_crc =
        "{\"type\":\"audio.end\",\"audio_id\":\"golden-vector\",\"frame_count\":10,\"chunk_count\":1}";
    AudioControlMessage message;
    AudioControlError error = AudioControlError::kNone;
    expect(!parseText(missing_crc, message, &error), "missing end crc is rejected");
    expect(error == AudioControlError::kMissingField, "missing end crc error is visible");
    expect(message.type == AudioControlType::kEnd, "missing crc still identifies the end message type");
    expect(std::strcmp(message.end.audio_id.bytes.data(), "golden-vector") == 0, "missing crc preserves the valid audio id");
}

void test_control_parser_enforces_audio_id_bounds() {
    AudioControlMessage message;
    const std::string valid_id(64, 'a');
    const std::string invalid_id(65, 'a');
    std::string start(kGoldenStartJson);
    const std::string fixture_id = "golden-vector";

    std::string valid = start.replace(start.find(fixture_id), fixture_id.size(), valid_id);
    expect(parseText(valid.c_str(), message), "64 character audio id in control json is accepted");
    expect(message.start.audio_id.length == 64, "64 character audio id length is exact");

    start = kGoldenStartJson;
    std::string invalid = start.replace(start.find(fixture_id), fixture_id.size(), invalid_id);
    expect(!parseText(invalid.c_str(), message), "65 character audio id in control json is rejected");
}

void test_control_parser_survives_truncation_and_byte_mutations() {
    AudioControlMessage message;
    const std::string exact(kGoldenStartJson);
    std::size_t attempts = 0;
    for (std::size_t length = 0; length < exact.size(); ++length) {
        parseAudioControlMessage(exact.data(), length, message);
        ++attempts;
    }
    for (std::size_t index = 0; index < exact.size(); ++index) {
        for (const char replacement : {'\0', '"', '\\', '{', '}', ':', ',', '9', 'x'}) {
            std::string mutated = exact;
            mutated[index] = replacement;
            parseAudioControlMessage(mutated.data(), mutated.size(), message);
            ++attempts;
        }
    }
    expect(attempts == exact.size() * 10U, "every truncated and mutated parser input returns");
}

void test_receiver_enforces_nonempty_twenty_second_frame_bounds() {
    std::int16_t storage[10]{};
    StoreEndpoint endpoint(storage, 10);
    AudioStreamReceiver receiver(endpoint);
    AudioControlMessage message;
    AudioStatusMessage status;

    constexpr const char* zero_start =
        "{\"type\":\"audio.start\",\"audio_id\":\"zero-frames\",\"sample_rate_hz\":16000,\"channels\":1,\"sample_format\":\"pcm_s16le\",\"frame_count\":0,\"chunk_count\":0,\"chunk_frames\":1024,\"gain\":0.8,\"crc32\":\"14693f5c\"}";
    expect(parseText(zero_start, message), "zero-frame start has valid json shape");
    expect(receiver.handleStart(message.start, &status), "zero-frame start is rejected");
    expect(std::strcmp(status.detail, audioStreamErrorDetail(AudioStreamError::kInvalidFrameCount)) == 0, "zero-frame rejection detail is exact");

    constexpr const char* oversized_start =
        "{\"type\":\"audio.start\",\"audio_id\":\"too-long\",\"sample_rate_hz\":16000,\"channels\":1,\"sample_format\":\"pcm_s16le\",\"frame_count\":320001,\"chunk_count\":313,\"chunk_frames\":1024,\"gain\":0.8,\"crc32\":\"14693f5c\"}";
    expect(parseText(oversized_start, message), "oversized start has valid json shape");
    expect(receiver.handleStart(message.start, &status), "oversized start is rejected");
    expect(std::strcmp(status.detail, audioStreamErrorDetail(AudioStreamError::kInvalidFrameCount)) == 0, "oversized rejection detail is exact");
}

void test_receiver_accepts_exact_golden_transfer_and_formats_status() {
    std::int16_t storage[10]{};
    StoreEndpoint endpoint(storage, 10);
    AudioStreamReceiver receiver(endpoint);
    AudioControlMessage message;
    AudioStatusMessage status;

    expect(parseText(kGoldenStartJson, message), "golden start fixture parses");
    expect(!receiver.handleStart(message.start, &status), "valid start waits for completion before accepted status");
    expect(receiver.handleBinary(kGoldenPcm, sizeof(kGoldenPcm), &status) == false, "valid golden chunk produces no early status");
    expect(endpoint.store().writtenFrames() == 10, "golden chunk is written in order");

    expect(parseText(kGoldenEndJson, message), "golden end fixture parses");
    expect(receiver.handleEnd(message.end, &status), "complete valid stream produces accepted status");
    expect(status.type == AudioStatusType::kAccepted, "accepted status type is exact");
    expect(endpoint.store().state() == AudioStreamState::kReady, "accepted stream is queued");

    char json[kMaxAudioStatusMessageBytes]{};
    const std::size_t length = formatAudioStatusMessage(status, json, sizeof(json));
    expect(length != 0, "accepted status serializes");
    expect(std::strcmp(json, "{\"type\":\"audio.accepted\",\"audio_id\":\"golden-vector\"}") == 0, "accepted status json is exact");
}

void test_receiver_preserves_playback_when_frames_arrive_without_active_transfer() {
    std::int16_t storage[10]{};
    StoreEndpoint endpoint(storage, 10);
    AudioStreamReceiver receiver(endpoint);
    AudioControlMessage message;
    AudioStatusMessage status;

    expect(parseText(kGoldenStartJson, message), "start fixture parses");
    receiver.handleStart(message.start, &status);
    receiver.handleBinary(kGoldenPcm, sizeof(kGoldenPcm), &status);
    expect(parseText(kGoldenEndJson, message), "end fixture parses");
    receiver.handleEnd(message.end, &status);
    expect(endpoint.store().startPlayback(), "fixture enters playback");

    expect(!receiver.handleBinary(kGoldenPcm, sizeof(kGoldenPcm), &status), "binary without active transfer has no valid audio id for an error");
    expect(endpoint.store().state() == AudioStreamState::kPlaying, "unexpected binary does not stop playback");
    expect(receiver.handleEnd(message.end, &status), "end without active transfer produces an error because it carries a valid audio id");
    expect(status.type == AudioStatusType::kError, "unexpected end status is an error");
    expect(endpoint.store().state() == AudioStreamState::kPlaying, "unexpected end does not stop playback");
}

void test_receiver_invalid_start_preserves_playback() {
    std::int16_t storage[10]{};
    StoreEndpoint endpoint(storage, 10);
    AudioStreamReceiver receiver(endpoint);
    AudioControlMessage message;
    AudioStatusMessage status;

    expect(parseText(kGoldenStartJson, message), "playback fixture start parses");
    receiver.handleStart(message.start, &status);
    receiver.handleBinary(kGoldenPcm, sizeof(kGoldenPcm), &status);
    expect(parseText(kGoldenEndJson, message), "playback fixture end parses");
    receiver.handleEnd(message.end, &status);
    expect(endpoint.store().startPlayback(), "playback fixture enters playback");

    expect(parseText(kGoldenStartJson, message), "replacement fixture start parses");
    AudioStreamMetadata invalid = message.start;
    invalid.channels = 2;
    expect(receiver.handleStart(invalid, &status), "invalid replacement start produces an error");
    expect(status.type == AudioStatusType::kError, "invalid replacement status is an error");
    expect(endpoint.store().state() == AudioStreamState::kPlaying, "invalid replacement start leaves playback intact");
}

void test_receiver_invalid_start_aborts_incomplete_reception() {
    std::int16_t storage[1034]{};
    StoreEndpoint endpoint(storage, 1034);
    AudioStreamReceiver receiver(endpoint);
    AudioStreamMetadata metadata{};
    expect(makeAudioStreamId("partial-stream", metadata.audio_id), "fixture id is valid");
    metadata.frame_count = 1034;
    metadata.chunk_count = 2;
    metadata.chunk_frames = kChunkFrames;
    metadata.gain = 1.0f;
    AudioStatusMessage status;

    const std::vector<std::uint8_t> first_chunk(kChunkFrames * 2U, 0x5a);
    expect(!receiver.handleStart(metadata, &status), "partial stream start is valid");
    expect(!receiver.handleBinary(first_chunk.data(), first_chunk.size(), &status), "first partial stream chunk is valid");
    expect(endpoint.store().state() == AudioStreamState::kReceiving, "partial stream is receiving");

    AudioStreamMetadata invalid = metadata;
    expect(makeAudioStreamId("replacement", invalid.audio_id), "replacement fixture id is valid");
    invalid.channels = 2;
    expect(receiver.handleStart(invalid, &status), "invalid replacement start produces an error");
    expect(endpoint.store().state() == AudioStreamState::kIdle, "invalid replacement start aborts ambiguous partial reception");
}

void test_receiver_suppresses_remaining_chunks_after_malformed_chunk() {
    std::int16_t storage[1034]{};
    StoreEndpoint endpoint(storage, 1034);
    AudioStreamReceiver receiver(endpoint);
    AudioStreamMetadata metadata{};
    expect(makeAudioStreamId("chunked", metadata.audio_id), "fixture id is valid");
    metadata.frame_count = 1034;
    metadata.chunk_count = 2;
    metadata.chunk_frames = kChunkFrames;
    metadata.gain = 1.0f;
    metadata.crc32 = 0;
    AudioStatusMessage status;

    expect(!receiver.handleStart(metadata, &status), "valid chunked start produces no error");
    expect(receiver.handleBinary(kGoldenPcm, 3, &status), "odd chunk size produces an error");
    expect(status.type == AudioStatusType::kError, "malformed chunk status is an error");
    expect(endpoint.store().state() == AudioStreamState::kIdle, "malformed chunk aborts reception");
    expect(!receiver.handleBinary(kGoldenPcm, sizeof(kGoldenPcm), &status), "remaining chunks are suppressed after rejection");
    AudioStreamEnd end{};
    end.audio_id = metadata.audio_id;
    end.frame_count = metadata.frame_count;
    end.chunk_count = metadata.chunk_count;
    expect(!receiver.handleEnd(end, &status), "end is suppressed after rejection");
}

void test_receiver_rejects_reordered_binary_chunks_by_crc() {
    constexpr std::size_t frame_count = 2049;
    std::vector<std::uint8_t> pcm(frame_count * 2U);
    for (std::size_t index = 0; index < pcm.size(); ++index) {
        pcm[index] = static_cast<std::uint8_t>((index * 37U + (index / 256U) * 11U + 3U) & 0xffU);
    }
    std::int16_t storage[frame_count]{};
    StoreEndpoint endpoint(storage, frame_count);
    AudioStreamReceiver receiver(endpoint);
    AudioStreamMetadata metadata{};
    expect(makeAudioStreamId("ordered-stream", metadata.audio_id), "fixture id is valid");
    metadata.frame_count = frame_count;
    metadata.chunk_count = 3;
    metadata.chunk_frames = kChunkFrames;
    metadata.gain = 1.0f;
    metadata.crc32 = crc32Ieee(pcm.data(), pcm.size());
    AudioStatusMessage status;

    expect(!receiver.handleStart(metadata, &status), "ordered stream start is valid");
    expect(!receiver.handleBinary(pcm.data() + kChunkFrames * 2U, kChunkFrames * 2U, &status), "second full chunk is accepted first");
    expect(!receiver.handleBinary(pcm.data(), kChunkFrames * 2U, &status), "first full chunk is accepted second");
    expect(!receiver.handleBinary(pcm.data() + kChunkFrames * 4U, pcm.size() - kChunkFrames * 4U, &status), "final chunk is accepted");
    AudioStreamEnd end{};
    end.audio_id = metadata.audio_id;
    end.frame_count = metadata.frame_count;
    end.chunk_count = metadata.chunk_count;
    end.crc32 = metadata.crc32;
    expect(receiver.handleEnd(end, &status), "reordered chunks fail crc validation");
    expect(std::strcmp(status.detail, audioStreamErrorDetail(AudioStreamError::kCrcMismatch)) == 0, "reordered chunk detail is crc mismatch");
    expect(endpoint.store().state() == AudioStreamState::kIdle, "reordered chunks do not enter playback");
}

void test_disconnect_aborts_only_incomplete_reception() {
    std::int16_t storage[10]{};
    StoreEndpoint endpoint(storage, 10);
    AudioStreamReceiver receiver(endpoint);
    AudioControlMessage message;
    AudioStatusMessage status;

    expect(parseText(kGoldenStartJson, message), "disconnect fixture start parses");
    receiver.handleStart(message.start, &status);
    receiver.handleDisconnect();
    expect(endpoint.store().state() == AudioStreamState::kIdle, "disconnect aborts incomplete reception");

    receiver.handleStart(message.start, &status);
    receiver.handleBinary(kGoldenPcm, sizeof(kGoldenPcm), &status);
    expect(parseText(kGoldenEndJson, message), "disconnect fixture end parses");
    receiver.handleEnd(message.end, &status);
    expect(endpoint.store().startPlayback(), "disconnect fixture enters playback");
    receiver.handleDisconnect();
    expect(endpoint.store().state() == AudioStreamState::kPlaying, "disconnect does not stop queued playback");
}

void test_receiver_reports_end_mismatch_and_crc_mismatch() {
    std::int16_t storage[10]{};
    StoreEndpoint endpoint(storage, 10);
    AudioStreamReceiver receiver(endpoint);
    AudioControlMessage message;
    AudioStatusMessage status;

    expect(parseText(kGoldenStartJson, message), "start fixture parses");
    receiver.handleStart(message.start, &status);
    receiver.handleBinary(kGoldenPcm, sizeof(kGoldenPcm), &status);
    AudioStreamEnd wrong_id{};
    expect(makeAudioStreamId("wrong-id", wrong_id.audio_id), "wrong id fixture is valid");
    wrong_id.frame_count = 10;
    wrong_id.chunk_count = 1;
    wrong_id.crc32 = kGoldenCrc32;
    expect(receiver.handleEnd(wrong_id, &status), "wrong end id produces an error");
    expect(status.type == AudioStatusType::kError, "wrong end status is an error");
    expect(std::strcmp(status.detail, audioStreamErrorDetail(AudioStreamError::kEndAudioIdMismatch)) == 0, "wrong end detail is exact");
    expect(endpoint.store().state() == AudioStreamState::kIdle, "wrong end aborts partial stream");

    AudioStreamMetadata bad_crc = message.start;
    bad_crc.crc32 ^= 1U;
    expect(!receiver.handleStart(bad_crc, &status), "bad crc start is structurally valid");
    receiver.handleBinary(kGoldenPcm, sizeof(kGoldenPcm), &status);
    AudioStreamEnd end{};
    end.audio_id = bad_crc.audio_id;
    end.frame_count = bad_crc.frame_count;
    end.chunk_count = bad_crc.chunk_count;
    end.crc32 = bad_crc.crc32;
    expect(receiver.handleEnd(end, &status), "crc mismatch produces an error");
    expect(std::strcmp(status.detail, audioStreamErrorDetail(AudioStreamError::kCrcMismatch)) == 0, "crc mismatch detail is exact");
}

void test_receiver_accepts_twenty_second_chunked_transfer() {
    std::vector<std::int16_t> storage(kMaxFrames);
    StoreEndpoint endpoint(storage.data(), storage.size());
    AudioStreamReceiver receiver(endpoint);
    std::vector<std::uint8_t> pcm(kMaxFrames * 2U);
    for (std::size_t index = 0; index < pcm.size(); ++index) {
        pcm[index] = static_cast<std::uint8_t>((index * 37U + 11U) & 0xffU);
    }
    const std::uint32_t crc32 = crc32Ieee(pcm.data(), pcm.size());
    expect(crc32 == 0xd0406a2cU, "maximum stream crc matches server-generated vector");

    constexpr const char* start_json =
        "{\"type\":\"audio.start\",\"audio_id\":\"twenty-second-transfer\",\"sample_rate_hz\":16000,\"channels\":1,\"sample_format\":\"pcm_s16le\",\"frame_count\":320000,\"chunk_count\":313,\"chunk_frames\":1024,\"gain\":0.8,\"crc32\":\"d0406a2c\"}";
    constexpr const char* end_json =
        "{\"type\":\"audio.end\",\"audio_id\":\"twenty-second-transfer\",\"frame_count\":320000,\"chunk_count\":313,\"crc32\":\"d0406a2c\"}";
    AudioControlMessage message;
    expect(parseText(start_json, message), "server-generated maximum start parses");
    AudioStreamMetadata metadata = message.start;
    AudioStatusMessage status;
    expect(!receiver.handleStart(metadata, &status), "maximum stream start is valid");

    std::size_t offset = 0;
    for (std::uint32_t chunk = 0; chunk < metadata.chunk_count; ++chunk) {
        const std::size_t length = std::min<std::size_t>(kChunkFrames * 2U, pcm.size() - offset);
        expect(!receiver.handleBinary(pcm.data() + offset, length, &status), "maximum stream chunks stay ordered");
        offset += length;
    }
    expect(offset == pcm.size(), "all maximum stream bytes are transferred");
    expect(endpoint.store().writtenFrames() == kMaxFrames, "maximum stream writes every frame");

    expect(parseText(end_json, message), "server-generated maximum end parses");
    expect(receiver.handleEnd(message.end, &status), "maximum stream completes");
    expect(status.type == AudioStatusType::kAccepted, "maximum stream is accepted");
    expect(endpoint.store().state() == AudioStreamState::kReady, "maximum stream is queued");
}

void test_completed_and_error_status_json_are_exact() {
    AudioStatusMessage status{};
    expect(makeAudioStreamId("golden-vector", status.audio_id), "status fixture id is valid");
    status.type = AudioStatusType::kCompleted;
    status.frames_played = 10;
    status.underrun_count = 0;
    char json[kMaxAudioStatusMessageBytes]{};
    expect(formatAudioStatusMessage(status, json, sizeof(json)) != 0, "completed status serializes");
    expect(std::strcmp(json, "{\"type\":\"audio.completed\",\"audio_id\":\"golden-vector\",\"frames_played\":10,\"underrun_count\":0}") == 0, "completed status json is exact");

    status = {};
    expect(makeAudioStreamId("golden-vector", status.audio_id), "error fixture id is valid");
    status.type = AudioStatusType::kError;
    status.detail = "crc32 mismatch";
    std::memset(json, 0, sizeof(json));
    expect(formatAudioStatusMessage(status, json, sizeof(json)) != 0, "error status serializes");
    expect(std::strcmp(json, "{\"type\":\"audio.error\",\"audio_id\":\"golden-vector\",\"detail\":\"crc32 mismatch\"}") == 0, "error status json is exact");
}

void test_websocket_reconnect_schedule_backs_off_and_recovers() {
    WebSocketReconnectSchedule schedule;
    expect(schedule.intervalMs() == 1000, "schedule starts at the base interval");
    expect(schedule.beginAttemptIfDue(1000), "first websocket attempt is immediate");
    expect(schedule.beginAttemptIfDue(1001), "an active websocket attempt keeps servicing");

    schedule.noteDisconnected(1100);
    expect(schedule.intervalMs() == 1000, "first websocket retry interval remains one second");
    expect(!schedule.beginAttemptIfDue(2099), "first websocket retry waits one second");
    expect(schedule.beginAttemptIfDue(2100), "first websocket retry starts after one second");

    schedule.noteDisconnected(2101);
    expect(schedule.intervalMs() == 2000, "second websocket retry interval is two seconds");
    expect(!schedule.beginAttemptIfDue(4100), "second websocket retry waits two seconds");
    expect(schedule.beginAttemptIfDue(4101), "second websocket retry starts after two seconds");

    schedule.noteDisconnected(4102);
    expect(schedule.intervalMs() == 4000, "third websocket retry interval is four seconds");
    expect(!schedule.beginAttemptIfDue(8101), "third websocket retry waits four seconds");
    expect(schedule.beginAttemptIfDue(8102), "third websocket retry starts after four seconds");

    schedule.noteConnected();
    schedule.noteDisconnected(8200);
    expect(!schedule.beginAttemptIfDue(9199), "a later websocket drop restarts at the base interval");
    expect(schedule.beginAttemptIfDue(9200), "a later websocket retry starts after the base interval");
}

void test_websocket_reconnect_schedule_survives_millis_wrap() {
    WebSocketReconnectSchedule schedule;
    expect(schedule.beginAttemptIfDue(0xfffffff0U), "wrap fixture starts an attempt");
    schedule.noteDisconnected(0xffffffffU);
    expect(!schedule.beginAttemptIfDue(998U), "wrapped websocket retry is not early");
    expect(schedule.beginAttemptIfDue(999U), "wrapped websocket retry starts at the wrapped deadline");
}

void test_audio_network_config_requires_ca_certificate() {
    expect(audioNetworkConfigComplete("wifi-ssid", "server.example", "session", "token", kDummyCaCert, "ntp.local"), "complete network config is accepted");
    expect(!audioNetworkConfigComplete("wifi-ssid", "server.example", "session", "token", "", "ntp.local"), "missing CA certificate disables network config");
    expect(!audioNetworkConfigComplete("wifi-ssid", "server.example", "session", "token", nullptr, "ntp.local"), "null CA certificate disables network config");
    expect(!audioNetworkConfigComplete("", "server.example", "session", "token", kDummyCaCert, "ntp.local"), "missing wifi ssid disables network config");
    expect(!audioNetworkConfigComplete("wifi-ssid", "", "session", "token", kDummyCaCert, "ntp.local"), "missing server host disables network config");
    expect(!audioNetworkConfigComplete("wifi-ssid", "server.example", "", "token", kDummyCaCert, "ntp.local"), "missing session id disables network config");
    expect(!audioNetworkConfigComplete("wifi-ssid", "server.example", "session", "", kDummyCaCert, "ntp.local"), "missing token disables network config");
}

void test_audio_network_config_requires_trusted_time_server() {
    expect(!audioNetworkConfigComplete("wifi-ssid", "server.example", "session", "token", kDummyCaCert, ""), "missing time server disables network config");
    expect(!audioNetworkConfigComplete("wifi-ssid", "server.example", "session", "token", kDummyCaCert, nullptr), "null time server disables network config");
}

void test_audio_network_config_requires_dns_hostname() {
    expect(audioNetworkConfigComplete("wifi-ssid", "aida-server.example", "session", "token", kDummyCaCert, "ntp.local"), "DNS server hostname is accepted");
    expect(audioNetworkConfigComplete("wifi-ssid", "aida-server.local", "session", "token", kDummyCaCert, "ntp.local"), "mDNS server hostname is accepted");
    expect(!audioNetworkConfigComplete("wifi-ssid", "192.168.10.20", "session", "token", kDummyCaCert, "ntp.local"), "IPv4 server host disables network config");
    expect(!audioNetworkConfigComplete("wifi-ssid", "001.002.003.004", "session", "token", kDummyCaCert, "ntp.local"), "zero-padded IPv4 server host disables network config");
}

void test_reconnect_backoff_progression_is_capped() {
    expect(wifiReconnectDelayMs(0) == 5000, "wifi first retry delay is five seconds");
    expect(wifiReconnectDelayMs(1) == 10000, "wifi second retry delay doubles");
    expect(wifiReconnectDelayMs(2) == 20000, "wifi third retry delay doubles");
    expect(wifiReconnectDelayMs(3) == 30000, "wifi retry delay is capped");
    expect(wifiReconnectDelayMs(99) == 30000, "wifi retry cap is stable");

    expect(webSocketReconnectDelayMs(0) == 1000, "websocket initial interval is one second");
    expect(webSocketReconnectDelayMs(1) == 2000, "websocket second retry interval doubles");
    expect(webSocketReconnectDelayMs(2) == 4000, "websocket third retry interval doubles");
    expect(webSocketReconnectDelayMs(3) == 8000, "websocket retry interval reaches cap");
    expect(webSocketReconnectDelayMs(99) == 8000, "websocket retry interval cap is stable");
}

}  // namespace

void run_audio_control_tests() {
    run("exact server start and end json parse", test_exact_server_start_and_end_json_parse);
    run("control parser accepts json key order and whitespace", test_control_parser_accepts_json_key_order_and_whitespace);
    run("control parser rejects malformed contract shapes", test_control_parser_rejects_malformed_contract_shapes);
    run("control parser preserves valid audio id for error status", test_control_parser_preserves_valid_audio_id_for_error_status);
    run("control parser enforces audio id bounds", test_control_parser_enforces_audio_id_bounds);
    run("control parser survives truncation and byte mutations", test_control_parser_survives_truncation_and_byte_mutations);
    run("receiver enforces nonempty twenty second frame bounds", test_receiver_enforces_nonempty_twenty_second_frame_bounds);
    run("receiver accepts exact golden transfer and formats status", test_receiver_accepts_exact_golden_transfer_and_formats_status);
    run("receiver preserves playback when frames arrive without active transfer", test_receiver_preserves_playback_when_frames_arrive_without_active_transfer);
    run("receiver invalid start preserves playback", test_receiver_invalid_start_preserves_playback);
    run("receiver invalid start aborts incomplete reception", test_receiver_invalid_start_aborts_incomplete_reception);
    run("receiver suppresses remaining chunks after malformed chunk", test_receiver_suppresses_remaining_chunks_after_malformed_chunk);
    run("receiver rejects reordered binary chunks by crc", test_receiver_rejects_reordered_binary_chunks_by_crc);
    run("disconnect aborts only incomplete reception", test_disconnect_aborts_only_incomplete_reception);
    run("receiver reports end mismatch and crc mismatch", test_receiver_reports_end_mismatch_and_crc_mismatch);
    run("receiver accepts twenty second chunked transfer", test_receiver_accepts_twenty_second_chunked_transfer);
    run("completed and error status json are exact", test_completed_and_error_status_json_are_exact);
    run("audio network config requires ca certificate", test_audio_network_config_requires_ca_certificate);
    run("audio network config requires trusted time server", test_audio_network_config_requires_trusted_time_server);
    run("audio network config requires dns hostname", test_audio_network_config_requires_dns_hostname);
    run("reconnect backoff progression is capped", test_reconnect_backoff_progression_is_capped);
    run("websocket reconnect schedule backoff and recovery", test_websocket_reconnect_schedule_backs_off_and_recovers);
    run("websocket reconnect schedule survives millis wrap", test_websocket_reconnect_schedule_survives_millis_wrap);
}
