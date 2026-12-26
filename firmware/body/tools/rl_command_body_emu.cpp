// Host-side emulator of the ESP32 body command parser for RL integration tests.
//
// It links the real core/rl_policy_bridge (mode machine, watchdogs, safe-stop
// latch) and, in UDP mode, the real core/wifi_control_bridge framing/auth/link
// watchdog. The RL command handling mirrors firmware/body/esp32/main.cpp
// (handleRlCommand / handleCommandLine). It is a test tool, not firmware.
//
// Modes:
//   --stdio            line protocol like USB serial: one command per line
//   (default)          UDP server like the opt-in Wi-Fi control build
// Options:
//   --host H --port P --token T --duration-ms N --link-timeout-ms N
//   --missing-imu      IMU input invalid (RL on refused: missing_inputs)
//   --missing-encoders encoder input invalid
//   --cross4           emulate the cross4 layout (RL on refused: cross4_layout)

#include <arpa/inet.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

#include "rl_policy_bridge.h"
#include "wifi_control_bridge.h"

namespace {

using aida::body::rl::RlControlMode;
using aida::body::rl::RlObservationInput;
using aida::body::rl::RlPolicyConfig;
using aida::body::rl::RlPolicyController;
using aida::body::rl::RlPolicyOutput;
using aida::body::rl::RlPolicyStatus;
using aida::body::rl::rlStopReasonName;
using namespace aida::body::wifi_control;

std::uint32_t monotonic_ms() {
    timespec now{};
    clock_gettime(CLOCK_MONOTONIC, &now);
    return static_cast<std::uint32_t>(now.tv_sec * 1000u + now.tv_nsec / 1000000u);
}

std::string lower(std::string text) {
    for (char& value : text) {
        value = static_cast<char>(std::tolower(static_cast<unsigned char>(value)));
    }
    return text;
}

std::string upper_hex(std::uint32_t value) {
    char buffer[16];
    std::snprintf(buffer, sizeof(buffer), "%X", value);
    return buffer;
}

std::string fixed3(float value) {
    char buffer[32];
    std::snprintf(buffer, sizeof(buffer), "%.3f", static_cast<double>(value));
    return buffer;
}

struct Body {
    RlPolicyController rl;
    bool imu_valid = true;
    bool encoders_valid = true;
    bool emergency_stop = false;
    bool external_override = false;
    float wheel_left = 0.0f;
    float wheel_right = 0.0f;
    float servo_deg = 0.0f;
    std::uint32_t last_sensor_ms = monotonic_ms();
    std::uint32_t last_rl_update_ms = 0;
    bool rl_update_started = false;
    unsigned link_loss_stops = 0;

    explicit Body(aida::body::DriveLayout layout) {
        RlPolicyConfig config;
        config.drive_layout = layout;
        rl = RlPolicyController(config);
    }

    std::uint32_t availability() const {
        std::uint32_t mask = 0;
        if (encoders_valid) mask |= aida::body::rl::kRlInputWheelEncoders;
        if (imu_valid) mask |= aida::body::rl::kRlInputImu;
        return mask;
    }

    void leave_rl_for_manual() {
        rl.notifyManualCommand();
        external_override = false;
    }

    void tick(std::uint32_t now) {
        if (!rl_update_started || now - last_rl_update_ms >= 10) {
            rl_update_started = true;
            last_rl_update_ms = now;
            last_sensor_ms = now;  // healthy sensor frames arrive every control cycle
            RlObservationInput input;
            input.imu_accel_z_m_s2 = 9.81f;
            const RlPolicyOutput output = rl.update(input, availability(), last_sensor_ms, now, 0.01f);
            if (output.override_outputs) {
                external_override = true;
                wheel_left = output.wheel_left_target_rad_s;
                wheel_right = output.wheel_right_target_rad_s;
                servo_deg = output.yaw_servo_target_rad * 180.0f / 3.14159265f;
            } else {
                external_override = false;
            }
        }
    }

