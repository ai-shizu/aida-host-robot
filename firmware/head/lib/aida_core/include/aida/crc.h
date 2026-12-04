#pragma once

#include <cstddef>
#include <cstdint>

namespace aida {

std::uint16_t crc16_ccitt(const std::uint8_t* data, std::size_t length, std::uint16_t seed = 0xFFFF);
std::uint32_t crc32_ieee(const std::uint8_t* data, std::size_t length, std::uint32_t seed = 0xFFFFFFFFu);

}  // namespace aida
