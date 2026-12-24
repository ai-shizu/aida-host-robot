// Host CLI for the body TTS audio player: feeds recorded datagrams through the
// same decoder and player the ESP32-S3 adapter uses, so Python encoders can be
// checked byte-for-byte against the firmware core.
//
// Input (stdin or --input FILE): a sequence of records
//     u32 little-endian now_ms | u16 little-endian datagram length | datagram bytes
// A record with length 0 means "render only" (advance time without a datagram).
//
// Options:
//   --render-samples N   mono samples rendered after every record (default 320)
//   --gain-q15 G         output gain (default 32768 = unity)
//   --prebuffer N        prebuffer frames (default 3)
//   --slots N            jitter buffer slots (default 8)
//   --timeout-ms N       receive timeout (default 1000, 0 = off)
//   --stereo             write interleaved stereo int16 instead of mono
//   --pcm FILE           raw int16 little-endian output (default stdout)
//   --trace              print one line per record to stderr: index result state
//
// At exit, one JSON line with the final state and telemetry is printed to stderr.

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "tts_audio_player.h"

namespace {

using namespace aida::body::tts;

bool read_exact(std::FILE* in, std::uint8_t* buffer, std::size_t length) {
    return std::fread(buffer, 1, length, in) == length;
}

std::uint16_t le16(const std::uint8_t* p) {
    return static_cast<std::uint16_t>(p[0] | (p[1] << 8));
}

std::uint32_t le32(const std::uint8_t* p) {
    return static_cast<std::uint32_t>(p[0]) | (static_cast<std::uint32_t>(p[1]) << 8) |
           (static_cast<std::uint32_t>(p[2]) << 16) | (static_cast<std::uint32_t>(p[3]) << 24);
}

}  // namespace