    void link_lost() {
        leave_rl_for_manual();
        wheel_left = 0.0f;
        wheel_right = 0.0f;
        ++link_loss_stops;
    }
};

std::string rl_status_line(Body& body) {
    const RlPolicyStatus status = body.rl.status(body.availability());
    std::ostringstream out;
    out << "rl mode=" << (status.mode == RlControlMode::RlPolicy ? "rl" : "manual")
        << " active=" << (status.active ? 1 : 0)
        << " safe_stop=" << (status.safe_stop_latched ? 1 : 0)
        << " reason=" << rlStopReasonName(status.stop_reason)
        << " refusal=" << rlStopReasonName(status.refusal_reason)
        << " missing=0x" << upper_hex(status.missing_inputs)
        << " goal=" << (status.goal_valid ? 1 : 0)
        << " speed=" << fixed3(body.rl.targetCruiseSpeed());
    return out.str();
}

std::vector<std::string> handle_rl(Body& body, std::vector<std::string>& args, std::uint32_t now) {
    if (args.empty()) return {"error usage: RL <on|off|goal|speed|head|status>"};
    const std::string& sub = args[0];
    if (sub == "on") {
        if (body.emergency_stop) return {"error emergency stop active; reset required"};
        const float servo_rad = body.servo_deg * 3.14159265f / 180.0f;
        if (!body.rl.requestEnable(now, body.availability(), servo_rad)) {
            const RlPolicyStatus status = body.rl.status(body.availability());
            return {"error rl unavailable reason=" + std::string(rlStopReasonName(status.refusal_reason)) +
                    " missing=0x" + upper_hex(status.missing_inputs)};
        }
        return {"ok rl on"};
    }
    if (sub == "off") {
        body.rl.requestDisable();
        body.external_override = false;
        return {"ok rl off"};
    }
    if (sub == "goal") {
        if (args.size() < 4) return {"error usage: RL goal <x_m> <y_m> <yaw_rad>"};
        if (!body.rl.setGoal(static_cast<float>(std::atof(args[1].c_str())),
                             static_cast<float>(std::atof(args[2].c_str())),
                             static_cast<float>(std::atof(args[3].c_str())), now)) {
            return {"error rl goal invalid"};
        }
        return {"ok rl goal"};
    }
    if (sub == "speed") {
        if (args.size() < 2) return {"error usage: RL speed <m_s>"};
        if (!body.rl.setTargetCruiseSpeed(static_cast<float>(std::atof(args[1].c_str())), now)) {
            return {"error rl speed outside 0.15..0.20"};
        }
        return {"ok rl speed"};
    }
    if (sub == "status") return {rl_status_line(body)};
    if (sub == "head") {
        if (args.size() < 2) return {"error usage: RL head <yaw_rad>"};
        if (!body.rl.setHeadYawCommand(static_cast<float>(std::atof(args[1].c_str())), now)) {
            return {"error rl head invalid"};
        }
        return {"ok rl head"};
    }
    return {"error usage: RL <on|off|goal|speed|head|status>"};
}

std::vector<std::string> handle_command(Body& body, const std::string& line, bool wifi, std::uint32_t now) {
    std::istringstream input(lower(line));
    std::vector<std::string> tokens;
    std::string token;
    while (input >> token) tokens.push_back(token);
    if (tokens.empty()) return {};
    const std::string& verb = tokens[0];
    std::vector<std::string> args(tokens.begin() + 1, tokens.end());
    if (wifi && (verb == "yawbench" || verb == "wheelbench")) {
        return {"error bench commands disabled on wifi"};
    }
    if (verb == "rl") return handle_rl(body, args, now);
    if (verb == "vel" || verb == "action" || verb == "servo" || verb == "tone" || verb == "toneoff" ||
        verb == "yawbench" || verb == "wheelbench") {
        body.leave_rl_for_manual();
        if ((verb == "vel" || verb == "action" || verb == "yawbench" || verb == "wheelbench") && body.emergency_stop) {
            return {"error emergency stop active; reset required"};
        }
        return {"ok " + verb};
    }
    if (verb == "stop") {
        body.leave_rl_for_manual();
        body.wheel_left = 0.0f;
        body.wheel_right = 0.0f;
        return {"ok stop"};
    }
    if (verb == "estop") {
        body.rl.emergencyStop();
        body.external_override = false;
        body.emergency_stop = true;
        body.wheel_left = 0.0f;
        body.wheel_right = 0.0f;
        return {"ok estop"};
    }
    if (verb == "reset") {
        body.leave_rl_for_manual();
        body.emergency_stop = false;
        return {"ok reset"};
    }
    if (verb == "status") {
        std::ostringstream out;
        out << "time_ms=" << now << " state=" << (body.emergency_stop ? "estop" : (body.rl.mode() == RlControlMode::RlPolicy ? "rl_policy" : "ready"))
            << " brake=" << (body.emergency_stop ? 1 : 0)
            << " rl_override=" << (body.external_override ? 1 : 0)
            << " wheel=" << fixed3(body.wheel_left) << "," << fixed3(body.wheel_right)
            << " servo_deg=" << fixed3(body.servo_deg)
            << " head_yaw_cmd=" << fixed3(body.rl.headYawCommand());
        return {out.str()};
    }
    if (verb == "help") {
        return {"commands: VEL <x> <y> | ACTION <name> | SERVO <angle_deg> | RL <on|off|goal|speed|head|status> | STOP | ESTOP | RESET | STATUS"};
    }
    return {"error unknown command"};
}

int run_stdio(Body& body) {
    std::string line;
    pollfd pfd{STDIN_FILENO, POLLIN, 0};
    while (true) {
        body.tick(monotonic_ms());
        const int ready = poll(&pfd, 1, 5);
        if (ready <= 0) continue;
        if (!std::getline(std::cin, line)) break;
        for (const std::string& reply : handle_command(body, line, false, monotonic_ms())) {
            std::cout << reply << "\n";
        }
        std::cout.flush();
    }
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    std::string host = "127.0.0.1";
    std::uint16_t port = 47030;
    std::string token;
    std::uint32_t duration_ms = 0;
    bool stdio = false;
    bool missing_imu = false;
    bool missing_encoders = false;
    bool cross4 = false;
    Config config;
    for (int index = 1; index < argc; ++index) {
        const std::string arg = argv[index];
        const bool has_value = index + 1 < argc;
        if (arg == "--stdio") stdio = true;
        else if (arg == "--missing-imu") missing_imu = true;
        else if (arg == "--missing-encoders") missing_encoders = true;
        else if (arg == "--cross4") cross4 = true;
        else if (arg == "--host" && has_value) host = argv[++index];
        else if (arg == "--port" && has_value) port = static_cast<std::uint16_t>(std::strtoul(argv[++index], nullptr, 10));
        else if (arg == "--token" && has_value) token = argv[++index];
        else if (arg == "--duration-ms" && has_value) duration_ms = static_cast<std::uint32_t>(std::strtoul(argv[++index], nullptr, 10));
        else if (arg == "--link-timeout-ms" && has_value) config.link_timeout_ms = static_cast<std::uint32_t>(std::strtoul(argv[++index], nullptr, 10));
        else {
            std::fprintf(stderr, "usage: %s [--stdio] [--host H] [--port P] [--token T] [--duration-ms N] [--link-timeout-ms N] [--missing-imu] [--missing-encoders] [--cross4]\n", argv[0]);
            return 2;
        }
    }
    Body body(cross4 ? aida::body::DriveLayout::Cross4 : aida::body::DriveLayout::Differential2);
    body.imu_valid = !missing_imu;
    body.encoders_valid = !missing_encoders;
    if (stdio) return run_stdio(body);

    config.token = token;
    WifiControlBridge bridge(config);
    const int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) { std::perror("socket"); return 1; }
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_port = htons(port);
    if (inet_pton(AF_INET, host.c_str(), &address.sin_addr) != 1) { std::fprintf(stderr, "bad host\n"); close(fd); return 2; }
    if (bind(fd, reinterpret_cast<sockaddr*>(&address), sizeof(address)) != 0) { std::perror("bind"); close(fd); return 1; }
    socklen_t address_length = sizeof(address);
    getsockname(fd, reinterpret_cast<sockaddr*>(&address), &address_length);
    const int flags = fcntl(fd, F_GETFL, 0);
    fcntl(fd, F_SETFL, flags | O_NONBLOCK);
    std::printf("{\"listening\":\"%s\",\"port\":%u}\n", host.c_str(), ntohs(address.sin_port));
    std::fflush(stdout);

