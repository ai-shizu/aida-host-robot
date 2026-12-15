#include <cmath>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>

#include "audio_stream.h"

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

AudioStreamMetadata makeMetadata(const char* id_text, std::uint32_t frame_count, std::uint32_t crc32) {
    AudioStreamMetadata metadata;
    expect(makeAudioStreamId(id_text, metadata.audio_id), "test audio id is valid");
    metadata.frame_count = frame_count;
    metadata.chunk_count = (frame_count + kChunkFrames - 1U) / kChunkFrames;
    metadata.chunk_frames = kChunkFrames;
    metadata.gain = 1.0f;
    metadata.crc32 = crc32;
    return metadata;
}

const std::uint8_t kGoldenPcm[] = {
    0x00, 0x00, 0xe8, 0x03, 0x18, 0xfc, 0xff, 0x7f, 0x00, 0x80,
    0x39, 0x30, 0xc7, 0xcf, 0x01, 0x00, 0xff, 0xff, 0x00, 0x00,
};
constexpr std::uint32_t kGoldenCrc32 = 0x14693f5cU;

void test_crc32_matches_shared_golden_vector() {
    expect(crc32Ieee(kGoldenPcm, sizeof(kGoldenPcm)) == kGoldenCrc32, "golden vector crc32 matches server contract");
}

void test_crc32_hex_parser_is_exact_lowercase_contract() {
    std::uint32_t parsed = 0;
    expect(parseCrc32Hex("14693f5c", parsed), "lowercase crc32 hex is accepted");
    expect(parsed == kGoldenCrc32, "crc32 hex decodes to the golden value");
    expect(!parseCrc32Hex("14693F5C", parsed), "uppercase crc32 hex is rejected");
    expect(!parseCrc32Hex("14693f5", parsed), "short crc32 hex is rejected");
    expect(!parseCrc32Hex("14693f5c00", parsed), "long crc32 hex is rejected");
    expect(!parseCrc32Hex("14693f5x", parsed), "non-hex crc32 text is rejected");
    expect(!parseCrc32Hex(nullptr, parsed), "null crc32 text is rejected");
}

void test_audio_id_contract_is_bounded_ascii() {
    AudioStreamId audio_id;
    expect(makeAudioStreamId("A9-_", audio_id), "allowed audio id characters are accepted");
    const std::string longest_valid(64, 'a');
    expect(makeAudioStreamId(longest_valid.c_str(), audio_id), "64 character audio id is accepted");
    const std::string too_long(65, 'a');
    expect(!makeAudioStreamId(too_long.c_str(), audio_id), "65 character audio id is rejected");
    expect(!makeAudioStreamId("", audio_id), "empty audio id is rejected");
    expect(!makeAudioStreamId("bad id", audio_id), "space in audio id is rejected");
    expect(!makeAudioStreamId("bad:id", audio_id), "colon in audio id is rejected");
    expect(!makeAudioStreamId("bad\xC3\xA9", audio_id), "non-ASCII audio id is rejected");

    std::int16_t storage[1]{};
    AudioStreamStore store(storage, 1);
    AudioStreamMetadata metadata = makeMetadata("valid", 1, 0);
    metadata.audio_id.bytes[0] = '!';
    AudioStreamError error = AudioStreamError::kNone;
    expect(!store.begin(metadata, &error), "invalid audio id inside metadata is rejected");
    expect(error == AudioStreamError::kInvalidAudioId, "audio id error is visible");
}

