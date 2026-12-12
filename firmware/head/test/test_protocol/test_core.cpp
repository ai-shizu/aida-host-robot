#include <unity.h>

#include <array>
#include <cstring>
#include <vector>

#include "aida/audio_chunker.h"
#include "aida/camera_stream.h"
#include "aida/crc.h"
#include "aida/face_model.h"
#include "aida/protocol.h"
#include "../../../common/bringup_report.h"

using namespace aida;
using namespace aida::camera;
using namespace aida::face;
using namespace aida::protocol;

namespace {

void test_crc_vectors() {
    const char* digits = "123456789";
    TEST_ASSERT_EQUAL_UINT16(0x29B1, crc16_ccitt(reinterpret_cast<const std::uint8_t*>(digits), 9));
    TEST_ASSERT_EQUAL_UINT32(0xCBF43926u, crc32_ieee(reinterpret_cast<const std::uint8_t*>(digits), 9));
}

void test_packet_roundtrip_preserves_fields() {
    const std::array<std::uint8_t, 4> payload{1, 2, 3, 4};
    std::array<std::uint8_t, kMaxEspNowPacketSize> encoded{};
    std::size_t encoded_length = 0;

    TEST_ASSERT_TRUE(encode_packet(MessageType::kFaceCommand,
                                   Role::kBody,
                                   kFlagAckRequested,
                                   0x1234,
                                   0x01020304,
                                   payload.data(),
                                   payload.size(),
                                   encoded.data(),
                                   encoded.size(),
                                   &encoded_length));
    TEST_ASSERT_EQUAL_size_t(kPacketOverhead + payload.size(), encoded_length);

    DecodedPacket decoded;
    TEST_ASSERT_EQUAL(DecodeError::kNone, decode_packet(encoded.data(), encoded_length, &decoded));
    TEST_ASSERT_EQUAL(MessageType::kFaceCommand, decoded.type);
    TEST_ASSERT_EQUAL(Role::kBody, decoded.sender);
    TEST_ASSERT_EQUAL_UINT8(kFlagAckRequested, decoded.flags);
    TEST_ASSERT_EQUAL_UINT16(0x1234, decoded.sequence);
    TEST_ASSERT_EQUAL_UINT32(0x01020304, decoded.timestamp_ms);
    TEST_ASSERT_EQUAL_UINT8(payload.size(), decoded.payload_length);
    TEST_ASSERT_EQUAL_MEMORY(payload.data(), decoded.payload.data(), payload.size());
}

void test_packet_accepts_maximum_payload_within_esp_now_limit() {
    std::array<std::uint8_t, kMaxPayloadSize> payload{};
    payload.fill(0xA5);
    std::array<std::uint8_t, kMaxEspNowPacketSize + 1> encoded{};
    std::size_t encoded_length = 0;

    TEST_ASSERT_TRUE(encode_packet(MessageType::kCameraChunk,
                                   Role::kHeadCamera,
                                   0,
                                   1,
                                   2,
                                   payload.data(),
                                   payload.size(),
                                   encoded.data(),
                                   encoded.size(),
                                   &encoded_length));
    TEST_ASSERT_EQUAL_size_t(kMaxEspNowPacketSize, encoded_length);

    DecodedPacket decoded;
    TEST_ASSERT_EQUAL(DecodeError::kNone, decode_packet(encoded.data(), encoded_length, &decoded));
    TEST_ASSERT_EQUAL_UINT8(kMaxPayloadSize, decoded.payload_length);
}

void corrupt_and_expect(std::vector<std::uint8_t> packet, std::size_t offset, std::uint8_t value, DecodeError expected) {
    packet[offset] = value;
    DecodedPacket decoded;
    TEST_ASSERT_EQUAL(expected, decode_packet(packet.data(), packet.size(), &decoded));
}

void refresh_crc(std::vector<std::uint8_t>* packet) {
    const std::uint16_t crc = crc16_ccitt(packet->data(), packet->size() - kCrcSize);
    (*packet)[packet->size() - 2] = static_cast<std::uint8_t>(crc & 0xFFu);
    (*packet)[packet->size() - 1] = static_cast<std::uint8_t>((crc >> 8) & 0xFFu);
}

void test_packet_rejects_invalid_wire_input() {
    const std::uint8_t payload = 7;
    std::array<std::uint8_t, kMaxEspNowPacketSize> encoded{};
    std::size_t encoded_length = 0;
    TEST_ASSERT_TRUE(encode_packet(MessageType::kHeartbeat,
                                   Role::kHeadDisplay,
                                   0,
                                   1,
                                   2,
                                   &payload,
                                   1,
                                   encoded.data(),
                                   encoded.size(),
                                   &encoded_length));
    const std::vector<std::uint8_t> valid(encoded.begin(), encoded.begin() + encoded_length);

    DecodedPacket decoded;
    TEST_ASSERT_EQUAL(DecodeError::kTooShort, decode_packet(valid.data(), kPacketOverhead - 1, &decoded));

    std::vector<std::uint8_t> oversized(kMaxEspNowPacketSize + 1, 0);
    TEST_ASSERT_EQUAL(DecodeError::kOversized, decode_packet(oversized.data(), oversized.size(), &decoded));

    corrupt_and_expect(valid, 0, 0, DecodeError::kBadMagic);
    corrupt_and_expect(valid, 2, kVersion + 1, DecodeError::kUnsupportedVersion);
    corrupt_and_expect(valid, 3, 0x7F, DecodeError::kUnknownMessageType);
    corrupt_and_expect(valid, 12, 2, DecodeError::kLengthMismatch);
    corrupt_and_expect(valid, encoded_length - 1, valid.back() ^ 0x01, DecodeError::kBadCrc);

    std::vector<std::uint8_t> unknown_role = valid;
    unknown_role[4] = 0;
    refresh_crc(&unknown_role);
    DecodedPacket role_decoded;
    TEST_ASSERT_EQUAL(DecodeError::kUnknownRole, decode_packet(unknown_role.data(), unknown_role.size(), &role_decoded));

    std::vector<std::uint8_t> invalid_flags = valid;
    invalid_flags[5] = 0x02;
    refresh_crc(&invalid_flags);
    TEST_ASSERT_EQUAL(DecodeError::kInvalidFlags, decode_packet(invalid_flags.data(), invalid_flags.size(), &role_decoded));

    std::size_t ignored_length = 0;
    TEST_ASSERT_FALSE(encode_packet(MessageType::kHeartbeat,
                                    Role::kUnknown,
                                    0,
                                    1,
                                    2,
                                    &payload,
                                    1,
                                    encoded.data(),
                                    encoded.size(),
                                    &ignored_length));
    TEST_ASSERT_FALSE(encode_packet(MessageType::kHeartbeat,
                                    Role::kHeadDisplay,
                                    0x02,
                                    1,
                                    2,
                                    &payload,
                                    1,
                                    encoded.data(),
                                    encoded.size(),
                                    &ignored_length));
}

void test_face_command_payload_roundtrip_and_validation() {
    FaceCommandPayload command;
    command.command_id = 42;
    command.state = FaceState::kHappy;
    command.intensity_percent = 80;
    command.brightness = 173;
    command.blink_enabled = false;
    command.duration_ms = 1200;
    command.transition_ms = 90;

    std::array<std::uint8_t, kFaceCommandPayloadSize> encoded{};
    TEST_ASSERT_TRUE(encode_face_command_payload(command, encoded.data(), encoded.size()));
    TEST_ASSERT_FALSE(encode_face_command_payload(command, nullptr, encoded.size()));

    FaceCommandPayload decoded;
    TEST_ASSERT_TRUE(decode_face_command_payload(encoded.data(), encoded.size(), &decoded));
    TEST_ASSERT_EQUAL_UINT16(42, decoded.command_id);
    TEST_ASSERT_EQUAL(FaceState::kHappy, decoded.state);
    TEST_ASSERT_EQUAL_UINT8(80, decoded.intensity_percent);
    TEST_ASSERT_EQUAL_UINT8(173, decoded.brightness);
    TEST_ASSERT_FALSE(decoded.blink_enabled);
    TEST_ASSERT_EQUAL_UINT16(1200, decoded.duration_ms);
    TEST_ASSERT_EQUAL_UINT16(90, decoded.transition_ms);

    encoded[2] = 99;
    TEST_ASSERT_FALSE(decode_face_command_payload(encoded.data(), encoded.size(), &decoded));
    encoded[2] = static_cast<std::uint8_t>(FaceState::kHappy);
    encoded[3] = 101;
    TEST_ASSERT_FALSE(decode_face_command_payload(encoded.data(), encoded.size(), &decoded));
}

void test_command_and_telemetry_payload_roundtrips() {
    MotionCuePayload cue{9, MotionCue::kPrompt, 65, 700};
    std::array<std::uint8_t, kMotionCuePayloadSize> cue_bytes{};
    TEST_ASSERT_TRUE(encode_motion_cue_payload(cue, cue_bytes.data(), cue_bytes.size()));
    MotionCuePayload decoded_cue;
    TEST_ASSERT_TRUE(decode_motion_cue_payload(cue_bytes.data(), cue_bytes.size(), &decoded_cue));
    TEST_ASSERT_EQUAL(MotionCue::kPrompt, decoded_cue.cue);
    TEST_ASSERT_EQUAL_UINT16(700, decoded_cue.duration_ms);

    CameraControlPayload camera{8, CameraAction::kConfigure, CameraFrameSize::kCif, 10, 5, 180};
    std::array<std::uint8_t, kCameraControlPayloadSize> camera_bytes{};
    TEST_ASSERT_TRUE(encode_camera_control_payload(camera, camera_bytes.data(), camera_bytes.size()));
    CameraControlPayload decoded_camera;
    TEST_ASSERT_TRUE(decode_camera_control_payload(camera_bytes.data(), camera_bytes.size(), &decoded_camera));
    TEST_ASSERT_EQUAL(CameraAction::kConfigure, decoded_camera.action);
    TEST_ASSERT_EQUAL(CameraFrameSize::kCif, decoded_camera.frame_size);
    TEST_ASSERT_EQUAL_UINT8(10, decoded_camera.jpeg_quality);
    TEST_ASSERT_EQUAL_UINT8(5, decoded_camera.frames_per_second);
    TEST_ASSERT_EQUAL_UINT16(180, decoded_camera.max_chunk_data_bytes);

    AckPayload ack{77, MessageType::kCameraControl, AckStatus::kBusy, 8, 3};
    std::array<std::uint8_t, kAckPayloadSize> ack_bytes{};
    TEST_ASSERT_TRUE(encode_ack_payload(ack, ack_bytes.data(), ack_bytes.size()));
    AckPayload decoded_ack;
    TEST_ASSERT_TRUE(decode_ack_payload(ack_bytes.data(), ack_bytes.size(), &decoded_ack));
    TEST_ASSERT_EQUAL_UINT16(77, decoded_ack.acked_sequence);
    TEST_ASSERT_EQUAL(AckStatus::kBusy, decoded_ack.status);

    ImuTelemetryPayload imu{-100, 200, 980, -1500, 0, 2500, 2312};
    std::array<std::uint8_t, kImuTelemetryPayloadSize> imu_bytes{};
    TEST_ASSERT_TRUE(encode_imu_telemetry_payload(imu, imu_bytes.data(), imu_bytes.size()));
    ImuTelemetryPayload decoded_imu;
    TEST_ASSERT_TRUE(decode_imu_telemetry_payload(imu_bytes.data(), imu_bytes.size(), &decoded_imu));
    TEST_ASSERT_EQUAL_INT16(-100, decoded_imu.accel_mg_x);
    TEST_ASSERT_EQUAL_INT16(-1500, decoded_imu.gyro_ddps_x);
    TEST_ASSERT_EQUAL_INT16(2312, decoded_imu.temperature_centi_c);
}

void test_camera_metadata_and_pairing_roundtrips() {
    CameraMetadataPayload metadata;
    metadata.frame_id = 12;
    metadata.width = 320;
    metadata.height = 240;
    metadata.total_size_bytes = 18342;
    metadata.total_chunks = 84;
    metadata.frame_crc32 = 0x89ABCDEF;
    metadata.capture_timestamp_ms = 123456;
    metadata.jpeg_quality = 12;
    metadata.frames_per_second = 3;

    std::array<std::uint8_t, kCameraMetadataPayloadSize> metadata_bytes{};
    TEST_ASSERT_TRUE(encode_camera_metadata_payload(metadata, metadata_bytes.data(), metadata_bytes.size()));
    CameraMetadataPayload decoded_metadata;
    TEST_ASSERT_TRUE(decode_camera_metadata_payload(metadata_bytes.data(), metadata_bytes.size(), &decoded_metadata));
    TEST_ASSERT_EQUAL_UINT16(12, decoded_metadata.frame_id);
    TEST_ASSERT_EQUAL_UINT16(320, decoded_metadata.width);
    TEST_ASSERT_EQUAL_UINT32(18342, decoded_metadata.total_size_bytes);
    TEST_ASSERT_EQUAL_UINT16(84, decoded_metadata.total_chunks);
    TEST_ASSERT_EQUAL_UINT32(0x89ABCDEF, decoded_metadata.frame_crc32);

    PairingAnnouncePayload pairing;
    pairing.role = Role::kHeadCamera;
    pairing.capabilities = 0x0003;
    pairing.mac = {0x24, 0x6F, 0x28, 1, 2, 3};
    pairing.nonce = 0xA5A5A5A5;
    std::array<std::uint8_t, kPairingAnnouncePayloadSize> pairing_bytes{};
    TEST_ASSERT_TRUE(encode_pairing_announce_payload(pairing, pairing_bytes.data(), pairing_bytes.size()));
    PairingAnnouncePayload decoded_pairing;
    TEST_ASSERT_TRUE(decode_pairing_announce_payload(pairing_bytes.data(), pairing_bytes.size(), &decoded_pairing));
    TEST_ASSERT_EQUAL(Role::kHeadCamera, decoded_pairing.role);
    TEST_ASSERT_EQUAL_MEMORY(pairing.mac.data(), decoded_pairing.mac.data(), pairing.mac.size());
    TEST_ASSERT_EQUAL_UINT32(0xA5A5A5A5, decoded_pairing.nonce);
}

void test_error_event_truncates_message_to_packet_budget() {
    std::array<std::uint8_t, 16> small{};
    const std::size_t written = encode_error_event_payload(
        ErrorSeverity::kWarning, 0x1234, Role::kHeadDisplay, "camera init failed", small.data(), small.size());
    TEST_ASSERT_EQUAL_size_t(16, written);
    TEST_ASSERT_EQUAL_UINT8(static_cast<std::uint8_t>(ErrorSeverity::kWarning), small[0]);
    TEST_ASSERT_EQUAL_UINT8(0x34, small[1]);
    TEST_ASSERT_EQUAL_UINT8(0x12, small[2]);
    TEST_ASSERT_EQUAL_UINT8(static_cast<std::uint8_t>(Role::kHeadDisplay), small[3]);
    TEST_ASSERT_EQUAL_UINT8(11, small[4]);
    TEST_ASSERT_EQUAL_MEMORY("camera init", small.data() + 5, 11);

    ErrorEventPayload decoded;
    TEST_ASSERT_TRUE(decode_error_event_payload(small.data(), written, &decoded));
    TEST_ASSERT_EQUAL(ErrorSeverity::kWarning, decoded.severity);
    TEST_ASSERT_EQUAL_UINT16(0x1234, decoded.code);
    TEST_ASSERT_EQUAL(Role::kHeadDisplay, decoded.origin);
    TEST_ASSERT_EQUAL_UINT8(11, decoded.message_length);
    TEST_ASSERT_EQUAL_STRING("camera init", decoded.message.data());
}


std::vector<std::uint8_t> patterned_bytes(std::size_t length) {
    std::vector<std::uint8_t> data(length);
    for (std::size_t i = 0; i < length; ++i) {
        data[i] = static_cast<std::uint8_t>((i * 37 + 11) % 251);
    }
    return data;
}

void test_fragment_frame_produces_decodable_chunks() {
    const std::vector<std::uint8_t> frame = patterned_bytes(500);
    FragmentedFrame fragmented;
    TEST_ASSERT_EQUAL(FragmentStatus::kOk, fragment_frame(frame.data(), frame.size(), 77, 100, &fragmented));
    TEST_ASSERT_EQUAL_UINT16(5, fragmented.total_chunks);
    TEST_ASSERT_EQUAL_size_t(5, fragmented.chunks.size());

    std::uint32_t expected_offset = 0;
    for (std::size_t index = 0; index < fragmented.chunks.size(); ++index) {
        CameraChunkView chunk;
        TEST_ASSERT_TRUE(decode_camera_chunk_payload(fragmented.chunks[index].data(), fragmented.chunks[index].size(), &chunk));
        TEST_ASSERT_EQUAL_UINT16(77, chunk.frame_id);
        TEST_ASSERT_EQUAL_UINT16(index, chunk.chunk_index);
        TEST_ASSERT_EQUAL_UINT16(5, chunk.total_chunks);
        TEST_ASSERT_EQUAL_UINT32(expected_offset, chunk.chunk_offset);
        TEST_ASSERT_EQUAL_UINT32(frame.size(), chunk.total_size_bytes);
        TEST_ASSERT_EQUAL_UINT32(fragmented.crc32, chunk.frame_crc32);
        TEST_ASSERT_EQUAL_size_t(100, chunk.data_length);
        expected_offset += 100;
    }
}

void test_fragment_frame_rejects_unusable_sizes() {
    const std::vector<std::uint8_t> frame = patterned_bytes(10);
    FragmentedFrame fragmented;
    TEST_ASSERT_EQUAL(FragmentStatus::kEmptyFrame, fragment_frame(nullptr, 0, 1, 100, &fragmented));
    TEST_ASSERT_EQUAL(FragmentStatus::kInvalidChunkSize, fragment_frame(frame.data(), frame.size(), 1, 0, &fragmented));
    TEST_ASSERT_EQUAL(FragmentStatus::kInvalidChunkSize, fragment_frame(frame.data(), frame.size(), 1, kMaxChunkDataSize + 1, &fragmented));
}

void test_reassembler_accepts_out_of_order_chunks_and_returns_frame() {
    const std::vector<std::uint8_t> frame = patterned_bytes(503);
    FragmentedFrame fragmented;
    TEST_ASSERT_EQUAL(FragmentStatus::kOk, fragment_frame(frame.data(), frame.size(), 23, 100, &fragmented));

    CameraFrameReassembler reassembler;
    IngestResult result;
    for (std::size_t reverse_index = fragmented.chunks.size(); reverse_index > 1; --reverse_index) {
        const std::size_t index = reverse_index - 1;
        result = reassembler.ingest(fragmented.chunks[index].data(), fragmented.chunks[index].size(), 1000 + index);
        TEST_ASSERT_EQUAL(IngestStatus::kAccepted, result.status);
        TEST_ASSERT_FALSE(result.frame_ready);
    }

    result = reassembler.ingest(fragmented.chunks[0].data(), fragmented.chunks[0].size(), 2000);
    TEST_ASSERT_EQUAL(IngestStatus::kCompleted, result.status);
    TEST_ASSERT_TRUE(result.frame_ready);

    ReceivedFrame received;
    TEST_ASSERT_TRUE(reassembler.take_frame(&received));
    TEST_ASSERT_EQUAL_UINT16(23, received.frame_id);
    TEST_ASSERT_EQUAL_UINT32(fragmented.crc32, received.crc32);
    TEST_ASSERT_EQUAL_size_t(frame.size(), received.data.size());
    TEST_ASSERT_EQUAL_MEMORY(frame.data(), received.data.data(), frame.size());
    TEST_ASSERT_FALSE(reassembler.active());
}

void test_reassembler_ignores_duplicate_chunks() {
    const std::vector<std::uint8_t> frame = patterned_bytes(150);
    FragmentedFrame fragmented;
    TEST_ASSERT_EQUAL(FragmentStatus::kOk, fragment_frame(frame.data(), frame.size(), 4, 100, &fragmented));

    CameraFrameReassembler reassembler;
    IngestResult result = reassembler.ingest(fragmented.chunks[0].data(), fragmented.chunks[0].size(), 10);
    TEST_ASSERT_EQUAL(IngestStatus::kAccepted, result.status);
    result = reassembler.ingest(fragmented.chunks[0].data(), fragmented.chunks[0].size(), 11);
    TEST_ASSERT_EQUAL(IngestStatus::kDuplicate, result.status);
    TEST_ASSERT_FALSE(result.frame_ready);
}

void test_reassembler_expires_incomplete_frame_after_loss() {
    const std::vector<std::uint8_t> frame = patterned_bytes(150);
    FragmentedFrame fragmented;
    TEST_ASSERT_EQUAL(FragmentStatus::kOk, fragment_frame(frame.data(), frame.size(), 4, 100, &fragmented));

    CameraFrameReassembler::Config config;
    config.timeout_ms = 100;
    CameraFrameReassembler reassembler(config);
    TEST_ASSERT_EQUAL(IngestStatus::kAccepted,
                      reassembler.ingest(fragmented.chunks[0].data(), fragmented.chunks[0].size(), 1000).status);
    TEST_ASSERT_TRUE(reassembler.active());
    TEST_ASSERT_FALSE(reassembler.expire_incomplete(1100));
    TEST_ASSERT_TRUE(reassembler.expire_incomplete(1101));
    TEST_ASSERT_FALSE(reassembler.active());

    ReceivedFrame received;
    TEST_ASSERT_FALSE(reassembler.take_frame(&received));
}

void test_reassembler_rejects_inconsistent_frame_parameters() {
    const std::vector<std::uint8_t> frame = patterned_bytes(150);
    FragmentedFrame fragmented;
    TEST_ASSERT_EQUAL(FragmentStatus::kOk, fragment_frame(frame.data(), frame.size(), 4, 100, &fragmented));

    CameraFrameReassembler reassembler;
    TEST_ASSERT_EQUAL(IngestStatus::kAccepted,
                      reassembler.ingest(fragmented.chunks[0].data(), fragmented.chunks[0].size(), 0).status);

    std::vector<std::uint8_t> inconsistent = fragmented.chunks[1];
    inconsistent[12] ^= 0x01;
    TEST_ASSERT_EQUAL(IngestStatus::kInconsistent,
                      reassembler.ingest(inconsistent.data(), inconsistent.size(), 1).status);
}

void test_reassembler_detects_overlapping_chunks() {
    const std::vector<std::uint8_t> frame = patterned_bytes(200);
    const std::uint32_t crc = crc32_ieee(frame.data(), frame.size());
    std::array<std::uint8_t, kChunkHeaderSize + 100> first{};
    std::array<std::uint8_t, kChunkHeaderSize + 100> second{};
    TEST_ASSERT_TRUE(encode_camera_chunk_payload(9, CameraFrameFormat::kJpeg, 0, 2, 0, 200, crc,
                                                 frame.data(), 100, first.data(), first.size()));
    TEST_ASSERT_TRUE(encode_camera_chunk_payload(9, CameraFrameFormat::kJpeg, 1, 2, 0, 200, crc,
                                                 frame.data() + 100, 100, second.data(), second.size()));

    CameraFrameReassembler reassembler;
    TEST_ASSERT_EQUAL(IngestStatus::kAccepted, reassembler.ingest(first.data(), first.size(), 0).status);
    TEST_ASSERT_EQUAL(IngestStatus::kInconsistent, reassembler.ingest(second.data(), second.size(), 1).status);
}

void test_reassembler_rejects_frame_with_bad_checksum() {
    std::vector<std::uint8_t> frame = patterned_bytes(150);
    FragmentedFrame fragmented;
    TEST_ASSERT_EQUAL(FragmentStatus::kOk, fragment_frame(frame.data(), frame.size(), 4, 100, &fragmented));
    fragmented.chunks[1][kChunkHeaderSize] ^= 0xFF;

    CameraFrameReassembler reassembler;
    TEST_ASSERT_EQUAL(IngestStatus::kAccepted,
                      reassembler.ingest(fragmented.chunks[0].data(), fragmented.chunks[0].size(), 0).status);
    const IngestResult result = reassembler.ingest(fragmented.chunks[1].data(), fragmented.chunks[1].size(), 1);
    TEST_ASSERT_EQUAL(IngestStatus::kChecksumFailed, result.status);
    TEST_ASSERT_FALSE(result.frame_ready);

    ReceivedFrame received;
    TEST_ASSERT_FALSE(reassembler.take_frame(&received));
}

void test_camera_chunk_decoder_rejects_malformed_payloads() {
    CameraChunkView chunk;
    const std::array<std::uint8_t, kChunkHeaderSize> too_short{};
    TEST_ASSERT_FALSE(decode_camera_chunk_payload(too_short.data(), too_short.size(), &chunk));

    const std::vector<std::uint8_t> frame = patterned_bytes(10);
    FragmentedFrame fragmented;
    TEST_ASSERT_EQUAL(FragmentStatus::kOk, fragment_frame(frame.data(), frame.size(), 1, 100, &fragmented));
    std::vector<std::uint8_t> malformed = fragmented.chunks[0];
    malformed[2] = 0;
    TEST_ASSERT_FALSE(decode_camera_chunk_payload(malformed.data(), malformed.size(), &chunk));

    malformed = fragmented.chunks[0];
    malformed[5] = 2;
    TEST_ASSERT_FALSE(decode_camera_chunk_payload(malformed.data(), malformed.size(), &chunk));
}


void test_audio_chunker_emits_chunk_only_at_exact_250ms_boundary() {
    audio::PcmChunker chunker;
    TEST_ASSERT_TRUE(chunker.valid());
    TEST_ASSERT_EQUAL_size_t(8000, chunker.config().chunk_bytes());

    const std::vector<std::uint8_t> pcm = patterned_bytes(8000);
    audio::AudioChunk completed;
    for (std::size_t piece = 0; piece < 8; ++piece) {
        const std::size_t offset = piece * 1000;
        const std::uint32_t timestamp_ms = 1000 + static_cast<std::uint32_t>(offset / 32);
        const audio::AudioAppendResult result = chunker.append(pcm.data() + offset, 1000, timestamp_ms, &completed);
        TEST_ASSERT_TRUE(result.accepted);
        TEST_ASSERT_EQUAL(piece == 7, result.chunk_ready);
    }

    TEST_ASSERT_EQUAL_UINT32(0, completed.sequence);
    TEST_ASSERT_EQUAL_UINT32(1000, completed.first_sample_timestamp_ms);
    TEST_ASSERT_EQUAL_size_t(8000, completed.length_bytes);
    TEST_ASSERT_FALSE(completed.final);
    TEST_ASSERT_EQUAL_MEMORY(pcm.data(), completed.data.data(), pcm.size());
    TEST_ASSERT_EQUAL_UINT32(1, chunker.stats().chunks_produced);
    TEST_ASSERT_EQUAL_UINT32(8000, static_cast<std::uint32_t>(chunker.stats().input_bytes));
}

void test_audio_chunker_assigns_sequence_and_first_sample_timestamps_across_reads() {
    audio::PcmChunker chunker;
    const std::vector<std::uint8_t> pcm = patterned_bytes(16000);
    audio::AudioChunk completed;

    audio::AudioAppendResult result = chunker.append(pcm.data(), 4000, 1000, &completed);
    TEST_ASSERT_TRUE(result.accepted);
    TEST_ASSERT_FALSE(result.chunk_ready);

    result = chunker.append(pcm.data() + 4000, 8000, 1125, &completed);
    TEST_ASSERT_TRUE(result.chunk_ready);
    TEST_ASSERT_EQUAL_UINT32(0, completed.sequence);
    TEST_ASSERT_EQUAL_UINT32(1000, completed.first_sample_timestamp_ms);
    TEST_ASSERT_EQUAL_MEMORY(pcm.data(), completed.data.data(), 8000);

    result = chunker.append(pcm.data() + 12000, 4000, 1375, &completed);
    TEST_ASSERT_TRUE(result.chunk_ready);
    TEST_ASSERT_EQUAL_UINT32(1, completed.sequence);
    TEST_ASSERT_EQUAL_UINT32(1250, completed.first_sample_timestamp_ms);
    TEST_ASSERT_EQUAL_MEMORY(pcm.data() + 8000, completed.data.data(), 8000);
    TEST_ASSERT_EQUAL_UINT32(2, chunker.next_sequence());
}

void test_audio_chunker_accounts_for_invalid_and_dropped_bytes() {
    audio::PcmChunker chunker;
    const std::array<std::uint8_t, 3> odd_bytes{1, 2, 3};
    audio::AudioChunk completed;

    const audio::AudioAppendResult result = chunker.append(odd_bytes.data(), odd_bytes.size(), 10, &completed);
    TEST_ASSERT_FALSE(result.accepted);
    TEST_ASSERT_FALSE(result.chunk_ready);
    TEST_ASSERT_EQUAL_size_t(3, result.dropped_bytes);
    TEST_ASSERT_EQUAL_UINT32(3, static_cast<std::uint32_t>(chunker.stats().invalid_input_bytes));
    TEST_ASSERT_EQUAL_UINT32(3, static_cast<std::uint32_t>(chunker.stats().dropped_bytes));
    TEST_ASSERT_EQUAL_UINT32(0, static_cast<std::uint32_t>(chunker.stats().input_bytes));

    chunker.note_output_drop(8000);
    TEST_ASSERT_EQUAL_UINT32(1, chunker.stats().chunks_dropped);
    TEST_ASSERT_EQUAL_UINT32(8003, static_cast<std::uint32_t>(chunker.stats().dropped_bytes));
}

void test_audio_chunker_finish_marks_final_partial_chunk() {
    audio::PcmChunker chunker;
    const std::vector<std::uint8_t> pcm = patterned_bytes(3000);
    audio::AudioChunk completed;

    const audio::AudioAppendResult result = chunker.append(pcm.data(), pcm.size(), 2000, &completed);
    TEST_ASSERT_TRUE(result.accepted);
    TEST_ASSERT_FALSE(result.chunk_ready);
    TEST_ASSERT_EQUAL_size_t(3000, chunker.pending_bytes());

    TEST_ASSERT_TRUE(chunker.finish(&completed));
    TEST_ASSERT_EQUAL_UINT32(0, completed.sequence);
    TEST_ASSERT_EQUAL_UINT32(2000, completed.first_sample_timestamp_ms);
    TEST_ASSERT_EQUAL_size_t(3000, completed.length_bytes);
    TEST_ASSERT_TRUE(completed.final);
    TEST_ASSERT_EQUAL_MEMORY(pcm.data(), completed.data.data(), pcm.size());
    TEST_ASSERT_EQUAL_size_t(0, chunker.pending_bytes());
    TEST_ASSERT_FALSE(chunker.finish(&completed));
}

void test_face_model_interpolates_command_transition() {
    FaceModel model;
    FaceCommandPayload command;
    command.state = FaceState::kHappy;
    command.intensity_percent = 100;
    command.brightness = 200;
    command.transition_ms = 100;
    model.apply_command(command, 0);

    const FaceVisual halfway = model.update(50);
    TEST_ASSERT_EQUAL(FaceState::kHappy, halfway.state);
    TEST_ASSERT_FLOAT_WITHIN(0.01F, 0.5F, halfway.transition_progress);
    TEST_ASSERT_FLOAT_WITHIN(0.01F, 0.5F, halfway.eye_curve);
    TEST_ASSERT_FLOAT_WITHIN(0.01F, 0.45F, halfway.mouth_smile);
    TEST_ASSERT_EQUAL_UINT8(200, halfway.brightness);

    const FaceVisual complete = model.update(100);
    TEST_ASSERT_FLOAT_WITHIN(0.01F, 1.0F, complete.transition_progress);
    TEST_ASSERT_FLOAT_WITHIN(0.01F, 1.0F, complete.eye_curve);
    TEST_ASSERT_FLOAT_WITHIN(0.01F, 0.9F, complete.mouth_smile);
    TEST_ASSERT_FLOAT_WITHIN(0.01F, 0.85F, complete.eye_openness);
}

void test_face_model_temporary_expression_returns_to_neutral() {
    FaceModel model;
    FaceCommandPayload command;
    command.state = FaceState::kAttentive;
    command.duration_ms = 300;
    command.transition_ms = 50;
    command.brightness = 180;
    model.apply_command(command, 1000);

    TEST_ASSERT_EQUAL(FaceState::kAttentive, model.update(1299).state);
    const FaceVisual expiring = model.update(1300);
    TEST_ASSERT_EQUAL(FaceState::kNeutral, expiring.state);
    TEST_ASSERT_FLOAT_WITHIN(0.01F, 0.0F, expiring.transition_progress);

    const FaceVisual settled = model.update(1550);
    TEST_ASSERT_EQUAL(FaceState::kNeutral, settled.state);
    TEST_ASSERT_FLOAT_WITHIN(0.01F, 1.0F, settled.transition_progress);
    TEST_ASSERT_FLOAT_WITHIN(0.01F, 0.0F, settled.eye_curve);
}

void test_face_model_sleepy_state_dims_brightness() {
    FaceModel model;
    FaceCommandPayload command;
    command.state = FaceState::kSleepy;
    command.brightness = 200;
    command.transition_ms = 0;
    model.apply_command(command, 0);

    const FaceVisual visual = model.update(1);
    TEST_ASSERT_EQUAL(FaceState::kSleepy, visual.state);
    TEST_ASSERT_EQUAL_UINT8(110, visual.brightness);
    TEST_ASSERT_FLOAT_WITHIN(0.01F, 0.38F, visual.eye_openness);
}

void test_face_model_blinks_deterministically_and_can_disable_blinking() {
    FaceModel blinking_model;
    FaceCommandPayload command;
    command.state = FaceState::kNeutral;
    command.transition_ms = 0;
    command.blink_enabled = true;
    blinking_model.apply_command(command, 0);

    const FaceVisual blink = blinking_model.update(2070);
    TEST_ASSERT_TRUE(blink.blinking);
    TEST_ASSERT_FLOAT_WITHIN(0.01F, 0.05F, blink.eye_openness);

    const FaceVisual open = blinking_model.update(2140);
    TEST_ASSERT_FALSE(open.blinking);
    TEST_ASSERT_FLOAT_WITHIN(0.01F, 1.0F, open.eye_openness);

    FaceModel steady_model;
    command.blink_enabled = false;
    steady_model.apply_command(command, 0);
    const FaceVisual steady = steady_model.update(2070);
    TEST_ASSERT_FALSE(steady.blinking);
    TEST_ASSERT_FLOAT_WITHIN(0.01F, 1.0F, steady.eye_openness);
}

void test_motion_cues_map_to_face_commands() {
    MotionCuePayload cue;
    cue.command_id = 33;
    cue.intensity_percent = 70;
    cue.duration_ms = 650;

    cue.cue = MotionCue::kJoy;
    FaceCommandPayload happy = face_command_for_motion_cue(cue);
    TEST_ASSERT_EQUAL(FaceState::kHappy, happy.state);
    TEST_ASSERT_EQUAL_UINT16(33, happy.command_id);
    TEST_ASSERT_EQUAL_UINT8(70, happy.intensity_percent);
    TEST_ASSERT_EQUAL_UINT16(650, happy.duration_ms);

    cue.cue = MotionCue::kPrompt;
    TEST_ASSERT_EQUAL(FaceState::kAttentive, face_command_for_motion_cue(cue).state);
    cue.cue = MotionCue::kDeny;
    TEST_ASSERT_EQUAL(FaceState::kConcerned, face_command_for_motion_cue(cue).state);
}

void test_bringup_report_keeps_head_calibration_fields_machine_readable() {
    bringup::BringupResult result;
    result.node = "head_camera";
    result.test = "espnow";
    result.wiring = bringup::WiringStatus::kOk;
    result.direction = bringup::DirectionStatus::kNotApplicable;
    result.calibration_key = "AIDA_ESP_NOW_CHANNEL";
    result.calibration_value = "1";
    result.detail = "tx_accepted=8,rx_valid=4,first_peer=24:6f:28:00:00:00";

    char line[256];
    TEST_ASSERT_TRUE(bringup::format_bringup_result(result, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING(
        "BRINGUP_RESULT node=head_camera test=espnow index=-1 wiring=ok measured_sign=0 configured_sign=0 direction=na calibration_key=AIDA_ESP_NOW_CHANNEL calibration_value=1 detail=tx_accepted=8,rx_valid=4,first_peer=24:6f:28:00:00:00",
        line
    );
}

void run_protocol_tests() {
    RUN_TEST(test_crc_vectors);
    RUN_TEST(test_packet_roundtrip_preserves_fields);
    RUN_TEST(test_packet_accepts_maximum_payload_within_esp_now_limit);
    RUN_TEST(test_packet_rejects_invalid_wire_input);
    RUN_TEST(test_face_command_payload_roundtrip_and_validation);
    RUN_TEST(test_command_and_telemetry_payload_roundtrips);
    RUN_TEST(test_camera_metadata_and_pairing_roundtrips);
    RUN_TEST(test_error_event_truncates_message_to_packet_budget);
    RUN_TEST(test_fragment_frame_produces_decodable_chunks);
    RUN_TEST(test_fragment_frame_rejects_unusable_sizes);
    RUN_TEST(test_reassembler_accepts_out_of_order_chunks_and_returns_frame);
    RUN_TEST(test_reassembler_ignores_duplicate_chunks);
    RUN_TEST(test_reassembler_expires_incomplete_frame_after_loss);
    RUN_TEST(test_reassembler_rejects_inconsistent_frame_parameters);
    RUN_TEST(test_reassembler_detects_overlapping_chunks);
    RUN_TEST(test_reassembler_rejects_frame_with_bad_checksum);
    RUN_TEST(test_camera_chunk_decoder_rejects_malformed_payloads);
    RUN_TEST(test_audio_chunker_emits_chunk_only_at_exact_250ms_boundary);
    RUN_TEST(test_audio_chunker_assigns_sequence_and_first_sample_timestamps_across_reads);
    RUN_TEST(test_audio_chunker_accounts_for_invalid_and_dropped_bytes);
    RUN_TEST(test_audio_chunker_finish_marks_final_partial_chunk);
    RUN_TEST(test_face_model_interpolates_command_transition);
    RUN_TEST(test_face_model_temporary_expression_returns_to_neutral);
    RUN_TEST(test_face_model_sleepy_state_dims_brightness);
    RUN_TEST(test_face_model_blinks_deterministically_and_can_disable_blinking);
    RUN_TEST(test_motion_cues_map_to_face_commands);
    RUN_TEST(test_bringup_report_keeps_head_calibration_fields_machine_readable);
}

}  // namespace

int main(int argc, char** argv) {
    (void)argc;
    (void)argv;
    UNITY_BEGIN();
    run_protocol_tests();
    return UNITY_END();
}
