#pragma once

#include <algorithm>
#include <cstdint>

namespace aida::body::audio {

inline constexpr std::uint32_t kWifiBaseReconnectMs = 5000;
inline constexpr std::uint32_t kWifiMaxReconnectMs = 30000;
inline constexpr std::uint32_t kWebSocketBaseReconnectMs = 1000;
inline constexpr std::uint32_t kWebSocketMaxReconnectMs = 8000;

inline std::uint32_t cappedBackoffMs(std::uint32_t base_ms, std::uint32_t max_ms, std::uint32_t step) {
    std::uint32_t delay = base_ms;
    for (std::uint32_t index = 0; index < step && delay < max_ms; ++index) {
        delay = std::min(delay * 2U, max_ms);
    }
    return std::min(delay, max_ms);
}

inline std::uint32_t wifiReconnectDelayMs(std::uint32_t failed_attempts) {
    return cappedBackoffMs(kWifiBaseReconnectMs, kWifiMaxReconnectMs, std::min(failed_attempts, 3U));
}

inline std::uint32_t webSocketReconnectDelayMs(std::uint32_t failed_attempts) {
    return cappedBackoffMs(kWebSocketBaseReconnectMs, kWebSocketMaxReconnectMs, std::min(failed_attempts, 3U));
}

inline bool timeReachedMs(std::uint32_t now_ms, std::uint32_t deadline_ms) {
    return static_cast<std::int32_t>(now_ms - deadline_ms) >= 0;
}

class WebSocketReconnectSchedule {
  public:
    void reset() {
        disconnected_ = false;
        attempt_active_ = false;
        failed_attempts_ = 0;
        current_interval_ms_ = kWebSocketBaseReconnectMs;
        next_attempt_ms_ = 0;
    }

    void noteConnected() {
        reset();
    }

    void noteDisconnected(std::uint32_t now_ms) {
        if (!disconnected_) {
            disconnected_ = true;
            failed_attempts_ = 0;
            current_interval_ms_ = kWebSocketBaseReconnectMs;
        }
        attempt_active_ = false;
        failed_attempts_ = std::min(failed_attempts_ + 1U, 4U);
        current_interval_ms_ = webSocketReconnectDelayMs(failed_attempts_ - 1U);
        next_attempt_ms_ = now_ms + current_interval_ms_;
    }

    bool beginAttemptIfDue(std::uint32_t now_ms) {
        if (attempt_active_) {
            return true;
        }
        if (!disconnected_) {
            disconnected_ = true;
            next_attempt_ms_ = now_ms;
        }
        if (!timeReachedMs(now_ms, next_attempt_ms_)) {
            return false;
        }
        attempt_active_ = true;
        return true;
    }

    std::uint32_t intervalMs() const {
        return current_interval_ms_;
    }

  private:
    bool disconnected_ = false;
    bool attempt_active_ = false;
    std::uint32_t failed_attempts_ = 0;
    std::uint32_t current_interval_ms_ = kWebSocketBaseReconnectMs;
    std::uint32_t next_attempt_ms_ = 0;
};

}  // namespace aida::body::audio
