#include "tts_audio_player.h"

#include <algorithm>
#include <cstring>

namespace aida::body::tts {

namespace {

std::uint16_t read_u16(const std::uint8_t* p) {
    return static_cast<std::uint16_t>(p[0] | (static_cast<std::uint16_t>(p[1]) << 8));
}

std::uint32_t read_u32(const std::uint8_t* p) {
    return static_cast<std::uint32_t>(p[0]) | (static_cast<std::uint32_t>(p[1]) << 8) |
           (static_cast<std::uint32_t>(p[2]) << 16) | (static_cast<std::uint32_t>(p[3]) << 24);
}

void write_u16(std::uint8_t* p, std::uint16_t v) {
    p[0] = static_cast<std::uint8_t>(v & 0xFF);
    p[1] = static_cast<std::uint8_t>(v >> 8);
}

void write_u32(std::uint8_t* p, std::uint32_t v) {
    p[0] = static_cast<std::uint8_t>(v & 0xFF);
    p[1] = static_cast<std::uint8_t>((v >> 8) & 0xFF);
    p[2] = static_cast<std::uint8_t>((v >> 16) & 0xFF);
    p[3] = static_cast<std::uint8_t>((v >> 24) & 0xFF);
}

bool valid_type(std::uint8_t type) {
    return type >= static_cast<std::uint8_t>(FrameType::kStart) &&
           type <= static_cast<std::uint8_t>(FrameType::kStop);
}

// Serial-number comparison for uint16 utterance ids (RFC 1982 style).
bool id_is_newer(std::uint16_t candidate, std::uint16_t reference) {
    const std::uint16_t diff = static_cast<std::uint16_t>(candidate - reference);
    return diff != 0 && diff < 0x8000;
}

constexpr std::uint32_t kMaxPcmSeq = 0xFFFF;

}  // namespace

const char* frame_type_name(FrameType type) {
    switch (type) {
        case FrameType::kStart: return "START";
        case FrameType::kPcm: return "PCM";
        case FrameType::kEnd: return "END";
        case FrameType::kStop: return "STOP";
    }
    return "UNKNOWN";
}

std::uint16_t crc16_ccitt_false(const std::uint8_t* data, std::size_t length) {
    std::uint16_t crc = 0xFFFF;
    for (std::size_t i = 0; i < length; ++i) {
        crc ^= static_cast<std::uint16_t>(static_cast<std::uint16_t>(data[i]) << 8);
        for (int bit = 0; bit < 8; ++bit) {
            if ((crc & 0x8000) != 0) {
                crc = static_cast<std::uint16_t>((crc << 1) ^ 0x1021);
            } else {
                crc = static_cast<std::uint16_t>(crc << 1);
            }
        }
    }
    return crc;
}

const char* decode_status_name(DecodeStatus status) {
    switch (status) {
        case DecodeStatus::kOk: return "ok";
        case DecodeStatus::kTooShort: return "too_short";
        case DecodeStatus::kBadMagic: return "bad_magic";
        case DecodeStatus::kBadVersion: return "bad_version";
        case DecodeStatus::kBadType: return "bad_type";
        case DecodeStatus::kReservedBits: return "reserved_bits";
        case DecodeStatus::kLengthMismatch: return "length_mismatch";
        case DecodeStatus::kCrcMismatch: return "crc_mismatch";
        case DecodeStatus::kBadFormat: return "bad_format";
        case DecodeStatus::kBadPayload: return "bad_payload";
    }
    return "unknown";
}

DecodeStatus decode_frame(const std::uint8_t* data, std::size_t length, DecodedFrame* out) {
    if (data == nullptr || out == nullptr || length < kHeaderSize + kCrcSize) {
        return DecodeStatus::kTooShort;
    }
    if (!std::equal(kMagic.begin(), kMagic.end(), data)) {
        return DecodeStatus::kBadMagic;
    }
    if (data[4] != kProtocolVersion) {
        return DecodeStatus::kBadVersion;
    }
    if (!valid_type(data[5])) {
        return DecodeStatus::kBadType;
    }
    const auto type = static_cast<FrameType>(data[5]);
    const std::uint8_t flags = data[6];
    if ((flags & static_cast<std::uint8_t>(~kKnownFlagsMask)) != 0 || data[7] != 0) {
        return DecodeStatus::kReservedBits;
    }
    if (type == FrameType::kStart || type == FrameType::kEnd) {
        if (flags != 0) {
            return DecodeStatus::kReservedBits;
        }
    }
    const std::uint16_t payload_len = read_u16(data + 22);
    if (payload_len > kMaxPayloadBytes) {
        return DecodeStatus::kLengthMismatch;
    }
    const std::size_t expected = kHeaderSize + payload_len + kCrcSize;
    if (length != expected) {
        return DecodeStatus::kLengthMismatch;
    }
    const std::uint16_t received_crc = read_u16(data + kHeaderSize + payload_len);
    if (crc16_ccitt_false(data, kHeaderSize + payload_len) != received_crc) {
        return DecodeStatus::kCrcMismatch;
    }
    const std::uint32_t sample_rate = read_u32(data + 16);
    if (sample_rate != kSampleRateHz || data[20] != kChannels || data[21] != kBitsPerSample) {
        return DecodeStatus::kBadFormat;
    }
    if (type == FrameType::kPcm) {
        if (payload_len == 0 || (payload_len % 2) != 0) {
            return DecodeStatus::kBadPayload;
        }
    } else if (payload_len != 0) {
        return DecodeStatus::kBadPayload;
    }

    out->header.type = type;
    out->header.flags = flags;
    out->header.utterance_id = read_u16(data + 8);
    out->header.seq = read_u16(data + 10);
    out->header.timestamp_ms = read_u32(data + 12);
    out->header.sample_rate_hz = sample_rate;
    out->header.payload_len = payload_len;
    out->payload = data + kHeaderSize;
    out->payload_length = payload_len;
    return DecodeStatus::kOk;
}

std::size_t encode_frame(const FrameHeader& header,
                         const std::uint8_t* payload,
                         std::size_t payload_length,
                         std::uint8_t* out,
                         std::size_t out_capacity) {
    if (out == nullptr || payload_length > kMaxPayloadBytes) {
        return 0;
    }
    if (payload_length > 0 && payload == nullptr) {
        return 0;
    }
    const std::size_t total = kHeaderSize + payload_length + kCrcSize;
    if (out_capacity < total) {
        return 0;
    }
    std::copy(kMagic.begin(), kMagic.end(), out);
    out[4] = kProtocolVersion;
    out[5] = static_cast<std::uint8_t>(header.type);
    out[6] = header.flags;
    out[7] = 0;
    write_u16(out + 8, header.utterance_id);
    write_u16(out + 10, header.seq);
    write_u32(out + 12, header.timestamp_ms);
    write_u32(out + 16, header.sample_rate_hz);
    out[20] = kChannels;
    out[21] = kBitsPerSample;
    write_u16(out + 22, static_cast<std::uint16_t>(payload_length));
    if (payload_length > 0) {
        std::memcpy(out + kHeaderSize, payload, payload_length);
    }
    write_u16(out + kHeaderSize + payload_length, crc16_ccitt_false(out, kHeaderSize + payload_length));
    return total;
}

const char* player_state_name(PlayerState state) {
    switch (state) {
        case PlayerState::kIdle: return "IDLE";
        case PlayerState::kBuffering: return "BUFFERING";
        case PlayerState::kPlaying: return "PLAYING";
        case PlayerState::kDraining: return "DRAINING";
        case PlayerState::kStopping: return "STOPPING";
    }
    return "UNKNOWN";
}

const char* receive_result_name(ReceiveResult result) {
    switch (result) {
        case ReceiveResult::kAccepted: return "accepted";
        case ReceiveResult::kStarted: return "started";
        case ReceiveResult::kEndReceived: return "end_received";
        case ReceiveResult::kStopped: return "stopped";
        case ReceiveResult::kDuplicate: return "duplicate";
        case ReceiveResult::kLate: return "late";
        case ReceiveResult::kBufferedOutOfOrder: return "buffered_out_of_order";
        case ReceiveResult::kRejectedDecode: return "rejected_decode";
        case ReceiveResult::kRejectedStale: return "rejected_stale";
        case ReceiveResult::kRejectedNoUtterance: return "rejected_no_utterance";
        case ReceiveResult::kDroppedBufferFull: return "dropped_buffer_full";
        case ReceiveResult::kDroppedTooLong: return "dropped_too_long";
    }
    return "unknown";
}

std::int16_t apply_gain_q15(std::int16_t sample, std::uint16_t gain_q15) {
    const std::int32_t scaled = (static_cast<std::int32_t>(sample) * static_cast<std::int32_t>(gain_q15)) / 32768;
    if (scaled > 32767) {
        return 32767;
    }
    if (scaled < -32768) {
        return -32768;
    }
    return static_cast<std::int16_t>(scaled);
}

std::size_t mono_to_stereo_interleaved(const std::int16_t* mono,
                                      std::size_t samples,
                                      std::int16_t* out,
                                      std::size_t out_capacity) {
    if (mono == nullptr || out == nullptr) {
        return 0;
    }
    const std::size_t frames = std::min(samples, out_capacity / 2);
    for (std::size_t i = 0; i < frames; ++i) {
        out[2 * i] = mono[i];
        out[2 * i + 1] = mono[i];
    }
    return frames;
}

TtsAudioPlayer::TtsAudioPlayer() : TtsAudioPlayer(Config{}) {}

TtsAudioPlayer::TtsAudioPlayer(Config config) : config_(config) {
    if (config_.jitter_slots == 0) {
        config_.jitter_slots = 1;
    }
    if (config_.jitter_slots > kMaxSlots) {
        config_.jitter_slots = static_cast<std::uint8_t>(kMaxSlots);
    }
    if (config_.prebuffer_frames == 0) {
        config_.prebuffer_frames = 1;
    }
    if (config_.prebuffer_frames > config_.jitter_slots) {
        config_.prebuffer_frames = config_.jitter_slots;
    }
}

void TtsAudioPlayer::clear_buffer() {
    for (auto& slot : slots_) {
        slot.present = false;
    }
    buffered_frames_ = 0;
    current_samples_ = 0;
    current_offset_ = 0;
}

void TtsAudioPlayer::begin_utterance(std::uint16_t utterance_id) {
    if (is_active()) {
        // A newer utterance replaces the current one: count it as interrupted.
        ++metrics_.utterances_interrupted;
    }
    clear_buffer();
    has_utterance_ = true;
    utterance_id_ = utterance_id;
    end_received_ = false;
    interrupted_ = false;
    next_play_seq_ = 0;
    starved_ = false;
    ramp_remaining_ = 0;
    state_ = PlayerState::kBuffering;
    ++metrics_.utterances_started;
}

void TtsAudioPlayer::finish_utterance(bool interrupted) {
    clear_buffer();
    if (interrupted) {
        ++metrics_.utterances_interrupted;
    } else {
        ++metrics_.utterances_completed;
    }
    end_received_ = false;
    starved_ = false;
    state_ = PlayerState::kIdle;
}

void TtsAudioPlayer::begin_barge_in() {
    clear_buffer();
    interrupted_ = true;
    ramp_total_ = config_.stop_ramp_samples;
    // Nothing audible to fade if the last output was already silence.
    ramp_remaining_ = last_output_ == 0 ? 0 : ramp_total_;
    state_ = PlayerState::kStopping;
}

bool TtsAudioPlayer::is_stale(std::uint16_t utterance_id) const {
    if (!has_utterance_) {
        return false;
    }
    if (utterance_id == utterance_id_) {
        return false;
    }
    return !id_is_newer(utterance_id, utterance_id_);
}

ReceiveResult TtsAudioPlayer::handle_start(const DecodedFrame& frame, std::uint32_t now_ms) {
    const std::uint16_t id = frame.header.utterance_id;
    if (has_utterance_ && id == utterance_id_) {
        // Duplicate START of the current or just finished utterance.
        ++metrics_.duplicates;
        ++metrics_.frames_dropped;
        return ReceiveResult::kDuplicate;
    }
    if (is_stale(id)) {
        ++metrics_.stale_frames;
        ++metrics_.frames_dropped;
        return ReceiveResult::kRejectedStale;
    }
    begin_utterance(id);
    utterance_start_ms_ = now_ms;
    ++metrics_.frames_accepted;
    return ReceiveResult::kStarted;
}

ReceiveResult TtsAudioPlayer::handle_pcm(const DecodedFrame& frame, std::uint32_t now_ms) {
    const std::uint16_t id = frame.header.utterance_id;
    ReceiveResult result = ReceiveResult::kAccepted;
    if (!has_utterance_ || id != utterance_id_) {
        if (is_stale(id)) {
            ++metrics_.stale_frames;
            ++metrics_.frames_dropped;
            return ReceiveResult::kRejectedStale;
        }
        // Newer utterance whose START was lost: start implicitly.
        begin_utterance(id);
        utterance_start_ms_ = now_ms;
        result = ReceiveResult::kStarted;
    } else if (!is_active()) {
        // Late packet of an utterance that already finished or was stopped.
        ++metrics_.stale_frames;
        ++metrics_.frames_dropped;
        return ReceiveResult::kRejectedStale;
    } else if (state_ == PlayerState::kStopping) {
        ++metrics_.stale_frames;
        ++metrics_.frames_dropped;
        return ReceiveResult::kRejectedStale;
    }

    if (config_.max_utterance_ms > 0 &&
        static_cast<std::uint32_t>(now_ms - utterance_start_ms_) > config_.max_utterance_ms) {
        ++metrics_.frames_dropped;
        return ReceiveResult::kDroppedTooLong;
    }

    const std::uint32_t seq = frame.header.seq;
    if (seq < next_play_seq_) {
        ++metrics_.late_frames;
        ++metrics_.frames_dropped;
        return ReceiveResult::kLate;
    }
    const std::uint32_t ahead = seq - next_play_seq_;
    if (ahead >= config_.jitter_slots) {
        ++metrics_.buffer_overflows;
        ++metrics_.frames_dropped;
        return ReceiveResult::kDroppedBufferFull;
    }
    Slot& slot = slots_[seq % config_.jitter_slots];
    if (slot.present) {
        ++metrics_.duplicates;
        ++metrics_.frames_dropped;
        return ReceiveResult::kDuplicate;
    }
    const std::size_t samples = frame.payload_length / 2;
    for (std::size_t i = 0; i < samples; ++i) {
        slot.data[i] = static_cast<std::int16_t>(read_u16(frame.payload + 2 * i));
    }
    slot.samples = static_cast<std::uint16_t>(samples);
    slot.present = true;
    ++buffered_frames_;
    ++metrics_.frames_accepted;

    bool out_of_order = false;
    for (std::uint32_t s = next_play_seq_; s < seq; ++s) {
        if (!slots_[s % config_.jitter_slots].present) {
            out_of_order = true;
            break;
        }
    }
    if (out_of_order) {
        ++metrics_.out_of_order;
        return ReceiveResult::kBufferedOutOfOrder;
    }
    return result;
}

ReceiveResult TtsAudioPlayer::handle_end(const DecodedFrame& frame) {
    const std::uint16_t id = frame.header.utterance_id;
    if (!has_utterance_ || id != utterance_id_) {
        if (has_utterance_ && id_is_newer(id, utterance_id_)) {
            // END of an utterance we never heard: remember it so late packets are stale.
            if (is_active()) {
                ++metrics_.utterances_interrupted;
            }
            clear_buffer();
            has_utterance_ = true;
            utterance_id_ = id;
            state_ = PlayerState::kIdle;
            ++metrics_.frames_accepted;
            return ReceiveResult::kEndReceived;
        }
        ++metrics_.stale_frames;
        ++metrics_.frames_dropped;
        return ReceiveResult::kRejectedStale;
    }
    if (!is_active() || state_ == PlayerState::kStopping) {
        ++metrics_.stale_frames;
        ++metrics_.frames_dropped;
        return ReceiveResult::kRejectedStale;
    }
    if (end_received_) {
        ++metrics_.duplicates;
        ++metrics_.frames_dropped;
        return ReceiveResult::kDuplicate;
    }
    end_received_ = true;
    ++metrics_.frames_accepted;
    return ReceiveResult::kEndReceived;
}

ReceiveResult TtsAudioPlayer::handle_stop(const DecodedFrame& frame) {
    const std::uint16_t id = frame.header.utterance_id;
    if (has_utterance_ && id != utterance_id_ && id_is_newer(id, utterance_id_)) {
        // STOP for a newer utterance that has not started yet (START/PCM lost or
        // still in flight). Interrupt the current one and mark the newer id as
        // cancelled so its late packets are rejected.
        if (is_active()) {
            begin_barge_in();
        }
        utterance_id_ = id;
        ++metrics_.frames_accepted;
        return ReceiveResult::kStopped;
    }
    if (!has_utterance_ || id != utterance_id_ || !is_active()) {
        if (has_utterance_ && id == utterance_id_) {
            ++metrics_.duplicates;
        } else {
            ++metrics_.stale_frames;
        }
        ++metrics_.frames_dropped;
        return has_utterance_ && id == utterance_id_ ? ReceiveResult::kDuplicate : ReceiveResult::kRejectedStale;
    }
    if (state_ == PlayerState::kStopping) {
        ++metrics_.duplicates;
        ++metrics_.frames_dropped;
        return ReceiveResult::kDuplicate;
    }
    begin_barge_in();
    ++metrics_.frames_accepted;
    return ReceiveResult::kStopped;
}

ReceiveResult TtsAudioPlayer::on_frame(const std::uint8_t* data, std::size_t length, std::uint32_t now_ms) {
    ++metrics_.frames_received;
    DecodedFrame frame;
    const DecodeStatus status = decode_frame(data, length, &frame);
    last_decode_status_ = status;
    if (status != DecodeStatus::kOk) {
        ++metrics_.decode_errors;
        if (status == DecodeStatus::kCrcMismatch) {
            ++metrics_.crc_errors;
        }
        return ReceiveResult::kRejectedDecode;
    }
    last_valid_frame_ms_ = now_ms;
    switch (frame.header.type) {
        case FrameType::kStart: return handle_start(frame, now_ms);
        case FrameType::kPcm: return handle_pcm(frame, now_ms);
        case FrameType::kEnd: return handle_end(frame);
        case FrameType::kStop: return handle_stop(frame);
    }
    return ReceiveResult::kRejectedDecode;
}

bool TtsAudioPlayer::stop(std::uint32_t now_ms) {
    (void)now_ms;
    if (!is_active() || state_ == PlayerState::kStopping) {
        return false;
    }
    begin_barge_in();
    return true;
}

void TtsAudioPlayer::tick(std::uint32_t now_ms) {
    if (!is_active() || state_ == PlayerState::kStopping || end_received_) {
        return;
    }
    if (config_.receive_timeout_ms == 0) {
        return;
    }
    if (static_cast<std::uint32_t>(now_ms - last_valid_frame_ms_) >= config_.receive_timeout_ms) {
        ++metrics_.receive_timeouts;
        // Treat as end of stream: play out what is buffered, then go idle.
        end_received_ = true;
    }
}

bool TtsAudioPlayer::pop_next_frame() {
    if (next_play_seq_ > kMaxPcmSeq) {
        return false;
    }
    Slot& slot = slots_[next_play_seq_ % config_.jitter_slots];
    if (!slot.present) {
        return false;
    }
    std::copy_n(slot.data.begin(), slot.samples, current_.begin());
    current_samples_ = slot.samples;
    current_offset_ = 0;
    slot.present = false;
    --buffered_frames_;
    ++next_play_seq_;
    ++metrics_.pcm_frames_played;
    return true;
}

bool TtsAudioPlayer::any_future_frame() const {
    for (std::size_t i = 0; i < config_.jitter_slots; ++i) {
        if (slots_[i].present) {
            return true;
        }
    }
    return false;
}

std::int16_t TtsAudioPlayer::apply_gain(std::int16_t sample) const {
    return apply_gain_q15(sample, config_.gain_q15);
}

std::size_t TtsAudioPlayer::render(std::int16_t* mono, std::size_t max_samples, std::uint32_t now_ms) {
    if (mono == nullptr || max_samples == 0) {
        return 0;
    }
    tick(now_ms);
    std::size_t produced = 0;
    std::size_t audio_samples = 0;
    while (produced < max_samples) {
        if (state_ == PlayerState::kStopping) {
            while (produced < max_samples && ramp_remaining_ > 0) {
                const std::int32_t value =
                    (static_cast<std::int32_t>(last_output_) * static_cast<std::int32_t>(ramp_remaining_)) /
                    static_cast<std::int32_t>(ramp_total_ == 0 ? 1 : ramp_total_);
                mono[produced++] = static_cast<std::int16_t>(value);
                --ramp_remaining_;
            }
            if (ramp_remaining_ == 0) {
                last_output_ = 0;
                finish_utterance(true);
            }
            continue;
        }

        if (state_ == PlayerState::kIdle) {
            break;
        }

        if (state_ == PlayerState::kBuffering) {
            const bool ready = buffered_frames_ >= config_.prebuffer_frames ||
                               (end_received_ && (buffered_frames_ > 0 || current_offset_ < current_samples_));
            if (!ready) {
                if (end_received_) {
                    // END with nothing buffered (e.g. empty utterance).
                    finish_utterance(false);
                    continue;
                }
                break;  // output silence while prebuffering
            }
            state_ = end_received_ ? PlayerState::kDraining : PlayerState::kPlaying;
        }

        // PLAYING or DRAINING
        if (current_offset_ < current_samples_) {
            const std::int16_t sample = apply_gain(current_[current_offset_++]);
            mono[produced++] = sample;
            last_output_ = sample;
            ++audio_samples;
            continue;
        }

        if (pop_next_frame()) {
            starved_ = false;
            continue;
        }
        if (end_received_ && !any_future_frame()) {
            finish_utterance(false);
            continue;
        }

        if (end_received_) {
            if (any_future_frame()) {
                // Missing frame(s) before buffered later frames: conceal with one
                // silent frame and skip the missing sequence.
                ++metrics_.pcm_frames_concealed;
                ++next_play_seq_;
                std::fill_n(mono + produced, std::min(kFrameSamples, max_samples - produced), std::int16_t{0});
                produced += std::min(kFrameSamples, max_samples - produced);
                continue;
            }
            finish_utterance(false);
            continue;
        }

        if (any_future_frame()) {
            // The next frame is missing but later frames are buffered: it is
            // lost (or too late). Conceal it with silence and move on.
            ++metrics_.pcm_frames_concealed;
            ++next_play_seq_;
            const std::size_t n = std::min(kFrameSamples, max_samples - produced);
            std::fill_n(mono + produced, n, std::int16_t{0});
            produced += n;
            continue;
        }

        // Starved: nothing buffered and the utterance has not ended.
        if (!starved_) {
            starved_ = true;
            ++metrics_.underruns;
            if (config_.rebuffer_on_underrun && state_ == PlayerState::kPlaying) {
                ++metrics_.rebuffers;
                state_ = PlayerState::kBuffering;
            }
        }
        break;
    }
    // If the output chunk ended exactly at the end of the last frame, finish now
    // instead of waiting for the next render call.
    if ((state_ == PlayerState::kPlaying || state_ == PlayerState::kDraining) && end_received_ &&
        current_offset_ >= current_samples_ && !any_future_frame()) {
        finish_utterance(false);
    }
    if (state_ == PlayerState::kStopping && ramp_remaining_ == 0) {
        last_output_ = 0;
        finish_utterance(true);
    }
    std::fill(mono + produced, mono + max_samples, std::int16_t{0});
    if (produced > 0 && state_ != PlayerState::kStopping) {
        // keep last_output_ from the last audio sample; silence fill does not reset it
    }
    return audio_samples;
}

std::size_t TtsAudioPlayer::render_stereo(std::int16_t* interleaved, std::size_t max_samples, std::uint32_t now_ms) {
    if (interleaved == nullptr || max_samples == 0) {
        return 0;
    }
    // Render mono into the second half? Simpler: render in small chunks into a
    // stack buffer and expand in place from the end to avoid overlap issues.
    std::size_t audio_total = 0;
    std::size_t done = 0;
    while (done < max_samples) {
        std::array<std::int16_t, 64> chunk{};
        const std::size_t n = std::min<std::size_t>(chunk.size(), max_samples - done);
        audio_total += render(chunk.data(), n, now_ms);
        mono_to_stereo_interleaved(chunk.data(), n, interleaved + 2 * done, 2 * n);
        done += n;
    }
    return audio_total;
}

}  // namespace aida::body::tts
