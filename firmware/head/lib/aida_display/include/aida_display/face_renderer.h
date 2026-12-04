#pragma once

#include <LovyanGFX.hpp>

#include "aida/face_model.h"
#include "aida_embedded/board_waveshare.h"

namespace aida::embedded {

class FaceRenderer {
public:
    explicit FaceRenderer(lgfx::LGFX_Device* display);

    bool begin();
    void render(const face::FaceVisual& visual);

private:
    template <typename Canvas>
    void draw_face(Canvas& canvas, const face::FaceVisual& visual) {
        canvas.fillScreen(TFT_BLACK);

        const int eye_y = 102;
        const int eye_width = 44;
        const int eye_height = static_cast<int>(54.0F * visual.eye_openness) + 4;
        const int pupil_radius = static_cast<int>(8.0F * visual.pupil_scale) + 2;

        draw_eye(canvas, 82, eye_y, eye_width, eye_height, pupil_radius, visual.eye_curve);
        draw_eye(canvas, 158, eye_y, eye_width, eye_height, pupil_radius, visual.eye_curve);
        draw_mouth(canvas, visual);
    }

    template <typename Canvas>
    void draw_eye(Canvas& canvas,
                  int center_x,
                  int center_y,
                  int width,
                  int height,
                  int pupil_radius,
                  float curve) {
        if (curve > 0.45F) {
            canvas.fillArc(center_x, center_y + 10, width / 2 - 4, width / 2 + 2, 200, 340, TFT_CYAN);
            return;
        }

        canvas.fillEllipse(center_x, center_y, width / 2, height / 2, TFT_CYAN);
        canvas.fillCircle(center_x, center_y, pupil_radius, TFT_NAVY);
        if (curve < -0.25F) {
            const int direction = center_x < 120 ? 1 : -1;
            canvas.drawWideLine(center_x - 18, center_y - height / 2 - 8,
                                center_x + 18, center_y - height / 2 - 8 + direction * 6,
                                2.5F, TFT_WHITE);
        }
    }

    template <typename Canvas>
    void draw_mouth(Canvas& canvas, const face::FaceVisual& visual) {
        const int center_x = 120;
        const int center_y = 154;
        if (visual.mouth_open > 0.15F) {
            canvas.fillEllipse(center_x, center_y + 4, 18, static_cast<int>(18 * visual.mouth_open) + 3, TFT_CYAN);
            return;
        }
        if (visual.mouth_smile > 0.2F) {
            canvas.fillArc(center_x, center_y - 8, 19, 25, 25, 155, TFT_CYAN);
            return;
        }
        if (visual.mouth_smile < -0.2F) {
            canvas.fillArc(center_x, center_y + 18, 19, 25, 205, 335, TFT_CYAN);
            return;
        }
        canvas.drawWideLine(center_x - 14, center_y, center_x + 14, center_y, 2.2F, TFT_CYAN);
    }

    lgfx::LGFX_Device* display_;
    lgfx::LGFX_Sprite sprite_;
    bool sprite_ready_ = false;
    std::uint8_t last_brightness_ = 0;
};

}  // namespace aida::embedded
