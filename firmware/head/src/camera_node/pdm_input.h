#pragma once

#include <cstddef>
#include <cstdint>

namespace aida::camera_node {

bool install_pdm_input();
void uninstall_pdm_input();
bool read_pdm_input(std::uint8_t* buffer,
                    std::size_t capacity,
                    std::size_t* bytes_read,
                    std::uint32_t timeout_ms);

}  // namespace aida::camera_node
