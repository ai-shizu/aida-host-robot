// Host CLI for the body -> operator PC camera bridge packetizer (ACAM).
//
// Generates deterministic mock JPEG-like frames, splits them with the same
// CameraBridgePacketizer the body firmware uses, and writes or sends the
// datagrams so the Python receiver (scripts/aida_camera_receiver.py) can be
// checked against the firmware encoder byte-for-byte.
//
// Frame bytes: xorshift-free LCG pattern, see pattern_byte(). Frame i (0-based)
// has size base_size + i * size_step and frame_id start_frame_id + i.
//
// Output:
//   default        records: u32 little-endian length | datagram bytes
//   --hex          one datagram per line as hex
//   --udp H:P      send each datagram over UDP (implies no stdout records)
//
// Impairment options (deterministic):
//   --drop F:C        omit chunk C of frame F
//   --duplicate F:C   send chunk C of frame F twice
//   --corrupt F:C     flip one payload bit of chunk C of frame F (CRC16 fails)
//   --bad-frame-crc F corrupt the frame CRC32 field of every chunk of frame F
//   --reorder         swap each pair of consecutive datagrams
//   --skip-frame F    omit every chunk of frame F (frame drop)

#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <set>
#include <string>
#include <utility>
#include <vector>

#include "camera_bridge_packetizer.h"

namespace {

using namespace aida::body::camera_bridge;

std::uint8_t pattern_byte(std::uint32_t frame_index, std::size_t i) {
    std::uint32_t x = (frame_index + 1u) * 2654435761u + 12345u;
    for (std::size_t k = 0; k <= i; ++k) {
        x = x * 1664525u + 1013904223u;
    }
    return static_cast<std::uint8_t>(x >> 24);
}

struct Options {
    std::uint32_t frames = 3;
    std::size_t base_size = 5000;
    std::size_t size_step = 0;
    std::size_t chunk_payload = kDefaultChunkPayload;
    std::uint16_t start_frame_id = 1;
    std::uint32_t start_seq = 0;
    std::uint16_t width = 320;
    std::uint16_t height = 240;
    bool hex = false;
    bool reorder = false;
    std::string udp;
    std::set<std::pair<std::uint32_t, std::uint32_t>> drop;
    std::set<std::pair<std::uint32_t, std::uint32_t>> duplicate;
    std::set<std::pair<std::uint32_t, std::uint32_t>> corrupt;
    std::set<std::uint32_t> bad_frame_crc;
    std::set<std::uint32_t> skip_frame;
};

bool parse_pair(const char* text, std::pair<std::uint32_t, std::uint32_t>& out) {
    char* end = nullptr;
    const unsigned long a = std::strtoul(text, &end, 10);
    if (end == text || *end != ':') {
        return false;
    }
    const char* second = end + 1;
    const unsigned long b = std::strtoul(second, &end, 10);
    if (end == second || *end != '\0') {
        return false;
    }
    out = {static_cast<std::uint32_t>(a), static_cast<std::uint32_t>(b)};
    return true;
}

class BufferSink : public DatagramSink {
public:
    std::vector<std::vector<std::uint8_t>> datagrams;
    bool send(const std::uint8_t* datagram, std::size_t length) override {
        datagrams.emplace_back(datagram, datagram + length);
        return true;
    }
};

}  // namespace

