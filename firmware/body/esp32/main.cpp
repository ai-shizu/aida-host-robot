#include <Arduino.h>

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <string>

#include "../core/body_firmware.h"
#include "../core/fusion_goal_bridge.h"
#include "../core/rl_policy_bridge.h"
#include "../core/wifi_control_bridge.h"
#include "board_config.h"
#include "esp32_board_hal.h"
#include "esp32_head_link.h"
#include "esp32_wifi_station.h"
#if defined(AIDA_BODY_TTS_AUDIO) && AIDA_BODY_TTS_AUDIO
#include "esp32_tts_audio.h"
#endif
#if defined(AIDA_BODY_CAMERA_BRIDGE) && AIDA_BODY_CAMERA_BRIDGE
#include "esp32_camera_bridge.h"
#endif
#include "production_peripherals.h"

#ifndef AIDA_BODY_WIFI_CONTROL
#define AIDA_BODY_WIFI_CONTROL 0
#endif
#if defined(AIDA_BODY_WIFI_CONTROL) && AIDA_BODY_WIFI_CONTROL
#include <WiFi.h>
#include <WiFiUdp.h>
#ifndef AIDA_BODY_WIFI_SSID
#define AIDA_BODY_WIFI_SSID ""
#endif
#ifndef AIDA_BODY_WIFI_PASSWORD
#define AIDA_BODY_WIFI_PASSWORD ""
#endif
#ifndef AIDA_BODY_WIFI_CONTROL_PORT
#define AIDA_BODY_WIFI_CONTROL_PORT 47030
#endif
#ifndef AIDA_BODY_WIFI_CONTROL_TOKEN
#define AIDA_BODY_WIFI_CONTROL_TOKEN ""
#endif
#ifndef AIDA_BODY_WIFI_LINK_TIMEOUT_MS
#define AIDA_BODY_WIFI_LINK_TIMEOUT_MS 1500
#endif
#endif

