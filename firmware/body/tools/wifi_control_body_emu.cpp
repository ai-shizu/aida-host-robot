// Host UDP emulator for the Sprint 14 operator PC -> body control endpoint.
// It uses the same WifiControlBridge framing/auth/link-watchdog core as the
// ESP32 firmware, plus a small simulated command handler for Python interop
// tests. This tool is not part of the robot firmware.

#include <arpa/inet.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>
#include <string>
#include <vector>

#include "wifi_control_bridge.h"

namespace {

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

struct EmuState {
    bool velocity_active = false;
    bool motion_active = false;
    bool emergency_stop = false;
    double servo_angle = 0.0;
    std::uint32_t started_ms = monotonic_ms();
    std::uint32_t last_velocity_ms = 0;
    std::uint32_t deadman_ms = 1000;
    unsigned deadman_stops = 0;
    unsigned link_loss_stops = 0;
};

std::string status_line(const EmuState& state) {
    const char* drive_state = "ready";
    if (state.emergency_stop) drive_state = "estop";
    else if (state.velocity_active) drive_state = "manual";
    else if (state.motion_active) drive_state = "primitive";
    char buffer[256];
    std::snprintf(buffer, sizeof(buffer),
                  "time_ms=%u state=%s brake=%d tof_en=0 bound=0 servo_ready=1 servo_deg=%.2f,%.2f",
                  monotonic_ms() - state.started_ms, drive_state, state.emergency_stop ? 1 : 0,
                  state.servo_angle, state.servo_angle);
    return buffer;
}

void stop_motion(EmuState& state) {
    state.velocity_active = false;
    state.motion_active = false;
}

std::vector<std::string> handle_command(EmuState& state, const std::string& command_line) {
    std::istringstream input(lower(command_line));
    std::string verb;
    input >> verb;
    if (verb == "status") return {status_line(state)};
    if (verb == "stop") {
        stop_motion(state);
        return {"ok stop"};
    }
    if (verb == "estop") {
        state.emergency_stop = true;
        stop_motion(state);
        return {"ok estop"};
    }
    if (verb == "reset") {
        state.emergency_stop = false;
        stop_motion(state);
        return {"ok reset"};
    }
    if (verb == "yawbench" || verb == "wheelbench") {
        return {"error bench commands disabled on wifi"};
    }
    if (verb == "vel") {
        double x = 0.0;
        double y = 0.0;
        if (!(input >> x >> y)) return {"error usage: VEL <x> <y>"};
        if (state.emergency_stop) return {"error emergency stop active; reset required"};
        state.motion_active = false;
        state.velocity_active = std::abs(x) > 0.001 || std::abs(y) > 0.001;
        state.last_velocity_ms = monotonic_ms();
        return {"ok vel"};
    }
    if (verb == "servo") {
        double angle = 0.0;
        if (!(input >> angle)) return {"error usage: SERVO <angle_deg>"};
        state.servo_angle = angle;
        return {"ok servo"};
    }
    if (verb == "action") {
        std::string action;
        if (!(input >> action)) return {"error unknown action"};
        if (state.emergency_stop) return {"error emergency stop active; reset required"};
        state.velocity_active = false;
        state.motion_active = true;
        return {"ok action"};
    }
    if (verb == "tone") return {"ok tone"};
    if (verb == "toneoff") return {"ok toneoff"};
    if (verb == "help") {
        return {"commands: VEL <x> <y> | ACTION <name> | SERVO <angle_deg> | STOP | ESTOP | RESET | STATUS"};
    }
    return {"error unknown command"};
}

void append_replies(std::string& payload, const Request& request, const std::vector<std::string>& lines) {
    for (const std::string& line : lines) {
        payload += WifiControlBridge::reply_line(request, line);
        payload += '\n';
    }
}

}  // namespace