int main(int argc, char** argv) {
    Options opt;
    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        const bool has_value = i + 1 < argc;
        std::pair<std::uint32_t, std::uint32_t> pair;
        if (arg == "--frames" && has_value) {
            opt.frames = static_cast<std::uint32_t>(std::strtoul(argv[++i], nullptr, 10));
        } else if (arg == "--size" && has_value) {
            opt.base_size = static_cast<std::size_t>(std::strtoul(argv[++i], nullptr, 10));
        } else if (arg == "--size-step" && has_value) {
            opt.size_step = static_cast<std::size_t>(std::strtoul(argv[++i], nullptr, 10));
        } else if (arg == "--chunk-payload" && has_value) {
            opt.chunk_payload = static_cast<std::size_t>(std::strtoul(argv[++i], nullptr, 10));
        } else if (arg == "--start-frame-id" && has_value) {
            opt.start_frame_id = static_cast<std::uint16_t>(std::strtoul(argv[++i], nullptr, 10));
        } else if (arg == "--start-seq" && has_value) {
            opt.start_seq = static_cast<std::uint32_t>(std::strtoul(argv[++i], nullptr, 10));
        } else if (arg == "--width" && has_value) {
            opt.width = static_cast<std::uint16_t>(std::strtoul(argv[++i], nullptr, 10));
        } else if (arg == "--height" && has_value) {
            opt.height = static_cast<std::uint16_t>(std::strtoul(argv[++i], nullptr, 10));
        } else if (arg == "--hex") {
            opt.hex = true;
        } else if (arg == "--reorder") {
            opt.reorder = true;
        } else if (arg == "--udp" && has_value) {
            opt.udp = argv[++i];
        } else if (arg == "--drop" && has_value && parse_pair(argv[++i], pair)) {
            opt.drop.insert(pair);
        } else if (arg == "--duplicate" && has_value && parse_pair(argv[++i], pair)) {
            opt.duplicate.insert(pair);
        } else if (arg == "--corrupt" && has_value && parse_pair(argv[++i], pair)) {
            opt.corrupt.insert(pair);
        } else if (arg == "--bad-frame-crc" && has_value) {
            opt.bad_frame_crc.insert(static_cast<std::uint32_t>(std::strtoul(argv[++i], nullptr, 10)));
        } else if (arg == "--skip-frame" && has_value) {
            opt.skip_frame.insert(static_cast<std::uint32_t>(std::strtoul(argv[++i], nullptr, 10)));
        } else {
            std::fprintf(stderr,
                         "usage: %s [--frames N] [--size BYTES] [--size-step B] [--chunk-payload B] "
                         "[--start-frame-id ID] [--start-seq S] [--width W] [--height H] [--hex] [--udp HOST:PORT] "
                         "[--drop F:C] [--duplicate F:C] [--corrupt F:C] [--bad-frame-crc F] [--skip-frame F] [--reorder]\n",
                         argv[0]);
            return 2;
        }
    }

    CameraBridgePacketizer::Config config;
    config.chunk_payload_bytes = opt.chunk_payload;
    CameraBridgePacketizer packetizer(config);
    std::uint32_t seq = opt.start_seq;
    std::vector<std::vector<std::uint8_t>> output;
    std::uint32_t frames_ok = 0;
    for (std::uint32_t f = 0; f < opt.frames; ++f) {
        const std::size_t size = opt.base_size + f * opt.size_step;
        std::vector<std::uint8_t> frame(size);
        for (std::size_t i = 0; i < size; ++i) {
            frame[i] = pattern_byte(f, i);
        }
        FrameDescriptor d;
        d.frame_id = static_cast<std::uint16_t>(opt.start_frame_id + f);
        d.width = opt.width;
        d.height = opt.height;
        d.capture_timestamp_ms = 1000u * (f + 1u);
        d.data = frame.data();
        d.size = frame.size();
        BufferSink sink;
        const PacketizeResult r = packetizer.packetize(d, seq, sink);
        if (r.status != PacketizeStatus::kOk) {
            std::fprintf(stderr, "packetize failed for frame %u: %s\n", f, packetize_status_name(r.status));
            return 1;
        }
        ++frames_ok;
        if (opt.skip_frame.count(f) != 0) {
            continue;  // sequence numbers still advance, as if the datagrams were lost in flight
        }
        for (std::size_t c = 0; c < sink.datagrams.size(); ++c) {
            const auto key = std::make_pair(f, static_cast<std::uint32_t>(c));
            if (opt.drop.count(key) != 0) {
                continue;
            }
            std::vector<std::uint8_t> datagram = sink.datagrams[c];
            if (opt.corrupt.count(key) != 0) {
                datagram[kHeaderSize] ^= 0x01;
            }
            if (opt.bad_frame_crc.count(f) != 0) {
                datagram[24] ^= 0xFF;
                const std::size_t body = datagram.size() - kCrcSize;
                const std::uint16_t crc = crc16_ccitt_false(datagram.data(), body);
                datagram[body] = static_cast<std::uint8_t>(crc & 0xFF);
                datagram[body + 1] = static_cast<std::uint8_t>(crc >> 8);
            }
            output.push_back(datagram);
            if (opt.duplicate.count(key) != 0) {
                output.push_back(datagram);
            }
        }
    }
    if (opt.reorder) {
        for (std::size_t i = 0; i + 1 < output.size(); i += 2) {
            std::swap(output[i], output[i + 1]);
        }
    }

    int udp_fd = -1;
    sockaddr_in dest{};
    if (!opt.udp.empty()) {
        const std::size_t colon = opt.udp.rfind(':');
        if (colon == std::string::npos) {
            std::fprintf(stderr, "--udp expects HOST:PORT\n");
            return 2;
        }
        dest.sin_family = AF_INET;
        dest.sin_port = htons(static_cast<std::uint16_t>(std::strtoul(opt.udp.c_str() + colon + 1, nullptr, 10)));
        if (inet_pton(AF_INET, opt.udp.substr(0, colon).c_str(), &dest.sin_addr) != 1) {
            std::fprintf(stderr, "bad --udp host\n");
            return 2;
        }
        udp_fd = socket(AF_INET, SOCK_DGRAM, 0);
        if (udp_fd < 0) {
            std::perror("socket");
            return 1;
        }
    }

    std::uint32_t sent = 0;
    for (const auto& datagram : output) {
        if (udp_fd >= 0) {
            const ssize_t n = sendto(udp_fd, datagram.data(), datagram.size(), 0,
                                     reinterpret_cast<sockaddr*>(&dest), sizeof(dest));
            if (n != static_cast<ssize_t>(datagram.size())) {
                std::perror("sendto");
                return 1;
            }
            usleep(200);
        } else if (opt.hex) {
            for (std::uint8_t b : datagram) {
                std::printf("%02x", b);
            }
            std::printf("\n");
        } else {
            const std::uint32_t length = static_cast<std::uint32_t>(datagram.size());
            const std::uint8_t prefix[4] = {static_cast<std::uint8_t>(length & 0xFF),
                                           static_cast<std::uint8_t>((length >> 8) & 0xFF),
                                           static_cast<std::uint8_t>((length >> 16) & 0xFF),
                                           static_cast<std::uint8_t>((length >> 24) & 0xFF)};
            std::fwrite(prefix, 1, 4, stdout);
            std::fwrite(datagram.data(), 1, datagram.size(), stdout);
        }
        ++sent;
    }
    if (udp_fd >= 0) {
        close(udp_fd);
    } else {
        std::fflush(stdout);
    }
    std::fprintf(stderr, "{\"frames\":%u,\"datagrams\":%u,\"next_packet_seq\":%u}\n", frames_ok, sent, seq);
    return 0;
}
