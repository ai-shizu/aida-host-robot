#pragma once

namespace aida::camera_node {

void audio_setup();
void audio_loop();
bool audio_serial_command(const char* command);
bool audio_capture_active();

}  // namespace aida::camera_node
