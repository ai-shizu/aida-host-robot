// Host CLI that emits head audio UDP frames with the same C++ encoder and streaming
// state machine the XIAO firmware uses (aida::head_audio). Used by
// tests/test_head_audio_firmware_interop.py to check that the Python decoder in
// scripts/aida_head_audio_receiver.py reads firmware-encoded frames exactly.
//
// Usage:
//   head_audio_emit --port PORT [--host 127.0.0.1] [--frames 50] [--frame-samples 320]
//                   [--start-seq 0] [--timestamp-start 0] [--stop explicit|timeout|capture_error]
//
// PCM pattern (deterministic, shared with the Python test):
//   sample(i) = ((i * 7919 + 104729) mod 65536) - 32768, i = absolute sample index
// Timestamps: timestamp_start + 20 * frame index (uint32 wrap). The stop frame(s) follow
// the firmware sender: a partial frame is not generated here; an empty end-of-stream
// frame is sent after the last audio frame.

#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "aida/head_audio_protocol.h"

using namespace aida::head_audio;

namespace {

std::int16_t pattern_sample(std::uint64_t index) {
    const std::uint64_t v = (index * 7919u + 104729u) % 65536u;
    return static_cast<std::int16_t>(static_cast<std::int32_t>(v) - 32768);
}

bool parse_u64(const char* text, std::uint64_t* out) {
    if (text == nullptr || *text == '\0') {
        return false;
    }
    char* end = nullptr;
    const unsigned long long value = std::strtoull(text, &end, 0);
    if (end == text || *end != '\0') {
        return false;
    }
    *out = value;
    return true;
}

}  // namespace

