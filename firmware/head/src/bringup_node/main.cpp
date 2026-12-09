#include <Arduino.h>

#include <array>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "../../../common/bringup_report.h"
#include "aida/protocol.h"
#include "aida_embedded/espnow_link.h"

#ifdef AIDA_NODE_DISPLAY
#include "aida/face_model.h"
#include "aida_embedded/board_waveshare.h"
#include "aida_display/face_renderer.h"
#include "aida_display/lgfx_waveshare.h"
#endif

#ifdef AIDA_NODE_CAMERA
#include <esp_camera.h>
#include "aida_embedded/board_xiao.h"
#endif

namespace {

#ifdef AIDA_NODE_DISPLAY
constexpr aida::protocol::Role kNodeRole = aida::protocol::Role::kHeadDisplay;
constexpr const char* kNodeName = "head_display";
#endif
#ifdef AIDA_NODE_CAMERA
constexpr aida::protocol::Role kNodeRole = aida::protocol::Role::kHeadCamera;
constexpr const char* kNodeName = "head_camera";
#endif

aida::embedded::EspNowLink espnow_link(kNodeRole);
bool espnow_ready = false;
char serial_line[96];
std::size_t serial_length = 0;

#ifdef AIDA_NODE_DISPLAY
aida::embedded::WaveshareRoundDisplay display;
aida::embedded::FaceRenderer renderer(&display);
aida::face::FaceModel face_model;
bool display_ready = false;
#endif

#ifdef AIDA_NODE_CAMERA
bool camera_ready = false;
#endif

void print_result(const aida::bringup::BringupResult& result) {
    char line[256];
    if (aida::bringup::format_bringup_result(result, line, sizeof(line))) {
        Serial.println(line);
    }
}

void print_calibration_hint(const char* test, const char* key, const char* value, const char* evidence) {
    char line[256];
    if (aida::bringup::format_calibration_hint(kNodeName, test, key, value, evidence, line, sizeof(line))) {
        Serial.println(line);
    }
}

void format_mac(const std::array<std::uint8_t, 6>& mac, char* out, std::size_t capacity) {
    std::snprintf(out, capacity, "%02x:%02x:%02x:%02x:%02x:%02x",
                  mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

void print_help() {
#ifdef AIDA_NODE_DISPLAY
    Serial.println(F("commands: PINS | DISPLAY [ms] | ESPNOW [ms] | HELP"));
#endif
#ifdef AIDA_NODE_CAMERA
    Serial.println(F("commands: PINS | CAMERA | ESPNOW [ms] | HELP"));
#endif
}

void print_pins() {
#ifdef AIDA_NODE_DISPLAY
    Serial.print(F("BRINGUP_PIN node=head_display lcd_clk_mosi_miso_dc_cs_rst_bl="));
    Serial.print(aida::boards::waveshare::kLcdClkPin);
    Serial.print(',');
    Serial.print(aida::boards::waveshare::kLcdMosiPin);
    Serial.print(',');
    Serial.print(aida::boards::waveshare::kLcdMisoPin);
    Serial.print(',');
    Serial.print(aida::boards::waveshare::kLcdDcPin);
    Serial.print(',');
    Serial.print(aida::boards::waveshare::kLcdCsPin);
    Serial.print(',');
    Serial.print(aida::boards::waveshare::kLcdResetPin);
    Serial.print(',');
    Serial.println(aida::boards::waveshare::kLcdBacklightPin);
#endif
#ifdef AIDA_NODE_CAMERA
    Serial.print(F("BRINGUP_PIN node=head_camera xclk_siod_sioc_vsync_href_pclk="));
    Serial.print(aida::boards::xiao::kCameraXclkPin);
    Serial.print(',');
    Serial.print(aida::boards::xiao::kCameraSiodPin);
    Serial.print(',');
    Serial.print(aida::boards::xiao::kCameraSiocPin);
    Serial.print(',');
    Serial.print(aida::boards::xiao::kCameraVsyncPin);
    Serial.print(',');
    Serial.print(aida::boards::xiao::kCameraHrefPin);
    Serial.print(',');
    Serial.println(aida::boards::xiao::kCameraPclkPin);
#endif
}

bool begin_espnow() {
    if (espnow_ready) {
        return true;
    }
    espnow_ready = espnow_link.begin();
    if (!espnow_ready) {
        Serial.println(F("error espnow init failed"));
    }
    return espnow_ready;
}

#ifdef AIDA_NODE_DISPLAY
void apply_face(aida::protocol::FaceState state) {
    aida::protocol::FaceCommandPayload command;
    command.state = state;
    command.transition_ms = 120;
    command.blink_enabled = true;
    face_model.apply_command(command, millis());
}

void run_display_test(std::uint32_t duration_ms) {
    if (!display_ready) {
        display_ready = renderer.begin();
    }
    if (!display_ready) {
        print_result({kNodeName, "display", -1, aida::bringup::WiringStatus::kFail, 0, 0,
                      aida::bringup::DirectionStatus::kNotApplicable, "", "", "init_failed"});
        return;
    }

    const aida::protocol::FaceState states[] = {
        aida::protocol::FaceState::kNeutral,
        aida::protocol::FaceState::kHappy,
        aida::protocol::FaceState::kConcerned,
    };
    const std::uint32_t started_ms = millis();
    std::size_t state_index = 0;
    apply_face(states[state_index]);
    std::uint32_t last_render_ms = 0;
    while (static_cast<std::uint32_t>(millis() - started_ms) < duration_ms) {
        const std::uint32_t now_ms = millis();
        if (static_cast<std::uint32_t>(now_ms - started_ms) > (state_index + 1) * duration_ms / 3 && state_index < 2) {
            ++state_index;
            apply_face(states[state_index]);
        }
        if (static_cast<std::uint32_t>(now_ms - last_render_ms) >= 40) {
            renderer.render(face_model.update(now_ms));
            last_render_ms = now_ms;
        }
        delay(2);
    }
    apply_face(aida::protocol::FaceState::kNeutral);
    renderer.render(face_model.update(millis()));

    print_result({kNodeName, "display", -1, aida::bringup::WiringStatus::kObserve, 0, 0,
                  aida::bringup::DirectionStatus::kObserve, "cfg.invert", "true", "cycle=neutral_happy_concerned"});
    print_calibration_hint("display", "cfg.offset_rotation", "0", "check_face_upright");
    print_calibration_hint("display", "cfg.invert", "true", "check_black_background_and_cyan_face");
}
#endif

#ifdef AIDA_NODE_CAMERA
bool initialize_camera() {
    if (camera_ready) {
        return true;
    }
    camera_config_t config{};
    config.pin_pwdn = aida::boards::xiao::kCameraPowerPin;
    config.pin_reset = aida::boards::xiao::kCameraResetPin;
    config.pin_xclk = aida::boards::xiao::kCameraXclkPin;
    config.pin_sccb_sda = aida::boards::xiao::kCameraSiodPin;
    config.pin_sccb_scl = aida::boards::xiao::kCameraSiocPin;
    config.pin_d7 = aida::boards::xiao::kCameraY9Pin;
    config.pin_d6 = aida::boards::xiao::kCameraY8Pin;
    config.pin_d5 = aida::boards::xiao::kCameraY7Pin;
    config.pin_d4 = aida::boards::xiao::kCameraY6Pin;
    config.pin_d3 = aida::boards::xiao::kCameraY5Pin;
    config.pin_d2 = aida::boards::xiao::kCameraY4Pin;
    config.pin_d1 = aida::boards::xiao::kCameraY3Pin;
    config.pin_d0 = aida::boards::xiao::kCameraY2Pin;
    config.pin_vsync = aida::boards::xiao::kCameraVsyncPin;
    config.pin_href = aida::boards::xiao::kCameraHrefPin;
    config.pin_pclk = aida::boards::xiao::kCameraPclkPin;
    config.xclk_freq_hz = 20000000;
    config.ledc_timer = LEDC_TIMER_0;
    config.ledc_channel = LEDC_CHANNEL_0;
    config.pixel_format = PIXFORMAT_JPEG;
    config.frame_size = FRAMESIZE_QVGA;
    config.jpeg_quality = 12;
    config.fb_count = 2;
    config.fb_location = CAMERA_FB_IN_PSRAM;
    config.grab_mode = CAMERA_GRAB_LATEST;
    camera_ready = esp_camera_init(&config) == ESP_OK;
    return camera_ready;
}

void run_camera_test() {
    if (!initialize_camera()) {
        print_result({kNodeName, "camera", -1, aida::bringup::WiringStatus::kFail, 0, 0,
                      aida::bringup::DirectionStatus::kNotApplicable, "board_xiao_camera_pins", "", "init_failed"});
        return;
    }
    delay(300);
    camera_fb_t* frame = esp_camera_fb_get();
    if (frame == nullptr) {
        print_result({kNodeName, "camera", -1, aida::bringup::WiringStatus::kFail, 0, 0,
                      aida::bringup::DirectionStatus::kNotApplicable, "board_xiao_camera_pins", "", "capture_failed"});
        return;
    }
    sensor_t* sensor = esp_camera_sensor_get();
    const unsigned sensor_pid = sensor == nullptr ? 0 : static_cast<unsigned>(sensor->id.PID);
    char detail[128];
    std::snprintf(detail, sizeof(detail), "sensor_pid=0x%02x,width=%u,height=%u,jpeg_bytes=%u",
                  sensor_pid,
                  static_cast<unsigned>(frame->width),
                  static_cast<unsigned>(frame->height),
                  static_cast<unsigned>(frame->len));
    print_result({kNodeName, "camera", -1, aida::bringup::WiringStatus::kOk, 0, 0,
                  aida::bringup::DirectionStatus::kNotApplicable, "frame_size", "qvga", detail});
    print_calibration_hint("camera", "jpeg_quality", "12", "inspect_test_frame_exposure");
    print_calibration_hint("camera", "vflip_hmirror", "check_orientation", "inspect_test_frame_upright");
    esp_camera_fb_return(frame);
}
#endif

void run_espnow_test(std::uint32_t duration_ms) {
    if (!begin_espnow()) {
        print_result({kNodeName, "espnow", -1, aida::bringup::WiringStatus::kFail, 0, 0,
                      aida::bringup::DirectionStatus::kNotApplicable, "", "", "init_failed"});
        return;
    }
    char own_mac_text[18];
    format_mac(espnow_link.own_mac(), own_mac_text, sizeof(own_mac_text));
    Serial.print(F("BRINGUP_SAMPLE test=espnow own_mac="));
    Serial.println(own_mac_text);

    aida::embedded::ReceivedPacket stale;
    while (espnow_link.poll(&stale)) {
    }

    unsigned tx_accepted = 0;
    unsigned rx_valid = 0;
    std::array<std::uint8_t, 6> first_peer{};
    bool have_first_peer = false;
    const std::uint32_t started_ms = millis();
    std::uint32_t last_ping_ms = 0;
    while (static_cast<std::uint32_t>(millis() - started_ms) < duration_ms) {
        const std::uint32_t now_ms = millis();
        espnow_link.loop(now_ms);
        if (now_ms - last_ping_ms >= 500) {
            aida::protocol::HeartbeatPayload heartbeat;
            heartbeat.uptime_ms = now_ms;
            heartbeat.node_state = aida::protocol::NodeState::kPairing;
            heartbeat.face_state = aida::protocol::FaceState::kNeutral;
            std::array<std::uint8_t, aida::protocol::kHeartbeatPayloadSize> payload{};
            if (aida::protocol::encode_heartbeat_payload(heartbeat, payload.data(), payload.size()) &&
                espnow_link.send_broadcast(aida::protocol::MessageType::kHeartbeat, 0, payload.data(), payload.size())) {
                ++tx_accepted;
            }
            last_ping_ms = now_ms;
        }
        aida::embedded::ReceivedPacket received;
        while (espnow_link.poll(&received)) {
            aida::protocol::DecodedPacket packet;
            if (aida::protocol::decode_packet(received.data.data(), received.length, &packet) == aida::protocol::DecodeError::kNone) {
                ++rx_valid;
                if (!have_first_peer && received.mac != espnow_link.own_mac()) {
                    first_peer = received.mac;
                    have_first_peer = true;
                }
            }
        }
        delay(2);
    }

    const bool link_ok = tx_accepted > 0 && rx_valid > 0;
    char peer_text[18] = "none";
    if (have_first_peer) {
        format_mac(first_peer, peer_text, sizeof(peer_text));
    }
    char detail[160];
    std::snprintf(detail, sizeof(detail), "tx_accepted=%u,rx_valid=%u,rx_dropped=%lu,first_peer=%s,body_peer=%u",
                  tx_accepted,
                  rx_valid,
                  static_cast<unsigned long>(espnow_link.dropped_receive_count()),
                  peer_text,
                  espnow_link.has_body_peer() ? 1U : 0U);
    char channel_value[8];
    std::snprintf(channel_value, sizeof(channel_value), "%d", AIDA_ESP_NOW_CHANNEL);
    print_result({kNodeName, "espnow", -1, link_ok ? aida::bringup::WiringStatus::kOk : aida::bringup::WiringStatus::kFail,
                  0, 0, aida::bringup::DirectionStatus::kNotApplicable,
                  "AIDA_ESP_NOW_CHANNEL", channel_value, detail});
    print_calibration_hint("espnow", "AIDA_BODY_MAC", have_first_peer ? peer_text : "run_second_node", "use_body_mac_when_fixed");
    print_calibration_hint("espnow", "AIDA_ESP_NOW_PMK_LMK", "same_on_body_and_heads", "pairing_requires_identical_keys");
}

std::uint32_t parse_duration(const char* text, std::uint32_t fallback) {
    if (text == nullptr) {
        return fallback;
    }
    const unsigned long parsed = std::strtoul(text, nullptr, 10);
    if (parsed < 500) {
        return 500;
    }
    return static_cast<std::uint32_t>(parsed > 10000 ? 10000 : parsed);
}

void unsupported(const char* test) {
    Serial.print(F("error unsupported test on this node: "));
    Serial.println(test);
}

void handle_serial_line(char* line) {
    for (char* cursor = line; *cursor != '\0'; ++cursor) {
        *cursor = static_cast<char>(std::tolower(static_cast<unsigned char>(*cursor)));
    }
    char* command = std::strtok(line, " \t");
    if (command == nullptr) {
        return;
    }
    if (std::strcmp(command, "pins") == 0) {
        print_pins();
        return;
    }
    if (std::strcmp(command, "display") == 0) {
#ifdef AIDA_NODE_DISPLAY
        run_display_test(parse_duration(std::strtok(nullptr, " \t"), 3000));
#else
        unsupported("display");
#endif
        return;
    }
    if (std::strcmp(command, "camera") == 0) {
#ifdef AIDA_NODE_CAMERA
        run_camera_test();
#else
        unsupported("camera");
#endif
        return;
    }
    if (std::strcmp(command, "espnow") == 0) {
        run_espnow_test(parse_duration(std::strtok(nullptr, " \t"), 4000));
        return;
    }
    if (std::strcmp(command, "help") == 0) {
        print_help();
        return;
    }
    Serial.println(F("error unknown command"));
    print_help();
}

void process_serial() {
    while (Serial.available() > 0) {
        const char value = static_cast<char>(Serial.read());
        if (value == '\r') {
            continue;
        }
        if (value == '\n') {
            serial_line[serial_length] = '\0';
            handle_serial_line(serial_line);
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

}  // namespace

void setup() {
    Serial.begin(115200);
    delay(200);
    Serial.print(F("aida "));
    Serial.print(kNodeName);
    Serial.println(F(" bringup ready"));
    print_help();
    begin_espnow();
}

void loop() {
    if (espnow_ready) {
        espnow_link.loop(millis());
    }
    process_serial();
    delay(2);
}
