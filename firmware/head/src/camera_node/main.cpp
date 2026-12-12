#include <Arduino.h>
#include <esp_camera.h>
#include <driver/i2s.h>

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <vector>

#include "aida/camera_stream.h"
#include "aida/protocol.h"
#include "aida_embedded/board_xiao.h"
#include "aida_embedded/espnow_link.h"

using aida::embedded::EspNowLink;
using aida::embedded::ReceivedPacket;
using namespace aida::protocol;
namespace boards = aida::boards;

namespace {

constexpr std::uint32_t kHeartbeatIntervalMs = 1000;
constexpr std::uint32_t kChunkPacingMs = 1;
constexpr std::uint32_t kMaxStreamingDurationMs = 10000;
constexpr i2s_port_t kPdmI2sPort = I2S_NUM_0;
constexpr std::size_t kMicReadSampleCapacity = 128;
constexpr std::uint8_t kCameraStateUnavailable = 0;
constexpr std::uint8_t kCameraStateIdle = 1;
constexpr std::uint8_t kCameraStateStreaming = 2;
constexpr std::uint8_t kCameraStateError = 3;

struct CameraSettings {
    CameraFrameSize frame_size = CameraFrameSize::kQvga;
    std::uint8_t jpeg_quality = 12;
    std::uint8_t frames_per_second = 3;
    std::uint16_t max_chunk_data_bytes = 200;
};

struct PendingTransmission {
    bool active = false;
    bool metadata_sent = false;
    std::uint16_t frame_id = 0;
    std::uint16_t width = 0;
    std::uint16_t height = 0;
    std::uint32_t capture_timestamp_ms = 0;
    std::size_t next_chunk = 0;
    std::uint32_t last_send_ms = 0;
    aida::camera::FragmentedFrame fragmented;
};

EspNowLink espnow_link(Role::kHeadCamera);
CameraSettings settings;
PendingTransmission transmission;
bool camera_ready = false;
bool camera_init_failed = false;
bool streaming_enabled = false;
bool capture_once_requested = false;
bool sensor_apply_failed = false;
bool camera_sensor_variant_known = false;
std::uint32_t camera_sensor_pid = 0;
std::uint32_t streaming_started_ms = 0;
char serial_line[64];
std::size_t serial_length = 0;
std::uint8_t error_count = 0;
std::uint16_t next_frame_id = 1;
std::uint32_t last_capture_ms = 0;
std::uint32_t last_heartbeat_ms = 0;

framesize_t to_framesize(CameraFrameSize frame_size) {
    switch (frame_size) {
        case CameraFrameSize::kQvga:
            return FRAMESIZE_QVGA;
        case CameraFrameSize::kCif:
            return FRAMESIZE_CIF;
        case CameraFrameSize::kVga:
            return FRAMESIZE_VGA;
    }
    return FRAMESIZE_QVGA;
}

void count_error() {
    if (error_count < 255) {
        ++error_count;
    }
}

void send_error_event(ErrorSeverity severity, std::uint16_t code, const char* message) {
    std::array<std::uint8_t, kMaxPayloadSize> payload{};
    const std::size_t length = encode_error_event_payload(
        severity, code, Role::kHeadCamera, message, payload.data(), payload.size());
    if (length > 0) {
        espnow_link.send_to_body(MessageType::kErrorEvent, 0, payload.data(), static_cast<std::uint8_t>(length));
    }
    count_error();
}

void send_ack(const DecodedPacket& packet, AckStatus status, std::uint16_t command_id) {
    AckPayload ack;
    ack.acked_sequence = packet.sequence;
    ack.acked_type = packet.type;
    ack.status = status;
    ack.command_id = command_id;

    std::array<std::uint8_t, kAckPayloadSize> payload{};
    if (encode_ack_payload(ack, payload.data(), payload.size())) {
        espnow_link.send_to_body(MessageType::kAck, 0, payload.data(), payload.size());
    }
}

bool apply_sensor_settings() {
    sensor_t* sensor = esp_camera_sensor_get();
    if (sensor == nullptr) {
        return false;
    }
    bool ok = true;
    if (sensor->set_quality != nullptr) {
        ok = sensor->set_quality(sensor, settings.jpeg_quality) == 0 && ok;
    }
    if (sensor->set_framesize != nullptr) {
        ok = sensor->set_framesize(sensor, to_framesize(settings.frame_size)) == 0 && ok;
    }
    return ok;
}

bool initialize_camera() {
    camera_config_t config{};
    config.pin_pwdn = boards::xiao::kCameraPowerPin;
    config.pin_reset = boards::xiao::kCameraResetPin;
    config.pin_xclk = boards::xiao::kCameraXclkPin;
    config.pin_sccb_sda = boards::xiao::kCameraSiodPin;
    config.pin_sccb_scl = boards::xiao::kCameraSiocPin;
    config.pin_d7 = boards::xiao::kCameraY9Pin;
    config.pin_d6 = boards::xiao::kCameraY8Pin;
    config.pin_d5 = boards::xiao::kCameraY7Pin;
    config.pin_d4 = boards::xiao::kCameraY6Pin;
    config.pin_d3 = boards::xiao::kCameraY5Pin;
    config.pin_d2 = boards::xiao::kCameraY4Pin;
    config.pin_d1 = boards::xiao::kCameraY3Pin;
    config.pin_d0 = boards::xiao::kCameraY2Pin;
    config.pin_vsync = boards::xiao::kCameraVsyncPin;
    config.pin_href = boards::xiao::kCameraHrefPin;
    config.pin_pclk = boards::xiao::kCameraPclkPin;
    config.xclk_freq_hz = 20000000;
    config.ledc_timer = LEDC_TIMER_0;
    config.ledc_channel = LEDC_CHANNEL_0;
    config.pixel_format = PIXFORMAT_JPEG;
    config.frame_size = FRAMESIZE_VGA;
    config.jpeg_quality = settings.jpeg_quality;
    config.fb_count = 2;
    config.fb_location = CAMERA_FB_IN_PSRAM;
    config.grab_mode = CAMERA_GRAB_LATEST;

    if (esp_camera_init(&config) != ESP_OK) {
        return false;
    }
    sensor_t* sensor = esp_camera_sensor_get();
    if (sensor == nullptr) {
        esp_camera_deinit();
        return false;
    }
    camera_sensor_pid = sensor->id.PID;
    camera_sensor_variant_known = camera_sensor_pid == 0x26 || camera_sensor_pid == 0x3660 || camera_sensor_pid == 0x5640;
    Serial.print(F("camera sensor pid=0x"));
    Serial.println(camera_sensor_pid, HEX);
    if (!apply_sensor_settings()) {
        esp_camera_deinit();
        return false;
    }
    return true;
}

std::uint8_t camera_state() {
    if (!camera_ready) {
        return camera_init_failed ? kCameraStateError : kCameraStateUnavailable;
    }
    if (sensor_apply_failed) {
        return kCameraStateError;
    }
    return streaming_enabled || transmission.active ? kCameraStateStreaming : kCameraStateIdle;
}

void send_heartbeat(std::uint32_t now_ms) {
    HeartbeatPayload heartbeat;
    heartbeat.uptime_ms = now_ms;
    heartbeat.battery_mv = 0;
    heartbeat.node_state = !camera_ready ? NodeState::kDegraded
                           : espnow_link.has_body_peer() ? NodeState::kReady
                                                         : NodeState::kPairing;
    heartbeat.camera_state = camera_state();
    heartbeat.face_state = FaceState::kNeutral;
    heartbeat.error_count = error_count;

    std::array<std::uint8_t, kHeartbeatPayloadSize> payload{};
    if (encode_heartbeat_payload(heartbeat, payload.data(), payload.size())) {
        espnow_link.send_to_body(MessageType::kHeartbeat, 0, payload.data(), payload.size());
    }
}

void handle_camera_control(const DecodedPacket& packet) {
    CameraControlPayload control;
    if (!decode_camera_control_payload(packet.payload.data(), packet.payload_length, &control)) {
        send_ack(packet, AckStatus::kInvalid, 0);
        send_error_event(ErrorSeverity::kWarning, 0x0201, "invalid camera control");
        return;
    }
    if (!camera_ready) {
        send_ack(packet, AckStatus::kFailed, control.command_id);
        return;
    }

    if (control.action != CameraAction::kStop) {
        settings.frame_size = control.frame_size;
        settings.jpeg_quality = control.jpeg_quality;
        settings.frames_per_second = control.frames_per_second == 0 ? settings.frames_per_second : control.frames_per_second;
        settings.max_chunk_data_bytes = static_cast<std::uint16_t>(std::min<std::size_t>(control.max_chunk_data_bytes, aida::camera::kMaxChunkDataSize));
        if (!apply_sensor_settings()) {
            sensor_apply_failed = true;
            send_ack(packet, AckStatus::kFailed, control.command_id);
            send_error_event(ErrorSeverity::kError, 0x0202, "camera configure failed");
            return;
        }
        sensor_apply_failed = false;
    }

    switch (control.action) {
        case CameraAction::kStop:
            streaming_enabled = false;
            break;
        case CameraAction::kStart:
            streaming_enabled = true;
            streaming_started_ms = millis();
            break;
        case CameraAction::kCaptureOnce:
            capture_once_requested = true;
            break;
        case CameraAction::kConfigure:
            break;
    }
    send_ack(packet, AckStatus::kOk, control.command_id);
}

bool capture_microphone_stats(std::uint32_t duration_ms, int& peak, float& rms, std::size_t& sample_count) {
    peak = 0;
    rms = 0.0f;
    sample_count = 0;

    i2s_config_t config{};
    config.mode = static_cast<i2s_mode_t>(I2S_MODE_MASTER | I2S_MODE_RX | I2S_MODE_PDM);
    config.sample_rate = 16000;
    config.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
    config.channel_format = I2S_CHANNEL_FMT_ONLY_LEFT;
    config.communication_format = I2S_COMM_FORMAT_STAND_I2S;
    config.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
    config.dma_buf_count = 4;
    config.dma_buf_len = 128;
    config.use_apll = false;
    config.tx_desc_auto_clear = false;
    config.fixed_mclk = 0;
    if (i2s_driver_install(kPdmI2sPort, &config, 0, nullptr) != ESP_OK) {
        return false;
    }

    i2s_pin_config_t pins{};
    pins.bck_io_num = I2S_PIN_NO_CHANGE;
    pins.ws_io_num = boards::xiao::kPdmMicClockPin;
    pins.data_out_num = I2S_PIN_NO_CHANGE;
    pins.data_in_num = boards::xiao::kPdmMicDataPin;
    if (i2s_set_pin(kPdmI2sPort, &pins) != ESP_OK) {
        i2s_driver_uninstall(kPdmI2sPort);
        return false;
    }

    const std::uint32_t started_ms = millis();
    double sum_squares = 0.0;
    std::int16_t samples[kMicReadSampleCapacity];
    while (static_cast<std::uint32_t>(millis() - started_ms) < duration_ms) {
        std::size_t bytes_read = 0;
        if (i2s_read(kPdmI2sPort, samples, sizeof(samples), &bytes_read, 20 / portTICK_PERIOD_MS) != ESP_OK) {
            i2s_driver_uninstall(kPdmI2sPort);
            return false;
        }
        if (static_cast<std::uint32_t>(millis() - started_ms) < 30) {
            continue;
        }
        const std::size_t count = bytes_read / sizeof(std::int16_t);
        for (std::size_t index = 0; index < count; ++index) {
            const int signed_sample = samples[index];
            const int magnitude = signed_sample < 0 ? -signed_sample : signed_sample;
            peak = std::max(peak, magnitude);
            sum_squares += static_cast<double>(signed_sample) * signed_sample;
            ++sample_count;
        }
    }
    i2s_driver_uninstall(kPdmI2sPort);
    if (sample_count == 0) {
        return false;
    }
    rms = static_cast<float>(std::sqrt(sum_squares / sample_count));
    return true;
}

void process_serial_line(char* line) {
    for (char* cursor = line; *cursor != '\0'; ++cursor) {
        *cursor = static_cast<char>(std::tolower(static_cast<unsigned char>(*cursor)));
    }
    char* command = std::strtok(line, " \t");
    if (command == nullptr || std::strcmp(command, "mic") != 0) {
        Serial.println(F("error usage: MIC [duration_ms<=500]"));
        return;
    }
    std::uint32_t duration_ms = 100;
    const char* duration_text = std::strtok(nullptr, " \t");
    if (duration_text != nullptr) {
        duration_ms = static_cast<std::uint32_t>(std::strtoul(duration_text, nullptr, 10));
    }
    if (duration_ms == 0 || duration_ms > 500) {
        Serial.println(F("error usage: MIC [duration_ms<=500]"));
        return;
    }
    int peak = 0;
    float rms = 0.0f;
    std::size_t sample_count = 0;
    if (!capture_microphone_stats(duration_ms, peak, rms, sample_count)) {
        Serial.println(F("error pdm microphone unavailable"));
        return;
    }
    Serial.print(F("mic_result samples="));
    Serial.print(sample_count);
    Serial.print(F(" peak="));
    Serial.print(peak);
    Serial.print(F(" rms="));
    Serial.println(rms, 1);
}

void process_serial() {
    while (Serial.available() > 0) {
        const char value = static_cast<char>(Serial.read());
        if (value == '\r') {
            continue;
        }
        if (value == '\n') {
            serial_line[serial_length] = '\0';
            process_serial_line(serial_line);
            serial_length = 0;
            continue;
        }
        if (serial_length + 1 >= sizeof(serial_line)) {
            serial_length = 0;
            continue;
        }
        serial_line[serial_length++] = value;
    }
}

bool from_body_peer(const ReceivedPacket& received) {
    return espnow_link.has_body_peer() && received.mac == espnow_link.body_mac();
}

void handle_packet(const ReceivedPacket& received) {
    DecodedPacket packet;
    if (decode_packet(received.data.data(), received.length, &packet) != DecodeError::kNone) {
        send_error_event(ErrorSeverity::kWarning, 0x0200, "invalid packet");
        return;
    }
    if ((packet.type == MessageType::kCameraControl || packet.type == MessageType::kFaceCommand ||
         packet.type == MessageType::kMotionCue) &&
        !from_body_peer(received)) {
        return;
    }

    switch (packet.type) {
        case MessageType::kCameraControl:
            handle_camera_control(packet);
            break;
        case MessageType::kPairingAnnounce:
        case MessageType::kHeartbeat:
        case MessageType::kAck:
        case MessageType::kCameraMetadata:
        case MessageType::kCameraChunk:
        case MessageType::kImuTelemetry:
        case MessageType::kErrorEvent:
            break;
        case MessageType::kFaceCommand:
        case MessageType::kMotionCue:
            send_ack(packet, AckStatus::kUnsupported, 0);
            break;
    }
}

std::uint32_t frame_interval_ms() {
    const std::uint8_t fps = std::max<std::uint8_t>(1, settings.frames_per_second);
    return 1000 / fps;
}

void capture_frame(std::uint32_t now_ms) {
    camera_fb_t* frame = esp_camera_fb_get();
    if (frame == nullptr) {
        send_error_event(ErrorSeverity::kWarning, 0x0203, "capture failed");
        return;
    }
    if (frame->format != PIXFORMAT_JPEG || frame->len == 0 || frame->len > 96 * 1024) {
        esp_camera_fb_return(frame);
        send_error_event(ErrorSeverity::kWarning, 0x0204, "unexpected frame format");
        return;
    }

    PendingTransmission next;
    next.frame_id = next_frame_id++;
    next.width = static_cast<std::uint16_t>(frame->width);
    next.height = static_cast<std::uint16_t>(frame->height);
    next.capture_timestamp_ms = now_ms;
    const std::size_t max_chunk = std::min<std::size_t>(settings.max_chunk_data_bytes, aida::camera::kMaxChunkDataSize);
    const aida::camera::FragmentStatus status = fragment_frame(
        frame->buf, frame->len, next.frame_id, max_chunk, &next.fragmented);
    esp_camera_fb_return(frame);

    if (status != aida::camera::FragmentStatus::kOk) {
        send_error_event(ErrorSeverity::kError, 0x0205, "fragmentation failed");
        return;
    }
    transmission = std::move(next);
    transmission.active = true;
    last_capture_ms = now_ms;
}

void service_transmission(std::uint32_t now_ms) {
    if (!transmission.active || static_cast<std::uint32_t>(now_ms - transmission.last_send_ms) < kChunkPacingMs) {
        return;
    }

    if (!transmission.metadata_sent) {
        CameraMetadataPayload metadata;
        metadata.frame_id = transmission.frame_id;
        metadata.width = transmission.width;
        metadata.height = transmission.height;
        metadata.total_size_bytes = transmission.fragmented.frame_size_bytes;
        metadata.total_chunks = transmission.fragmented.total_chunks;
        metadata.frame_crc32 = transmission.fragmented.crc32;
        metadata.capture_timestamp_ms = transmission.capture_timestamp_ms;
        metadata.jpeg_quality = settings.jpeg_quality;
        metadata.frames_per_second = settings.frames_per_second;

        std::array<std::uint8_t, kCameraMetadataPayloadSize> payload{};
        if (!encode_camera_metadata_payload(metadata, payload.data(), payload.size()) ||
            !espnow_link.send_to_body(MessageType::kCameraMetadata, 0, payload.data(), payload.size())) {
            transmission.active = false;
            send_error_event(ErrorSeverity::kWarning, 0x0206, "metadata send failed");
            return;
        }
        transmission.metadata_sent = true;
        transmission.last_send_ms = now_ms;
        return;
    }

    if (transmission.next_chunk < transmission.fragmented.chunks.size()) {
        const std::vector<std::uint8_t>& chunk = transmission.fragmented.chunks[transmission.next_chunk];
        if (!espnow_link.send_to_body(MessageType::kCameraChunk,
                                      0,
                                      chunk.data(),
                                      static_cast<std::uint8_t>(chunk.size()))) {
            transmission.last_send_ms = now_ms;
            return;
        }
        ++transmission.next_chunk;
        transmission.last_send_ms = now_ms;
    }

    if (transmission.next_chunk >= transmission.fragmented.chunks.size()) {
        transmission.active = false;
        transmission.fragmented.chunks.clear();
    }
}

void update_status_led(std::uint32_t now_ms) {
    const bool on = camera_ready && (transmission.active || (now_ms / 1000) % 2 == 0);
    digitalWrite(boards::xiao::kStatusLedPin, on ? LOW : HIGH);
}

}  // namespace