int main(int argc, char** argv) {
    std::string host = "127.0.0.1";
    std::uint16_t port = 47030;
    std::string token;
    std::uint32_t duration_ms = 0;
    EmuState state;
    Config config;
    for (int index = 1; index < argc; ++index) {
        const std::string arg = argv[index];
        const bool has_value = index + 1 < argc;
        if (arg == "--host" && has_value) {
            host = argv[++index];
        } else if (arg == "--port" && has_value) {
            port = static_cast<std::uint16_t>(std::strtoul(argv[++index], nullptr, 10));
        } else if (arg == "--token" && has_value) {
            token = argv[++index];
        } else if (arg == "--duration-ms" && has_value) {
            duration_ms = static_cast<std::uint32_t>(std::strtoul(argv[++index], nullptr, 10));
        } else if (arg == "--deadman-ms" && has_value) {
            state.deadman_ms = static_cast<std::uint32_t>(std::strtoul(argv[++index], nullptr, 10));
        } else if (arg == "--link-timeout-ms" && has_value) {
            config.link_timeout_ms = static_cast<std::uint32_t>(std::strtoul(argv[++index], nullptr, 10));
        } else {
            std::fprintf(stderr,
                         "usage: %s [--host H] [--port P] [--token T] [--duration-ms N] [--deadman-ms N] "
                         "[--link-timeout-ms N]\n",
                         argv[0]);
            return 2;
        }
    }
    config.token = token;
    WifiControlBridge bridge(config);

    const int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) {
        std::perror("socket");
        return 1;
    }
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_port = htons(port);
    if (inet_pton(AF_INET, host.c_str(), &address.sin_addr) != 1) {
        std::fprintf(stderr, "bad host\n");
        close(fd);
        return 2;
    }
    if (bind(fd, reinterpret_cast<sockaddr*>(&address), sizeof(address)) != 0) {
        std::perror("bind");
        close(fd);
        return 1;
    }
    socklen_t address_length = sizeof(address);
    if (getsockname(fd, reinterpret_cast<sockaddr*>(&address), &address_length) != 0) {
        std::perror("getsockname");
        close(fd);
        return 1;
    }
    const int flags = fcntl(fd, F_GETFL, 0);
    fcntl(fd, F_SETFL, flags | O_NONBLOCK);
    std::printf("{\"listening\":\"127.0.0.1\",\"port\":%u}\n", ntohs(address.sin_port));
    std::fflush(stdout);

    const std::uint32_t end_ms = monotonic_ms() + duration_ms;
    while (duration_ms == 0 || monotonic_ms() < end_ms) {
        const std::uint32_t now = monotonic_ms();
        if (state.velocity_active && now - state.last_velocity_ms >= state.deadman_ms) {
            state.velocity_active = false;
            ++state.deadman_stops;
        }
        if (bridge.tick(now) == LinkEvent::kLost) {
            stop_motion(state);
            ++state.link_loss_stops;
        }

        std::uint8_t datagram[512];
        sockaddr_in sender{};
        socklen_t sender_length = sizeof(sender);
        const ssize_t count = recvfrom(fd, datagram, sizeof(datagram), 0,
                                       reinterpret_cast<sockaddr*>(&sender), &sender_length);
        if (count < 0) {
            usleep(1000);
            continue;
        }
        Request request = bridge.on_datagram(datagram, static_cast<std::size_t>(count), now);
        std::string payload;
        if (request.status == DatagramStatus::kAccepted) {
            append_replies(payload, request, handle_command(state, request.command));
        } else {
            const std::string error = WifiControlBridge::error_text(request.status);
            if (!error.empty()) {
                append_replies(payload, request, {error});
            }
        }
        if (!payload.empty()) {
            sendto(fd, payload.data(), payload.size(), 0, reinterpret_cast<sockaddr*>(&sender), sender_length);
        }
    }
    std::fprintf(stderr,
                 "{\"deadman_stops\":%u,\"link_loss_stops\":%u,\"valid\":%u,\"unauthorized\":%u,"
                 "\"malformed\":%u,\"oversize\":%u}\n",
                 state.deadman_stops, state.link_loss_stops, bridge.valid_count(), bridge.unauthorized_count(),
                 bridge.malformed_count(), bridge.oversize_count());
    close(fd);
    return 0;
}
