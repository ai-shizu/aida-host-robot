// Host tests for the body -> operator PC camera bridge packetizer (ACAM).

#include <cstdint>
#include <cstring>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

#include "camera_bridge_packetizer.h"

namespace {

using namespace aida::body::camera_bridge;

int g_checks = 0;

void expect(bool condition, const std::string& message) {
    ++g_checks;
    if (!condition) {
        throw std::runtime_error(message);
    }
}

std::vector<std::uint8_t> pattern_frame(std::size_t size, std::uint32_t seed = 1) {
    std::vector<std::uint8_t> out(size);
    std::uint32_t x = seed * 2654435761u + 12345u;
    for (std::size_t i = 0; i < size; ++i) {
        x = x * 1664525u + 1013904223u;
        out[i] = static_cast<std::uint8_t>(x >> 24);
    }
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

class CollectSink : public DatagramSink {
public:
    std::vector<std::vector<std::uint8_t>> datagrams;
    int fail_at = -1;
    bool send(const std::uint8_t* datagram, std::size_t length) override {
        if (fail_at >= 0 && static_cast<int>(datagrams.size()) == fail_at) {
            return false;
        }
        datagrams.emplace_back(datagram, datagram + length);
        return true;
    }
};

FrameDescriptor describe(const std::vector<std::uint8_t>& frame, std::uint16_t id) {
    FrameDescriptor d;
    d.frame_id = id;
    d.width = 320;
    d.height = 240;
    d.capture_timestamp_ms = 0x0A0B0C0D;
    d.data = frame.data();
    d.size = frame.size();
    return d;
}

void fix_crc(std::vector<std::uint8_t>& datagram) {
    const std::size_t body = datagram.size() - kCrcSize;
    const std::uint16_t crc = crc16_ccitt_false(datagram.data(), body);
    datagram[body] = static_cast<std::uint8_t>(crc & 0xFF);
    datagram[body + 1] = static_cast<std::uint8_t>(crc >> 8);
}

void test_crc_check_values() {
    const auto* text = reinterpret_cast<const std::uint8_t*>("123456789");
    expect(crc16_ccitt_false(text, 9) == 0x29B1, "crc16 check value");
    expect(crc32_ieee(text, 9) == 0xCBF43926u, "crc32 check value");
}

void test_golden_single_chunk() {
    // 4-byte frame {DE AD BE EF}, frame_id 0x0102, 320x240, timestamp 0x0A0B0C0D, packet_seq 0.
    const std::vector<std::uint8_t> frame = {0xDE, 0xAD, 0xBE, 0xEF};
    CameraBridgePacketizer packetizer;
    CollectSink sink;
    std::uint32_t seq = 0;
    const PacketizeResult result = packetizer.packetize(describe(frame, 0x0102), seq, sink);
    expect(result.status == PacketizeStatus::kOk, "golden packetize ok");
    expect(sink.datagrams.size() == 1, "golden single datagram");
    const std::vector<std::uint8_t>& d = sink.datagrams[0];
    expect(d.size() == kHeaderSize + 4 + kCrcSize, "golden length");
    const std::string expected_header =
        "4143414d"  // magic
        "01"        // version
        "01"        // type
        "03"        // flags first|last
        "01"        // jpeg
        "0201"      // frame_id
        "0000"      // chunk_index
        "0100"      // chunk_count
        "0400"      // payload_len
        "00000000"  // offset
        "04000000"  // frame size
        "5aa39c7c"  // crc32 of DE AD BE EF (zlib.crc32 = 0x7C9CA35A)
        "0d0c0b0a"  // timestamp
        "4001"      // width 320
        "f000"      // height 240
        "00000000"  // packet_seq
        "deadbeef";
    expect(hex(d).substr(0, expected_header.size()) == expected_header, "golden header bytes: " + hex(d));
    DecodedChunk decoded;
    expect(decode_chunk(d.data(), d.size(), &decoded) == DecodeStatus::kOk, "golden decodes");
    expect(decoded.header.frame_crc32 == 0x7C9CA35Au, "golden crc32 value");
    expect(decoded.header.width == 320 && decoded.header.height == 240, "golden dimensions");
    expect(decoded.payload_length == 4 && std::memcmp(decoded.payload, frame.data(), 4) == 0, "golden payload");
}

void test_multi_chunk_round_trip() {
    const std::vector<std::uint8_t> frame = pattern_frame(5000);
    CameraBridgePacketizer packetizer;
    CollectSink sink;
    std::uint32_t seq = 100;
    const PacketizeResult result = packetizer.packetize(describe(frame, 7), seq, sink);
    expect(result.status == PacketizeStatus::kOk, "multi ok");
    expect(result.chunks_total == 5 && result.chunks_sent == 5, "5 chunks for 5000 bytes");
    expect(seq == 105, "packet seq advanced");
    std::vector<std::uint8_t> joined;
    for (std::size_t i = 0; i < sink.datagrams.size(); ++i) {
        DecodedChunk c;
        expect(decode_chunk(sink.datagrams[i].data(), sink.datagrams[i].size(), &c) == DecodeStatus::kOk, "chunk decodes");
        expect(c.header.chunk_index == i, "chunk index");
        expect(c.header.chunk_count == 5, "chunk count");
        expect(c.header.packet_seq == 100 + i, "packet seq");
        expect(c.header.chunk_offset == i * 1200, "chunk offset");
        expect(c.header.frame_size == 5000, "frame size");
        expect(c.header.frame_crc32 == crc32_ieee(frame.data(), frame.size()), "frame crc");
        expect(((c.header.flags & kFlagFirstChunk) != 0) == (i == 0), "first flag");
        expect(((c.header.flags & kFlagLastChunk) != 0) == (i == 4), "last flag");
        expect(c.payload_length == (i == 4 ? 200u : 1200u), "payload length");
        joined.insert(joined.end(), c.payload, c.payload + c.payload_length);
    }
    expect(joined == frame, "joined payload equals frame");
}

void test_exact_multiple_and_limits() {
    CameraBridgePacketizer packetizer;
    expect(packetizer.chunk_count_for(2400) == 2, "exact multiple");
    expect(packetizer.chunk_count_for(2401) == 3, "one over");
    expect(packetizer.chunk_count_for(0) == 0, "empty count");
    expect(packetizer.chunk_count_for(kMaxFrameBytes) == 82, "max frame chunks");
    const std::vector<std::uint8_t> frame = pattern_frame(2400, 3);
    CollectSink sink;
    std::uint32_t seq = 0;
    packetizer.packetize(describe(frame, 1), seq, sink);
    expect(sink.datagrams.size() == 2, "two datagrams");
    DecodedChunk c;
    decode_chunk(sink.datagrams[1].data(), sink.datagrams[1].size(), &c);
    expect(c.payload_length == 1200 && (c.header.flags & kFlagLastChunk), "full last chunk");

    const std::vector<std::uint8_t> big = pattern_frame(kMaxFrameBytes, 4);
    CollectSink big_sink;
    const PacketizeResult r = packetizer.packetize(describe(big, 2), seq, big_sink);
    expect(r.status == PacketizeStatus::kOk && big_sink.datagrams.size() == 82, "max frame packetized");
    for (const auto& d : big_sink.datagrams) {
        expect(d.size() <= kHeaderSize + kDefaultChunkPayload + kCrcSize, "datagram size bounded");
    }
}

void test_rejections() {
    CameraBridgePacketizer packetizer;
    CollectSink sink;
    std::uint32_t seq = 0;
    FrameDescriptor empty;
    expect(packetizer.packetize(empty, seq, sink).status == PacketizeStatus::kEmptyFrame, "empty rejected");
    const std::vector<std::uint8_t> big = pattern_frame(kMaxFrameBytes + 1);
    expect(packetizer.packetize(describe(big, 1), seq, sink).status == PacketizeStatus::kTooLarge, "too large");
    const std::vector<std::uint8_t> frame = pattern_frame(100, 9);
    FrameDescriptor bad_crc = describe(frame, 2);
    bad_crc.has_expected_crc32 = true;
    bad_crc.expected_crc32 = crc32_ieee(frame.data(), frame.size()) ^ 1u;
    expect(packetizer.packetize(bad_crc, seq, sink).status == PacketizeStatus::kCrcMismatch, "crc mismatch");
    FrameDescriptor good_crc = describe(frame, 3);
    good_crc.has_expected_crc32 = true;
    good_crc.expected_crc32 = crc32_ieee(frame.data(), frame.size());
    expect(packetizer.packetize(good_crc, seq, sink).status == PacketizeStatus::kOk, "matching crc accepted");
    FrameDescriptor bad_format = describe(frame, 4);
    bad_format.format = static_cast<FrameFormat>(2);
    expect(packetizer.packetize(bad_format, seq, sink).status == PacketizeStatus::kBadFormat, "bad format");
    CameraBridgePacketizer small(CameraBridgePacketizer::Config{32, kMaxFrameBytes});
    expect(small.packetize(describe(frame, 5), seq, sink).status == PacketizeStatus::kBadChunkSize, "chunk too small");
    CameraBridgePacketizer huge(CameraBridgePacketizer::Config{2000, kMaxFrameBytes});
    expect(huge.packetize(describe(frame, 6), seq, sink).status == PacketizeStatus::kBadChunkSize, "chunk too big");
    expect(seq == 1, "only the accepted frame consumed a packet seq");
    expect(packetizer.metrics().frames_rejected == 4, "rejections counted");
    expect(packetizer.metrics().crc_mismatches == 1, "crc mismatch counted");
}

void test_send_failure_keeps_sequence_gap() {
    const std::vector<std::uint8_t> frame = pattern_frame(3000, 5);
    CameraBridgePacketizer packetizer;
    CollectSink sink;
    sink.fail_at = 1;
    std::uint32_t seq = 10;
    const PacketizeResult r = packetizer.packetize(describe(frame, 1), seq, sink);
    expect(r.status == PacketizeStatus::kSendFailed, "send failure reported");
    expect(r.chunks_sent == 1 && r.chunks_total == 3, "stopped at failing chunk");
    expect(seq == 12, "failed datagram still consumes its sequence");
    expect(packetizer.metrics().send_failures == 1, "send failure counted");
}

void test_decode_rejections() {
    const std::vector<std::uint8_t> frame = pattern_frame(3000, 6);
    CameraBridgePacketizer packetizer;
    CollectSink sink;
    std::uint32_t seq = 0;
    packetizer.packetize(describe(frame, 9), seq, sink);
    const std::vector<std::uint8_t> good = sink.datagrams[1];
    DecodedChunk c;
    expect(decode_chunk(good.data(), good.size(), &c) == DecodeStatus::kOk, "baseline ok");
    expect(decode_chunk(good.data(), kHeaderSize + 1, &c) == DecodeStatus::kTooShort, "too short");
    expect(decode_chunk(nullptr, 100, &c) == DecodeStatus::kTooShort, "null");

    auto mutated = [&](std::size_t offset, std::uint8_t value, bool refix) {
        std::vector<std::uint8_t> d = good;
        d[offset] = value;
        if (refix) {
            fix_crc(d);
        }
        return d;
    };
    auto status = [&](const std::vector<std::uint8_t>& d) { return decode_chunk(d.data(), d.size(), &c); };

    expect(status(mutated(0, 'X', true)) == DecodeStatus::kBadMagic, "bad magic");
    expect(status(mutated(4, 2, true)) == DecodeStatus::kBadVersion, "bad version");
    expect(status(mutated(5, 2, true)) == DecodeStatus::kBadType, "bad type");
    expect(status(mutated(6, 0x80, true)) == DecodeStatus::kReservedBits, "reserved flag");
    expect(status(mutated(7, 2, true)) == DecodeStatus::kBadFormat, "bad format");
    expect(status(mutated(20, 0x00, false)) == DecodeStatus::kCrcMismatch, "crc corruption");
    std::vector<std::uint8_t> truncated(good.begin(), good.end() - 1);
    expect(status(truncated) == DecodeStatus::kLengthMismatch, "truncated");
    std::vector<std::uint8_t> extended = good;
    extended.push_back(0);
    expect(status(extended) == DecodeStatus::kLengthMismatch, "trailing byte");
    expect(status(mutated(6, kFlagFirstChunk, true)) == DecodeStatus::kBadGeometry, "first flag on middle chunk");
    std::vector<std::uint8_t> index_too_big = good;
    index_too_big[10] = 3;  // chunk_count is 3
    fix_crc(index_too_big);
    expect(status(index_too_big) == DecodeStatus::kBadGeometry, "index >= count");
    std::vector<std::uint8_t> zero_count = good;
    zero_count[12] = 0;
    fix_crc(zero_count);
    expect(status(zero_count) == DecodeStatus::kBadGeometry, "zero count");
    std::vector<std::uint8_t> offset_past = good;
    offset_past[16] = 0xFF;
    offset_past[17] = 0xFF;
    fix_crc(offset_past);
    expect(status(offset_past) == DecodeStatus::kBadGeometry, "offset past end");

    // First chunk must start at offset 0; last chunk must end at frame_size.
    std::vector<std::uint8_t> first = sink.datagrams[0];
    first[16] = 1;
    fix_crc(first);
    expect(status(first) == DecodeStatus::kBadGeometry, "first chunk nonzero offset");
    std::vector<std::uint8_t> last = sink.datagrams[2];
    last[20] = static_cast<std::uint8_t>(last[20] + 1);
    fix_crc(last);
    expect(status(last) == DecodeStatus::kBadGeometry, "last chunk does not end at frame size");
}

void test_custom_chunk_size() {
    CameraBridgePacketizer packetizer(CameraBridgePacketizer::Config{kMaxChunkPayload, kMaxFrameBytes});
    const std::vector<std::uint8_t> frame = pattern_frame(2801, 8);
    CollectSink sink;
    std::uint32_t seq = 0xFFFFFFFEu;
    const PacketizeResult r = packetizer.packetize(describe(frame, 0xFFFF), seq, sink);
    expect(r.status == PacketizeStatus::kOk && sink.datagrams.size() == 3, "1400-byte chunks");
    expect(sink.datagrams[0].size() == kMaxDatagramSize, "max datagram size");
    DecodedChunk c;
    decode_chunk(sink.datagrams[2].data(), sink.datagrams[2].size(), &c);
    expect(c.header.packet_seq == 0u, "packet seq wraps at 2^32");
    expect(c.header.frame_id == 0xFFFF, "frame id preserved");
}

}  // namespace

int main() {
    struct TestCase {
        const char* name;
        void (*fn)();
    };
    const TestCase tests[] = {
        {"crc check values", test_crc_check_values},
        {"golden single chunk bytes", test_golden_single_chunk},
        {"multi chunk round trip", test_multi_chunk_round_trip},
        {"exact multiple and limits", test_exact_multiple_and_limits},
        {"packetize rejections", test_rejections},
        {"send failure keeps sequence gap", test_send_failure_keeps_sequence_gap},
        {"decode rejections", test_decode_rejections},
        {"custom chunk size and seq wrap", test_custom_chunk_size},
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
    std::cout << (count - static_cast<std::size_t>(failures)) << '/' << count << " camera bridge tests passed ("
              << g_checks << " checks)\n";
    return failures == 0 ? 0 : 1;
}
