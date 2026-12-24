// Compiles the Arduino-independent head link core and the shared head wire
// codec into the ESP32 body builds. The codec sources are the head firmware's
// own implementation (firmware/head/lib/aida_core), so both sides share one
// definition of protocol version 1.

#include "../../head/lib/aida_core/src/crc.cpp"
#include "../../head/lib/aida_core/src/protocol.cpp"
#include "../../head/lib/aida_core/src/camera_stream.cpp"
#include "../core/head_link_receiver.cpp"
