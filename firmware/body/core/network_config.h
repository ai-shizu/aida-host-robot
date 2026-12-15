#pragma once

namespace aida::body::audio {

inline bool configTextPresent(const char* value) {
    return value != nullptr && value[0] != '\0';
}

inline bool audioNetworkConfigComplete(
    const char* wifi_ssid,
    const char* server_host,
    const char* body_session_id,
    const char* api_token,
    const char* server_ca_cert
) {
    return configTextPresent(wifi_ssid) &&
        configTextPresent(server_host) &&
        configTextPresent(body_session_id) &&
        configTextPresent(api_token) &&
        configTextPresent(server_ca_cert);
}

}  // namespace aida::body::audio
