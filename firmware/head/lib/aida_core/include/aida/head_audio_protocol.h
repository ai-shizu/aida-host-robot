#pragma once

// XIAO ESP32S3 Sense head PDM audio frame encoder and streaming state machine.
// Frame format: docs/head-audio-protocol.md (24-byte header + PCM payload + CRC32 trailer,
// little endian). The operator PC decoder is scripts/aida_head_audio_receiver.py.
// This header has no Arduino / ESP-IDF dependency so it can be unit tested on the host.

#include <cstddef>
#include <cstdint>

namespace aida::head_audio {

inline constexpr std::uint8_t kMagic[4] = {'A', 'I', 'D', 'A'};
inline constexpr std::uint8_t kVersion = 1;
inline constexpr std::uint8_t kFlagEndOfStream = 0x01;
inline constexpr std::size_t kHeaderSize = 24;
inline constexpr std::size_t kCrcSize = 4;
inline constexpr std::size_t kFrameOverhead = kHeaderSize + kCrcSize;
inline constexpr std::uint32_t kSampleRateHz = 16000;
inline constexpr std::uint8_t kChannels = 1;
inline constexpr std::uint8_t kBitsPerSample = 16;
inline constexpr std::size_t kBytesPerSample = 2;

// 20 ms per frame: 320 samples, 640 payload bytes, 668 byte datagram.
inline constexpr std::size_t kDefaultFrameSamples = 320;

// The payload length field is uint16 and must hold a whole number of 16-bit samples.
inline constexpr std::size_t kMaxPayloadBytes = 0xFFFEu;
inline constexpr std::size_t kMaxSamplesPerFrame = kMaxPayloadBytes / kBytesPerSample;
inline constexpr std::size_t kMaxFrameBytes = kFrameOverhead + kMaxPayloadBytes;

// Conservative datagram limit for one Ethernet MTU (1500 - 20 IPv4 - 8 UDP).
inline constexpr std::size_t kMaxUdpDatagramBytes = 1472;
inline constexpr std::size_t kMaxSamplesPerDatagram = (kMaxUdpDatagramBytes - kFrameOverhead) / kBytesPerSample;

enum class EncodeStatus : std::uint8_t {
    kOk = 0,
    kNullOutput,
    kNullSamples,
    kInvalidSampleCount,  // more than kMaxSamplesPerFrame
    kBufferTooSmall,
};

const char* encode_status_name(EncodeStatus status);

// Bytes needed for a frame with sample_count samples (0 when sample_count is too large).
std::size_t encoded_frame_size(std::size_t sample_count);

// Encodes one frame. flags keeps only bit 0 (end of stream); reserved bits are written as 0.
// sample_count may be 0 (for example an end-of-stream frame without audio). On success
// *out_length receives the frame size. On failure the output buffer is not used as a frame
// and *out_length (if non-null) is set to 0.
EncodeStatus encode_frame(std::uint32_t sequence,
                          std::uint32_t timestamp_ms,
                          std::uint8_t flags,
                          const std::int16_t* samples,
                          std::size_t sample_count,
                          std::uint8_t* out,
                          std::size_t out_capacity,
                          std::size_t* out_length);

// Reads back the fields of a frame produced by encode_frame (used by tests and tools).
struct DecodedFrame {
    std::uint8_t version = 0;
    std::uint8_t flags = 0;
    std::uint32_t sequence = 0;
    std::uint32_t timestamp_ms = 0;
    std::uint32_t sample_rate = 0;
    std::uint8_t channels = 0;
    std::uint8_t bits_per_sample = 0;
    std::uint16_t payload_length = 0;
    const std::uint8_t* payload = nullptr;
};

// Returns false when the buffer is too short, the magic/version is wrong, the length does
// not match, or the CRC32 does not match.
bool decode_frame(const std::uint8_t* data, std::size_t length, DecodedFrame* out);

// --------------------------------------------------------------------------- streaming

enum class StopReason : std::uint8_t {
    kNone = 0,
    kExplicitStop,
    kSafetyTimeout,
    kCaptureError,
};

const char* stop_reason_name(StopReason reason);

struct StreamConfig {
    // Auto-stop after this many milliseconds of streaming. 0 disables the safety timeout
    // (not recommended on the head battery).
    std::uint32_t max_stream_ms = 10000;
    std::size_t frame_samples = kDefaultFrameSamples;
};

// Host-testable streaming state. Audio streaming is stopped at boot. start() begins a
// session with sequence 0. stop(), the safety timeout, or a capture error ends the session
// and arms exactly one end-of-stream frame, which the caller sends with
// take_end_of_stream().
class StreamController {
public:
    explicit StreamController(const StreamConfig& config = StreamConfig());

    // Returns true when a new session started. Ignored (returns false) while streaming.
    bool start(std::uint32_t now_ms);
    // Explicit stop. Returns true when a running session was stopped.
    bool stop(std::uint32_t now_ms);
    // Stops on capture failure. Returns true when a running session was stopped.
    bool fail(std::uint32_t now_ms);
    // Call periodically; applies the safety timeout. Returns true when the timeout fired.
    bool poll(std::uint32_t now_ms);

    bool streaming() const { return streaming_; }
    std::uint32_t sequence() const { return sequence_; }
    // Overrides the next sequence (host emitter uses it to exercise uint32 wrap).
    void set_sequence(std::uint32_t sequence) { sequence_ = sequence; }
    // Returns the sequence for the next frame and advances it (uint32 wrap).
    std::uint32_t take_sequence();
    std::size_t frame_samples() const { return config_.frame_samples; }
    std::uint32_t max_stream_ms() const { return config_.max_stream_ms; }
    std::uint32_t elapsed_ms(std::uint32_t now_ms) const;
    StopReason last_stop_reason() const { return last_stop_reason_; }
    bool end_of_stream_pending() const { return end_of_stream_pending_; }
    // True once per stop; the caller then sends an end-of-stream frame.
    bool take_end_of_stream();
    std::uint32_t sessions_started() const { return sessions_started_; }

private:
    bool finish(StopReason reason);

    StreamConfig config_;
    bool streaming_ = false;
    bool end_of_stream_pending_ = false;
    std::uint32_t sequence_ = 0;
    std::uint32_t started_ms_ = 0;
    std::uint32_t sessions_started_ = 0;
    StopReason last_stop_reason_ = StopReason::kNone;
};

// Sample accumulator that groups microphone samples into fixed-size frames.
class FrameAssembler {
public:
    explicit FrameAssembler(std::size_t frame_samples = kDefaultFrameSamples);

    std::size_t frame_samples() const { return frame_samples_; }
    std::size_t pending() const { return count_; }
    const std::int16_t* data() const { return buffer_; }

    // Appends up to the remaining room of the current frame and returns how many samples
    // were consumed. The caller checks complete() and calls reset() after sending.
    std::size_t push(const std::int16_t* samples, std::size_t count);
    bool complete() const { return count_ >= frame_samples_; }
    void reset() { count_ = 0; }

private:
    std::size_t frame_samples_;
    std::size_t count_ = 0;
    std::int16_t buffer_[kMaxSamplesPerDatagram]{};
};

// Serial console commands for explicit start/stop ("audio start", "audio stop",
// "audio status"). Case-insensitive, surrounding whitespace ignored.
enum class AudioCommand : std::uint8_t {
    kNone = 0,
    kStart,
    kStop,
    kStatus,
    kUnknown,
};

AudioCommand parse_audio_command(const char* line);

}  // namespace aida::head_audio