namespace {

using aida::body::BodyController;
using aida::body::BodyControllerConfig;
using aida::body::BodyFirmware;
using aida::body::BodyFirmwareConfig;
using aida::body::ControlOutput;
using aida::body::DriveState;
using aida::body::Esp32BoardHal;
using aida::body::MotionCommand;
using aida::body::ProductionPeripherals;
using aida::body::RobotAction;
using aida::body::rl::RlControlMode;
using aida::body::rl::RlObservationInput;
using aida::body::rl::RlPolicyConfig;
using aida::body::rl::RlPolicyController;
using aida::body::rl::RlPolicyOutput;
using aida::body::rl::RlPolicyStatus;
using aida::body::rl::rlStopReasonName;
using aida::body::board::kControlPeriodUs;
using aida::body::board::kTelemetryPeriodMs;

constexpr std::uint32_t kManualVelocityTimeoutMs = 1000;
#if defined(AIDA_DISABLE_TOF_SAFETY)
constexpr bool kTofSafetyEnabled = false;
#else
constexpr bool kTofSafetyEnabled = true;
#endif

BodyControllerConfig makeControllerConfig() {
    BodyControllerConfig config;
    config.wheel_pid.max_duty = aida::body::board::kMaxDuty;
    config.tof.enabled = kTofSafetyEnabled;
    config.drive.layout = aida::body::board::kDriveLayout;
    config.drive.yaw_rate_to_wheel_delta = aida::body::board::kYawRateToWheelDelta;
    config.head_retention_startup_time_s = aida::body::board::kHeadRetentionStartupTimeS;
    config.head_retention_torque_ramp_s = aida::body::board::kHeadRetentionTorqueRampS;
    config.head_retention_acceleration_limit_m_s2 = aida::body::board::kHeadRetentionAccelerationLimitMps2;
    config.head_retention_speed_limit_m_s = aida::body::board::kHeadRetentionSpeedLimitMps;
    config.head_retention_torque_limit_nm = aida::body::board::kHeadRetentionTorqueLimitNm;
    config.head_retention_position_gain_scale = aida::body::board::kHeadRetentionPositionGainScale;
    config.head_retention_velocity_gain_scale = aida::body::board::kHeadRetentionVelocityGainScale;
    config.head_retention_tilt_gain_scale = aida::body::board::kHeadRetentionTiltGainScale;
    config.head_retention_tilt_rate_gain_scale = aida::body::board::kHeadRetentionTiltRateGainScale;
    config.head_retention_centering_x_gain_m_s_per_rad = aida::body::board::kHeadRetentionCenteringXGainMpsPerRad;
    config.head_retention_centering_y_gain_m_s_per_rad = aida::body::board::kHeadRetentionCenteringYGainMpsPerRad;
    config.head_retention_release_time_s = aida::body::board::kHeadRetentionReleaseTimeS;
    config.head_retention_operation_acceleration_limit_m_s2 = aida::body::board::kHeadRetentionOperationAccelerationLimitMps2;
    config.head_retention_operation_speed_limit_m_s = aida::body::board::kHeadRetentionOperationSpeedLimitMps;
    config.head_retention_operation_torque_limit_nm = aida::body::board::kHeadRetentionOperationTorqueLimitNm;
    config.neck_servo.enabled = aida::body::board::kProductionPeripheralsEnabled;
    config.neck_servo.min_angle_deg = aida::body::board::kNeckServoMinAngleDeg;
    config.neck_servo.max_angle_deg = aida::body::board::kNeckServoMaxAngleDeg;
    config.neck_servo.max_rate_dps = aida::body::board::kNeckServoMaxRateDps;
    config.neck_servo.max_head_yaw_rate_dps = aida::body::board::kNeckServoMaxHeadYawRateDps;
    config.neck_servo.deny_amplitude_deg = aida::body::board::kNeckServoDenyAmplitudeDeg;
    config.neck_servo.deny_cycles = aida::body::board::kNeckServoDenyCycles;
    return config;
}

BodyFirmwareConfig makeFirmwareConfig() {
    BodyFirmwareConfig config;
    config.nominal_dt_s = static_cast<float>(kControlPeriodUs) * 1.0e-6f;
    config.encoder.counts_per_output_revolution = aida::body::board::kEncoderCountsPerOutputRevolution;
    config.encoder.direction_sign = aida::body::board::kEncoderDirectionSign;
    return config;
}

Esp32BoardHal hal;
ProductionPeripherals peripherals;
aida::body::head_link::Esp32HeadLink headLink;
#if defined(AIDA_BODY_TTS_AUDIO) && AIDA_BODY_TTS_AUDIO
aida::body::tts::Esp32TtsAudio ttsAudio;
#endif
#if defined(AIDA_BODY_CAMERA_BRIDGE) && AIDA_BODY_CAMERA_BRIDGE
aida::body::camera_bridge::Esp32CameraBridge cameraBridge;
#endif
BodyController controller(makeControllerConfig());

RlPolicyConfig makeRlPolicyConfig() {
    RlPolicyConfig config;
    config.drive_layout = aida::body::board::kDriveLayout;
    config.decoder.servo_min_angle_rad = aida::body::degreesToRadians(aida::body::board::kNeckServoMinAngleDeg);
    config.decoder.servo_max_angle_rad = aida::body::degreesToRadians(aida::body::board::kNeckServoMaxAngleDeg);
    config.decoder.servo_max_rate_rad_s = aida::body::degreesToRadians(aida::body::board::kNeckServoMaxRateDps);
    return config;
}

RlPolicyController rlController(makeRlPolicyConfig());
BodyFirmware firmware(hal, controller, makeFirmwareConfig());
ControlOutput latest_output;
bool firmware_ready = false;
bool manual_velocity_active = false;
std::uint32_t last_manual_velocity_ms = 0;
std::uint32_t last_control_us = 0;
std::uint32_t last_rl_update_us = 0;
bool rl_update_started = false;
std::uint32_t last_telemetry_ms = 0;
char serial_line[96];
std::size_t serial_length = 0;
bool pack_voltage_seen = false;
bool driver_fault_reported = false;
bool pack_stop_reported = false;
std::uint8_t pack_present_samples = 0;
std::uint8_t driver_fault_samples = 0;
std::uint32_t last_power_warning_ms = 0;

void stopMotionActuators();
void handleCommandLine(char* line, Print& out);
bool rejectDuringEmergencyStop(Print& out);

std::uint32_t rlAvailabilityMask() {
    const aida::body::SensorFrame& sensors = firmware.lastSensorFrame();
    std::uint32_t mask = 0;
    if (sensors.encoders_valid) {
        mask |= aida::body::rl::kRlInputWheelEncoders;
    }
    if (sensors.imu.valid) {
        mask |= aida::body::rl::kRlInputImu;
    }
    return mask;
}

RlObservationInput makeRlObservationInput() {
    const aida::body::SensorFrame& sensors = firmware.lastSensorFrame();
    RlObservationInput input;
    input.wheel_left_rad_s = sensors.wheel_speed_rad_s[0];
    input.wheel_right_rad_s = sensors.wheel_speed_rad_s[1];
    input.imu_gyro_x_rad_s = sensors.imu.gyro_rad_s.x;
    input.imu_gyro_y_rad_s = sensors.imu.gyro_rad_s.y;
    input.imu_gyro_z_rad_s = sensors.imu.gyro_rad_s.z;
    input.roll_rad = latest_output.roll_rad;
    input.pitch_rad = latest_output.pitch_rad;
    input.imu_accel_x_m_s2 = sensors.imu.accel_m_s2.x;
    input.imu_accel_y_m_s2 = sensors.imu.accel_m_s2.y;
    input.imu_accel_z_m_s2 = sensors.imu.accel_m_s2.z;
    return input;
}

void leaveRlForManualCommand() {
    rlController.notifyManualCommand();
    controller.clearExternalWheelSpeedTargets();
}

void emergencyStopMotion() {
    rlController.emergencyStop();
    controller.clearExternalWheelSpeedTargets();
    controller.emergencyStop();
    manual_velocity_active = false;
}

#if defined(AIDA_BODY_WIFI_CONTROL) && AIDA_BODY_WIFI_CONTROL
using aida::body::wifi_control::DatagramStatus;
using aida::body::wifi_control::LinkEvent;
using aida::body::wifi_control::Request;
using aida::body::wifi_control::WifiControlBridge;

WiFiUDP wifiControlUdp;

WifiControlBridge makeWifiControlBridge() {
    aida::body::wifi_control::Config config;
    config.token = AIDA_BODY_WIFI_CONTROL_TOKEN;
    config.link_timeout_ms = static_cast<std::uint32_t>(AIDA_BODY_WIFI_LINK_TIMEOUT_MS);
    return WifiControlBridge(config);
}

WifiControlBridge wifiControlBridge = makeWifiControlBridge();
bool wifi_control_started = false;
const char* wifi_control_error = nullptr;

class BufferPrint : public Print {
public:
    size_t write(uint8_t value) override {
        buffer_.push_back(static_cast<char>(value));
        return 1;
    }