int main(int argc, char** argv) {
    TtsAudioPlayer::Config config;
    std::size_t render_samples = kFrameSamples;
    bool stereo = false;
    bool trace = false;
    const char* input_path = nullptr;
    const char* pcm_path = nullptr;
    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        const bool has_value = i + 1 < argc;
        if (arg == "--render-samples" && has_value) {
            render_samples = static_cast<std::size_t>(std::strtoul(argv[++i], nullptr, 10));
        } else if (arg == "--gain-q15" && has_value) {
            config.gain_q15 = static_cast<std::uint16_t>(std::strtoul(argv[++i], nullptr, 10));
        } else if (arg == "--prebuffer" && has_value) {
            config.prebuffer_frames = static_cast<std::uint8_t>(std::strtoul(argv[++i], nullptr, 10));
        } else if (arg == "--slots" && has_value) {
            config.jitter_slots = static_cast<std::uint8_t>(std::strtoul(argv[++i], nullptr, 10));
        } else if (arg == "--timeout-ms" && has_value) {
            config.receive_timeout_ms = static_cast<std::uint32_t>(std::strtoul(argv[++i], nullptr, 10));
        } else if (arg == "--stereo") {
            stereo = true;
        } else if (arg == "--trace") {
            trace = true;
        } else if (arg == "--input" && has_value) {
            input_path = argv[++i];
        } else if (arg == "--pcm" && has_value) {
            pcm_path = argv[++i];
        } else {
            std::fprintf(stderr, "usage: %s [--input FILE] [--pcm FILE] [--render-samples N] [--gain-q15 G] "
                                 "[--prebuffer N] [--slots N] [--timeout-ms N] [--stereo] [--trace]\n",
                         argv[0]);
            return 2;
        }
    }
    if (render_samples == 0 || render_samples > 4096) {
        std::fprintf(stderr, "render-samples must be 1..4096\n");
        return 2;
    }

    std::FILE* in = stdin;
    if (input_path != nullptr) {
        in = std::fopen(input_path, "rb");
        if (in == nullptr) {
            std::fprintf(stderr, "cannot open input\n");
            return 2;
        }
    }
    std::FILE* out = stdout;
    if (pcm_path != nullptr) {
        out = std::fopen(pcm_path, "wb");
        if (out == nullptr) {
            std::fprintf(stderr, "cannot open pcm output\n");
            return 2;
        }
    }

    TtsAudioPlayer player(config);
    std::vector<std::int16_t> mono(render_samples);
    std::vector<std::int16_t> interleaved(render_samples * 2);
    std::vector<std::uint8_t> pcm_bytes(render_samples * 4);
    std::uint32_t records = 0;
    std::uint32_t last_now = 0;

    auto emit = [&](std::uint32_t now_ms) {
        if (stereo) {
            player.render_stereo(interleaved.data(), render_samples, now_ms);
        } else {
            player.render(mono.data(), render_samples, now_ms);
        }
        const std::int16_t* src = stereo ? interleaved.data() : mono.data();
        const std::size_t count = stereo ? render_samples * 2 : render_samples;
        for (std::size_t i = 0; i < count; ++i) {
            const std::uint16_t v = static_cast<std::uint16_t>(src[i]);
            pcm_bytes[2 * i] = static_cast<std::uint8_t>(v & 0xFF);
            pcm_bytes[2 * i + 1] = static_cast<std::uint8_t>(v >> 8);
        }
        std::fwrite(pcm_bytes.data(), 1, count * 2, out);
    };

    while (true) {
        std::uint8_t header[6];
        const std::size_t got = std::fread(header, 1, sizeof(header), in);
        if (got == 0) {
            break;
        }
        if (got != sizeof(header)) {
            std::fprintf(stderr, "truncated record header\n");
            return 1;
        }
        const std::uint32_t now_ms = le32(header);
        const std::uint16_t length = le16(header + 4);
        last_now = now_ms;
        const char* result = "tick";
        if (length > 0) {
            std::vector<std::uint8_t> datagram(length);
            if (!read_exact(in, datagram.data(), length)) {
                std::fprintf(stderr, "truncated datagram\n");
                return 1;
            }
            result = receive_result_name(player.on_frame(datagram.data(), datagram.size(), now_ms));
        } else {
            player.tick(now_ms);
        }
        emit(now_ms);
        if (trace) {
            std::fprintf(stderr, "record %u %s %s\n", records, result, player_state_name(player.state()));
        }
        ++records;
    }

    // Drain whatever is still buffered after the input ends (bounded).
    for (int i = 0; i < 4096 && player.is_active(); ++i) {
        emit(last_now);
    }
    std::fflush(out);

    const PlayerMetrics& m = player.metrics();
    std::fprintf(stderr,
                 "{\"records\":%u,\"state\":\"%s\",\"utterance_id\":%u,\"frames_received\":%u,"
                 "\"frames_accepted\":%u,\"frames_dropped\":%u,\"decode_errors\":%u,\"crc_errors\":%u,"
                 "\"pcm_frames_played\":%u,\"pcm_frames_concealed\":%u,\"duplicates\":%u,\"out_of_order\":%u,"
                 "\"late_frames\":%u,\"stale_frames\":%u,\"buffer_overflows\":%u,\"underruns\":%u,"
                 "\"rebuffers\":%u,\"utterances_started\":%u,\"utterances_completed\":%u,"
                 "\"utterances_interrupted\":%u,\"receive_timeouts\":%u}\n",
                 records, player_state_name(player.state()), static_cast<unsigned>(player.utterance_id()),
                 m.frames_received, m.frames_accepted, m.frames_dropped, m.decode_errors, m.crc_errors,
                 m.pcm_frames_played, m.pcm_frames_concealed, m.duplicates, m.out_of_order, m.late_frames,
                 m.stale_frames, m.buffer_overflows, m.underruns, m.rebuffers, m.utterances_started,
                 m.utterances_completed, m.utterances_interrupted, m.receive_timeouts);
    if (in != stdin) std::fclose(in);
    if (out != stdout) std::fclose(out);
    return 0;
}
