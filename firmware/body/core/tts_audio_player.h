#pragma once

// Body-side TTS audio playback core for operator PC -> body speaker streaming.
// Arduino-independent C++17. Wire format: docs/body-tts-audio-protocol.md.
//
// The module decodes and validates AIDA TTS frames (magic "ATTS", version 1,
// CRC16-CCITT-FALSE), reassembles PCM frames in a fixed-size jitter buffer,
// runs the utterance lifecycle
//   IDLE -> BUFFERING -> PLAYING -> DRAINING -> IDLE
//                  \-> STOPPING (barge-in) -> IDLE
// and renders mono 16-bit samples or interleaved stereo samples for the
// MAX98357A (I2S_CHANNEL_FMT_RIGHT_LEFT, same sample on both slots).
//
// No dynamic allocation: all storage lives inside the TtsAudioPlayer object.

#include <array>
#include <cstddef>
#include <cstdint>

namespace aida::body::tts {

constexpr std::array<std::uint8_t, 4> kMagic = {0x41, 0x54, 0x54, 0x53};  // "ATTS"
constexpr std::uint8_t kProtocolVersion = 1;
constexpr std::size_t kHeaderSize = 24;
constexpr std::size_t kCrcSize = 2;
constexpr std::uint32_t kSampleRateHz = 16000;
constexpr std::uint8_t kChannels = 1;
constexpr std::uint8_t kBitsPerSample = 16;
constexpr std::size_t kFrameSamples = 320;  // 20 ms
constexpr std::size_t kMaxPayloadBytes = kFrameSamples * 2;
constexpr std::size_t kMaxFrameBytes = kHeaderSize + kMaxPayloadBytes + kCrcSize;

constexpr std::uint8_t kFlagLastPcm = 0x01;     // PCM: this is the last PCM frame of the utterance
constexpr std::uint8_t kFlagBargeIn = 0x01;    // STOP: interruption (barge-in); informational
constexpr std::uint8_t kKnownFlagsMask = 0x01; // every other flag bit is reserved and must be 0

enum class FrameType : std::uint8_t {
    kStart = 1,
    kPcm = 2,
    kEnd = 3,
    kStop = 4,
};

const char* frame_type_name(FrameType type);

// CRC-16/CCITT-FALSE: polynomial 0x1021, init 0xFFFF, no reflection, xorout 0.
// Check value for "123456789" is 0x29B1. Same CRC as ESP-NOW wire protocol v1.
std::uint16_t crc16_ccitt_false(const std::uint8_t* data, std::size_t length);

struct FrameHeader {
    FrameType type = FrameType::kStart;
    std::uint8_t flags = 0;
    std::uint16_t utterance_id = 0;
    std::uint16_t seq = 0;
    std::uint32_t timestamp_ms = 0;
    std::uint32_t sample_rate_hz = kSampleRateHz;
    std::uint16_t payload_len = 0;
};

enum class DecodeStatus : std::uint8_t {
    kOk = 0,
    kTooShort,
    kBadMagic,
    kBadVersion,
    kBadType,
    kReservedBits,
    kLengthMismatch,
    kCrcMismatch,
    kBadFormat,
    kBadPayload,
};

const char* decode_status_name(DecodeStatus status);

struct DecodedFrame {
    FrameHeader header{};
    const std::uint8_t* payload = nullptr;  // points into the input datagram
    std::size_t payload_length = 0;
};

// Validates one datagram (1 datagram = 1 frame). On success out->payload points
// into data. Never reads outside [data, data + length).
DecodeStatus decode_frame(const std::uint8_t* data, std::size_t length, DecodedFrame* out);

// Encodes one frame into out. Returns the encoded length, or 0 if the arguments
// are invalid or the output buffer is too small. payload may be null when
// payload_length is 0. Mainly for host tests and tools.
std::size_t encode_frame(const FrameHeader& header,
                         const std::uint8_t* payload,
                         std::size_t payload_length,
                         std::uint8_t* out,
                         std::size_t out_capacity);

enum class PlayerState : std::uint8_t {
    kIdle = 0,
    kBuffering,
    kPlaying,
    kDraining,
    kStopping,
};

const char* player_state_name(PlayerState state);

enum class ReceiveResult : std::uint8_t {
    kAccepted = 0,       // PCM frame stored
    kStarted,            // utterance started (START or implicit start)
    kEndReceived,        // END accepted
    kStopped,            // STOP accepted, barge-in ramp started
    kDuplicate,          // PCM frame already buffered or already played
    kLate,               // PCM frame arrived after its playout point (already concealed)
    kBufferedOutOfOrder, // PCM frame stored ahead of a missing earlier frame
    kRejectedDecode,     // failed decode_frame
    kRejectedStale,      // frame belongs to an older or already finished utterance
    kRejectedNoUtterance,// PCM/END while idle
    kDroppedBufferFull,  // jitter buffer full or frame too far ahead
    kDroppedTooLong,     // utterance exceeded max_utterance_ms
};

const char* receive_result_name(ReceiveResult result);

struct PlayerMetrics {
    std::uint32_t frames_received = 0;   // datagrams passed to on_frame
    std::uint32_t frames_accepted = 0;   // valid frames acted upon
    std::uint32_t frames_dropped = 0;    // valid frames discarded (duplicate, late, stale, full, ...)
    std::uint32_t decode_errors = 0;     // datagrams rejected by decode_frame
    std::uint32_t crc_errors = 0;        // subset of decode_errors with CRC mismatch
    std::uint32_t pcm_frames_played = 0;
    std::uint32_t pcm_frames_concealed = 0;  // missing frames replaced by silence
    std::uint32_t duplicates = 0;
    std::uint32_t out_of_order = 0;
    std::uint32_t late_frames = 0;
    std::uint32_t stale_frames = 0;
    std::uint32_t buffer_overflows = 0;
    std::uint32_t underruns = 0;         // playout starved mid-utterance (not after END)
    std::uint32_t rebuffers = 0;         // PLAYING -> BUFFERING after starvation
    std::uint32_t utterances_started = 0;
    std::uint32_t utterances_completed = 0;
    std::uint32_t utterances_interrupted = 0;
    std::uint32_t receive_timeouts = 0;
};

class TtsAudioPlayer {
public:
    static constexpr std::size_t kMaxSlots = 16;