void test_metadata_validation_preserves_current_stream_on_invalid_start() {
    std::int16_t storage[10]{};
    AudioStreamStore store(storage, 10);
    AudioStreamError error = AudioStreamError::kNone;

    const AudioStreamMetadata valid = makeMetadata("valid", 10, kGoldenCrc32);
    expect(store.begin(valid, &error), "valid canonical metadata starts a stream");
    expect(store.state() == AudioStreamState::kReceiving, "valid start enters receiving state");

    AudioStreamMetadata invalid = valid;
    invalid.sample_rate_hz = 8000;
    expect(!store.begin(invalid, &error), "wrong sample rate is rejected");
    expect(error == AudioStreamError::kInvalidSampleRate, "wrong sample rate error is visible");
    expect(store.state() == AudioStreamState::kReceiving, "invalid start does not displace the active stream");

    invalid = valid;
    invalid.channels = 2;
    expect(!store.begin(invalid, &error), "stereo input is rejected");
    expect(error == AudioStreamError::kInvalidChannels, "stereo input error is visible");

    invalid = valid;
    invalid.frame_count = 0;
    invalid.chunk_count = 0;
    expect(!store.begin(invalid, &error), "zero frames are rejected");
    expect(error == AudioStreamError::kInvalidFrameCount, "zero frame error is visible");

    invalid = valid;
    invalid.frame_count = kMaxFrames + 1U;
    invalid.chunk_count = (invalid.frame_count + kChunkFrames - 1U) / kChunkFrames;
    expect(!store.begin(invalid, &error), "frames above the 20 second bound are rejected");
    expect(error == AudioStreamError::kInvalidFrameCount, "frame bound error is visible");

    invalid = valid;
    invalid.chunk_count += 1;
    expect(!store.begin(invalid, &error), "wrong chunk count is rejected");
    expect(error == AudioStreamError::kInvalidChunkCount, "chunk count error is visible");

    invalid = valid;
    invalid.chunk_frames = 512;
    invalid.chunk_count = (invalid.frame_count + invalid.chunk_frames - 1U) / invalid.chunk_frames;
    expect(!store.begin(invalid, &error), "non-contract chunk frames are rejected");
    expect(error == AudioStreamError::kInvalidChunkFrames, "chunk frames error is visible");

    invalid = valid;
    invalid.gain = -0.1f;
    expect(!store.begin(invalid, &error), "negative gain is rejected");
    expect(error == AudioStreamError::kInvalidGain, "negative gain error is visible");
    invalid.gain = kMaxGain + 0.1f;
    expect(!store.begin(invalid, &error), "gain above the bound is rejected");
    invalid.gain = NAN;
    expect(!store.begin(invalid, &error), "NaN gain is rejected");

    AudioStreamStore mute_store(storage, 10);
    AudioStreamMetadata muted = valid;
    muted.gain = 0.0f;
    expect(mute_store.begin(muted, &error), "zero gain is accepted by the server contract");

    invalid = valid;
    invalid.frame_count = 11;
    invalid.chunk_count = 1;
    expect(!store.begin(invalid, &error), "storage smaller than the stream is rejected");
    expect(error == AudioStreamError::kStorageTooSmall, "storage failure error is visible");
}