int main(int argc, char** argv) {
    std::string host = "127.0.0.1";
    long port = -1;
    std::uint64_t frames = 50;
    std::uint64_t frame_samples = kDefaultFrameSamples;
    std::uint64_t start_seq = 0;
    std::uint64_t timestamp_start = 0;
    std::string stop_mode = "explicit";

    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        const bool has_value = i + 1 < argc;
        std::uint64_t value = 0;
        if (arg == "--host" && has_value) {
            host = argv[++i];
        } else if (arg == "--port" && has_value && parse_u64(argv[i + 1], &value)) {
            port = static_cast<long>(value);
            ++i;
        } else if (arg == "--frames" && has_value && parse_u64(argv[i + 1], &value)) {
            frames = value;
            ++i;
        } else if (arg == "--frame-samples" && has_value && parse_u64(argv[i + 1], &value)) {
            frame_samples = value;
            ++i;
        } else if (arg == "--start-seq" && has_value && parse_u64(argv[i + 1], &value)) {
            start_seq = value;
            ++i;
        } else if (arg == "--timestamp-start" && has_value && parse_u64(argv[i + 1], &value)) {
            timestamp_start = value;
            ++i;
        } else if (arg == "--stop" && has_value) {
            stop_mode = argv[++i];
        } else {
            std::fprintf(stderr, "invalid or incomplete argument: %s\n", arg.c_str());
            return 2;
        }
    }
    if (port <= 0 || port > 65535 || frame_samples == 0 || frame_samples > kMaxSamplesPerDatagram ||
        start_seq > 0xFFFFFFFFull || timestamp_start > 0xFFFFFFFFull || frames > 1000000ull) {
        std::fprintf(stderr, "invalid options (need --port 1..65535, frame samples 1..%zu)\n", kMaxSamplesPerDatagram);
        return 2;
    }
    if (stop_mode != "explicit" && stop_mode != "timeout" && stop_mode != "capture_error") {
        std::fprintf(stderr, "--stop must be explicit, timeout, or capture_error\n");
        return 2;
    }

    const int sock = socket(AF_INET, SOCK_DGRAM, 0);
    if (sock < 0) {
        std::perror("socket");
        return 1;
    }
    sockaddr_in target{};
    target.sin_family = AF_INET;
    target.sin_port = htons(static_cast<std::uint16_t>(port));
    if (inet_pton(AF_INET, host.c_str(), &target.sin_addr) != 1) {
        std::fprintf(stderr, "invalid host %s\n", host.c_str());
        close(sock);
        return 2;
    }

    StreamConfig config;
    config.frame_samples = static_cast<std::size_t>(frame_samples);
    // Timeout mode: the safety timeout equals the requested stream length.
    config.max_stream_ms = stop_mode == "timeout" ? static_cast<std::uint32_t>(frames * 20u) : 0u;
    if (stop_mode == "timeout" && frames == 0) {
        config.max_stream_ms = 1;
    }
    StreamController controller(config);
    FrameAssembler assembler(controller.frame_samples());

    std::vector<std::uint8_t> buffer(kMaxUdpDatagramBytes);
    std::uint32_t sent = 0;
    std::uint32_t failures = 0;
    auto send_frame = [&](std::uint32_t seq, std::uint32_t ts, std::uint8_t flags, const std::int16_t* samples,
                          std::size_t count) {
        std::size_t length = 0;
        if (encode_frame(seq, ts, flags, samples, count, buffer.data(), buffer.size(), &length) != EncodeStatus::kOk) {
            ++failures;
            return;
        }
        const ssize_t n = sendto(sock, buffer.data(), length, 0, reinterpret_cast<sockaddr*>(&target), sizeof(target));
        if (n != static_cast<ssize_t>(length)) {
            ++failures;
            return;
        }
        ++sent;
    };

    // Session starts at sequence 0; for wrap tests advance to the requested start sequence.
    controller.start(0);
    controller.set_sequence(static_cast<std::uint32_t>(start_seq));

    std::uint64_t sample_index = 0;
    std::vector<std::int16_t> chunk(static_cast<std::size_t>(frame_samples));
    const std::uint64_t total_samples = frames * frame_samples;
    // Feed samples in irregular chunk sizes to exercise FrameAssembler.
    std::uint64_t produced = 0;
    std::uint64_t frame_index = 0;
    while (produced < total_samples && controller.streaming()) {
        const std::size_t want = static_cast<std::size_t>(1 + (produced * 7u) % 97u);
        std::size_t n = 0;
        while (n < want && produced < total_samples) {
            chunk[n++] = pattern_sample(sample_index++);
            ++produced;
        }
        std::size_t offset = 0;
        std::size_t remaining = n;
        while (remaining > 0) {
            const std::size_t used = assembler.push(chunk.data() + offset, remaining);
            offset += used;
            remaining -= used;
            if (assembler.complete()) {
                const std::uint32_t ts = static_cast<std::uint32_t>(timestamp_start + 20u * frame_index);
                send_frame(controller.take_sequence(), ts, 0, assembler.data(), assembler.pending());
                assembler.reset();
                ++frame_index;
                controller.poll(static_cast<std::uint32_t>(20u * frame_index));
            }
            if (used == 0) {
                break;
            }
        }
    }

    const std::uint32_t end_ms = static_cast<std::uint32_t>(20u * frame_index);
    if (stop_mode == "explicit") {
        controller.stop(end_ms);
    } else if (stop_mode == "capture_error") {
        controller.fail(end_ms);
    } else {
        controller.poll(end_ms + (frames == 0 ? 1u : 0u));
    }
    if (controller.take_end_of_stream()) {
        const std::uint32_t ts = static_cast<std::uint32_t>(timestamp_start + 20u * frame_index);
        send_frame(controller.take_sequence(), ts, kFlagEndOfStream, nullptr, 0);
    }
    close(sock);

    std::printf("{\"frames_sent\": %u, \"send_failures\": %u, \"stop_reason\": \"%s\", \"next_sequence\": %u}\n",
                sent, failures, stop_reason_name(controller.last_stop_reason()), controller.sequence());
    return failures == 0 ? 0 : 1;
}
