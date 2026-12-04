#pragma once

#include <Wire.h>

#include <cstdint>

#include "aida/protocol.h"

namespace aida::embedded {

class Qmi8658 {
public:
    bool begin(TwoWire& wire, int sda_pin, int scl_pin, std::uint8_t preferred_address = 0x6B);
    bool read(protocol::ImuTelemetryPayload* out);
    bool available() const;
    std::uint8_t address() const;

private:
    bool probe(std::uint8_t address);
    bool write_register(std::uint8_t reg, std::uint8_t value);
    bool read_registers(std::uint8_t reg, std::uint8_t* out, std::size_t length);

    TwoWire* wire_ = nullptr;
    std::uint8_t address_ = 0;
    bool available_ = false;
    std::uint8_t consecutive_failures_ = 0;
};

}  // namespace aida::embedded
