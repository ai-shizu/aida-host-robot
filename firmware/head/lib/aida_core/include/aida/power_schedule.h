#pragma once

#include <cstdint>

namespace aida::power {

inline constexpr std::uint32_t kHeadBatteryCapacityMah = 300;
inline constexpr std::uint32_t kHeadBatteryContinuousDischargeLimitMa = 300;
inline constexpr std::uint32_t kDefaultPeakGuardGapMs = 20;

enum class PeakLoad : std::uint8_t {
    kCameraCapture = 0,
    kTofRanging = 1,
};

enum class PeakStartStatus : std::uint8_t {
    kStarted = 0,
    kAlreadyActive = 1,
    kDeferred = 2,
};

class PowerPeakArbiter {
public:
    explicit constexpr PowerPeakArbiter(std::uint32_t guard_gap_ms = kDefaultPeakGuardGapMs)
        : guard_gap_ms_(guard_gap_ms) {}

    PeakStartStatus try_begin_camera_capture(std::uint32_t now_ms) {
        return try_begin(PeakLoad::kCameraCapture, now_ms);
    }

    PeakStartStatus try_begin_tof_ranging(std::uint32_t now_ms) {
        return try_begin(PeakLoad::kTofRanging, now_ms);
    }

    bool end_camera_capture(std::uint32_t now_ms) {
        return end(PeakLoad::kCameraCapture, now_ms);
    }

    bool end_tof_ranging(std::uint32_t now_ms) {
        return end(PeakLoad::kTofRanging, now_ms);
    }

    bool active(PeakLoad load) const {
        return active_ == active_state(load);
    }

    bool idle() const {
        return active_ == ActiveLoad::kNone;
    }

private:
    enum class ActiveLoad : std::uint8_t {
        kNone = 0,
        kCameraCapture = 1,
        kTofRanging = 2,
    };

    struct EndStamp {
        bool valid = false;
        std::uint32_t at_ms = 0;
    };

    static constexpr ActiveLoad active_state(PeakLoad load) {
        return load == PeakLoad::kCameraCapture ? ActiveLoad::kCameraCapture : ActiveLoad::kTofRanging;
    }

    PeakStartStatus try_begin(PeakLoad load, std::uint32_t now_ms) {
        const ActiveLoad requested = active_state(load);
        if (active_ == requested) {
            return PeakStartStatus::kAlreadyActive;
        }
        if (active_ != ActiveLoad::kNone || within_opposite_guard(load, now_ms)) {
            return PeakStartStatus::kDeferred;
        }
        active_ = requested;
        return PeakStartStatus::kStarted;
    }

    bool end(PeakLoad load, std::uint32_t now_ms) {
        if (active_ != active_state(load)) {
            return false;
        }
        active_ = ActiveLoad::kNone;
        EndStamp& stamp = load == PeakLoad::kCameraCapture ? camera_end_ : tof_end_;
        stamp.valid = true;
        stamp.at_ms = now_ms;
        return true;
    }

    bool within_opposite_guard(PeakLoad load, std::uint32_t now_ms) const {
        const EndStamp& opposite = load == PeakLoad::kCameraCapture ? tof_end_ : camera_end_;
        return opposite.valid && static_cast<std::uint32_t>(now_ms - opposite.at_ms) < guard_gap_ms_;
    }

    std::uint32_t guard_gap_ms_;
    ActiveLoad active_ = ActiveLoad::kNone;
    EndStamp camera_end_;
    EndStamp tof_end_;
};

}  // namespace aida::power