    const std::uint32_t start_ms = monotonic_ms();
    while (duration_ms == 0 || monotonic_ms() - start_ms < duration_ms) {
        const std::uint32_t now = monotonic_ms();
        body.tick(now);
        if (bridge.tick(now) == LinkEvent::kLost) body.link_lost();
        std::uint8_t datagram[512];
        sockaddr_in sender{};
        socklen_t sender_length = sizeof(sender);
        const ssize_t count = recvfrom(fd, datagram, sizeof(datagram), 0, reinterpret_cast<sockaddr*>(&sender), &sender_length);
        if (count < 0) { usleep(1000); continue; }
        Request request = bridge.on_datagram(datagram, static_cast<std::size_t>(count), now);
        std::string payload;
        std::vector<std::string> lines;
        if (request.status == DatagramStatus::kAccepted) {
            lines = handle_command(body, request.command, true, now);
        } else {
            const std::string error = WifiControlBridge::error_text(request.status);
            if (!error.empty()) lines = {error};
        }
        for (const std::string& reply : lines) {
            payload += WifiControlBridge::reply_line(request, reply);
            payload += '\n';
        }
        if (!payload.empty()) {
            sendto(fd, payload.data(), payload.size(), 0, reinterpret_cast<sockaddr*>(&sender), sender_length);
        }
    }
    close(fd);
    return 0;
}
