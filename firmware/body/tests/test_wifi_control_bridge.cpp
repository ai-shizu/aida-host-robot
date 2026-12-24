// Host tests for the operator PC -> body Wi-Fi UDP control bridge core.

#include <cstdint>
#include <cstring>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

#include "wifi_control_bridge.h"

namespace {

using namespace aida::body::wifi_control;

int g_checks = 0;

void expect(bool condition, const std::string& message) {
    ++g_checks;
    if (!condition) {
        throw std::runtime_error(message);
    }
}

Request receive(WifiControlBridge& bridge, const std::string& datagram, std::uint32_t now_ms = 0) {
    const auto* bytes = reinterpret_cast<const std::uint8_t*>(datagram.data());
    return bridge.on_datagram(bytes, datagram.size(), now_ms);
}

void test_plain_command_round_trip() {
    WifiControlBridge bridge;
    const Request request = receive(bridge, "STATUS", 100);
    expect(request.status == DatagramStatus::kAccepted, "plain command accepted");
    expect(!request.sequence_present, "plain command has no sequence");
    expect(request.command == "STATUS", "plain command text");
    expect(WifiControlBridge::reply_line(request, "time_ms=1 state=ready") == "time_ms=1 state=ready",
           "unsequenced reply is unprefixed");
    expect(bridge.link_state() == LinkState::kActive, "valid datagram activates session");
}

void test_sequence_and_token_framing() {
    Config config;
    config.token = "operator-token";
    WifiControlBridge bridge(config);
    const Request request = receive(bridge, "#42 @operator-token VEL 0.1 0", 200);
    expect(request.status == DatagramStatus::kAccepted, "sequenced authenticated command accepted");
    expect(request.sequence_present && request.sequence == 42, "sequence parsed");
    expect(request.command == "VEL 0.1 0", "command after prefixes");
    expect(WifiControlBridge::reply_line(request, "ok vel") == "#42 ok vel", "reply has sequence prefix");
}

void test_token_accept_reject_and_no_echo() {
    Config config;
    config.token = "operator-token";
    WifiControlBridge bridge(config);

    const Request missing = receive(bridge, "#7 STATUS", 0);
    expect(missing.status == DatagramStatus::kUnauthorized, "missing token rejected");
    const Request wrong = receive(bridge, "#8 @operator-tokem STATUS", 1);
    expect(wrong.status == DatagramStatus::kUnauthorized, "wrong token rejected");
    const Request right = receive(bridge, "#9 @operator-token STATUS", 2);
    expect(right.status == DatagramStatus::kAccepted, "right token accepted");

    expect(bridge.unauthorized_count() == 2, "unauthorized counter");
    const std::string reply = WifiControlBridge::reply_line(wrong, WifiControlBridge::error_text(wrong.status));
    expect(reply == "#8 error unauthorized", "unauthorized reply keeps sequence only");
    expect(reply.find("operator-token") == std::string::npos && reply.find("operator-tokem") == std::string::npos,
           "tokens are never echoed");
    expect(bridge.valid_count() == 1, "unauthorized datagrams do not refresh watchdog");
}

void test_token_compare_handles_different_lengths() {
    Config config;
    config.token = "abcdef";
    WifiControlBridge bridge(config);
    expect(receive(bridge, "@abcde STATUS").status == DatagramStatus::kUnauthorized, "short token rejected");
    expect(receive(bridge, "@abcdefg STATUS").status == DatagramStatus::kUnauthorized, "long token rejected");
    expect(receive(bridge, "@abcdef STATUS").status == DatagramStatus::kAccepted, "exact token accepted");
}

void test_link_timeout_once_and_reconnect() {
    Config config;
    config.link_timeout_ms = 100;
    WifiControlBridge bridge(config);
    expect(bridge.tick(99) == LinkEvent::kNone, "idle session does not fire watchdog");
    expect(receive(bridge, "#1 VEL 0.2 0", 1000).status == DatagramStatus::kAccepted, "velocity starts session");
    expect(bridge.tick(1099) == LinkEvent::kNone, "watchdog quiet before timeout");
    expect(bridge.tick(1100) == LinkEvent::kLost, "watchdog fires at timeout with wrap-safe elapsed time");
    expect(bridge.tick(1200) == LinkEvent::kNone, "watchdog reports loss once");
    expect(bridge.link_state() == LinkState::kLost, "state is lost");

    const Request stop = receive(bridge, "#2 STOP", 1300);
    expect(stop.status == DatagramStatus::kAccepted, "STOP accepted after loss");
    expect(stop.link_recovered, "first valid datagram after loss marks recovery");
    expect(bridge.link_state() == LinkState::kActive, "valid datagram reactivates session");
}

void test_wifi_disconnect_signals_once_and_reconnect_requires_valid_datagram() {
    WifiControlBridge bridge;
    expect(bridge.set_wifi_connected(false, 0) == LinkEvent::kNone, "disconnect before session is quiet");
    receive(bridge, "#1 STATUS", 10);
    expect(bridge.set_wifi_connected(false, 20) == LinkEvent::kLost, "wifi disconnect signals link loss");
    expect(bridge.set_wifi_connected(false, 21) == LinkEvent::kNone, "wifi disconnect only once");
    expect(bridge.link_state() == LinkState::kDisconnected, "state disconnected");
    expect(bridge.set_wifi_connected(true, 500) == LinkEvent::kNone, "wifi reconnect alone does not resume control");
    expect(bridge.link_state() == LinkState::kIdle, "wifi reconnect waits for proof from operator");
    const Request resumed = receive(bridge, "#2 STATUS", 600);
    expect(resumed.status == DatagramStatus::kAccepted, "new valid datagram accepted");
    expect(resumed.link_recovered, "new valid datagram is the recovery signal");
}

void test_malformed_inputs() {
    WifiControlBridge bridge;
    expect(receive(bridge, "").status == DatagramStatus::kMalformed, "empty malformed");
    expect(receive(bridge, "# STATUS").status == DatagramStatus::kMalformed, "missing sequence number malformed");
    expect(receive(bridge, "#4294967296 STATUS").status == DatagramStatus::kMalformed, "sequence overflow malformed");
    expect(receive(bridge, "@token").status == DatagramStatus::kMalformed, "token without command malformed");
    expect(receive(bridge, "   ").status == DatagramStatus::kMalformed, "spaces only malformed");
    const char newline_datagram[] = {'S', 'T', 'A', 'T', 'U', 'S', '\n'};
    expect(bridge.on_datagram(reinterpret_cast<const std::uint8_t*>(newline_datagram), sizeof(newline_datagram), 0).status ==
               DatagramStatus::kMalformed,
           "embedded newline malformed");
    const char zero_datagram[] = {'S', '\0', 'S'};
    expect(bridge.on_datagram(reinterpret_cast<const std::uint8_t*>(zero_datagram), sizeof(zero_datagram), 0).status ==
               DatagramStatus::kMalformed,
           "NUL malformed");
    expect(bridge.malformed_count() == 7, "malformed counter");
    expect(bridge.valid_count() == 0, "malformed input never activates link");
}

void test_size_limit() {
    Config config;
    config.max_datagram_bytes = 16;
    WifiControlBridge bridge(config);
    expect(receive(bridge, "1234567890123456").status == DatagramStatus::kAccepted, "exact size accepted");
    expect(receive(bridge, "12345678901234567").status == DatagramStatus::kOversize, "oversize rejected");
    expect(bridge.oversize_count() == 1, "oversize counter");
    expect(WifiControlBridge::error_text(DatagramStatus::kOversize).empty(), "oversize is dropped without echoing attacker bytes");
}

void test_order_of_prefixes_and_trimming() {
    Config config;
    config.token = "tok";
    WifiControlBridge bridge(config);
    expect(receive(bridge, "#5 @tok   STATUS  ", 0).status == DatagramStatus::kAccepted, "extra spaces accepted");
    expect(receive(bridge, "@tok #6 STATUS", 0).status == DatagramStatus::kAccepted, "prefix order is robust");
    const Request duplicate = receive(bridge, "#7 #8 @tok STATUS", 0);
    expect(duplicate.status == DatagramStatus::kUnauthorized,
           "a second prefix-like field is command text, so the required token is absent");
}

using TestFunction = void (*)();

struct TestCase {
    const char* name;
    TestFunction function;
};

}  // namespace

int main() {
    const std::vector<TestCase> tests = {
        {"plain command round trip", test_plain_command_round_trip},
        {"sequence and token framing", test_sequence_and_token_framing},
        {"token accept reject no echo", test_token_accept_reject_and_no_echo},
        {"token length compare", test_token_compare_handles_different_lengths},
        {"link timeout once reconnect", test_link_timeout_once_and_reconnect},
        {"wifi disconnect reconnect", test_wifi_disconnect_signals_once_and_reconnect_requires_valid_datagram},
        {"malformed inputs", test_malformed_inputs},
        {"size limit", test_size_limit},
        {"prefix ordering", test_order_of_prefixes_and_trimming},
    };
    int passed = 0;
    for (const TestCase& test : tests) {
        try {
            test.function();
            ++passed;
            std::cout << "PASS " << test.name << '\n';
        } catch (const std::exception& error) {
            std::cerr << "FAIL " << test.name << ": " << error.what() << '\n';
            return 1;
        }
    }
    std::cout << "wifi control bridge: " << passed << "/" << tests.size() << " tests passed (" << g_checks << " checks)\n";
    return 0;
}
