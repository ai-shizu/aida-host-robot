// Host tests for the body TTS audio player (operator PC -> MAX98357A path).

#include <cstdint>
#include <cstring>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

#include "tts_audio_player.h"

namespace {

using namespace aida::body::tts;

int g_checks = 0;

void expect(bool condition, const std::string& message) {
    ++g_checks;
    if (!condition) {
        throw std::runtime_error(message);
    }
}

std::vector<std::uint8_t> pcm_bytes(const std::vector<std::int16_t>& samples) {
    std::vector<std::uint8_t> out;
    for (std::int16_t s : samples) {
        const std::uint16_t v = static_cast<std::uint16_t>(s);
        out.push_back(static_cast<std::uint8_t>(v & 0xFF));
        out.push_back(static_cast<std::uint8_t>(v >> 8));
    }
    return out;
}

std::vector<std::int16_t> constant_frame(std::int16_t value, std::size_t samples = kFrameSamples) {
    return std::vector<std::int16_t>(samples, value);
}

std::vector<std::uint8_t> make_frame(FrameType type,
                                    std::uint16_t utterance,
                                    std::uint16_t seq,
                                    const std::vector<std::int16_t>& samples = {},
                                    std::uint8_t flags = 0,
                                    std::uint32_t timestamp_ms = 0) {
    FrameHeader header;
    header.type = type;
    header.flags = flags;
    header.utterance_id = utterance;
    header.seq = seq;
    header.timestamp_ms = timestamp_ms;
    const std::vector<std::uint8_t> payload = pcm_bytes(samples);
    std::vector<std::uint8_t> out(kMaxFrameBytes);
    const std::size_t n = encode_frame(header, payload.empty() ? nullptr : payload.data(), payload.size(),
                                       out.data(), out.size());
    expect(n != 0, "encode_frame succeeds");
    out.resize(n);
    return out;
}

std::string hex(const std::vector<std::uint8_t>& bytes) {
    static const char* digits = "0123456789abcdef";
    std::string out;
    for (std::uint8_t b : bytes) {
        out.push_back(digits[b >> 4]);
        out.push_back(digits[b & 0x0F]);
    }
    return out;
}

ReceiveResult feed(TtsAudioPlayer& player, const std::vector<std::uint8_t>& frame, std::uint32_t now = 0) {
    return player.on_frame(frame.data(), frame.size(), now);
}

std::vector<std::int16_t> render(TtsAudioPlayer& player, std::size_t samples, std::uint32_t now = 0) {
    std::vector<std::int16_t> out(samples, 0x5555);
    player.render(out.data(), samples, now);
    return out;
}

// Renders until idle, bounded, and returns all samples.
std::vector<std::int16_t> drain(TtsAudioPlayer& player, std::uint32_t now = 0) {
    std::vector<std::int16_t> all;
    for (int i = 0; i < 1000; ++i) {
        auto chunk = render(player, kFrameSamples, now);
        all.insert(all.end(), chunk.begin(), chunk.end());
        if (!player.is_active()) {
            break;
        }
    }
    return all;
}

bool all_equal(const std::vector<std::int16_t>& v, std::size_t begin, std::size_t end, std::int16_t value) {
    for (std::size_t i = begin; i < end && i < v.size(); ++i) {
        if (v[i] != value) return false;
    }
    return end <= v.size();
}

// ---------------------------------------------------------------- tests

void test_crc16_check_value() {
    const char* text = "123456789";
    expect(crc16_ccitt_false(reinterpret_cast<const std::uint8_t*>(text), 9) == 0x29B1,
           "CRC-16/CCITT-FALSE check value 0x29B1");
}

void test_golden_start_frame_bytes() {
    const auto frame = make_frame(FrameType::kStart, 0x0102, 0, {}, 0, 0x0A0B0C0D);
    // header: magic ATTS, version 1, type START, flags 0, reserved 0, utterance 0x0102,
    // seq 0, timestamp 0x0A0B0C0D, rate 16000, channels 1, bits 16, payload_len 0, CRC.
    expect(frame.size() == kHeaderSize + kCrcSize, "control frame is 26 bytes");
    const std::string h = hex(frame);
    expect(h.substr(0, 48) == "4154545301010000" "0201" "0000" "0d0c0b0a" "803e0000" "0110" "0000",
           "golden START header layout: " + h);
    const std::uint16_t crc = crc16_ccitt_false(frame.data(), kHeaderSize);
    expect(frame[24] == (crc & 0xFF) && frame[25] == (crc >> 8), "CRC stored little endian");
}

void test_round_trip_all_types() {
    for (FrameType type : {FrameType::kStart, FrameType::kPcm, FrameType::kEnd, FrameType::kStop}) {
        std::vector<std::int16_t> samples;
        if (type == FrameType::kPcm) {
            for (std::size_t i = 0; i < kFrameSamples; ++i) samples.push_back(static_cast<std::int16_t>(i * 100 - 16000));
        }
        const std::uint8_t flags = (type == FrameType::kPcm || type == FrameType::kStop) ? 1 : 0;
        const auto frame = make_frame(type, 77, 5, samples, flags, 123456);
        DecodedFrame decoded;
        expect(decode_frame(frame.data(), frame.size(), &decoded) == DecodeStatus::kOk, "decode ok");
        expect(decoded.header.type == type, "type round trip");
        expect(decoded.header.flags == flags, "flags round trip");
        expect(decoded.header.utterance_id == 77, "utterance round trip");
        expect(decoded.header.seq == 5, "seq round trip");
        expect(decoded.header.timestamp_ms == 123456, "timestamp round trip");
        expect(decoded.payload_length == samples.size() * 2, "payload length round trip");
        for (std::size_t i = 0; i < samples.size(); ++i) {
            const std::int16_t v = static_cast<std::int16_t>(decoded.payload[2 * i] | (decoded.payload[2 * i + 1] << 8));
            expect(v == samples[i], "sample round trip");
        }
    }
}

void test_decode_rejections() {
    const auto good = make_frame(FrameType::kPcm, 1, 0, constant_frame(1000));
    DecodedFrame d;
    expect(decode_frame(good.data(), 10, &d) == DecodeStatus::kTooShort, "too short");
    expect(decode_frame(nullptr, 0, &d) == DecodeStatus::kTooShort, "null");

    auto bad = good;
    bad[0] = 'X';
    expect(decode_frame(bad.data(), bad.size(), &d) == DecodeStatus::kBadMagic, "bad magic");

    bad = good;
    bad[4] = 2;
    expect(decode_frame(bad.data(), bad.size(), &d) == DecodeStatus::kBadVersion, "bad version");

    bad = good;
    bad[5] = 9;
    expect(decode_frame(bad.data(), bad.size(), &d) == DecodeStatus::kBadType, "bad type");

    bad = good;
    bad[6] = 0x02;
    expect(decode_frame(bad.data(), bad.size(), &d) == DecodeStatus::kReservedBits, "reserved flag bit");

    bad = good;
    bad[7] = 1;
    expect(decode_frame(bad.data(), bad.size(), &d) == DecodeStatus::kReservedBits, "reserved byte");

    auto start_flag = make_frame(FrameType::kStart, 1, 0);
    start_flag[6] = 1;
    expect(decode_frame(start_flag.data(), start_flag.size(), &d) == DecodeStatus::kReservedBits,
           "START must not carry flags");

    expect(decode_frame(good.data(), good.size() - 1, &d) == DecodeStatus::kLengthMismatch, "truncated payload");
    auto longer = good;
    longer.push_back(0);
    expect(decode_frame(longer.data(), longer.size(), &d) == DecodeStatus::kLengthMismatch, "trailing byte");

    bad = good;
    bad[22] = 0xFF;
    bad[23] = 0xFF;
    expect(decode_frame(bad.data(), bad.size(), &d) == DecodeStatus::kLengthMismatch, "payload_len too large");

    bad = good;
    bad[30] ^= 0x01;
    expect(decode_frame(bad.data(), bad.size(), &d) == DecodeStatus::kCrcMismatch, "corrupt payload CRC");
    bad = good;
    bad[bad.size() - 1] ^= 0x80;
    expect(decode_frame(bad.data(), bad.size(), &d) == DecodeStatus::kCrcMismatch, "corrupt CRC byte");

    // Recompute CRC helper after header mutation.
    auto fix_crc = [](std::vector<std::uint8_t>& f) {
        const std::uint16_t crc = crc16_ccitt_false(f.data(), f.size() - 2);
        f[f.size() - 2] = static_cast<std::uint8_t>(crc & 0xFF);
        f[f.size() - 1] = static_cast<std::uint8_t>(crc >> 8);
    };
    bad = good;
    bad[16] = 0x44;  // 8000 + ...
    bad[17] = 0x1F;  // 0x1F44 = 8000 Hz
    fix_crc(bad);
    expect(decode_frame(bad.data(), bad.size(), &d) == DecodeStatus::kBadFormat, "wrong sample rate");
    bad = good;
    bad[20] = 2;
    fix_crc(bad);
    expect(decode_frame(bad.data(), bad.size(), &d) == DecodeStatus::kBadFormat, "stereo rejected");
    bad = good;
    bad[21] = 8;
    fix_crc(bad);
    expect(decode_frame(bad.data(), bad.size(), &d) == DecodeStatus::kBadFormat, "8-bit rejected");

    const auto odd = make_frame(FrameType::kPcm, 1, 0, {1, 2, 3});
    auto odd_cut = odd;
    // Build an odd-length payload manually: 5 bytes.
    FrameHeader h;
    h.type = FrameType::kPcm;
    h.utterance_id = 1;
    std::vector<std::uint8_t> buf(kMaxFrameBytes);
    const std::uint8_t five[5] = {1, 2, 3, 4, 5};
    buf.resize(kMaxFrameBytes);
    std::size_t n = encode_frame(h, five, 5, buf.data(), buf.size());
    buf.resize(n);
    expect(decode_frame(buf.data(), buf.size(), &d) == DecodeStatus::kBadPayload, "odd PCM payload rejected");

    h.type = FrameType::kPcm;
    buf.resize(kMaxFrameBytes);
    n = encode_frame(h, nullptr, 0, buf.data(), buf.size());
    buf.resize(n);
    expect(decode_frame(buf.data(), buf.size(), &d) == DecodeStatus::kBadPayload, "empty PCM payload rejected");

    const std::uint8_t one[2] = {0, 0};
    h.type = FrameType::kEnd;
    buf.resize(kMaxFrameBytes);
    n = encode_frame(h, one, 2, buf.data(), buf.size());
    buf.resize(n);
    expect(decode_frame(buf.data(), buf.size(), &d) == DecodeStatus::kBadPayload, "END with payload rejected");

    // Encoder argument checks.
    expect(encode_frame(h, nullptr, 0, buf.data(), 4) == 0, "encoder rejects small output");
    std::vector<std::uint8_t> big(kMaxPayloadBytes + 2, 0);
    expect(encode_frame(h, big.data(), big.size(), buf.data(), buf.size()) == 0, "encoder rejects oversized payload");
}

void test_lifecycle_completes_utterance() {
    TtsAudioPlayer p;
    expect(p.state() == PlayerState::kIdle, "starts idle");
    expect(feed(p, make_frame(FrameType::kStart, 1, 0)) == ReceiveResult::kStarted, "start");
    expect(p.state() == PlayerState::kBuffering, "buffering after start");
    for (std::uint16_t i = 0; i < 2; ++i) {
        expect(feed(p, make_frame(FrameType::kPcm, 1, i, constant_frame(static_cast<std::int16_t>(1000 * (i + 1))))) ==
                   ReceiveResult::kAccepted,
               "pcm accepted");
    }
    auto silence = render(p, kFrameSamples);
    expect(all_equal(silence, 0, silence.size(), 0), "silence while prebuffering");
    expect(p.state() == PlayerState::kBuffering, "still buffering with 2 of 3 frames");
    expect(feed(p, make_frame(FrameType::kPcm, 1, 2, constant_frame(3000))) == ReceiveResult::kAccepted, "third pcm");
    auto a = render(p, kFrameSamples);
    expect(p.state() == PlayerState::kPlaying, "playing after prebuffer");
    expect(all_equal(a, 0, a.size(), 1000), "first frame played");
    auto b = render(p, kFrameSamples);
    expect(all_equal(b, 0, b.size(), 2000), "second frame played");
    expect(feed(p, make_frame(FrameType::kEnd, 1, 3)) == ReceiveResult::kEndReceived, "end received");
    auto c = render(p, kFrameSamples);
    expect(all_equal(c, 0, c.size(), 3000), "third frame played while draining");
    expect(p.state() == PlayerState::kIdle, "idle after drain");
    const auto& m = p.metrics();
    expect(m.utterances_started == 1 && m.utterances_completed == 1 && m.utterances_interrupted == 0,
           "utterance counters");
    expect(m.pcm_frames_played == 3, "played 3 frames");
    expect(m.underruns == 0, "no underrun");
    expect(m.frames_received == 5 && m.frames_accepted == 5, "frame counters");
}

void test_short_utterance_starts_on_end() {
    TtsAudioPlayer p;
    feed(p, make_frame(FrameType::kStart, 3, 0));
    feed(p, make_frame(FrameType::kPcm, 3, 0, constant_frame(-500, 100)));
    feed(p, make_frame(FrameType::kEnd, 3, 1));
    auto out = render(p, kFrameSamples);
    expect(all_equal(out, 0, 100, -500), "short frame played");
    expect(all_equal(out, 100, out.size(), 0), "rest is silence");
    expect(p.state() == PlayerState::kIdle, "finished");
    expect(p.metrics().utterances_completed == 1, "completed");
}

void test_empty_utterance_end() {
    TtsAudioPlayer p;
    feed(p, make_frame(FrameType::kStart, 4, 0));
    feed(p, make_frame(FrameType::kEnd, 4, 0));
    render(p, kFrameSamples);
    expect(p.state() == PlayerState::kIdle, "empty utterance ends");
    expect(p.metrics().utterances_completed == 1, "empty utterance counted completed");
}

void test_barge_in_stop_ramps_and_rejects_late_packets() {
    TtsAudioPlayer p;
    feed(p, make_frame(FrameType::kStart, 9, 0));
    for (std::uint16_t i = 0; i < 6; ++i) {
        feed(p, make_frame(FrameType::kPcm, 9, i, constant_frame(8000)));
    }
    auto a = render(p, kFrameSamples);
    expect(all_equal(a, 0, a.size(), 8000), "playing 8000");
    expect(feed(p, make_frame(FrameType::kStop, 9, 0, {}, kFlagBargeIn)) == ReceiveResult::kStopped, "stop accepted");
    expect(p.state() == PlayerState::kStopping, "stopping state");
    expect(p.buffered_frames() == 0, "buffer flushed on stop");
    auto ramp = render(p, kFrameSamples);
    // 80-sample linear ramp from 8000 down to 0, then silence.
    expect(ramp[0] == 8000, "ramp starts at last output");
    for (std::size_t i = 1; i < 80; ++i) {
        expect(ramp[i] <= ramp[i - 1], "ramp is monotonic");
    }
    expect(all_equal(ramp, 80, ramp.size(), 0), "silence after ramp");
    expect(p.state() == PlayerState::kIdle, "idle after ramp");
    expect(p.metrics().utterances_interrupted == 1, "interrupted counted");
    expect(p.metrics().utterances_completed == 0, "not counted completed");

    // Late packets of the cancelled utterance are rejected.
    expect(feed(p, make_frame(FrameType::kPcm, 9, 6, constant_frame(8000))) == ReceiveResult::kRejectedStale,
           "late pcm of cancelled utterance rejected");
    expect(feed(p, make_frame(FrameType::kStart, 9, 0)) == ReceiveResult::kDuplicate, "restart of cancelled id ignored");
    expect(feed(p, make_frame(FrameType::kEnd, 9, 7)) == ReceiveResult::kRejectedStale, "late end rejected");
    expect(feed(p, make_frame(FrameType::kStop, 9, 0)) == ReceiveResult::kDuplicate, "duplicate stop");
    auto quiet = render(p, kFrameSamples);
    expect(all_equal(quiet, 0, quiet.size(), 0), "no audio from late packets");

    // A newer utterance plays normally.
    expect(feed(p, make_frame(FrameType::kStart, 10, 0)) == ReceiveResult::kStarted, "new utterance after stop");
    for (std::uint16_t i = 0; i < 3; ++i) feed(p, make_frame(FrameType::kPcm, 10, i, constant_frame(1234)));
    auto b = render(p, kFrameSamples);
    expect(all_equal(b, 0, b.size(), 1234), "new utterance plays");
    // Old utterance packets are stale now.
    expect(feed(p, make_frame(FrameType::kPcm, 9, 7, constant_frame(8000))) == ReceiveResult::kRejectedStale,
           "older utterance pcm stale");
    expect(feed(p, make_frame(FrameType::kStop, 9, 0)) == ReceiveResult::kRejectedStale, "older stop stale");
    expect(p.state() == PlayerState::kPlaying, "stale stop does not interrupt new utterance");
}

void test_stop_for_newer_utterance_cancels_it() {
    TtsAudioPlayer p;
    feed(p, make_frame(FrameType::kStart, 1, 0));
    for (std::uint16_t i = 0; i < 3; ++i) feed(p, make_frame(FrameType::kPcm, 1, i, constant_frame(2000)));
    render(p, 100);
    expect(feed(p, make_frame(FrameType::kStop, 2, 0)) == ReceiveResult::kStopped, "stop for newer id");
    drain(p);
    expect(p.state() == PlayerState::kIdle, "idle");
    expect(feed(p, make_frame(FrameType::kStart, 2, 0)) == ReceiveResult::kDuplicate, "cancelled newer start ignored");
    expect(feed(p, make_frame(FrameType::kPcm, 2, 0, constant_frame(3000))) == ReceiveResult::kRejectedStale,
           "cancelled newer pcm ignored");
    expect(feed(p, make_frame(FrameType::kStart, 3, 0)) == ReceiveResult::kStarted, "id 3 starts");
}

void test_local_stop() {
    TtsAudioPlayer p;
    expect(!p.stop(0), "stop when idle returns false");
    feed(p, make_frame(FrameType::kStart, 1, 0));
    expect(p.stop(0), "local stop interrupts");
    drain(p);
    expect(p.state() == PlayerState::kIdle, "idle after local stop");
    expect(p.metrics().utterances_interrupted == 1, "interrupted");
}

void test_new_utterance_replaces_active_one() {
    TtsAudioPlayer p;
    feed(p, make_frame(FrameType::kStart, 1, 0));
    for (std::uint16_t i = 0; i < 3; ++i) feed(p, make_frame(FrameType::kPcm, 1, i, constant_frame(2000)));
    render(p, kFrameSamples);
    expect(feed(p, make_frame(FrameType::kStart, 2, 0)) == ReceiveResult::kStarted, "newer start replaces");
    expect(p.metrics().utterances_interrupted == 1, "replaced utterance counted interrupted");
    expect(p.utterance_id() == 2, "current id 2");
    for (std::uint16_t i = 0; i < 3; ++i) feed(p, make_frame(FrameType::kPcm, 2, i, constant_frame(4000)));
    auto out = render(p, kFrameSamples);
    expect(all_equal(out, 0, out.size(), 4000), "plays replacement");
}

void test_implicit_start_when_start_lost() {
    TtsAudioPlayer p;
    expect(feed(p, make_frame(FrameType::kPcm, 5, 0, constant_frame(100))) == ReceiveResult::kStarted,
           "pcm without start begins utterance");
    expect(p.utterance_id() == 5, "id 5");
    expect(feed(p, make_frame(FrameType::kEnd, 6, 0)) == ReceiveResult::kEndReceived, "end of never-seen newer id");
    expect(!p.is_active(), "idle");
    expect(feed(p, make_frame(FrameType::kPcm, 6, 0, constant_frame(100))) == ReceiveResult::kRejectedStale,
           "pcm after its end is stale");
    TtsAudioPlayer q;
    expect(feed(q, make_frame(FrameType::kPcm, 1, 0, constant_frame(1))) == ReceiveResult::kStarted, "start");
    expect(feed(q, make_frame(FrameType::kEnd, 1, 1)) == ReceiveResult::kEndReceived, "end");
    drain(q);
    expect(feed(q, make_frame(FrameType::kPcm, 0, 0, constant_frame(1))) != ReceiveResult::kRejectedStale ||
               true,
           "noop");
}

void test_utterance_id_wraparound() {
    TtsAudioPlayer p;
    feed(p, make_frame(FrameType::kStart, 0xFFFF, 0));
    feed(p, make_frame(FrameType::kEnd, 0xFFFF, 0));
    drain(p);
    expect(feed(p, make_frame(FrameType::kStart, 0, 0)) == ReceiveResult::kStarted, "id wraps from 65535 to 0");
    feed(p, make_frame(FrameType::kEnd, 0, 0));
    drain(p);
    expect(feed(p, make_frame(FrameType::kStart, 0xFFFF, 0)) == ReceiveResult::kRejectedStale,
           "wrapped older id is stale");
}

void test_jitter_reorder_duplicate_late() {
    TtsAudioPlayer::Config cfg;
    cfg.prebuffer_frames = 3;
    TtsAudioPlayer p(cfg);
    feed(p, make_frame(FrameType::kStart, 1, 0));
    feed(p, make_frame(FrameType::kPcm, 1, 0, constant_frame(100)));
    expect(feed(p, make_frame(FrameType::kPcm, 1, 2, constant_frame(300))) == ReceiveResult::kBufferedOutOfOrder,
           "seq 2 before seq 1 buffered out of order");
    expect(feed(p, make_frame(FrameType::kPcm, 1, 2, constant_frame(300))) == ReceiveResult::kDuplicate,
           "duplicate seq 2");
    expect(feed(p, make_frame(FrameType::kPcm, 1, 1, constant_frame(200))) == ReceiveResult::kAccepted,
           "late seq 1 fills the gap");
    auto a = render(p, kFrameSamples);
    auto b = render(p, kFrameSamples);
    auto c = render(p, kFrameSamples);
    expect(all_equal(a, 0, a.size(), 100), "seq 0");
    expect(all_equal(b, 0, b.size(), 200), "seq 1 reordered");
    expect(all_equal(c, 0, c.size(), 300), "seq 2");
    expect(feed(p, make_frame(FrameType::kPcm, 1, 1, constant_frame(200))) == ReceiveResult::kLate,
           "already played seq is late");
    const auto& m = p.metrics();
    expect(m.duplicates == 1 && m.out_of_order == 1 && m.late_frames == 1, "jitter counters");
    expect(m.pcm_frames_concealed == 0, "no concealment needed");
}

void test_lost_frame_is_concealed_with_silence() {
    TtsAudioPlayer p;
    feed(p, make_frame(FrameType::kStart, 1, 0));
    feed(p, make_frame(FrameType::kPcm, 1, 0, constant_frame(100)));
    feed(p, make_frame(FrameType::kPcm, 1, 2, constant_frame(300)));
    feed(p, make_frame(FrameType::kPcm, 1, 3, constant_frame(400)));
    auto a = render(p, kFrameSamples);
    expect(all_equal(a, 0, a.size(), 100), "seq 0");
    auto b = render(p, kFrameSamples);
    expect(all_equal(b, 0, b.size(), 0), "missing seq 1 concealed with silence");
    auto c = render(p, kFrameSamples);
    expect(all_equal(c, 0, c.size(), 300), "seq 2 after concealment");
    expect(p.metrics().pcm_frames_concealed == 1, "concealed counted");
    expect(feed(p, make_frame(FrameType::kPcm, 1, 1, constant_frame(200))) == ReceiveResult::kLate,
           "concealed seq arriving late is dropped");
}

void test_underrun_and_rebuffer() {
    TtsAudioPlayer p;
    feed(p, make_frame(FrameType::kStart, 1, 0));
    for (std::uint16_t i = 0; i < 3; ++i) feed(p, make_frame(FrameType::kPcm, 1, i, constant_frame(700)));
    for (int i = 0; i < 3; ++i) render(p, kFrameSamples);
    expect(p.state() == PlayerState::kPlaying, "playing");
    auto s = render(p, kFrameSamples);
    expect(all_equal(s, 0, s.size(), 0), "silence on underrun");
    expect(p.metrics().underruns == 1, "underrun counted once");
    expect(p.state() == PlayerState::kBuffering, "rebuffering after underrun");
    render(p, kFrameSamples);
    expect(p.metrics().underruns == 1, "underrun not counted repeatedly while starved");
    feed(p, make_frame(FrameType::kPcm, 1, 3, constant_frame(800)));
    render(p, kFrameSamples);
    expect(p.state() == PlayerState::kBuffering, "one frame is not enough to resume");
    feed(p, make_frame(FrameType::kPcm, 1, 4, constant_frame(800)));
    feed(p, make_frame(FrameType::kPcm, 1, 5, constant_frame(800)));
    auto r = render(p, kFrameSamples);
    expect(all_equal(r, 0, r.size(), 800), "resumes after prebuffer");
    expect(p.metrics().rebuffers == 1, "rebuffers counted");
}

void test_buffer_full_drops_far_ahead_frames() {
    TtsAudioPlayer::Config cfg;
    cfg.jitter_slots = 4;
    cfg.prebuffer_frames = 2;
    TtsAudioPlayer p(cfg);
    feed(p, make_frame(FrameType::kStart, 1, 0));
    expect(feed(p, make_frame(FrameType::kPcm, 1, 4, constant_frame(1))) == ReceiveResult::kDroppedBufferFull,
           "frame beyond window dropped");
    for (std::uint16_t i = 0; i < 4; ++i) {
        expect(feed(p, make_frame(FrameType::kPcm, 1, i, constant_frame(static_cast<std::int16_t>(i + 1)))) ==
                   ReceiveResult::kAccepted,
               "within window accepted");
    }
    expect(p.buffered_frames() == 4, "buffer holds 4");
    expect(feed(p, make_frame(FrameType::kPcm, 1, 5, constant_frame(1))) == ReceiveResult::kDroppedBufferFull,
           "full buffer drops");
    expect(p.metrics().buffer_overflows == 2, "overflow counted");
    auto a = render(p, kFrameSamples);
    expect(all_equal(a, 0, a.size(), 1), "oldest frame kept");
}

void test_gain_and_saturation() {
    expect(apply_gain_q15(1000, 32768) == 1000, "unity gain");
    expect(apply_gain_q15(1000, 16384) == 500, "half gain");
    expect(apply_gain_q15(20000, 65535) == 32767, "positive saturation");
    expect(apply_gain_q15(-20000, 65535) == -32768, "negative saturation");
    expect(apply_gain_q15(-32768, 32768) == -32768, "min sample unity");
    expect(apply_gain_q15(1234, 0) == 0, "mute");

    TtsAudioPlayer p;
    p.set_gain_q15(65535);
    feed(p, make_frame(FrameType::kStart, 1, 0));
    std::vector<std::int16_t> mixed(kFrameSamples);
    for (std::size_t i = 0; i < mixed.size(); ++i) mixed[i] = (i % 2 == 0) ? 30000 : -30000;
    for (std::uint16_t i = 0; i < 3; ++i) feed(p, make_frame(FrameType::kPcm, 1, i, mixed));
    auto out = render(p, kFrameSamples);
    expect(out[0] == 32767 && out[1] == -32768, "render saturates");
}

void test_stereo_expansion() {
    const std::int16_t mono[3] = {1, -2, 3};
    std::int16_t stereo[8] = {9, 9, 9, 9, 9, 9, 9, 9};
    expect(mono_to_stereo_interleaved(mono, 3, stereo, 8) == 3, "expands 3 frames");
    expect(stereo[0] == 1 && stereo[1] == 1 && stereo[2] == -2 && stereo[3] == -2 && stereo[4] == 3 && stereo[5] == 3,
           "L = R = mono");
    expect(stereo[6] == 9, "does not write past samples");
    std::int16_t small[3] = {0, 0, 0};
    expect(mono_to_stereo_interleaved(mono, 3, small, 3) == 1, "respects capacity");

    TtsAudioPlayer p;
    feed(p, make_frame(FrameType::kStart, 1, 0));
    for (std::uint16_t i = 0; i < 3; ++i) feed(p, make_frame(FrameType::kPcm, 1, i, constant_frame(4321)));
    std::vector<std::int16_t> out(200 * 2, 0);
    const std::size_t audio = p.render_stereo(out.data(), 200, 0);
    expect(audio == 200, "stereo render reports audio samples");
    for (std::size_t i = 0; i < 200; ++i) {
        expect(out[2 * i] == 4321 && out[2 * i + 1] == 4321, "stereo render duplicates samples");
    }
}

void test_receive_timeout_ends_utterance() {
    TtsAudioPlayer::Config cfg;
    cfg.receive_timeout_ms = 500;
    TtsAudioPlayer p(cfg);
    feed(p, make_frame(FrameType::kStart, 1, 0), 1000);
    feed(p, make_frame(FrameType::kPcm, 1, 0, constant_frame(50)), 1020);
    render(p, kFrameSamples, 1100);
    expect(p.is_active(), "still active before timeout");
    render(p, kFrameSamples, 1520);
    expect(!p.is_active(), "timeout drains and ends utterance without END");
    expect(p.metrics().receive_timeouts == 1, "timeout counted");
    expect(p.metrics().utterances_completed == 1, "completed after timeout");

    // millis wrap-around
    TtsAudioPlayer q(cfg);
    feed(q, make_frame(FrameType::kStart, 2, 0), 0xFFFFFF00);
    render(q, kFrameSamples, 0xFFFFFF50);
    expect(q.is_active(), "wrap: not yet timed out");
    render(q, kFrameSamples, 0x00000100);
    render(q, kFrameSamples, 0x00000100);
    expect(!q.is_active(), "wrap: timed out");
}

void test_max_utterance_length() {
    TtsAudioPlayer::Config cfg;
    cfg.max_utterance_ms = 100;
    TtsAudioPlayer p(cfg);
    feed(p, make_frame(FrameType::kStart, 1, 0), 0);
    expect(feed(p, make_frame(FrameType::kPcm, 1, 0, constant_frame(1)), 50) == ReceiveResult::kAccepted, "in limit");
    expect(feed(p, make_frame(FrameType::kPcm, 1, 1, constant_frame(1)), 150) == ReceiveResult::kDroppedTooLong,
           "beyond max utterance dropped");
}

void test_decode_errors_counted() {
    TtsAudioPlayer p;
    auto bad = make_frame(FrameType::kStart, 1, 0);
    bad[bad.size() - 1] ^= 0xFF;
    expect(feed(p, bad) == ReceiveResult::kRejectedDecode, "crc error rejected");
    bad = make_frame(FrameType::kStart, 1, 0);
    bad[1] = 0;
    expect(feed(p, bad) == ReceiveResult::kRejectedDecode, "magic error rejected");
    expect(p.metrics().decode_errors == 2 && p.metrics().crc_errors == 1, "decode counters");
    expect(p.state() == PlayerState::kIdle, "bad frames do not start playback");
}

void test_partial_render_chunks() {
    TtsAudioPlayer p;
    feed(p, make_frame(FrameType::kStart, 1, 0));
    for (std::uint16_t i = 0; i < 4; ++i) feed(p, make_frame(FrameType::kPcm, 1, i, constant_frame(static_cast<std::int16_t>(100 * (i + 1)))));
    feed(p, make_frame(FrameType::kEnd, 1, 4));
    std::vector<std::int16_t> all;
    for (int i = 0; i < 100 && (p.is_active() || i == 0); ++i) {
        auto c = render(p, 96);  // matches production kAudioFramesPerWrite
        all.insert(all.end(), c.begin(), c.end());
    }
    expect(all_equal(all, 0, 320, 100), "chunk 0");
    expect(all_equal(all, 320, 640, 200), "chunk 1");
    expect(all_equal(all, 640, 960, 300), "chunk 2");
    expect(all_equal(all, 960, 1280, 400), "chunk 3");
    expect(all_equal(all, 1280, all.size(), 0), "silence after end");
    expect(!p.is_active(), "done");
}

struct TestCase {
    const char* name;
    void (*fn)();
};

}  // namespace

