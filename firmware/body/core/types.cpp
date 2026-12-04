#include "types.h"

#include <cmath>

namespace aida::body {

float norm(Vec2 value) {
    return std::sqrt(squaredNorm(value));
}

Vec2 clamped(Vec2 value, float min_component, float max_component) {
    return {
        clamp(value.x, min_component, max_component),
        clamp(value.y, min_component, max_component),
    };
}

float clamp(float value, float minimum, float maximum) {
    if (value < minimum) {
        return minimum;
    }
    if (value > maximum) {
        return maximum;
    }
    return value;
}

float approach(float current, float target, float max_delta) {
    const float delta = target - current;
    if (delta > max_delta) {
        return current + max_delta;
    }
    if (delta < -max_delta) {
        return current - max_delta;
    }
    return target;
}

}  // namespace aida::body