void test_chunk_sizes_and_finish_validation_are_exact() {
    AudioStreamStore ordering_store(nullptr, 0);
    AudioStreamError ordering_error = AudioStreamError::kNone;
    AudioStreamId ordering_id;
    expect(makeAudioStreamId("ordering", ordering_id), "ordering fixture id is valid");
    expect(!ordering_store.writeChunk(kGoldenPcm, sizeof(kGoldenPcm), &ordering_error), "binary before start is rejected");
    expect(ordering_error == AudioStreamError::kUnexpectedChunk, "unexpected binary error is visible");
    expect(!ordering_store.finish(ordering_id, 10, 1, kGoldenCrc32, &ordering_error), "end before start is rejected");
    expect(ordering_error == AudioStreamError::kUnexpectedEnd, "unexpected end error is visible");

    std::uint8_t pcm[(kChunkFrames + 1U) * 2U];
    for (std::size_t index = 0; index < sizeof(pcm); ++index) {
        pcm[index] = static_cast<std::uint8_t>((index * 37U + 11U) & 0xffU);
    }
    const std::uint32_t crc = crc32Ieee(pcm, sizeof(pcm));

    std::int16_t storage[kChunkFrames + 1U]{};
    AudioStreamStore store(storage, kChunkFrames + 1U);
    AudioStreamError error = AudioStreamError::kNone;
    const AudioStreamMetadata metadata = makeMetadata("chunked", kChunkFrames + 1U, crc);
    expect(store.begin(metadata, &error), "chunked stream starts");
    expect(store.writeChunk(pcm, kChunkFrames * 2U, &error), "full first chunk is accepted");
    expect(store.writeChunk(pcm + kChunkFrames * 2U, 2, &error), "short final chunk is accepted");
    expect(store.finish(metadata.audio_id, metadata.frame_count, metadata.chunk_count, crc, &error), "complete chunked stream finishes");
    expect(store.state() == AudioStreamState::kReady, "finished stream is queued for playback");

    AudioStreamStore wrong_size_store(storage, kChunkFrames + 1U);
    expect(wrong_size_store.begin(metadata, &error), "wrong-size stream starts");
    expect(!wrong_size_store.writeChunk(pcm, 2, &error), "short non-final chunk is rejected");
    expect(error == AudioStreamError::kChunkSizeMismatch, "chunk size error is visible");

    AudioStreamStore incomplete_store(storage, kChunkFrames + 1U);
    expect(incomplete_store.begin(metadata, &error), "incomplete stream starts");
    expect(!incomplete_store.finish(metadata.audio_id, metadata.frame_count, metadata.chunk_count, crc, &error), "end before chunks is rejected");
    expect(error == AudioStreamError::kIncompleteStream, "incomplete stream error is visible");

    AudioStreamStore crc_store(storage, kChunkFrames + 1U);
    expect(crc_store.begin(metadata, &error), "crc stream starts");
    expect(crc_store.writeChunk(pcm, kChunkFrames * 2U, &error), "crc first chunk accepted");
    expect(crc_store.writeChunk(pcm + kChunkFrames * 2U, 2, &error), "crc final chunk accepted");
    expect(!crc_store.finish(metadata.audio_id, metadata.frame_count, metadata.chunk_count, crc ^ 1U, &error), "wrong end crc is rejected");
    expect(error == AudioStreamError::kCrcMismatch, "crc error is visible");

    AudioStreamStore count_store(storage, kChunkFrames + 1U);
    expect(count_store.begin(metadata, &error), "count stream starts");
    expect(count_store.writeChunk(pcm, kChunkFrames * 2U, &error), "count first chunk accepted");
    expect(count_store.writeChunk(pcm + kChunkFrames * 2U, 2, &error), "count final chunk accepted");
    expect(!count_store.finish(metadata.audio_id, metadata.frame_count + 1U, metadata.chunk_count, crc, &error), "wrong end frame count is rejected");
    expect(error == AudioStreamError::kEndCountMismatch, "end count error is visible");

    AudioStreamStore wrong_id_store(storage, kChunkFrames + 1U);
    expect(wrong_id_store.begin(metadata, &error), "wrong-id stream starts");
    expect(wrong_id_store.writeChunk(pcm, kChunkFrames * 2U, &error), "wrong-id first chunk accepted");
    expect(wrong_id_store.writeChunk(pcm + kChunkFrames * 2U, 2, &error), "wrong-id final chunk accepted");
    AudioStreamId wrong_id;
    expect(makeAudioStreamId("other", wrong_id), "wrong-id fixture is valid");
    expect(!wrong_id_store.finish(wrong_id, metadata.frame_count, metadata.chunk_count, crc, &error), "wrong end audio id is rejected");
    expect(error == AudioStreamError::kEndAudioIdMismatch, "end audio id error is visible");
    expect(wrong_id_store.state() == AudioStreamState::kIdle, "wrong end audio id aborts the malformed stream");
}

void test_golden_stream_peek_consume_and_completion_behavior() {
    std::int16_t storage[10]{};
    AudioStreamStore store(storage, 10);
    AudioStreamError error = AudioStreamError::kNone;
    const AudioStreamMetadata metadata = makeMetadata("golden", 10, kGoldenCrc32);

    expect(store.begin(metadata, &error), "golden stream starts");
    expect(store.writeChunk(kGoldenPcm, sizeof(kGoldenPcm), &error), "golden chunk is accepted");
    expect(store.finish(metadata.audio_id, 10, 1, kGoldenCrc32, &error), "golden stream validates");
    expect(store.startPlayback(), "queued stream starts playback");

    std::int16_t stereo[20]{};
    expect(store.peekStereo(stereo, 10) == 10, "first peek renders the whole golden stream");
    expect(stereo[0] == 0 && stereo[1] == 0, "first mono frame is duplicated");
    expect(stereo[2] == 1000 && stereo[3] == 1000, "positive frame is duplicated");
    expect(stereo[4] == -1000 && stereo[5] == -1000, "negative frame is duplicated");
    expect(stereo[6] == 32767 && stereo[7] == 32767, "positive full scale is preserved");
    expect(stereo[8] == -32768 && stereo[9] == -32768, "negative full scale is preserved");
    expect(store.playbackPositionFrames() == 0, "peek does not consume frames");
    expect(store.peekStereo(stereo, 10) == 10, "second peek observes the same frames");

    store.consume(3);
    expect(store.playbackPositionFrames() == 3, "consume advances the playback position");
    expect(store.peekStereo(stereo, 2) == 2, "peek after consume starts at the current frame");
    expect(stereo[0] == 32767 && stereo[2] == -32768, "consumed playback order is preserved");
    store.consume(2);
    store.consume(5);

    AudioPlaybackCompletion completion;
    expect(store.takeCompletion(&completion), "completed stream reports completion");
    expect(audioStreamIdEquals(completion.audio_id, metadata.audio_id), "completion keeps the audio id");
    expect(completion.frames_played == 10, "completion reports all played frames");
    expect(completion.underrun_count == 0, "fully buffered playback has no stream underrun");
    expect(!store.takeCompletion(&completion), "completion is delivered once");
    expect(store.peekStereo(stereo, 1) == 0, "completed stream cannot be replayed");
}

