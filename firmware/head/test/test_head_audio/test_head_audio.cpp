// Host unit tests for the head PDM audio frame encoder and streaming state machine.
// Plain C++ (no Unity) so `make -C firmware/head test` works without PlatformIO.
// Also built by `pio test -d firmware/head -e native` as test/test_head_audio.

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>

#include "aida/crc.h"
#include "aida/head_audio_protocol.h"

using namespace aida::head_audio;

namespace {

int g_failures = 0;
int g_checks = 0;
const char* g_current = "";
const char* kSourceName = "test/test_head_audio/test_head_audio.cpp";

#define CHECK(condition)                                                                      \
    do {                                                                                      \
        ++g_checks;                                                                           \
        if (!(condition)) {                                                                   \
            ++g_failures;                                                                     \
            std::printf("  FAIL %s:%d [%s] %s\n", __FILE__, __LINE__, g_current, #condition); \
        }                                                                                     \
    } while (0)

#define CHECK_EQ(actual, expected)                                                               \
    do {                                                                                         \
        ++g_checks;                                                                              \
        const long long a_ = static_cast<long long>(actual);                                     \
        const long long e_ = static_cast<long long>(expected);                                   \
        if (a_ != e_) {                                                                          \
            ++g_failures;                                                                        \
            std::printf("  FAIL %s:%d [%s] %s = %lld, expected %s = %lld\n", __FILE__, __LINE__, \
                        g_current, #actual, a_, #expected, e_);                                  \
        }                                                                                        \
    } while (0)

std::uint32_t read_u32(const std::uint8_t* p) {
    return static_cast<std::uint32_t>(p[0]) | (static_cast<std::uint32_t>(p[1]) << 8) |
           (static_cast<std::uint32_t>(p[2]) << 16) | (static_cast<std::uint32_t>(p[3]) << 24);
}

std::uint16_t read_u16(const std::uint8_t* p) {
    return static_cast<std::uint16_t>(p[0] | (p[1] << 8));
}

void test_crc32_matches_ieee_vector() {
    const char* digits = "123456789";
    CHECK_EQ(aida::crc32_ieee(reinterpret_cast<const std::uint8_t*>(digits), 9), 0xCBF43926u);
}

void test_header_byte_layout() {
    const std::int16_t samples[3] = {0x0102, -2, -32768};
    std::uint8_t out[64];
    std::memset(out, 0xAA, sizeof(out));
    std::size_t length = 0;
    CHECK_EQ(encode_frame(0x04030201u, 0x08070605u, 0, samples, 3, out, sizeof(out), &length), EncodeStatus::kOk);
    CHECK_EQ(length, 24 + 6 + 4);
    CHECK_EQ(out[0], 'A');
    CHECK_EQ(out[1], 'I');
    CHECK_EQ(out[2], 'D');
    CHECK_EQ(out[3], 'A');
    CHECK_EQ(out[4], 1);  // version
    CHECK_EQ(out[5], 0);  // flags
    CHECK_EQ(out[6], 0x01);
    CHECK_EQ(out[7], 0x02);
    CHECK_EQ(out[8], 0x03);
    CHECK_EQ(out[9], 0x04);
    CHECK_EQ(out[10], 0x05);
    CHECK_EQ(out[11], 0x06);
    CHECK_EQ(out[12], 0x07);
    CHECK_EQ(out[13], 0x08);
    CHECK_EQ(read_u32(out + 14), 16000);
    CHECK_EQ(out[14], 0x80);
    CHECK_EQ(out[15], 0x3E);
    CHECK_EQ(out[16], 0);
    CHECK_EQ(out[17], 0);
    CHECK_EQ(out[18], 1);   // channels
    CHECK_EQ(out[19], 16);  // bits
    CHECK_EQ(out[20], 6);   // payload_len
    CHECK_EQ(out[21], 0);
    CHECK_EQ(out[22], 0);  // reserved
    CHECK_EQ(out[23], 0);
    // PCM little endian, two's complement
    CHECK_EQ(out[24], 0x02);
    CHECK_EQ(out[25], 0x01);
    CHECK_EQ(out[26], 0xFE);
    CHECK_EQ(out[27], 0xFF);
    CHECK_EQ(out[28], 0x00);
    CHECK_EQ(out[29], 0x80);
    CHECK_EQ(read_u32(out + 30), aida::crc32_ieee(out, 30));
    CHECK_EQ(out[34], 0xAA);  // nothing written past the frame
}

void test_flags_end_of_stream_and_reserved_bits_cleared() {
    std::uint8_t out[64];
    std::size_t length = 0;
    CHECK_EQ(encode_frame(7, 9, 0xFF, nullptr, 0, out, sizeof(out), &length), EncodeStatus::kOk);
    CHECK_EQ(length, 28);
    CHECK_EQ(out[5], kFlagEndOfStream);
    CHECK_EQ(read_u16(out + 20), 0);
    CHECK_EQ(encode_frame(7, 9, 0xFE, nullptr, 0, out, sizeof(out), &length), EncodeStatus::kOk);
    CHECK_EQ(out[5], 0);
}

void test_sequence_and_timestamp_extremes() {
    std::uint8_t out[64];
    std::size_t length = 0;
    const std::int16_t s = 1234;
    CHECK_EQ(encode_frame(0xFFFFFFFFu, 0xFFFFFFFFu, 0, &s, 1, out, sizeof(out), &length), EncodeStatus::kOk);
    CHECK_EQ(read_u32(out + 6), 0xFFFFFFFFu);
    CHECK_EQ(read_u32(out + 10), 0xFFFFFFFFu);
    DecodedFrame decoded;
    CHECK(decode_frame(out, length, &decoded));
    CHECK_EQ(decoded.sequence, 0xFFFFFFFFu);
    CHECK_EQ(decoded.timestamp_ms, 0xFFFFFFFFu);
    CHECK_EQ(decoded.sample_rate, 16000);
    CHECK_EQ(decoded.channels, 1);
    CHECK_EQ(decoded.bits_per_sample, 16);
    CHECK_EQ(decoded.payload_length, 2);
    CHECK_EQ(read_u16(decoded.payload), 1234);
}

void test_default_frame_size() {
    std::vector<std::int16_t> samples(kDefaultFrameSamples, 100);
    std::vector<std::uint8_t> out(encoded_frame_size(samples.size()));
    std::size_t length = 0;
    CHECK_EQ(out.size(), 668);
    CHECK_EQ(encode_frame(1, 20, 0, samples.data(), samples.size(), out.data(), out.size(), &length),
             EncodeStatus::kOk);
    CHECK_EQ(length, 668);
    CHECK(length <= kMaxUdpDatagramBytes);
}

void test_max_sample_count_and_rejection() {
    std::vector<std::int16_t> samples(kMaxSamplesPerFrame + 1, -1);
    std::vector<std::uint8_t> out(kMaxFrameBytes + 16, 0);
    std::size_t length = 99;
    CHECK_EQ(encoded_frame_size(kMaxSamplesPerFrame), kMaxFrameBytes);
    CHECK_EQ(encode_frame(0, 0, 0, samples.data(), kMaxSamplesPerFrame, out.data(), out.size(), &length),
             EncodeStatus::kOk);
    CHECK_EQ(length, kMaxFrameBytes);
    CHECK_EQ(read_u16(out.data() + 20), 0xFFFE);

    length = 99;
    CHECK_EQ(encode_frame(0, 0, 0, samples.data(), kMaxSamplesPerFrame + 1, out.data(), out.size(), &length),
             EncodeStatus::kInvalidSampleCount);
    CHECK_EQ(length, 0);
    CHECK_EQ(encode_frame(0, 0, 0, samples.data(), SIZE_MAX, out.data(), out.size(), &length),
             EncodeStatus::kInvalidSampleCount);
    CHECK_EQ(encoded_frame_size(kMaxSamplesPerFrame + 1), 0);
}

void test_buffer_too_small_and_null_arguments() {
    const std::int16_t samples[4] = {1, 2, 3, 4};
    std::uint8_t out[64];
    std::size_t length = 5;
    const std::size_t needed = encoded_frame_size(4);  // 36
    CHECK_EQ(encode_frame(0, 0, 0, samples, 4, out, needed - 1, &length), EncodeStatus::kBufferTooSmall);
    CHECK_EQ(length, 0);
    CHECK_EQ(encode_frame(0, 0, 0, samples, 4, out, 0, &length), EncodeStatus::kBufferTooSmall);
    CHECK_EQ(encode_frame(0, 0, 0, samples, 4, out, needed, &length), EncodeStatus::kOk);
    CHECK_EQ(length, needed);
    CHECK_EQ(encode_frame(0, 0, 0, samples, 4, nullptr, 64, &length), EncodeStatus::kNullOutput);
    CHECK_EQ(encode_frame(0, 0, 0, nullptr, 4, out, 64, &length), EncodeStatus::kNullSamples);
    CHECK_EQ(encode_frame(0, 0, 0, nullptr, 0, out, 64, nullptr), EncodeStatus::kOk);
    CHECK(std::strcmp(encode_status_name(EncodeStatus::kBufferTooSmall), "buffer_too_small") == 0);
}

void test_decode_rejects_corruption() {
    const std::int16_t samples[4] = {1, 2, 3, 4};
    std::uint8_t out[64];
    std::size_t length = 0;
    encode_frame(3, 4, 0, samples, 4, out, sizeof(out), &length);
    DecodedFrame decoded;
    CHECK(decode_frame(out, length, &decoded));
    std::uint8_t bad[64];
    std::memcpy(bad, out, length);
    bad[25] ^= 0x01;
    CHECK(!decode_frame(bad, length, &decoded));
    std::memcpy(bad, out, length);
    bad[0] = 'X';
    CHECK(!decode_frame(bad, length, &decoded));
    std::memcpy(bad, out, length);
    bad[4] = 2;
    CHECK(!decode_frame(bad, length, &decoded));
    CHECK(!decode_frame(out, length - 1, &decoded));
    CHECK(!decode_frame(out, 10, &decoded));
}

void test_stream_controller_boots_stopped_and_requires_explicit_start() {
    StreamController controller;
    CHECK(!controller.streaming());
    CHECK(!controller.end_of_stream_pending());
    CHECK(!controller.stop(100));
    CHECK(!controller.end_of_stream_pending());
    CHECK(!controller.poll(100000));
    CHECK_EQ(controller.sequence(), 0);
    CHECK_EQ(controller.max_stream_ms(), 10000);
    CHECK_EQ(controller.frame_samples(), kDefaultFrameSamples);

    CHECK(controller.start(1000));
    CHECK(controller.streaming());
    CHECK(!controller.start(1001));  // already streaming
    CHECK_EQ(controller.sessions_started(), 1);
    CHECK_EQ(controller.elapsed_ms(1250), 250);
}

void test_stream_controller_explicit_stop_emits_one_end_of_stream() {
    StreamController controller;
    controller.start(0);
    CHECK_EQ(controller.take_sequence(), 0);
    CHECK_EQ(controller.take_sequence(), 1);
    CHECK(controller.stop(500));
    CHECK(!controller.streaming());
    CHECK_EQ(controller.last_stop_reason(), StopReason::kExplicitStop);
    CHECK(controller.end_of_stream_pending());
    CHECK(controller.take_end_of_stream());
    CHECK(!controller.take_end_of_stream());
    CHECK(!controller.stop(600));

    // A new session restarts the sequence at 0.
    CHECK(controller.start(1000));
    CHECK_EQ(controller.sequence(), 0);
    CHECK(!controller.end_of_stream_pending());
    CHECK_EQ(controller.sessions_started(), 2);
}

void test_stream_controller_safety_timeout() {
    StreamConfig config;
    config.max_stream_ms = 10000;
    StreamController controller(config);
    controller.start(5000);
    CHECK(!controller.poll(14999));
    CHECK(controller.streaming());
    CHECK(controller.poll(15000));
    CHECK(!controller.streaming());
    CHECK_EQ(controller.last_stop_reason(), StopReason::kSafetyTimeout);
    CHECK(controller.take_end_of_stream());
    CHECK(!controller.poll(99999));
    CHECK(!controller.end_of_stream_pending());
}

void test_stream_controller_timeout_across_millis_wrap() {
    StreamConfig config;
    config.max_stream_ms = 1000;
    StreamController controller(config);
    const std::uint32_t start = 0xFFFFFF00u;
    controller.start(start);
    CHECK(!controller.poll(start + 999u));
    CHECK(controller.streaming());
    CHECK(controller.poll(start + 1000u));  // wraps past 2^32
    CHECK(!controller.streaming());
    CHECK_EQ(controller.last_stop_reason(), StopReason::kSafetyTimeout);
}

void test_stream_controller_timeout_disabled_and_capture_error() {
    StreamConfig config;
    config.max_stream_ms = 0;
    StreamController controller(config);
    controller.start(0);
    CHECK(!controller.poll(0x7FFFFFFFu));
    CHECK(controller.streaming());
    CHECK(controller.fail(10));
    CHECK_EQ(controller.last_stop_reason(), StopReason::kCaptureError);
    CHECK(controller.take_end_of_stream());
    CHECK(std::strcmp(stop_reason_name(StopReason::kSafetyTimeout), "safety_timeout") == 0);
}

void test_stream_controller_sequence_wraparound() {
    std::uint8_t out[64];
    std::size_t length = 0;
    const std::int16_t s = 5;
    StreamController controller;
    controller.start(0);
    std::uint32_t last = 0;
    for (std::uint64_t i = 0; i < 0xFFFFFFFFull; ++i) {
        last = controller.take_sequence();
    }
    CHECK_EQ(last, 0xFFFFFFFEu);
    const std::uint32_t seq_max = controller.take_sequence();
    const std::uint32_t seq_zero = controller.take_sequence();
    const std::uint32_t seq_one = controller.take_sequence();
    CHECK_EQ(seq_max, 0xFFFFFFFFu);
    CHECK_EQ(seq_zero, 0);  // wraps
    CHECK_EQ(seq_one, 1);

    DecodedFrame decoded;
    encode_frame(seq_max, 0, 0, &s, 1, out, sizeof(out), &length);
    CHECK(decode_frame(out, length, &decoded));
    CHECK_EQ(decoded.sequence, 0xFFFFFFFFu);
    encode_frame(seq_zero, 0, 0, &s, 1, out, sizeof(out), &length);
    CHECK(decode_frame(out, length, &decoded));
    CHECK_EQ(decoded.sequence, 0);
}

void test_stream_controller_clamps_frame_samples() {
    StreamConfig config;
    config.frame_samples = 100000;
    StreamController controller(config);
    CHECK_EQ(controller.frame_samples(), kMaxSamplesPerDatagram);
    CHECK(encoded_frame_size(controller.frame_samples()) <= kMaxUdpDatagramBytes);
    config.frame_samples = 0;
    StreamController small(config);
    CHECK_EQ(small.frame_samples(), 1);
}

void test_frame_assembler_groups_samples() {
    FrameAssembler assembler(4);
    const std::int16_t a[3] = {1, 2, 3};
    const std::int16_t b[4] = {4, 5, 6, 7};
    CHECK_EQ(assembler.push(a, 3), 3);
    CHECK(!assembler.complete());
    CHECK_EQ(assembler.push(b, 4), 1);
    CHECK(assembler.complete());
    CHECK_EQ(assembler.pending(), 4);
    for (int i = 0; i < 4; ++i) {
        CHECK_EQ(assembler.data()[i], i + 1);
    }
    CHECK_EQ(assembler.push(b, 4), 0);  // full until reset
    assembler.reset();
    CHECK_EQ(assembler.pending(), 0);
    CHECK_EQ(assembler.push(nullptr, 2), 0);
}

void test_parse_audio_commands() {
    CHECK_EQ(parse_audio_command("audio start"), AudioCommand::kStart);
    CHECK_EQ(parse_audio_command("  AUDIO   Stop \r\n"), AudioCommand::kStop);
    CHECK_EQ(parse_audio_command("audio status"), AudioCommand::kStatus);
    CHECK_EQ(parse_audio_command(""), AudioCommand::kNone);
    CHECK_EQ(parse_audio_command("   "), AudioCommand::kNone);
    CHECK_EQ(parse_audio_command(nullptr), AudioCommand::kNone);
    CHECK_EQ(parse_audio_command("audio"), AudioCommand::kUnknown);
    CHECK_EQ(parse_audio_command("audio start now"), AudioCommand::kUnknown);
    CHECK_EQ(parse_audio_command("audiostart"), AudioCommand::kUnknown);
    CHECK_EQ(parse_audio_command("start"), AudioCommand::kUnknown);
}

struct TestCase {
    const char* name;
    void (*fn)();
};

}  // namespace

int main() {
    const TestCase tests[] = {
        {"crc32_matches_ieee_vector", test_crc32_matches_ieee_vector},
        {"header_byte_layout", test_header_byte_layout},
        {"flags_end_of_stream_and_reserved_bits_cleared", test_flags_end_of_stream_and_reserved_bits_cleared},
        {"sequence_and_timestamp_extremes", test_sequence_and_timestamp_extremes},
        {"default_frame_size", test_default_frame_size},
        {"max_sample_count_and_rejection", test_max_sample_count_and_rejection},
        {"buffer_too_small_and_null_arguments", test_buffer_too_small_and_null_arguments},
        {"decode_rejects_corruption", test_decode_rejects_corruption},
        {"stream_controller_boots_stopped_and_requires_explicit_start",
         test_stream_controller_boots_stopped_and_requires_explicit_start},
        {"stream_controller_explicit_stop_emits_one_end_of_stream",
         test_stream_controller_explicit_stop_emits_one_end_of_stream},
        {"stream_controller_safety_timeout", test_stream_controller_safety_timeout},
        {"stream_controller_timeout_across_millis_wrap", test_stream_controller_timeout_across_millis_wrap},
        {"stream_controller_timeout_disabled_and_capture_error",
         test_stream_controller_timeout_disabled_and_capture_error},
        {"stream_controller_sequence_wraparound", test_stream_controller_sequence_wraparound},
        {"stream_controller_clamps_frame_samples", test_stream_controller_clamps_frame_samples},
        {"frame_assembler_groups_samples", test_frame_assembler_groups_samples},
        {"parse_audio_commands", test_parse_audio_commands},
    };
    int failed_tests = 0;
    for (const TestCase& test : tests) {
        g_current = test.name;
        const int before = g_failures;
        test.fn();
        const bool ok = g_failures == before;
        failed_tests += ok ? 0 : 1;
        // Unity line format so `pio test` counts each case.
        std::printf("%s:1:%s:%s\n", kSourceName, test.name, ok ? "PASS" : "FAIL");
    }
    const int total = static_cast<int>(sizeof(tests) / sizeof(tests[0]));
    std::printf("head_audio host tests: %d/%d passed, %d checks, %d failed checks\n", total - failed_tests, total,
                g_checks, g_failures);
    // Unity-style summary so `pio test` reports PASSED/FAILED instead of SKIPPED.
    std::printf("%d Tests %d Failures 0 Ignored\n", total, failed_tests);
    std::printf("%s\n", g_failures == 0 ? "OK" : "FAIL");
    return g_failures == 0 ? 0 : 1;
}