void setup() {
    Serial.begin(115200);
    pinMode(boards::xiao::kStatusLedPin, OUTPUT);
    digitalWrite(boards::xiao::kStatusLedPin, HIGH);

    camera_ready = initialize_camera();
    camera_init_failed = !camera_ready;
    if (!espnow_link.begin()) {
        count_error();
    } else if (camera_init_failed) {
        send_error_event(ErrorSeverity::kError, 0x0207, "camera init failed");
    } else if (!camera_sensor_variant_known) {
        send_error_event(ErrorSeverity::kWarning, 0x0208, "unknown camera sensor variant");
    }
}

void loop() {
    process_serial();
    const std::uint32_t now_ms = millis();
    espnow_link.loop(now_ms);

    ReceivedPacket received;
    while (espnow_link.poll(&received)) {
        handle_packet(received);
    }

    service_transmission(now_ms);

    const std::uint32_t stream_check_ms = millis();
    if (streaming_enabled && static_cast<std::uint32_t>(stream_check_ms - streaming_started_ms) >= kMaxStreamingDurationMs) {
        streaming_enabled = false;
        send_error_event(ErrorSeverity::kWarning, 0x0209, "camera stream time limit");
    }

    const bool frame_due = static_cast<std::uint32_t>(now_ms - last_capture_ms) >= frame_interval_ms();
    if (camera_ready && espnow_link.has_body_peer() && !transmission.active &&
        ((streaming_enabled && frame_due) || capture_once_requested)) {
        capture_once_requested = false;
        capture_frame(now_ms);
    }

    if (static_cast<std::uint32_t>(now_ms - last_heartbeat_ms) >= kHeartbeatIntervalMs) {
        send_heartbeat(now_ms);
        last_heartbeat_ms = now_ms;
    }

    update_status_led(now_ms);
    delay(1);
}
