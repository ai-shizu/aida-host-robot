#pragma once

#include <cstdint>

#include "types.h"

namespace aida::body {

class BoardHal {
  public:
    virtual ~BoardHal() = default;

    virtual bool begin() = 0;
    virtual std::uint32_t micros() = 0;
    virtual bool readEncoderCounts(WheelArray<std::int64_t>& counts) = 0;
    virtual bool readImu(ImuSample& sample) = 0;
    virtual bool readTof(TofArray<TofSample>& samples) = 0;
    virtual void writeMotorDuty(const WheelArray<float>& duty) = 0;
    virtual void writeMotorBrake() = 0;
};

}  // namespace aida::body
