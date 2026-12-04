#pragma once

#include <LovyanGFX.hpp>

#include "aida_embedded/board_waveshare.h"

namespace aida::embedded {

class WaveshareRoundDisplay : public lgfx::LGFX_Device {
public:
    WaveshareRoundDisplay() {
        {
            auto cfg = bus_.config();
            cfg.spi_host = SPI2_HOST;
            cfg.spi_mode = 0;
            cfg.freq_write = 40000000;
            cfg.freq_read = 16000000;
            cfg.spi_3wire = false;
            cfg.use_lock = true;
            cfg.dma_channel = SPI_DMA_CH_AUTO;
            cfg.pin_sclk = boards::waveshare::kLcdClkPin;
            cfg.pin_mosi = boards::waveshare::kLcdMosiPin;
            cfg.pin_miso = boards::waveshare::kLcdMisoPin;
            cfg.pin_dc = boards::waveshare::kLcdDcPin;
            bus_.config(cfg);
            panel_.setBus(&bus_);
        }
        {
            auto cfg = panel_.config();
            cfg.pin_cs = boards::waveshare::kLcdCsPin;
            cfg.pin_rst = boards::waveshare::kLcdResetPin;
            cfg.pin_busy = -1;
            cfg.panel_width = boards::waveshare::kLcdWidth;
            cfg.panel_height = boards::waveshare::kLcdHeight;
            cfg.memory_width = boards::waveshare::kLcdWidth;
            cfg.memory_height = boards::waveshare::kLcdHeight;
            cfg.offset_x = 0;
            cfg.offset_y = 0;
            cfg.offset_rotation = 0;
            cfg.readable = false;
            cfg.invert = true;
            cfg.rgb_order = false;
            cfg.dlen_16bit = false;
            cfg.bus_shared = true;
            panel_.config(cfg);
        }
        {
            auto cfg = light_.config();
            cfg.pin_bl = boards::waveshare::kLcdBacklightPin;
            cfg.invert = false;
            cfg.freq = 44100;
            cfg.pwm_channel = 7;
            light_.config(cfg);
            panel_.setLight(&light_);
        }
        setPanel(&panel_);
    }

private:
    lgfx::Bus_SPI bus_;
    lgfx::Panel_GC9A01 panel_;
    lgfx::Light_PWM light_;
};

}  // namespace aida::embedded
