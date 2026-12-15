#include "body_audio_network.h"

#include <Arduino.h>
#include <WiFi.h>
#include <esp_sntp.h>
#include <mbedtls/x509_crt.h>

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cstring>
#include <ctime>

#include "../core/network_backoff.h"
#include "../core/network_config.h"
#include "../core/tls_validity.h"

#if __has_include("local_config.h")
#include "local_config.h"
#endif

#ifndef AIDA_WIFI_SSID
#define AIDA_WIFI_SSID ""
#endif
#ifndef AIDA_WIFI_PASSWORD
#define AIDA_WIFI_PASSWORD ""
#endif
#ifndef AIDA_SERVER_HOST
#define AIDA_SERVER_HOST ""
#endif
#ifndef AIDA_SERVER_PORT
#define AIDA_SERVER_PORT 8000
#endif
#ifndef AIDA_BODY_SESSION_ID
#define AIDA_BODY_SESSION_ID ""
#endif
#ifndef AIDA_API_TOKEN
#define AIDA_API_TOKEN ""
#endif
#ifndef AIDA_SERVER_CA_CERT
#define AIDA_SERVER_CA_CERT ""
#endif
#ifndef AIDA_TRUSTED_NTP_SERVER
#define AIDA_TRUSTED_NTP_SERVER ""
#endif