void test_gain_rendering_is_bounded() {
    const std::uint8_t pcm[] = {
        0xe8, 0x03, 0x18, 0xfc, 0xff, 0x7f, 0x00, 0x80,
    };
    const std::uint32_t crc = crc32Ieee(pcm, sizeof(pcm));
    std::int16_t storage[4]{};
    AudioStreamStore store(storage, 4);
    AudioStreamError error = AudioStreamError::kNone;
    AudioStreamMetadata metadata = makeMetadata("gain", 4, crc);
    metadata.gain = 0.5f;

    expect(store.begin(metadata, &error), "gain stream starts");
    expect(store.writeChunk(pcm, sizeof(pcm), &error), "gain chunk is accepted");
    expect(store.finish(metadata.audio_id, 4, 1, crc, &error), "gain stream validates");
    expect(store.startPlayback(), "gain stream starts playback");

    std::int16_t stereo[8]{};
    expect(store.peekStereo(stereo, 4) == 4, "gain stream renders");
    expect(stereo[0] == 500, "positive gain scales samples");
    expect(stereo[2] == -500, "negative gain scales samples");
    expect(stereo[4] == 16384, "positive full scale is rounded symmetrically");
    expect(stereo[6] == -16384, "negative full scale is rounded symmetrically");
}

void test_valid_start_replaces_playing_stream_but_invalid_start_does_not() {
    const std::uint8_t first_pcm[] = {1, 0, 2, 0, 3, 0, 4, 0};
    const std::uint32_t first_crc = crc32Ieee(first_pcm, sizeof(first_pcm));
    std::int16_t storage[10]{};
    AudioStreamStore store(storage, 10);
    AudioStreamError error = AudioStreamError::kNone;

    const AudioStreamMetadata first = makeMetadata("first", 4, first_crc);
    expect(store.begin(first, &error), "first stream starts");
    expect(store.writeChunk(first_pcm, sizeof(first_pcm), &error), "first chunk accepted");
    expect(store.finish(first.audio_id, 4, 1, first_crc, &error), "first stream validates");
    expect(store.startPlayback(), "first stream plays");
    store.consume(1);

    const AudioStreamMetadata replacement = makeMetadata("replacement", 10, kGoldenCrc32);
    expect(store.begin(replacement, &error), "valid replacement start is accepted");
    expect(store.state() == AudioStreamState::kReceiving, "valid replacement supersedes playing stream");
    expect(store.writeChunk(kGoldenPcm, sizeof(kGoldenPcm), &error), "replacement chunk accepted");
    expect(store.finish(replacement.audio_id, 10, 1, kGoldenCrc32, &error), "replacement validates");
    expect(store.startPlayback(), "replacement plays");

    AudioStreamMetadata invalid = replacement;
    invalid.channels = 2;
    expect(!store.begin(invalid, &error), "invalid start during playback is rejected");
    expect(store.state() == AudioStreamState::kPlaying, "invalid replacement leaves playback intact");

    std::int16_t stereo[4]{};
    expect(store.peekStereo(stereo, 2) == 2, "replacement stream still renders after invalid start");
    expect(stereo[0] == 0 && stereo[2] == 1000, "replacement frames are the new stream");
}

}  // namespace

void run_audio_stream_tests() {
    run("crc32 matches shared golden vector", test_crc32_matches_shared_golden_vector);
    run("crc32 hex parser is exact lowercase contract", test_crc32_hex_parser_is_exact_lowercase_contract);
    run("audio id contract is bounded ascii", test_audio_id_contract_is_bounded_ascii);
    run("metadata validation preserves stream on invalid start", test_metadata_validation_preserves_current_stream_on_invalid_start);
    run("chunk sizes and finish validation are exact", test_chunk_sizes_and_finish_validation_are_exact);
    run("golden stream peek consume and completion behavior", test_golden_stream_peek_consume_and_completion_behavior);
    run("gain rendering is bounded", test_gain_rendering_is_bounded);
    run("valid start replaces playback but invalid start does not", test_valid_start_replaces_playing_stream_but_invalid_start_does_not);
}
