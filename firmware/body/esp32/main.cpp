#include <Arduino.h>

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <cstring>

#include "../core/body_firmware.h"
#include "board_config.h"
#include "esp32_board_hal.h"
#include "esp32_head_link.h"
#if defined(AIDA_BODY_TTS_AUDIO) && AIDA_BODY_TTS_AUDIO
#include "esp32_tts_audio.h"
#endif
#if defined(AIDA_BODY_CAMERA_BRIDGE) && AIDA_BODY_CAMERA_BRIDGE
#include "esp32_camera_bridge.h"
#endif
#include "production_peripherals.h"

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
BodyFirmware firmware(hal, controller, makeFirmwareConfig());
ControlOutput latest_output;
bool firmware_ready = false;
bool manual_velocity_active = false;
std::uint32_t last_manual_velocity_ms = 0;
std::uint32_t last_control_us = 0;
std::uint32_t last_telemetry_ms = 0;
char serial_line[96];
std::size_t serial_length = 0;
bool pack_voltage_seen = false;
bool driver_fault_reported = false;
bool pack_stop_reported = false;
std::uint8_t pack_present_samples = 0;
std::uint8_t driver_fault_samples = 0;
std::uint32_t last_power_warning_ms = 0;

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

void printHelp() {
    Serial.println(F("commands: VEL <x> <y> | ACTION <nod|deny|joy|prompt|retreat|approach|hold|turn_to> [intensity] [duration_ms] | SERVO <angle_deg> | TONE <freq_hz> <duration_ms> | TONEOFF | YAWBENCH <wheel_delta_rad_s> <duration_ms> | WHEELBENCH <wheel_index> <speed_rad_s> <duration_ms> | STOP | RESET | STATUS"));
}

void printStatus() {
    Serial.print(F("time_ms="));
    Serial.print(millis());
    Serial.print(F(" state="));
    Serial.print(driveStateName(latest_output.drive_state));
    Serial.print(F(" ref_v="));
    Serial.print(latest_output.reference_velocity_m_s.x, 3);
    Serial.print(',');
    Serial.print(latest_output.reference_velocity_m_s.y, 3);
    Serial.print(F(" est_v="));
    Serial.print(latest_output.estimated_velocity_m_s.x, 3);
    Serial.print(',');
    Serial.print(latest_output.estimated_velocity_m_s.y, 3);
    Serial.print(F(" duty="));
    for (std::size_t index = 0; index < aida::body::kWheelCount; ++index) {
        if (index != 0) Serial.print(',');
        Serial.print(latest_output.motor_duty[index], 3);
    }
    Serial.print(F(" target_w="));
    for (std::size_t index = 0; index < aida::body::kWheelCount; ++index) {
        if (index != 0) Serial.print(',');
        Serial.print(latest_output.target_wheel_speed_rad_s[index], 3);
    }
    Serial.print(F(" meas_w="));
    for (std::size_t index = 0; index < aida::body::kWheelCount; ++index) {
        if (index != 0) Serial.print(',');
        Serial.print(latest_output.measured_wheel_speed_rad_s[index], 3);
    }
    const aida::body::SensorFrame& sensors = firmware.lastSensorFrame();
    Serial.print(F(" cmd_v="));
    Serial.print(latest_output.command.normalized_velocity.x, 3);
    Serial.print(',');
    Serial.print(latest_output.command.normalized_velocity.y, 3);
    Serial.print(F(" cmd_yaw="));
    Serial.print(latest_output.command.yaw_rate_dps, 2);
    Serial.print(F(" imu_a="));
    Serial.print(sensors.imu.accel_m_s2.x, 3);
    Serial.print(',');
    Serial.print(sensors.imu.accel_m_s2.y, 3);
    Serial.print(',');
    Serial.print(sensors.imu.accel_m_s2.z, 3);
    Serial.print(F(" imu_g="));
    Serial.print(sensors.imu.gyro_rad_s.x, 4);
    Serial.print(',');
    Serial.print(sensors.imu.gyro_rad_s.y, 4);
    Serial.print(',');
    Serial.print(sensors.imu.gyro_rad_s.z, 4);
    Serial.print(F(" imu_valid="));
    Serial.print(sensors.imu.valid ? 1 : 0);
    Serial.print(F(" tof_mm="));
    unsigned int tof_valid_mask = 0;
    for (std::size_t index = 0; index < aida::body::kTofCount; ++index) {
        if (index != 0) Serial.print(',');
        Serial.print(sensors.tof[index].range_mm);
        if (sensors.tof[index].valid) tof_valid_mask |= 1U << index;
    }
    Serial.print(F(" tof_valid="));
    Serial.print(tof_valid_mask);
    Serial.print(F(" hr="));
    Serial.print(latest_output.head_retention.startup_active ? 1 : 0);
    Serial.print(',');
    Serial.print(latest_output.head_retention.centering_enabled ? 1 : 0);
    Serial.print(',');
    Serial.print(latest_output.head_retention.torque_scale, 3);
    Serial.print(',');
    Serial.print(latest_output.head_retention.torque_limit_nm * 1000.0f, 4);
    Serial.print(',');
    Serial.print(latest_output.head_retention.acceleration_limit_m_s2, 4);
    Serial.print(',');
    Serial.print(latest_output.head_retention.speed_limit_m_s, 4);
    Serial.print(F(" tilt="));
    Serial.print(latest_output.pitch_rad, 3);
    Serial.print(',');
    Serial.print(latest_output.roll_rad, 3);
    Serial.print(F(" yaw_rate="));
    Serial.print(latest_output.yaw_rate_rad_s, 4);
    Serial.print(F(" slip="));
    Serial.print(latest_output.slip_severity, 2);
    Serial.print(F(" tof="));
    Serial.print(static_cast<int>(latest_output.tof.state));
    Serial.print(F(" brake="));
    Serial.print(latest_output.brake_requested ? 1 : 0);
    Serial.print(F(" tof_en="));
    Serial.print(kTofSafetyEnabled ? 1 : 0);
    Serial.print(F(" bound="));
    Serial.print(latest_output.no_tof_bound_latched ? 1 : 0);
    Serial.print(F(" pack_mv="));
    Serial.print(peripherals.packVoltageMv());
    Serial.print(F(" drv_fault="));
    Serial.print(peripherals.driverFaultActive() ? 1 : 0);
    Serial.print(F(" servo_ready="));
    Serial.print(peripherals.servoReady() ? 1 : 0);
    Serial.print(F(" servo_deg="));
    Serial.print(latest_output.neck_servo.target_angle_deg, 2);
    Serial.print(',');
    Serial.print(latest_output.neck_servo.commanded_angle_deg, 2);
    Serial.print(F(" audio_ready="));
    Serial.println(peripherals.audioReady() ? 1 : 0);
}

