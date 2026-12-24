#include "tof_safety.h"

namespace aida::body {

TofSafety::TofSafety(TofSafetyConfig config) : config_(config) {}

void TofSafety::reset() {
    state_ = TofSafetyState::Clear;
    braking_elapsed_s_ = 0.0f;
    clear_elapsed_s_ = 0.0f;
}

bool TofSafety::edgeTriggered(const TofArray<TofSample>& samples) const {
    for (const TofSample& sample : samples) {
        if (!sample.valid) {
            if (config_.invalid_triggers_edge) {
                return true;
            }
            continue;
        }
        if (sample.range_mm > config_.edge_trigger_mm) {
            return true;
        }
    }
    return false;
}

bool TofSafety::tableClear(const TofArray<TofSample>& samples) const {
    for (const TofSample& sample : samples) {
        if (!sample.valid || sample.range_mm >= config_.clear_mm) {
            return false;
        }
    }
    return true;
}

TofSafetyStatus TofSafety::update(const TofArray<TofSample>& samples, float dt_s) {
    if (!config_.enabled) {
        state_ = TofSafetyState::Clear;
        braking_elapsed_s_ = 0.0f;
        clear_elapsed_s_ = 0.0f;
        return {TofSafetyState::Clear, false, false};
    }
    const bool edge = edgeTriggered(samples);
    if (edge) {
        state_ = TofSafetyState::Braking;
        braking_elapsed_s_ = 0.0f;
        clear_elapsed_s_ = 0.0f;
    } else if (state_ == TofSafetyState::Braking) {
        braking_elapsed_s_ += dt_s;
        if (braking_elapsed_s_ >= config_.min_braking_time_s) {
            state_ = TofSafetyState::Hold;
        }
    } else if (state_ == TofSafetyState::Hold) {
        if (tableClear(samples)) {
            clear_elapsed_s_ += dt_s;
            if (clear_elapsed_s_ >= config_.clear_hold_time_s) {
                state_ = TofSafetyState::Clear;
                clear_elapsed_s_ = 0.0f;
            }
        } else {
            clear_elapsed_s_ = 0.0f;
        }
    }

    return {
        state_,
        edge,
        state_ != TofSafetyState::Clear,
    };
}

}  // namespace aida::body
