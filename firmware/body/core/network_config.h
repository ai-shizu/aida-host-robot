#pragma once

namespace aida::body::audio {

inline bool configTextPresent(const char* value) {
    return value != nullptr && value[0] != '\0';
}

inline bool isIpv4Literal(const char* value) {
    if (!configTextPresent(value)) {
        return false;
    }
    unsigned int groups = 0;
    unsigned int digits = 0;
    for (const char* cursor = value; *cursor != '\0'; ++cursor) {
        if (*cursor >= '0' && *cursor <= '9') {
            ++digits;
            if (digits > 3) {
                return false;
            }
            continue;
        }
        if (*cursor != '.' || digits == 0) {
            return false;
        }
        ++groups;
        digits = 0;
    }
    return groups == 3 && digits > 0;
}

inline bool audioNetworkConfigComplete(
    const char* wifi_ssid,
    const char* server_host,
    const char* body_session_id,
    const char* api_token,
    const char* server_ca_cert,
    const char* trusted_time_server
) {
    return configTextPresent(wifi_ssid) &&
        configTextPresent(server_host) &&
        !isIpv4Literal(server_host) &&
        configTextPresent(body_session_id) &&
        configTextPresent(api_token) &&
        configTextPresent(server_ca_cert) &&
        configTextPresent(trusted_time_server);
}

}  // namespace aida::body::audio