namespace aida::body {
namespace {

constexpr std::size_t kInboundQueueDepth = 4;
constexpr std::size_t kOutboundQueueDepth = 8;
constexpr std::uint32_t kNetworkTaskStackBytes = 8192;
constexpr std::uint32_t kNetworkTaskDelayMs = 1;
constexpr std::uint32_t kNetworkTaskPriority = 1;
constexpr std::uint32_t kNetworkTaskCore = 0;
constexpr std::uint32_t kWifiWaitDelayMs = 20;
constexpr std::uint32_t kWebSocketPingIntervalMs = 15000;
constexpr std::uint32_t kWebSocketPongTimeoutMs = 3000;
constexpr std::uint8_t kWebSocketPongTimeoutCount = 2;
constexpr std::uint32_t kTrustedTimeRetryMs = 10000;
constexpr std::int64_t kMinimumSynchronizedEpoch2024 = 1704067200;

std::atomic<bool> trusted_time_synced{false};

void noteTrustedTimeSync(timeval*) {
    trusted_time_synced.store(true);
}

bool trustedTimeSynchronized() {
    return trusted_time_synced.load() &&
        static_cast<std::int64_t>(std::time(nullptr)) >= kMinimumSynchronizedEpoch2024;
}

void configureTrustedTime() {
    static bool callback_registered = false;
    static bool time_service_started = false;
    trusted_time_synced.store(false);
    if (!callback_registered) {
        sntp_set_time_sync_notification_cb(noteTrustedTimeSync);
        callback_registered = true;
    }
    if (time_service_started) {
        esp_sntp_stop();
    }
    esp_sntp_setoperatingmode(ESP_SNTP_OPMODE_POLL);
    esp_sntp_setservername(0, AIDA_TRUSTED_NTP_SERVER);
    esp_sntp_init();
    time_service_started = true;
}

}  // namespace

void TimeValidatingWebSocketsClient::loop() {
    if (_port == 0) {
        return;
    }
    WEBSOCKETS_YIELD();
    if (!clientIsConnected(&_client)) {
        if ((millis() - _lastConnectionFail) < _reconnectInterval) {
            return;
        }
        if (!_client.isSSL) {
            WebSocketsClient::loop();
            return;
        }

        if (_client.ssl != nullptr) {
            delete _client.ssl;
            _client.ssl = nullptr;
            _client.tcp = nullptr;
        }
        _client.ssl = new WEBSOCKETS_NETWORK_SSL_CLASS();
        _client.tcp = _client.ssl;
        if (_client.tcp == nullptr) {
            return;
        }
        if (_CA_cert != nullptr) {
            if (_client_cert != nullptr && _client_key != nullptr) {
                _client.ssl->setCertificate(_client_cert);
                _client.ssl->setPrivateKey(_client_key);
            }
            _client.ssl->setCACert(_CA_cert);
        } else if (_CA_bundle != nullptr) {
            _client.ssl->setCACertBundle(_CA_bundle);
        } else if (!SSL_FINGERPRINT_IS_SET) {
            _client.ssl->setInsecure();
        }

        WEBSOCKETS_YIELD();
        if (_client.tcp->connect(_host.c_str(), _port, WEBSOCKETS_TCP_TIMEOUT)) {
            if (peerCertificateTimeValid()) {
                connectedCb();
                _lastConnectionFail = 0;
            } else {
                _client.tcp->stop();
                connectFailedCb();
                _lastConnectionFail = millis();
            }
        } else {
            connectFailedCb();
            _lastConnectionFail = millis();
        }
        return;
    }

    handleClientData();
    WEBSOCKETS_YIELD();
    if (_client.status == WSC_CONNECTED) {
        handleHBPing();
        handleHBTimeout(&_client);
    }
}

bool TimeValidatingWebSocketsClient::peerCertificateTimeValid() const {
    if (_client.ssl == nullptr) {
        return false;
    }
    const mbedtls_x509_crt* peer = _client.ssl->getPeerCertificate();
    if (peer == nullptr || peer->raw.p == nullptr) {
        return false;
    }
    const std::time_t now = std::time(nullptr);
    if (now <= 0) {
        return false;
    }
    for (const mbedtls_x509_crt* certificate = peer; certificate != nullptr; certificate = certificate->next) {
        if (certificate->raw.p == nullptr ||
            audio::validateCertificateTime(
                certificate->raw.p,
                certificate->raw.len,
                static_cast<std::int64_t>(now)
            ) != audio::CertificateTimeStatus::kValid) {
            return false;
        }
    }
    return true;
}

bool BodyAudioNetwork::begin(ProductionPeripherals* peripherals) {
    peripherals_ = peripherals;
    enabled_ = false;
    const bool config_complete = audio::audioNetworkConfigComplete(
        AIDA_WIFI_SSID,
        AIDA_SERVER_HOST,
        AIDA_BODY_SESSION_ID,
        AIDA_API_TOKEN,
        AIDA_SERVER_CA_CERT,
        AIDA_TRUSTED_NTP_SERVER
    );
    if (peripherals_ == nullptr || !peripherals_->enabled() || !config_complete) {
        return false;
    }
    const int path_length = std::snprintf(path_, sizeof(path_), "/v1/body/%s", AIDA_BODY_SESSION_ID);
    if (path_length <= 0 || static_cast<std::size_t>(path_length) >= sizeof(path_)) {
        return false;
    }

    inbound_queue_ = xQueueCreate(kInboundQueueDepth, sizeof(InboundEvent));
    outbound_queue_ = xQueueCreate(kOutboundQueueDepth, sizeof(OutboundEvent));
    if (inbound_queue_ == nullptr || outbound_queue_ == nullptr) {
        if (inbound_queue_ != nullptr) {
            vQueueDelete(inbound_queue_);
            inbound_queue_ = nullptr;
        }
        if (outbound_queue_ != nullptr) {
            vQueueDelete(outbound_queue_);
            outbound_queue_ = nullptr;
        }
        return false;
    }
    receiver_.emplace(*peripherals_);
    web_socket_.onEvent([this](WStype_t type, std::uint8_t* payload, std::size_t length) {
        handleWebSocketEvent(type, payload, length);
    });
    configureWebSocket();
    const BaseType_t created = xTaskCreatePinnedToCore(
        taskEntry,
        "aida_audio_net",
        kNetworkTaskStackBytes,
        this,
        kNetworkTaskPriority,
        nullptr,
        kNetworkTaskCore
    );
    enabled_ = created == pdPASS;
    if (!enabled_) {
        receiver_.reset();
        vQueueDelete(inbound_queue_);
        vQueueDelete(outbound_queue_);
        inbound_queue_ = nullptr;
        outbound_queue_ = nullptr;
    }
    return enabled_;
}

void BodyAudioNetwork::service() {
    if (!enabled_ || peripherals_ == nullptr) {
        return;
    }

    InboundEvent event{};
    if (xQueueReceive(inbound_queue_, &event, 0) == pdTRUE) {
        handleInboundEvent(event);
    }

    audio::AudioPlaybackCompletion completion;
    if (peripherals_->takeSpeechCompletion(completion)) {
        audio::AudioStatusMessage status{};
        status.type = audio::AudioStatusType::kCompleted;
        status.audio_id = completion.audio_id;
        status.frames_played = completion.frames_played;
        status.underrun_count = completion.underrun_count;
        enqueueStatus(status);
    }
}

void BodyAudioNetwork::taskEntry(void* parameter) {
    static_cast<BodyAudioNetwork*>(parameter)->taskMain();
}

void BodyAudioNetwork::taskMain() {
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(false);

    std::uint32_t wifi_failed_attempts = 0;
    std::uint32_t last_wifi_attempt_ms = 0;
    std::uint32_t last_time_sync_attempt_ms = 0;
    bool wifi_attempted = false;
    bool time_sync_attempted = false;
    for (;;) {
        if (WiFi.status() != WL_CONNECTED) {
            connected_.store(false);
            web_socket_.disconnect();
            websocket_schedule_.reset();
            const std::uint32_t now_ms = millis();
            if (!wifi_attempted || now_ms - last_wifi_attempt_ms >= audio::wifiReconnectDelayMs(wifi_failed_attempts)) {
                if (wifi_attempted) {
                    ++wifi_failed_attempts;
                }
                WiFi.disconnect();
                WiFi.begin(AIDA_WIFI_SSID, AIDA_WIFI_PASSWORD);
                last_wifi_attempt_ms = now_ms;
                wifi_attempted = true;
            }
            vTaskDelay(pdMS_TO_TICKS(kWifiWaitDelayMs));
            continue;
        }
        wifi_failed_attempts = 0;

        if (!trustedTimeSynchronized()) {
            connected_.store(false);
            web_socket_.disconnect();
            websocket_schedule_.reset();
            const std::uint32_t now_ms = millis();
            if (!time_sync_attempted || now_ms - last_time_sync_attempt_ms >= kTrustedTimeRetryMs) {
                configureTrustedTime();
                last_time_sync_attempt_ms = now_ms;
                time_sync_attempted = true;
            }
            vTaskDelay(pdMS_TO_TICKS(kWifiWaitDelayMs));
            continue;
        }

        if (web_socket_.isConnected()) {
            web_socket_.loop();
        } else {
            const std::uint32_t now_ms = millis();
            web_socket_.setReconnectInterval(websocket_schedule_.intervalMs());
            if (websocket_schedule_.beginAttemptIfDue(now_ms)) {
                web_socket_.loop();
            }
        }

        drainOutbound();
        vTaskDelay(pdMS_TO_TICKS(kNetworkTaskDelayMs));
    }
}

void BodyAudioNetwork::configureWebSocket() {
    web_socket_.beginSslWithCA(AIDA_SERVER_HOST, AIDA_SERVER_PORT, path_, AIDA_SERVER_CA_CERT, "");
    String authorization = "Bearer ";
    authorization += AIDA_API_TOKEN;
    web_socket_.setAuthorization(authorization.c_str());
    web_socket_.setReconnectInterval(audio::kWebSocketBaseReconnectMs);
    web_socket_.enableHeartbeat(kWebSocketPingIntervalMs, kWebSocketPongTimeoutMs, kWebSocketPongTimeoutCount);
}

void BodyAudioNetwork::handleWebSocketEvent(WStype_t type, std::uint8_t* payload, std::size_t length) {
    switch (type) {
        case WStype_CONNECTED:
            connected_.store(true);
            websocket_schedule_.noteConnected();
            break;
        case WStype_DISCONNECTED: {
            connected_.store(false);
            websocket_schedule_.noteDisconnected(millis());
            InboundEvent event{};
            event.type = InboundType::kDisconnected;
            enqueueInbound(event);
            break;
        }
        case WStype_TEXT:
            if (payload == nullptr || length == 0 || length > audio::kMaxAudioControlMessageBytes) {
                break;
            }
            {
                InboundEvent event{};
                event.type = InboundType::kText;
                event.text.length = static_cast<std::uint16_t>(length);
                std::memcpy(event.text.bytes, payload, length);
                enqueueInbound(event);
            }
            break;
        case WStype_BIN: {
            InboundEvent event{};
            event.type = InboundType::kBinary;
            event.binary.length = static_cast<std::uint16_t>(std::min(length, sizeof(event.binary.bytes)));
            if (payload != nullptr && event.binary.length != 0) {
                std::memcpy(event.binary.bytes, payload, event.binary.length);
            }
            if (length > sizeof(event.binary.bytes)) {
                event.binary.length = 0;
            }
            enqueueInbound(event);
            break;
        }
        case WStype_FRAGMENT_TEXT_START:
        case WStype_FRAGMENT_BIN_START:
        case WStype_FRAGMENT:
        case WStype_FRAGMENT_FIN:
            break;
        default:
            break;
    }
}

void BodyAudioNetwork::handleInboundEvent(const InboundEvent& event) {
    if (!receiver_.has_value()) {
        return;
    }
    audio::AudioStatusMessage status{};
    bool has_status = false;
    switch (event.type) {
        case InboundType::kText:
            handleControlMessage(event.text.bytes, event.text.length);
            break;
        case InboundType::kBinary:
            has_status = receiver_->handleBinary(event.binary.bytes, event.binary.length, &status);
            break;
        case InboundType::kDisconnected:
            receiver_->handleDisconnect();
            break;
    }
    if (has_status) {
        enqueueStatus(status);
    }
}

void BodyAudioNetwork::handleControlMessage(const char* text, std::size_t length) {
    audio::AudioControlMessage message;
    audio::AudioControlError parse_error = audio::AudioControlError::kNone;
    if (!audio::parseAudioControlMessage(text, length, message, &parse_error)) {
        audio::AudioStreamId error_audio_id;
        if (message.type == audio::AudioControlType::kStart) {
            error_audio_id = message.start.audio_id;
        } else if (message.type == audio::AudioControlType::kEnd) {
            error_audio_id = message.end.audio_id;
        }
        enqueueError(error_audio_id, audio::audioControlErrorDetail(parse_error));
        return;
    }

    audio::AudioStatusMessage status{};
    bool has_status = false;
    if (message.type == audio::AudioControlType::kStart) {
        has_status = receiver_->handleStart(message.start, &status);
    } else if (message.type == audio::AudioControlType::kEnd) {
        has_status = receiver_->handleEnd(message.end, &status);
    }
    if (has_status) {
        enqueueStatus(status);
    }
}

void BodyAudioNetwork::enqueueInbound(const InboundEvent& event) {
    xQueueSend(inbound_queue_, &event, portMAX_DELAY);
}

void BodyAudioNetwork::enqueueStatus(const audio::AudioStatusMessage& status) {
    OutboundEvent event{};
    event.type = status.type;
    event.audio_id = status.audio_id;
    event.frames_played = status.frames_played;
    event.underrun_count = status.underrun_count;
    std::snprintf(event.detail, sizeof(event.detail), "%s", status.detail != nullptr ? status.detail : "");
    xQueueSend(outbound_queue_, &event, 0);
}

void BodyAudioNetwork::enqueueError(const audio::AudioStreamId& audio_id, const char* detail) {
    if (audio_id.length == 0) {
        return;
    }
    audio::AudioStatusMessage status{};
    status.type = audio::AudioStatusType::kError;
    status.audio_id = audio_id;
    status.detail = detail;
    enqueueStatus(status);
}

void BodyAudioNetwork::drainOutbound() {
    if (!web_socket_.isConnected()) {
        return;
    }
    OutboundEvent event{};
    while (xQueueReceive(outbound_queue_, &event, 0) == pdTRUE) {
        sendOutbound(event);
    }
}

void BodyAudioNetwork::sendOutbound(const OutboundEvent& event) {
    audio::AudioStatusMessage status{};
    status.type = event.type;
    status.audio_id = event.audio_id;
    status.frames_played = event.frames_played;
    status.underrun_count = event.underrun_count;
    status.detail = event.detail;

    char json[audio::kMaxAudioStatusMessageBytes];
    const std::size_t length = audio::formatAudioStatusMessage(status, json, sizeof(json));
    if (length != 0) {
        web_socket_.sendTXT(json, length);
    }
}

}  // namespace aida::body