void stopMotion() {
    controller.stopMotion();
    controller.setVelocityCommand({});
    manual_velocity_active = false;
    Serial.println(F("ok stop"));
}

bool rejectDuringEmergencyStop() {
    if (!controller.emergencyStopActive()) {
        return false;
    }
    Serial.println(F("error emergency stop active; reset required"));
    return true;
}

void handleSerialLine(char* line) {
    for (char* cursor = line; *cursor != '\0'; ++cursor) {
        *cursor = static_cast<char>(std::tolower(static_cast<unsigned char>(*cursor)));
    }
    char* command = std::strtok(line, " \t");
    if (command == nullptr) {
        return;
    }

    if (std::strcmp(command, "vel") == 0) {
        const char* x_text = std::strtok(nullptr, " \t");
        const char* y_text = std::strtok(nullptr, " \t");
        if (x_text == nullptr || y_text == nullptr) {
            Serial.println(F("error usage: VEL <x> <y>"));
            return;
        }
        if (rejectDuringEmergencyStop()) {
            return;
        }
        controller.stopMotion();
        const float velocity_x = static_cast<float>(std::atof(x_text));
        const float velocity_y = static_cast<float>(std::atof(y_text));
        controller.setHeadRetentionCenteringEnabled(true);
        controller.setVelocityCommand({velocity_x, velocity_y});
        manual_velocity_active = std::fabs(velocity_x) > 0.001f || std::fabs(velocity_y) > 0.001f;
        last_manual_velocity_ms = millis();
        Serial.println(F("ok vel"));
        return;
    }

    if (std::strcmp(command, "action") == 0) {
        const char* action_text = std::strtok(nullptr, " \t");
        RobotAction action;
        if (action_text == nullptr || !actionFromName(action_text, action)) {
            Serial.println(F("error unknown action"));
            return;
        }
        if (rejectDuringEmergencyStop()) {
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
            Serial.println(F("error motion rejected"));
            return;
        }
        controller.setHeadRetentionCenteringEnabled(true);
        Serial.println(F("ok action"));
        return;
    }

    if (std::strcmp(command, "servo") == 0) {
        const char* angle_text = std::strtok(nullptr, " \t");
        if (angle_text == nullptr) {
            Serial.println(F("error usage: SERVO <angle_deg>"));
            return;
        }
        if (!peripherals.servoReady()) {
            Serial.println(F("error servo unavailable"));
            return;
        }
        controller.setNeckServoAngle(static_cast<float>(std::atof(angle_text)));
        Serial.println(F("ok servo"));
        return;
    }

    if (std::strcmp(command, "tone") == 0) {
        const char* frequency_text = std::strtok(nullptr, " \t");
        const char* duration_text = std::strtok(nullptr, " \t");
        if (frequency_text == nullptr || duration_text == nullptr) {
            Serial.println(F("error usage: TONE <freq_hz> <duration_ms>"));
            return;
        }
        if (!peripherals.startTone(
                static_cast<float>(std::atof(frequency_text)),
                static_cast<std::uint32_t>(std::strtoul(duration_text, nullptr, 10))
            )) {
            Serial.println(F("error tone unavailable"));
            return;
        }
        Serial.println(F("ok tone"));
        return;
    }

    if (std::strcmp(command, "toneoff") == 0) {
        peripherals.stopTone();
        Serial.println(F("ok toneoff"));
        return;
    }

    if (std::strcmp(command, "yawbench") == 0) {
        const char* delta_text = std::strtok(nullptr, " \t");
        const char* duration_text = std::strtok(nullptr, " \t");
        if (delta_text == nullptr || duration_text == nullptr) {
            Serial.println(F("error usage: YAWBENCH <wheel_delta_rad_s> <duration_ms>"));
            return;
        }
        if (rejectDuringEmergencyStop()) {
            return;
        }
        if (!controller.startYawBench(
                static_cast<float>(std::atof(delta_text)),
                static_cast<std::uint32_t>(std::strtoul(duration_text, nullptr, 10))
            )) {
            Serial.println(F("error yawbench unavailable"));
            return;
        }
        manual_velocity_active = false;
        Serial.println(F("ok yawbench"));
        return;
    }

    if (std::strcmp(command, "wheelbench") == 0) {
        const char* wheel_text = std::strtok(nullptr, " \t");
        const char* speed_text = std::strtok(nullptr, " \t");
        const char* duration_text = std::strtok(nullptr, " \t");
        if (wheel_text == nullptr || speed_text == nullptr || duration_text == nullptr) {
            Serial.println(F("error usage: WHEELBENCH <wheel_index> <speed_rad_s> <duration_ms>"));
            return;
        }
        if (rejectDuringEmergencyStop()) {
            return;
        }
        if (!controller.startWheelBench(
                static_cast<std::size_t>(std::strtoul(wheel_text, nullptr, 10)),
                static_cast<float>(std::atof(speed_text)),
                static_cast<std::uint32_t>(std::strtoul(duration_text, nullptr, 10))
            )) {
            Serial.println(F("error wheelbench unavailable"));
            return;
        }
        manual_velocity_active = false;
        Serial.println(F("ok wheelbench"));
        return;
    }

    if (std::strcmp(command, "stop") == 0) {
        stopMotion();
        return;
    }
    if (std::strcmp(command, "estop") == 0) {
        controller.emergencyStop();
        manual_velocity_active = false;
        Serial.println(F("ok estop"));
        return;
    }
    if (std::strcmp(command, "reset") == 0) {
        controller.setHeadRetentionCenteringEnabled(true);
        controller.stopMotion();
        controller.setVelocityCommand({});
        controller.clearLatchedFaults();
        manual_velocity_active = false;
        Serial.println(F("ok reset"));
        return;
    }
    if (std::strcmp(command, "status") == 0) {
        printStatus();
        return;
    }
    if (std::strcmp(command, "help") == 0) {
        printHelp();
        return;
    }
    Serial.println(F("error unknown command"));
    printHelp();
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
    printHelp();
    last_control_us = micros();
    last_telemetry_ms = millis();
}

void loop() {
    processSerial();
    peripherals.service(millis());
    headLink.service(millis());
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
            controller.emergencyStop();
            manual_velocity_active = false;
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
            controller.emergencyStop();
            manual_velocity_active = false;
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
        latest_output = firmware.update();
        if (peripherals.enabled()) {
            peripherals.writeNeckServoAngle(latest_output.neck_servo.commanded_angle_deg);
        }
    }

    const std::uint32_t now_ms = millis();
    if (now_ms - last_telemetry_ms >= kTelemetryPeriodMs) {
        last_telemetry_ms = now_ms;
        printStatus();
    }
}
