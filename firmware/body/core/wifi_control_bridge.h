#pragma once

// Host-testable framing and link watchdog for the operator PC -> body UDP
// control bridge. This core is transport independent: the ESP32 adapter feeds
// WiFiUDP datagrams into it, while host tests and emulators feed bytes directly.
//
// Datagram format (one datagram carries exactly one command line):
//   [#<seq> ][@<token> ]<command line>
// Replies are UTF-8 text lines. When the request carried #<seq>, every reply
// line is prefixed with "#<seq> " so the operator PC can match responses.

#include <cstddef>
#include <cstdint>
#include <string>

namespace aida::body::wifi_control {

constexpr std::uint32_t kDefaultLinkTimeoutMs = 1500;
constexpr std::size_t kDefaultMaxDatagramBytes = 192;

struct Config {
    std::string token;
    std::uint32_t link_timeout_ms = kDefaultLinkTimeoutMs;
    std::size_t max_datagram_bytes = kDefaultMaxDatagramBytes;
};

enum class DatagramStatus {
    kAccepted,
    kMalformed,
    kUnauthorized,
    kOversize,
};

enum class LinkState {
    kIdle,
    kActive,
    kLost,
    kDisconnected,
};

enum class LinkEvent {
    kNone,
    kLost,
};

struct Request {
    DatagramStatus status = DatagramStatus::kMalformed;
    bool sequence_present = false;
    std::uint32_t sequence = 0;
    std::string command;
    // True when this datagram re-established a session after loss/disconnect.
    bool link_recovered = false;
};

class WifiControlBridge {
public:
    explicit WifiControlBridge(Config config = {});

    // Parses and authenticates one datagram. A return value of kAccepted means
    // command may be executed. Other statuses must not execute a command.
    Request on_datagram(const std::uint8_t* data, std::size_t length, std::uint32_t now_ms);

    // Reports Wi-Fi association state. Dropping Wi-Fi during an established
    // session emits one kLost event. Calling this repeatedly while disconnected
    // does not emit repeated events.
    LinkEvent set_wifi_connected(bool connected, std::uint32_t now_ms);

    // Watchdog tick. Emits kLost once when no valid datagram has arrived for
    // the configured timeout while a wireless control session is active.
    LinkEvent tick(std::uint32_t now_ms);

    LinkState link_state() const { return link_state_; }
    bool accepting_motion() const { return link_state_ == LinkState::kActive; }
    std::uint32_t last_valid_ms() const { return last_valid_ms_; }
    std::uint32_t valid_count() const { return valid_count_; }
    std::uint32_t unauthorized_count() const { return unauthorized_count_; }
    std::uint32_t malformed_count() const { return malformed_count_; }
    std::uint32_t oversize_count() const { return oversize_count_; }
    std::uint32_t link_loss_count() const { return link_loss_count_; }

    static std::string format_reply_line(bool sequence_present, std::uint32_t sequence, const std::string& line);
    static std::string reply_line(const Request& request, const std::string& line);
    static std::string error_text(DatagramStatus status);

private:
    Config config_;
    LinkState link_state_ = LinkState::kIdle;
    bool session_seen_ = false;
    std::uint32_t last_valid_ms_ = 0;
    std::uint32_t valid_count_ = 0;
    std::uint32_t unauthorized_count_ = 0;
    std::uint32_t malformed_count_ = 0;
    std::uint32_t oversize_count_ = 0;
    std::uint32_t link_loss_count_ = 0;

    bool token_matches(const std::string& presented) const;
    LinkEvent mark_link_lost();
};

}  // namespace aida::body::wifi_control