    struct Config {
        std::uint8_t jitter_slots = 8;        // frames the jitter buffer holds (1..kMaxSlots)
        std::uint8_t prebuffer_frames = 3;    // frames buffered before PLAYING starts (END releases earlier)
        std::uint16_t gain_q15 = 32768;       // 32768 = unity gain, saturating
        std::uint16_t stop_ramp_samples = 80; // 5 ms fade to zero on barge-in STOP
        std::uint32_t receive_timeout_ms = 1000;  // no valid frame for this long ends the utterance (0 = off)
        std::uint32_t max_utterance_ms = 60000;   // PCM beyond this per utterance is dropped (0 = unlimited)
        bool rebuffer_on_underrun = true;
    };

    TtsAudioPlayer();
    explicit TtsAudioPlayer(Config config);

    // Feeds one received datagram. now_ms is a millisecond clock (wrap-safe).
    ReceiveResult on_frame(const std::uint8_t* data, std::size_t length, std::uint32_t now_ms);

    // Local barge-in (e.g. serial command or safety stop). Same effect as STOP
    // for the current utterance. Returns true if an utterance was active.
    bool stop(std::uint32_t now_ms);

    // Advances time: applies the receive timeout. Call from the service loop.
    void tick(std::uint32_t now_ms);

    // Renders up to max_samples mono samples with gain and saturation applied.
    // Missing audio is filled with silence. Returns the number of samples that
    // carry utterance audio (the rest of [0, max_samples) is silence).
    std::size_t render(std::int16_t* mono, std::size_t max_samples, std::uint32_t now_ms);

    // Same as render, but writes 2 * max_samples interleaved int16 values
    // (left = right = mono sample) for I2S_CHANNEL_FMT_RIGHT_LEFT.
    std::size_t render_stereo(std::int16_t* interleaved, std::size_t max_samples, std::uint32_t now_ms);

    PlayerState state() const { return state_; }
    bool is_active() const { return state_ != PlayerState::kIdle; }
    std::uint16_t utterance_id() const { return utterance_id_; }
    std::size_t buffered_frames() const { return buffered_frames_; }
    const PlayerMetrics& metrics() const { return metrics_; }
    DecodeStatus last_decode_status() const { return last_decode_status_; }

    void set_gain_q15(std::uint16_t gain_q15) { config_.gain_q15 = gain_q15; }
    std::uint16_t gain_q15() const { return config_.gain_q15; }

private:
    struct Slot {
        bool present = false;
        std::uint16_t samples = 0;
        std::array<std::int16_t, kFrameSamples> data{};
    };

    ReceiveResult handle_start(const DecodedFrame& frame, std::uint32_t now_ms);
    ReceiveResult handle_pcm(const DecodedFrame& frame, std::uint32_t now_ms);
    ReceiveResult handle_end(const DecodedFrame& frame);
    ReceiveResult handle_stop(const DecodedFrame& frame);
    void begin_utterance(std::uint16_t utterance_id);
    void finish_utterance(bool interrupted);
    void begin_barge_in();
    void clear_buffer();
    bool is_stale(std::uint16_t utterance_id) const;
    bool pop_next_frame();
    bool any_future_frame() const;
    std::int16_t apply_gain(std::int16_t sample) const;

    Config config_;
    PlayerState state_ = PlayerState::kIdle;

    bool has_utterance_ = false;
    std::uint16_t utterance_id_ = 0;  // current or most recent utterance
    bool end_received_ = false;
    bool interrupted_ = false;
    std::uint32_t utterance_start_ms_ = 0;
    std::uint32_t last_valid_frame_ms_ = 0;
    bool starved_ = false;

    std::uint32_t next_play_seq_ = 0;  // next PCM sequence to play (may pass 0xFFFF before wrap check)
    std::array<Slot, kMaxSlots> slots_{};
    std::size_t buffered_frames_ = 0;

    std::array<std::int16_t, kFrameSamples> current_{};
    std::size_t current_samples_ = 0;
    std::size_t current_offset_ = 0;

    std::int16_t last_output_ = 0;
    std::uint16_t ramp_total_ = 0;
    std::uint16_t ramp_remaining_ = 0;

    PlayerMetrics metrics_{};
    DecodeStatus last_decode_status_ = DecodeStatus::kOk;
};

// Expands mono samples to interleaved stereo (L = R = sample). Returns the
// number of stereo frames written. Safe when out_capacity is too small.
std::size_t mono_to_stereo_interleaved(const std::int16_t* mono,
                                      std::size_t samples,
                                      std::int16_t* out,
                                      std::size_t out_capacity);

// Saturating gain: sample * gain_q15 / 32768, clamped to int16 range.
std::int16_t apply_gain_q15(std::int16_t sample, std::uint16_t gain_q15);

}  // namespace aida::body::tts