    size_t write(const uint8_t* data, size_t size) override {
        if (data == nullptr) {
            return 0;
        }
        buffer_.append(reinterpret_cast<const char*>(data), size);
        return size;
    }

    const std::string& str() const { return buffer_; }

private:
    std::string buffer_;
};

bool wirelessBenchCommand(const std::string& line) {
    std::size_t end = 0;
    while (end < line.size() && line[end] != ' ' && line[end] != '\t') {
        ++end;
    }
    std::string command = line.substr(0, end);
    for (char& value : command) {
        value = static_cast<char>(std::tolower(static_cast<unsigned char>(value)));
    }
    return command == "yawbench" || command == "wheelbench";
}

bool beginWifiControl() {
    const char* ssid = AIDA_BODY_WIFI_SSID;
    if (ssid[0] == '\0') {
        wifi_control_error = "wifi ssid not configured";
        return false;
    }
    beginAidaWifiStation(ssid, AIDA_BODY_WIFI_PASSWORD);
    if (!wifiControlUdp.begin(static_cast<std::uint16_t>(AIDA_BODY_WIFI_CONTROL_PORT))) {
        wifi_control_error = "udp bind failed";
        return false;
    }
    wifi_control_started = true;
    wifi_control_error = nullptr;
    return true;
}

void stopForWirelessLinkLoss() {
    leaveRlForManualCommand();
    stopMotionActuators();
    Serial.println(F("warn wifi control link lost; motion stopped"));
}

void appendSequencedReplies(std::string& payload, const Request& request, const std::string& raw) {
    std::size_t position = 0;
    while (position < raw.size()) {
        std::size_t newline = raw.find('\n', position);
        const bool has_newline = newline != std::string::npos;
        const std::size_t end = has_newline ? newline : raw.size();
        std::string line = raw.substr(position, end - position);
        if (!line.empty() && line.back() == '\r') {
            line.pop_back();
        }
        if (!line.empty()) {
            payload += WifiControlBridge::reply_line(request, line);
            payload += '\n';
        }
        if (!has_newline) {
            break;
        }
        position = newline + 1;
    }
}

void sendWifiControlReply(const Request& request, const std::string& raw) {
    std::string payload;
    appendSequencedReplies(payload, request, raw);
    if (payload.empty()) {
        return;
    }
    if (!wifiControlUdp.beginPacket(wifiControlUdp.remoteIP(), wifiControlUdp.remotePort())) {
        return;
    }
    wifiControlUdp.write(reinterpret_cast<const std::uint8_t*>(payload.data()), payload.size());
    wifiControlUdp.endPacket();
}

void serviceWifiControl(std::uint32_t now_ms) {
    if (!wifi_control_started) {
        return;
    }
    if (wifiControlBridge.set_wifi_connected(WiFi.status() == WL_CONNECTED, now_ms) == LinkEvent::kLost) {
        stopForWirelessLinkLoss();
    }
    if (wifiControlBridge.tick(now_ms) == LinkEvent::kLost) {
        stopForWirelessLinkLoss();
    }

    constexpr int kMaxPacketsPerService = 4;
    constexpr std::size_t kMaxDatagramBytes = aida::body::wifi_control::kDefaultMaxDatagramBytes;
    std::uint8_t datagram[kMaxDatagramBytes];
    for (int packet_index = 0; packet_index < kMaxPacketsPerService; ++packet_index) {
        const int packet_size = wifiControlUdp.parsePacket();
        if (packet_size <= 0) {
            break;
        }
        if (packet_size > static_cast<int>(kMaxDatagramBytes)) {
            while (wifiControlUdp.available() > 0) {
                wifiControlUdp.read(datagram, sizeof(datagram));
            }
            wifiControlBridge.on_datagram(nullptr, kMaxDatagramBytes + 1, now_ms);
            continue;
        }
        const int read = wifiControlUdp.read(datagram, sizeof(datagram));
        if (read <= 0) {
            continue;
        }
        Request request = wifiControlBridge.on_datagram(datagram, static_cast<std::size_t>(read), now_ms);
        if (request.status != DatagramStatus::kAccepted) {
            const std::string error = WifiControlBridge::error_text(request.status);
            if (!error.empty()) {
                sendWifiControlReply(request, error + "\n");
            }
            continue;
        }

        BufferPrint replies;
        if (wirelessBenchCommand(request.command)) {
            replies.println(F("error bench commands disabled on wifi"));
        } else {
            char command_line[kMaxDatagramBytes + 1];
            std::strncpy(command_line, request.command.c_str(), sizeof(command_line) - 1);
            command_line[sizeof(command_line) - 1] = '\0';
            handleCommandLine(command_line, replies);
        }
        sendWifiControlReply(request, replies.str());
    }
}
#endif

const char* driveStateName(DriveState state) {
    switch (state) {
        case DriveState::Ready: return "ready";
        case DriveState::ManualVelocity: return "manual";
        case DriveState::MotionPrimitive: return "primitive";
        case DriveState::YawBench: return "yaw_bench";
        case DriveState::WheelBench: return "wheel_bench";
        case DriveState::TractionLimited: return "traction";
        case DriveState::EdgeBraking: return "edge_braking";
        case DriveState::EdgeHold: return "edge_hold";
        case DriveState::FaultStopped: return "fault";
        case DriveState::EmergencyStop: return "estop";
        case DriveState::RlPolicy: return "rl_policy";
    }
    return "unknown";
}

bool actionFromName(const char* name, RobotAction& action) {
    if (std::strcmp(name, "hold") == 0) action = RobotAction::Hold;
    else if (std::strcmp(name, "approach") == 0) action = RobotAction::Approach;
    else if (std::strcmp(name, "turn_to") == 0) action = RobotAction::TurnTo;
    else if (std::strcmp(name, "retreat") == 0) action = RobotAction::Retreat;
    else if (std::strcmp(name, "nod") == 0) action = RobotAction::Nod;
    else if (std::strcmp(name, "deny") == 0) action = RobotAction::Deny;
    else if (std::strcmp(name, "joy") == 0) action = RobotAction::Joy;
    else if (std::strcmp(name, "prompt") == 0) action = RobotAction::Prompt;
    else return false;
    return true;
}

void printHelp(Print& out) {
    out.println(F("commands: VEL <x> <y> | ACTION <nod|deny|joy|prompt|retreat|approach|hold|turn_to> [intensity] [duration_ms] | SERVO <angle_deg> | TONE <freq_hz> <duration_ms> | TONEOFF | YAWBENCH <wheel_delta_rad_s> <duration_ms> | WHEELBENCH <wheel_index> <speed_rad_s> <duration_ms> | RL <on|off|goal|speed|status> | STOP | RESET | STATUS"));
}

void printStatus(Print& out) {
    out.print(F("time_ms="));
    out.print(millis());
    out.print(F(" state="));
    out.print(driveStateName(latest_output.drive_state));
    out.print(F(" ref_v="));
    out.print(latest_output.reference_velocity_m_s.x, 3);
    out.print(',');
    out.print(latest_output.reference_velocity_m_s.y, 3);
    out.print(F(" est_v="));
    out.print(latest_output.estimated_velocity_m_s.x, 3);
    out.print(',');
    out.print(latest_output.estimated_velocity_m_s.y, 3);
    out.print(F(" duty="));
    for (std::size_t index = 0; index < aida::body::kWheelCount; ++index) {
        if (index != 0) out.print(',');
        out.print(latest_output.motor_duty[index], 3);
    }
    out.print(F(" target_w="));
    for (std::size_t index = 0; index < aida::body::kWheelCount; ++index) {
        if (index != 0) out.print(',');
        out.print(latest_output.target_wheel_speed_rad_s[index], 3);
    }
    out.print(F(" meas_w="));
    for (std::size_t index = 0; index < aida::body::kWheelCount; ++index) {
        if (index != 0) out.print(',');
        out.print(latest_output.measured_wheel_speed_rad_s[index], 3);
    }
    const aida::body::SensorFrame& sensors = firmware.lastSensorFrame();
    out.print(F(" cmd_v="));
    out.print(latest_output.command.normalized_velocity.x, 3);
    out.print(',');
    out.print(latest_output.command.normalized_velocity.y, 3);
    out.print(F(" cmd_yaw="));
    out.print(latest_output.command.yaw_rate_dps, 2);
    out.print(F(" imu_a="));
    out.print(sensors.imu.accel_m_s2.x, 3);
    out.print(',');
    out.print(sensors.imu.accel_m_s2.y, 3);
    out.print(',');
    out.print(sensors.imu.accel_m_s2.z, 3);
    out.print(F(" imu_g="));
    out.print(sensors.imu.gyro_rad_s.x, 4);
    out.print(',');
    out.print(sensors.imu.gyro_rad_s.y, 4);
    out.print(',');
    out.print(sensors.imu.gyro_rad_s.z, 4);
    out.print(F(" imu_valid="));
    out.print(sensors.imu.valid ? 1 : 0);
    out.print(F(" tof_mm="));
    unsigned int tof_valid_mask = 0;
    for (std::size_t index = 0; index < aida::body::kTofCount; ++index) {
        if (index != 0) out.print(',');
        out.print(sensors.tof[index].range_mm);
        if (sensors.tof[index].valid) tof_valid_mask |= 1U << index;
    }
    out.print(F(" tof_valid="));
    out.print(tof_valid_mask);
    out.print(F(" hr="));
    out.print(latest_output.head_retention.startup_active ? 1 : 0);
    out.print(',');
    out.print(latest_output.head_retention.centering_enabled ? 1 : 0);
    out.print(',');
    out.print(latest_output.head_retention.torque_scale, 3);
    out.print(',');
    out.print(latest_output.head_retention.torque_limit_nm * 1000.0f, 4);
    out.print(',');
    out.print(latest_output.head_retention.acceleration_limit_m_s2, 4);
    out.print(',');
    out.print(latest_output.head_retention.speed_limit_m_s, 4);
    out.print(F(" tilt="));
    out.print(latest_output.pitch_rad, 3);
    out.print(',');
    out.print(latest_output.roll_rad, 3);
    out.print(F(" yaw_rate="));
    out.print(latest_output.yaw_rate_rad_s, 4);
    out.print(F(" slip="));
    out.print(latest_output.slip_severity, 2);
    out.print(F(" tof="));
    out.print(static_cast<int>(latest_output.tof.state));
    out.print(F(" brake="));
    out.print(latest_output.brake_requested ? 1 : 0);
    out.print(F(" tof_en="));
    out.print(kTofSafetyEnabled ? 1 : 0);
    out.print(F(" bound="));
    out.print(latest_output.no_tof_bound_latched ? 1 : 0);
    out.print(F(" pack_mv="));
    out.print(peripherals.packVoltageMv());
    out.print(F(" drv_fault="));
    out.print(peripherals.driverFaultActive() ? 1 : 0);
    out.print(F(" servo_ready="));
    out.print(peripherals.servoReady() ? 1 : 0);
    out.print(F(" servo_deg="));
    out.print(latest_output.neck_servo.target_angle_deg, 2);
    out.print(',');
    out.print(latest_output.neck_servo.commanded_angle_deg, 2);
    out.print(F(" audio_ready="));
    out.println(peripherals.audioReady() ? 1 : 0);
}

void stopMotionActuators() {
    controller.stopMotion();
    controller.setVelocityCommand({});
    manual_velocity_active = false;
}

void printRlStatus(Print& out) {
    const RlPolicyStatus status = rlController.status(rlAvailabilityMask());
    out.print(F("rl mode="));
    out.print(status.mode == RlControlMode::RlPolicy ? "rl" : "manual");
    out.print(F(" active="));
    out.print(status.active ? 1 : 0);
    out.print(F(" safe_stop="));
    out.print(status.safe_stop_latched ? 1 : 0);
    out.print(F(" reason="));
    out.print(rlStopReasonName(status.stop_reason));
    out.print(F(" refusal="));
    out.print(rlStopReasonName(status.refusal_reason));
    out.print(F(" missing=0x"));
    out.print(status.missing_inputs, HEX);
    out.print(F(" goal="));
    out.print(status.goal_valid ? 1 : 0);
    out.print(F(" speed="));
    out.println(rlController.targetCruiseSpeed(), 3);
}

void handleRlCommand(char* command, Print& out) {
    if (command == nullptr) {
        out.println(F("error usage: RL <on|off|goal|speed|head|status>"));
        return;
    }
    if (std::strcmp(command, "on") == 0) {
        if (rejectDuringEmergencyStop(out)) {
            return;
        }
        const float servo_rad = aida::body::degreesToRadians(latest_output.neck_servo.commanded_angle_deg);
        if (!rlController.requestEnable(millis(), rlAvailabilityMask(), servo_rad)) {
            const RlPolicyStatus status = rlController.status(rlAvailabilityMask());
            out.print(F("error rl unavailable reason="));
            out.print(rlStopReasonName(status.refusal_reason));
            out.print(F(" missing=0x"));
            out.println(status.missing_inputs, HEX);
            return;
        }
        controller.stopMotion();
        controller.setVelocityCommand({});
        manual_velocity_active = false;
        controller.setExternalWheelSpeedTargets(0.0f, 0.0f);
        out.println(F("ok rl on"));
        return;
    }
    if (std::strcmp(command, "off") == 0) {
        rlController.requestDisable();
        controller.clearExternalWheelSpeedTargets();
        out.println(F("ok rl off"));
        return;
    }
    if (std::strcmp(command, "goal") == 0) {
        const char* x_text = std::strtok(nullptr, " \t");
        const char* y_text = std::strtok(nullptr, " \t");
        const char* yaw_text = std::strtok(nullptr, " \t");
        if (x_text == nullptr || y_text == nullptr || yaw_text == nullptr) {
            out.println(F("error usage: RL goal <x_m> <y_m> <yaw_rad>"));
            return;
        }
        if (!rlController.setGoal(
                static_cast<float>(std::atof(x_text)),
                static_cast<float>(std::atof(y_text)),
                static_cast<float>(std::atof(yaw_text)),
                millis()
            )) {
            out.println(F("error rl goal invalid"));
            return;
        }
        out.println(F("ok rl goal"));
        return;
    }
    if (std::strcmp(command, "speed") == 0) {
        const char* speed_text = std::strtok(nullptr, " \t");
        if (speed_text == nullptr) {
            out.println(F("error usage: RL speed <m_s>"));
            return;
        }
        if (!rlController.setTargetCruiseSpeed(static_cast<float>(std::atof(speed_text)), millis())) {
            out.println(F("error rl speed outside 0.15..0.20"));
            return;
        }
        out.println(F("ok rl speed"));
        return;
    }
    if (std::strcmp(command, "status") == 0) {
        printRlStatus(out);
        return;
    }
    if (std::strcmp(command, "head") == 0) {
        const char* yaw_text = std::strtok(nullptr, " \t");
        if (yaw_text == nullptr) {
            out.println(F("error usage: RL head <yaw_rad>"));
            return;
        }
        if (!rlController.setHeadYawCommand(static_cast<float>(std::atof(yaw_text)), millis())) {
            out.println(F("error rl head invalid"));
            return;
        }
        out.println(F("ok rl head"));
        return;
    }
    out.println(F("error usage: RL <on|off|goal|speed|head|status>"));
}

void stopMotion(Print& out) {
    stopMotionActuators();
    out.println(F("ok stop"));
}

bool rejectDuringEmergencyStop(Print& out) {
    if (!controller.emergencyStopActive()) {
        return false;
    }
    out.println(F("error emergency stop active; reset required"));
    return true;
}

void handleCommandLine(char* line, Print& out) {
    for (char* cursor = line; *cursor != '\0'; ++cursor) {
        *cursor = static_cast<char>(std::tolower(static_cast<unsigned char>(*cursor)));
    }
    char* command = std::strtok(line, " \t");
    if (command == nullptr) {
        return;
    }

    if (std::strcmp(command, "vel") == 0) {
        leaveRlForManualCommand();
        const char* x_text = std::strtok(nullptr, " \t");
        const char* y_text = std::strtok(nullptr, " \t");
        if (x_text == nullptr || y_text == nullptr) {
            out.println(F("error usage: VEL <x> <y>"));
            return;
        }
        if (rejectDuringEmergencyStop(out)) {
            return;
        }
        controller.stopMotion();
        const float velocity_x = static_cast<float>(std::atof(x_text));
        const float velocity_y = static_cast<float>(std::atof(y_text));
        controller.setHeadRetentionCenteringEnabled(true);
        controller.setVelocityCommand({velocity_x, velocity_y});
        manual_velocity_active = std::fabs(velocity_x) > 0.001f || std::fabs(velocity_y) > 0.001f;
        last_manual_velocity_ms = millis();
        out.println(F("ok vel"));
        return;
    }

    if (std::strcmp(command, "action") == 0) {
        leaveRlForManualCommand();
        const char* action_text = std::strtok(nullptr, " \t");
        RobotAction action;
        if (action_text == nullptr || !actionFromName(action_text, action)) {
            out.println(F("error unknown action"));
            return;
        }
        if (rejectDuringEmergencyStop(out)) {
            return;
        }
        MotionCommand motion;
        motion.action = action;
        const char* intensity_text = std::strtok(nullptr, " \t");
        const char* duration_text = std::strtok(nullptr, " \t");
        if (intensity_text != nullptr) motion.intensity = static_cast<float>(std::atof(intensity_text));
        if (duration_text != nullptr) motion.duration_ms = static_cast<std::uint32_t>(std::strtoul(duration_text, nullptr, 10));
        controller.setVelocityCommand({});
        manual_velocity_active = false;
        if (!controller.startMotion(motion, micros())) {
            out.println(F("error motion rejected"));
            return;
        }
        controller.setHeadRetentionCenteringEnabled(true);
        out.println(F("ok action"));
        return;
    }

    if (std::strcmp(command, "servo") == 0) {
        leaveRlForManualCommand();
        const char* angle_text = std::strtok(nullptr, " \t");
        if (angle_text == nullptr) {
            out.println(F("error usage: SERVO <angle_deg>"));
            return;
        }
        if (!peripherals.servoReady()) {
            out.println(F("error servo unavailable"));
            return;
        }
        controller.setNeckServoAngle(static_cast<float>(std::atof(angle_text)));
        out.println(F("ok servo"));
        return;
    }

    if (std::strcmp(command, "tone") == 0) {
        leaveRlForManualCommand();
        const char* frequency_text = std::strtok(nullptr, " \t");
        const char* duration_text = std::strtok(nullptr, " \t");
        if (frequency_text == nullptr || duration_text == nullptr) {
            out.println(F("error usage: TONE <freq_hz> <duration_ms>"));
            return;
        }
        if (!peripherals.startTone(
                static_cast<float>(std::atof(frequency_text)),
                static_cast<std::uint32_t>(std::strtoul(duration_text, nullptr, 10))
            )) {
            out.println(F("error tone unavailable"));
            return;
        }
        out.println(F("ok tone"));
        return;
    }

    if (std::strcmp(command, "toneoff") == 0) {
        leaveRlForManualCommand();
        peripherals.stopTone();
        out.println(F("ok toneoff"));
        return;
    }

    if (std::strcmp(command, "yawbench") == 0) {
        leaveRlForManualCommand();
        const char* delta_text = std::strtok(nullptr, " \t");
        const char* duration_text = std::strtok(nullptr, " \t");
        if (delta_text == nullptr || duration_text == nullptr) {
            out.println(F("error usage: YAWBENCH <wheel_delta_rad_s> <duration_ms>"));
            return;
        }
        if (rejectDuringEmergencyStop(out)) {
            return;
        }
        if (!controller.startYawBench(
                static_cast<float>(std::atof(delta_text)),
                static_cast<std::uint32_t>(std::strtoul(duration_text, nullptr, 10))
            )) {
            out.println(F("error yawbench unavailable"));
            return;
        }
        manual_velocity_active = false;
        out.println(F("ok yawbench"));
        return;
    }

    if (std::strcmp(command, "wheelbench") == 0) {
        leaveRlForManualCommand();
        const char* wheel_text = std::strtok(nullptr, " \t");
        const char* speed_text = std::strtok(nullptr, " \t");
        const char* duration_text = std::strtok(nullptr, " \t");
        if (wheel_text == nullptr || speed_text == nullptr || duration_text == nullptr) {
            out.println(F("error usage: WHEELBENCH <wheel_index> <speed_rad_s> <duration_ms>"));
            return;
        }
        if (rejectDuringEmergencyStop(out)) {
            return;
        }
        if (!controller.startWheelBench(
                static_cast<std::size_t>(std::strtoul(wheel_text, nullptr, 10)),
                static_cast<float>(std::atof(speed_text)),
                static_cast<std::uint32_t>(std::strtoul(duration_text, nullptr, 10))
            )) {
            out.println(F("error wheelbench unavailable"));
            return;
        }
        manual_velocity_active = false;
        out.println(F("ok wheelbench"));
        return;
    }

    if (std::strcmp(command, "rl") == 0) {
        handleRlCommand(std::strtok(nullptr, " \t"), out);
        return;
    }

    if (std::strcmp(command, "stop") == 0) {
        leaveRlForManualCommand();
        stopMotion(out);
        return;
    }
    if (std::strcmp(command, "estop") == 0) {
        emergencyStopMotion();
        out.println(F("ok estop"));
        return;
    }
    if (std::strcmp(command, "reset") == 0) {
        leaveRlForManualCommand();
        controller.setHeadRetentionCenteringEnabled(true);
        controller.stopMotion();
        controller.setVelocityCommand({});
        controller.clearLatchedFaults();
        manual_velocity_active = false;
        out.println(F("ok reset"));
        return;
    }
    if (std::strcmp(command, "status") == 0) {
        printStatus(out);
        return;
    }
    if (std::strcmp(command, "help") == 0) {
        printHelp(out);
        return;
    }
    out.println(F("error unknown command"));
    printHelp(out);
}

void handleSerialLine(char* line) {
    handleCommandLine(line, Serial);
}

void processSerial() {
    while (Serial.available() > 0) {
        const char value = static_cast<char>(Serial.read());
        if (value == '\r') {
            continue;
        }
        if (value == '\n') {
            serial_line[serial_length] = '\0';
            handleSerialLine(serial_line);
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
    delay(100);
    if (!kTofSafetyEnabled) {
        Serial.println(F("tof safety disabled (1/18 no-ToF mode)"));
    }
    firmware_ready = firmware.begin();
    if (firmware_ready) {
        Serial.println(F("aida body ready"));
    } else {
        Serial.print(F("aida body sensor init failed: "));
        Serial.println(hal.lastError() != nullptr ? hal.lastError() : "unknown");
    }
    if (peripherals.begin()) {
        if (peripherals.enabled()) {
            Serial.println(F("production peripherals ready"));
        }
    } else {
        Serial.print(F("warn production peripheral init failed: "));
        Serial.println(peripherals.lastError() != nullptr ? peripherals.lastError() : "unknown");
    }
    if (headLink.begin()) {
        Serial.print(F("head link ready own_mac="));
        const auto own_mac = headLink.ownMac();
        for (std::size_t index = 0; index < own_mac.size(); ++index) {
            if (index != 0) Serial.print(':');
            if (own_mac[index] < 0x10) Serial.print('0');
            Serial.print(own_mac[index], HEX);
        }
        Serial.println();
    } else if (headLink.enabled()) {
        Serial.print(F("warn head link not started: "));
        Serial.println(headLink.lastError() != nullptr ? headLink.lastError() : "unknown");
    }
#if defined(AIDA_BODY_WIFI_CONTROL) && AIDA_BODY_WIFI_CONTROL
    if (beginWifiControl()) {
        Serial.print(F("wifi control ready udp="));
        Serial.println(static_cast<unsigned int>(AIDA_BODY_WIFI_CONTROL_PORT));
    } else {
        Serial.print(F("warn wifi control not started: "));
        Serial.println(wifi_control_error != nullptr ? wifi_control_error : "unknown");
    }
#endif
#if defined(AIDA_BODY_TTS_AUDIO) && AIDA_BODY_TTS_AUDIO
    if (ttsAudio.begin(peripherals.audioReady())) {
        Serial.println(F("tts audio ready"));
    } else if (ttsAudio.enabled()) {
        Serial.print(F("warn tts audio not started: "));
        Serial.println(ttsAudio.lastError() != nullptr ? ttsAudio.lastError() : "unknown");
    }
#endif
#if defined(AIDA_BODY_CAMERA_BRIDGE) && AIDA_BODY_CAMERA_BRIDGE
    if (cameraBridge.begin()) {
        Serial.println(F("camera bridge ready"));
    } else if (cameraBridge.enabled()) {
        Serial.print(F("warn camera bridge not started: "));
        Serial.println(cameraBridge.lastError() != nullptr ? cameraBridge.lastError() : "unknown");
    }
#endif
    printHelp(Serial);
    last_control_us = micros();
    last_telemetry_ms = millis();
}

void loop() {
    processSerial();
#if defined(AIDA_BODY_WIFI_CONTROL) && AIDA_BODY_WIFI_CONTROL
    serviceWifiControl(millis());
#endif
    peripherals.service(millis());
    headLink.service(millis());
    aida::protocol::FusionTargetPayload fusion_target;
    if (headLink.receiver().take_fusion_target(&fusion_target)) {
        const aida::body::fusion::FusionAction fusion_action =
            aida::body::fusion::action_from_fusion_target(fusion_target);
        if (fusion_action.type == aida::body::fusion::FusionActionType::kEmergencyStop) {
            emergencyStopMotion();
            rlController.emergencyStop();
            Serial.println(F("error head fusion table edge; emergency stop"));
        } else if (fusion_action.type == aida::body::fusion::FusionActionType::kSetGoal) {
            if (!rlController.setGoal(
                    fusion_action.goal_x_m,
                    fusion_action.goal_y_m,
                    fusion_action.goal_yaw_rad,
                    millis())) {
                Serial.println(F("warn head fusion goal rejected"));
            }
        }
    }
#if defined(AIDA_BODY_CAMERA_BRIDGE) && AIDA_BODY_CAMERA_BRIDGE
    cameraBridge.service(headLink.receiver(), millis());
#endif
#if defined(AIDA_BODY_TTS_AUDIO) && AIDA_BODY_TTS_AUDIO
    ttsAudio.service(millis());
#endif

    if (peripherals.enabled()) {
        const bool driver_fault = peripherals.driverFaultActive();
        driver_fault_samples = driver_fault
            ? static_cast<std::uint8_t>(std::min<std::uint8_t>(driver_fault_samples + 1, 3))
            : 0;
        if (driver_fault_samples >= 3) {
            emergencyStopMotion();
            if (!driver_fault_reported) {
                driver_fault_reported = true;
                Serial.println(F("error drv8833 fault; reset required"));
            }
        } else if (driver_fault_samples == 0) {
            driver_fault_reported = false;
        }

        const std::uint16_t pack_mv = peripherals.packVoltageMv();
        pack_present_samples = pack_mv >= 1000
            ? static_cast<std::uint8_t>(std::min<std::uint8_t>(pack_present_samples + 1, 5))
            : 0;
        if (pack_present_samples >= 5) {
            pack_voltage_seen = true;
        }
        if (pack_voltage_seen && pack_mv <= aida::body::board::kPackStopMv) {
            emergencyStopMotion();
            if (!pack_stop_reported) {
                pack_stop_reported = true;
                Serial.println(F("error pack voltage stop; reset required"));
            }
        } else if (pack_mv > aida::body::board::kPackStopMv + 200) {
            pack_stop_reported = false;
        }
        if (pack_voltage_seen && pack_mv > aida::body::board::kPackStopMv && pack_mv <= aida::body::board::kPackWarnMv &&
            static_cast<std::uint32_t>(millis() - last_power_warning_ms) >= 2000) {
            last_power_warning_ms = millis();
            Serial.println(F("warn pack voltage low"));
        }
    }

    const std::uint32_t loop_now_ms = millis();
    if (manual_velocity_active && loop_now_ms - last_manual_velocity_ms >= kManualVelocityTimeoutMs) {
        controller.setVelocityCommand({});
        manual_velocity_active = false;
        Serial.println(F("warn manual velocity timeout"));
    }

    const std::uint32_t now_us = micros();
    if (static_cast<std::uint32_t>(now_us - last_control_us) >= kControlPeriodUs) {
        last_control_us += kControlPeriodUs;
        if (static_cast<std::uint32_t>(now_us - last_control_us) > kControlPeriodUs * 4U) {
            last_control_us = now_us;
        }
        constexpr std::uint32_t kRlPolicyPeriodUs = 10000U;
        constexpr float kRlPolicyDtS = 0.01f;
        if (!rl_update_started
            || static_cast<std::uint32_t>(now_us - last_rl_update_us) >= kRlPolicyPeriodUs) {
            rl_update_started = true;
            last_rl_update_us = now_us;
            const std::uint32_t control_now_ms = millis();
            const std::uint32_t sensor_age_ms = static_cast<std::uint32_t>(
                now_us - firmware.lastSensorFrame().timestamp_us
            ) / 1000U;
            const std::uint32_t sensor_timestamp_ms = control_now_ms - sensor_age_ms;
            const RlPolicyOutput rl_output = rlController.update(
                makeRlObservationInput(),
                rlAvailabilityMask(),
                sensor_timestamp_ms,
                control_now_ms,
                kRlPolicyDtS
            );
            if (rl_output.override_outputs) {
                controller.setExternalWheelSpeedTargets(
                    rl_output.wheel_left_target_rad_s,
                    rl_output.wheel_right_target_rad_s
                );
                controller.setNeckServoAngle(aida::body::radiansToDegrees(rl_output.yaw_servo_target_rad));
            } else {
                controller.clearExternalWheelSpeedTargets();
            }
        }
        latest_output = firmware.update();
        if (rlController.mode() == RlControlMode::RlPolicy
            && (latest_output.drive_state == DriveState::FaultStopped
                || latest_output.drive_state == DriveState::EmergencyStop
                || latest_output.drive_state == DriveState::EdgeBraking
                || latest_output.drive_state == DriveState::EdgeHold
                || latest_output.tof.override_active
                || latest_output.no_tof_bound_latched)) {
            rlController.notifyControllerSafety();
        }
        if (peripherals.enabled()) {
            peripherals.writeNeckServoAngle(latest_output.neck_servo.commanded_angle_deg);
        }
    }

    const std::uint32_t now_ms = millis();
    if (now_ms - last_telemetry_ms >= kTelemetryPeriodMs) {
        last_telemetry_ms = now_ms;
        printStatus(Serial);
    }
}
