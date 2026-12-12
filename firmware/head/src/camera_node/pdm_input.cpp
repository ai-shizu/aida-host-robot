#include "pdm_input.h"

#include <driver/i2s.h>
#include <freertos/FreeRTOS.h>

#include "aida_embedded/board_xiao.h"

namespace aida::camera_node {
namespace {

constexpr i2s_port_t kPdmI2sPort = I2S_NUM_0;

}  // namespace

bool install_pdm_input() {
    i2s_config_t config{};
    config.mode = static_cast<i2s_mode_t>(I2S_MODE_MASTER | I2S_MODE_RX | I2S_MODE_PDM);
    config.sample_rate = 16000;
    config.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
    config.channel_format = I2S_CHANNEL_FMT_ONLY_LEFT;
    config.communication_format = I2S_COMM_FORMAT_STAND_I2S;
    config.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
    config.dma_buf_count = 4;
    config.dma_buf_len = 128;
    config.use_apll = false;
    config.tx_desc_auto_clear = false;
    config.fixed_mclk = 0;
    if (i2s_driver_install(kPdmI2sPort, &config, 0, nullptr) != ESP_OK) {
        return false;
    }

    i2s_pin_config_t pins{};
    pins.bck_io_num = I2S_PIN_NO_CHANGE;
    pins.ws_io_num = boards::xiao::kPdmMicClockPin;
    pins.data_out_num = I2S_PIN_NO_CHANGE;
    pins.data_in_num = boards::xiao::kPdmMicDataPin;
    if (i2s_set_pin(kPdmI2sPort, &pins) != ESP_OK) {
        i2s_driver_uninstall(kPdmI2sPort);
        return false;
    }
    return true;
}

void uninstall_pdm_input() {
    i2s_driver_uninstall(kPdmI2sPort);
}

bool read_pdm_input(std::uint8_t* buffer,
                    std::size_t capacity,
                    std::size_t* bytes_read,
                    std::uint32_t timeout_ms) {
    if (bytes_read == nullptr) {
        return false;
    }
    *bytes_read = 0;
    if (buffer == nullptr || capacity == 0) {
        return false;
    }
    const esp_err_t status = i2s_read(kPdmI2sPort, buffer, capacity, bytes_read, pdMS_TO_TICKS(timeout_ms));
    return status == ESP_OK || status == ESP_ERR_TIMEOUT;
}

}  // namespace aida::camera_node
