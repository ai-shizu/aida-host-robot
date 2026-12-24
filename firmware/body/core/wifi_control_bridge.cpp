#include "wifi_control_bridge.h"

#include <algorithm>
#include <limits>
#include <utility>

namespace aida::body::wifi_control {
namespace {

bool ascii_space(char value) {
    return value == ' ' || value == '\t';
}

void skip_spaces(const std::string& text, std::size_t& position) {
    while (position < text.size() && ascii_space(text[position])) {
        ++position;
    }
}

bool parse_u32(const std::string& text, std::size_t& position, std::uint32_t& out) {
    const std::size_t begin = position;
    std::uint64_t value = 0;
    while (position < text.size() && text[position] >= '0' && text[position] <= '9') {
        value = value * 10u + static_cast<unsigned>(text[position] - '0');
        if (value > std::numeric_limits<std::uint32_t>::max()) {
            return false;
        }
        ++position;
        if (position - begin > 10) {
            return false;
        }
    }
    if (position == begin) {
        return false;
    }
    out = static_cast<std::uint32_t>(value);
    return true;
}

bool printable_datagram(const std::uint8_t* data, std::size_t length) {
    if (data == nullptr && length != 0) {
        return false;
    }
    for (std::size_t index = 0; index < length; ++index) {
        const std::uint8_t value = data[index];
        if ((value < 0x20 && value != '\t') || value > 0x7e) {
            return false;
        }
    }
    return true;
}

}  // namespace

WifiControlBridge::WifiControlBridge(Config config) : config_(std::move(config)) {
    if (config_.link_timeout_ms == 0) {
        config_.link_timeout_ms = kDefaultLinkTimeoutMs;
    }
    if (config_.max_datagram_bytes == 0) {
        config_.max_datagram_bytes = kDefaultMaxDatagramBytes;
    }
}

bool WifiControlBridge::token_matches(const std::string& presented) const {
    const std::string& expected = config_.token;
    if (expected.empty()) {
        return true;
    }
    if (presented.empty()) {
        return false;
    }
    const std::size_t max_length = std::max(expected.size(), presented.size());
    std::uint8_t difference = expected.size() == presented.size() ? 0 : 1;
    for (std::size_t index = 0; index < max_length; ++index) {
        const char expected_char = index < expected.size() ? expected[index] : '\0';
        const char presented_char = index < presented.size() ? presented[index] : '\0';
        difference |= static_cast<std::uint8_t>(expected_char ^ presented_char);
    }
    return difference == 0;
}

LinkEvent WifiControlBridge::mark_link_lost() {
    if (link_state_ == LinkState::kActive) {
        link_state_ = LinkState::kLost;
        ++link_loss_count_;
        return LinkEvent::kLost;
    }
    if (link_state_ == LinkState::kLost) {
        return LinkEvent::kNone;
    }
    return LinkEvent::kNone;
}

LinkEvent WifiControlBridge::set_wifi_connected(bool connected, std::uint32_t now_ms) {
    (void)now_ms;
    if (connected) {
        if (link_state_ == LinkState::kDisconnected) {
            link_state_ = LinkState::kIdle;
        }
        return LinkEvent::kNone;
    }
    if (link_state_ == LinkState::kActive) {
        ++link_loss_count_;
        link_state_ = LinkState::kDisconnected;
        return LinkEvent::kLost;
    }
    if (link_state_ == LinkState::kLost) {
        link_state_ = LinkState::kDisconnected;
    }
    return LinkEvent::kNone;
}

LinkEvent WifiControlBridge::tick(std::uint32_t now_ms) {
    if (link_state_ != LinkState::kActive) {
        return LinkEvent::kNone;
    }
    if (static_cast<std::uint32_t>(now_ms - last_valid_ms_) < config_.link_timeout_ms) {
        return LinkEvent::kNone;
    }
    return mark_link_lost();
}

Request WifiControlBridge::on_datagram(const std::uint8_t* data, std::size_t length, std::uint32_t now_ms) {
    Request request;
    if (length > config_.max_datagram_bytes) {
        request.status = DatagramStatus::kOversize;
        ++oversize_count_;
        return request;
    }
    if (length == 0 || !printable_datagram(data, length)) {
        request.status = DatagramStatus::kMalformed;
        ++malformed_count_;
        return request;
    }

    std::string text(reinterpret_cast<const char*>(data), length);
    while (!text.empty() && ascii_space(text.back())) {
        text.pop_back();
    }
    std::size_t position = 0;
    skip_spaces(text, position);
    bool sequence_seen = false;
    bool token_seen = false;
    std::string presented_token;

    while (position < text.size()) {
        if (text[position] == '#' && !sequence_seen) {
            ++position;
            if (!parse_u32(text, position, request.sequence)) {
                request.status = DatagramStatus::kMalformed;
                ++malformed_count_;
                return request;
            }
            if (position >= text.size() || !ascii_space(text[position])) {
                request.status = DatagramStatus::kMalformed;
                ++malformed_count_;
                return request;
            }
            sequence_seen = true;
            request.sequence_present = true;
            skip_spaces(text, position);
            continue;
        }
        if (text[position] == '@' && !token_seen) {
            ++position;
            const std::size_t begin = position;
            while (position < text.size() && !ascii_space(text[position])) {
                ++position;
            }
            presented_token = text.substr(begin, position - begin);
            if (presented_token.empty() || position >= text.size()) {
                request.status = DatagramStatus::kMalformed;
                ++malformed_count_;
                return request;
            }
            token_seen = true;
            skip_spaces(text, position);
            continue;
        }
        break;
    }

    if (position >= text.size()) {
        request.status = DatagramStatus::kMalformed;
        ++malformed_count_;
        return request;
    }
    request.command = text.substr(position);
    if (!config_.token.empty() && (!token_seen || !token_matches(presented_token))) {
        request.status = DatagramStatus::kUnauthorized;
        ++unauthorized_count_;
        return request;
    }

    const bool recovering = session_seen_ && link_state_ != LinkState::kActive;
    session_seen_ = true;
    link_state_ = LinkState::kActive;
    last_valid_ms_ = now_ms;
    ++valid_count_;
    request.status = DatagramStatus::kAccepted;
    request.link_recovered = recovering;
    return request;
}

std::string WifiControlBridge::format_reply_line(bool sequence_present, std::uint32_t sequence, const std::string& line) {
    if (!sequence_present) {
        return line;
    }
    return "#" + std::to_string(sequence) + " " + line;
}

std::string WifiControlBridge::reply_line(const Request& request, const std::string& line) {
    return format_reply_line(request.sequence_present, request.sequence, line);
}

std::string WifiControlBridge::error_text(DatagramStatus status) {
    switch (status) {
        case DatagramStatus::kUnauthorized:
            return "error unauthorized";
        case DatagramStatus::kMalformed:
            return "error malformed datagram";
        case DatagramStatus::kOversize:
        case DatagramStatus::kAccepted:
            break;
    }
    return "";
}

}  // namespace aida::body::wifi_control
