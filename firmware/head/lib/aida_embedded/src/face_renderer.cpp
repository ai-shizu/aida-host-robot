#include "aida_embedded/face_renderer.h"

namespace aida::embedded {

FaceRenderer::FaceRenderer(lgfx::LGFX_Device* display) : display_(display), sprite_(display) {}

bool FaceRenderer::begin() {
    if (display_ == nullptr) {
        return false;
    }
    if (!display_->init()) {
        return false;
    }
    display_->setColorDepth(16);
    display_->setSwapBytes(true);
    display_->setRotation(0);
    display_->fillScreen(TFT_BLACK);

    sprite_.setColorDepth(16);
    sprite_ready_ = sprite_.createSprite(boards::waveshare::kLcdWidth, boards::waveshare::kLcdHeight) != nullptr;
    return true;
}

void FaceRenderer::render(const face::FaceVisual& visual) {
    if (display_ == nullptr) {
        return;
    }
    if (visual.brightness != last_brightness_) {
        display_->setBrightness(visual.brightness);
        last_brightness_ = visual.brightness;
    }

    if (sprite_ready_) {
        draw_face(sprite_, visual);
        sprite_.pushSprite(0, 0);
        return;
    }

    display_->startWrite();
    draw_face(*display_, visual);
    display_->endWrite();
}

}  // namespace aida::embedded
