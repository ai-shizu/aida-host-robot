#pragma once

// Shared one-shot Wi-Fi station starter for optional body network adapters.
// TTS receive, camera forwarding, and the control bridge can coexist in one
// firmware image; without this guard each adapter would restart Wi-Fi.begin()
// during setup. Credentials still come only from build flags.

#if defined(ARDUINO)
#include <WiFi.h>

inline bool beginAidaWifiStation(const char* ssid, const char* password) {
    static bool attempted = false;
    if (attempted) {
        return true;
    }
    attempted = true;
    WiFi.persistent(false);
    if (WiFi.getMode() != WIFI_STA && WiFi.getMode() != WIFI_AP_STA) {
        WiFi.mode(WIFI_STA);
    }
    WiFi.begin(ssid, password);
    return true;
}
#endif