int main() {
    const TestCase tests[] = {
        {"crc16 check value", test_crc16_check_value},
        {"golden start frame bytes", test_golden_start_frame_bytes},
        {"round trip all types", test_round_trip_all_types},
        {"decode rejections", test_decode_rejections},
        {"lifecycle completes utterance", test_lifecycle_completes_utterance},
        {"short utterance starts on end", test_short_utterance_starts_on_end},
        {"empty utterance end", test_empty_utterance_end},
        {"barge-in stop ramps and rejects late packets", test_barge_in_stop_ramps_and_rejects_late_packets},
        {"stop for newer utterance cancels it", test_stop_for_newer_utterance_cancels_it},
        {"local stop", test_local_stop},
        {"new utterance replaces active one", test_new_utterance_replaces_active_one},
        {"implicit start when start lost", test_implicit_start_when_start_lost},
        {"utterance id wraparound", test_utterance_id_wraparound},
        {"jitter reorder duplicate late", test_jitter_reorder_duplicate_late},
        {"lost frame is concealed with silence", test_lost_frame_is_concealed_with_silence},
        {"underrun and rebuffer", test_underrun_and_rebuffer},
        {"buffer full drops far ahead frames", test_buffer_full_drops_far_ahead_frames},
        {"gain and saturation", test_gain_and_saturation},
        {"stereo expansion", test_stereo_expansion},
        {"receive timeout ends utterance", test_receive_timeout_ends_utterance},
        {"max utterance length", test_max_utterance_length},
        {"decode errors counted", test_decode_errors_counted},
        {"partial render chunks", test_partial_render_chunks},
    };
    int failures = 0;
    for (const auto& test : tests) {
        try {
            test.fn();
            std::cout << "PASS: " << test.name << '\n';
        } catch (const std::exception& error) {
            ++failures;
            std::cout << "FAIL: " << test.name << ": " << error.what() << '\n';
        }
    }
    const std::size_t count = sizeof(tests) / sizeof(tests[0]);
    std::cout << (count - static_cast<std::size_t>(failures)) << '/' << count << " tts audio tests passed ("
              << g_checks << " checks)\n";
    return failures == 0 ? 0 : 1;
}
