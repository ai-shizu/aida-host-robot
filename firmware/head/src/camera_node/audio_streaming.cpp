#include "audio_streaming.h"

#include <Arduino.h>
#include <HTTPClient.h>
#include <WiFi.h>
#include <esp_wifi.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>

#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstring>

#include "aida/audio_chunker.h"
#include "aida_embedded/espnow_link.h"
#include "aida_audio_config.h"
#include "pdm_input.h"

namespace aida::camera_node {
namespace {

constexpr std::size_t kAudioQueueLength = 4;
constexpr std::size_t kAudioNetworkTaskStackBytes = 8192;
constexpr std::uint32_t kWifiRetryIntervalMs = 5000;
constexpr std::uint32_t kStoppedQueueDrainTimeoutMs = 5000;
constexpr std::uint16_t kHttpTimeoutMs = 1200;
constexpr std::size_t kI2sReadCapacityBytes = 256;
constexpr std::size_t kStreamIdCapacity = 65;
constexpr char kHttpScheme[] = "http://";

enum class AudioStreamPhase : std::uint8_t {
    kStopped = 0,
    kActive,
};

struct AudioRuntime {
    std::atomic<AudioStreamPhase> phase{AudioStreamPhase::kStopped};
    aida::audio::PcmChunker chunker;
    QueueHandle_t queue = nullptr;
    TaskHandle_t network_task = nullptr;
    char stream_id[kStreamIdCapacity] = {};
    bool wifi_start_attempted = false;
    bool wifi_release_pending = false;
    std::uint32_t last_wifi_attempt_ms = 0;
    std::uint32_t stopped_queue_deadline_ms = 0;
};

struct QueuedAudioChunk {
    char stream_id[kStreamIdCapacity] = {};
    aida::audio::AudioChunk chunk;
};

AudioRuntime runtime;
QueuedAudioChunk output_chunk;
QueuedAudioChunk network_chunk;
std::uint32_t boot_timestamp_ms = 0;
std::uint32_t stream_start_count = 0;
std::atomic<std::uint32_t> sent_chunks{0};
std::atomic<std::uint32_t> post_errors{0};
std::atomic<std::uint32_t> post_error_bytes{0};
std::atomic<std::uint32_t> read_errors{0};

bool audio_config_complete() {
    return std::strlen(AIDA_AUDIO_WIFI_SSID) != 0 && std::strlen(AIDA_AUDIO_SERVER_BASE_URL) != 0 &&
           std::strlen(AIDA_AUDIO_SESSION_ID) != 0 && std::strlen(AIDA_AUDIO_OPERATOR_TOKEN) != 0;
}

bool audio_server_url_supported() {
    for (std::size_t index = 0; kHttpScheme[index] != '\0'; ++index) {
        char value = AIDA_AUDIO_SERVER_BASE_URL[index];
        if (value >= 'A' && value <= 'Z') {
            value = static_cast<char>(value - 'A' + 'a');
        }
        if (value != kHttpScheme[index]) {
            return false;
        }
    }
    return true;
}

void print_missing_audio_config() {
    Serial.print(F("error audio config missing"));
    if (std::strlen(AIDA_AUDIO_WIFI_SSID) == 0) {
        Serial.print(F(" AIDA_AUDIO_WIFI_SSID"));
    }
    if (std::strlen(AIDA_AUDIO_SERVER_BASE_URL) == 0) {
        Serial.print(F(" AIDA_AUDIO_SERVER_BASE_URL"));
    }
    if (std::strlen(AIDA_AUDIO_SESSION_ID) == 0) {
        Serial.print(F(" AIDA_AUDIO_SESSION_ID"));
    }
    if (std::strlen(AIDA_AUDIO_OPERATOR_TOKEN) == 0) {
        Serial.print(F(" AIDA_AUDIO_OPERATOR_TOKEN"));
    }
    Serial.println();
}

String audio_upload_url() {
    String base(AIDA_AUDIO_SERVER_BASE_URL);
    for (std::size_t index = 0; kHttpScheme[index] != '\0' && index < base.length(); ++index) {
        base.setCharAt(index, kHttpScheme[index]);
    }
    while (base.endsWith("/")) {
        base.remove(base.length() - 1);
    }
    return base + F("/v1/sessions/") + AIDA_AUDIO_SESSION_ID + F("/audio/chunks");
}

void decimal_text(std::uint32_t value, char* out, std::size_t capacity) {
    std::snprintf(out, capacity, "%lu", static_cast<unsigned long>(value));
}

void add_decimal_header(HTTPClient& http, const char* name, std::uint32_t value) {
    char text[16];
    decimal_text(value, text, sizeof(text));
    http.addHeader(name, text);
}

bool post_audio_chunk(const QueuedAudioChunk& item) {
    const aida::audio::AudioChunk& chunk = item.chunk;
    HTTPClient http;
    http.setTimeout(kHttpTimeoutMs);
    if (!http.begin(audio_upload_url())) {
        return false;
    }

    http.addHeader(F("Authorization"), String(F("Bearer ")) + AIDA_AUDIO_OPERATOR_TOKEN);
    http.addHeader(F("Content-Type"), F("application/octet-stream"));
    http.addHeader(F("X-AIDA-Audio-Stream"), item.stream_id);
    add_decimal_header(http, "X-AIDA-Audio-Sequence", chunk.sequence);
    add_decimal_header(http, "X-AIDA-Audio-Timestamp-Ms", chunk.first_sample_timestamp_ms);
    http.addHeader(F("X-AIDA-Audio-Format"), F("pcm_s16le"));
    add_decimal_header(http, "X-AIDA-Audio-Rate", aida::audio::kSampleRateHz);
    add_decimal_header(http, "X-AIDA-Audio-Channels", aida::audio::kChannelCount);
    if (chunk.final) {
        http.addHeader(F("X-AIDA-Audio-Final"), F("1"));
    }

    const int status = http.POST(const_cast<std::uint8_t*>(chunk.data.data()), chunk.length_bytes);
    http.end();
    return status >= 200 && status < 300;
}

void maintain_wifi() {
    if (WiFi.status() == WL_CONNECTED) {
        return;
    }
    const std::uint32_t now_ms = millis();
    if (runtime.wifi_start_attempted &&
        static_cast<std::uint32_t>(now_ms - runtime.last_wifi_attempt_ms) < kWifiRetryIntervalMs) {
        return;
    }
    WiFi.begin(AIDA_AUDIO_WIFI_SSID,
               std::strlen(AIDA_AUDIO_WIFI_PASSWORD) == 0 ? nullptr : AIDA_AUDIO_WIFI_PASSWORD);
    runtime.wifi_start_attempted = true;
    runtime.last_wifi_attempt_ms = now_ms;
}

bool queued_audio_waiting() {
    return runtime.queue != nullptr && uxQueueMessagesWaiting(runtime.queue) != 0;
}

bool audio_network_needed() {
    return runtime.phase.load() == AudioStreamPhase::kActive || queued_audio_waiting();
}

void release_audio_wifi() {
    if (!runtime.wifi_release_pending && (runtime.wifi_start_attempted || WiFi.status() == WL_CONNECTED)) {
        WiFi.disconnect();
        runtime.wifi_start_attempted = false;
        runtime.wifi_release_pending = true;
    }
    if (runtime.wifi_release_pending && WiFi.status() != WL_CONNECTED) {
        esp_wifi_set_channel(AIDA_ESP_NOW_CHANNEL, WIFI_SECOND_CHAN_NONE);
        runtime.wifi_release_pending = false;
    }
}

void audio_network_task(void* unused) {
    (void)unused;
    for (;;) {
        if (!audio_network_needed()) {
            release_audio_wifi();
            vTaskDelay(pdMS_TO_TICKS(50));
            continue;
        }
        runtime.wifi_release_pending = false;

        maintain_wifi();
        if (WiFi.status() != WL_CONNECTED) {
            vTaskDelay(pdMS_TO_TICKS(50));
            continue;
        }

        if (xQueueReceive(runtime.queue, &network_chunk, pdMS_TO_TICKS(250)) != pdTRUE) {
            continue;
        }
        if (post_audio_chunk(network_chunk)) {
            sent_chunks.fetch_add(1);
        } else {
            post_errors.fetch_add(1);
            post_error_bytes.fetch_add(static_cast<std::uint32_t>(network_chunk.chunk.length_bytes));
        }
    }
}

bool ensure_network_resources() {
    if (runtime.queue == nullptr) {
        runtime.queue = xQueueCreate(kAudioQueueLength, sizeof(QueuedAudioChunk));
        if (runtime.queue == nullptr) {
            return false;
        }
    }
    if (runtime.network_task == nullptr) {
        const BaseType_t created = xTaskCreatePinnedToCore(audio_network_task,
                                                           "aida_audio_net",
                                                           kAudioNetworkTaskStackBytes,
                                                           nullptr,
                                                           1,
                                                           &runtime.network_task,
                                                           0);
        if (created != pdPASS) {
            runtime.network_task = nullptr;
            return false;
        }
    }
    return true;
}

void make_stream_id(char* out, std::size_t capacity) {
    const std::uint64_t mac = ESP.getEfuseMac();
    const unsigned int mac_high = static_cast<unsigned int>((mac >> 32) & 0xFFFFu);
    const unsigned long mac_low = static_cast<unsigned long>(mac & 0xFFFFFFFFu);
    std::snprintf(out,
                  capacity,
                  "xiao-%04x%08lx-%08lx-%08lx",
                  mac_high,
                  mac_low,
                  static_cast<unsigned long>(boot_timestamp_ms),
                  static_cast<unsigned long>(stream_start_count));
    if (capacity != 0) {
        out[capacity - 1] = '\0';
    }
}

void enqueue_output_chunk() {
    std::strncpy(output_chunk.stream_id, runtime.stream_id, sizeof(output_chunk.stream_id) - 1);
    output_chunk.stream_id[sizeof(output_chunk.stream_id) - 1] = '\0';
    if (runtime.queue == nullptr || xQueueSend(runtime.queue, &output_chunk, 0) != pdTRUE) {
        runtime.chunker.note_output_drop(output_chunk.chunk.length_bytes);
    }
}

void drop_expired_stopped_queue() {
    if (runtime.phase.load() == AudioStreamPhase::kActive || runtime.queue == nullptr ||
        runtime.stopped_queue_deadline_ms == 0) {
        return;
    }
    if (static_cast<std::int32_t>(millis() - runtime.stopped_queue_deadline_ms) < 0) {
        return;
    }

    QueuedAudioChunk& expired_chunk = output_chunk;
    while (xQueueReceive(runtime.queue, &expired_chunk, 0) == pdTRUE) {
        runtime.chunker.note_output_drop(expired_chunk.chunk.length_bytes);
    }
    runtime.stopped_queue_deadline_ms = 0;
}

bool start_audio_stream() {
    if (runtime.phase.load() == AudioStreamPhase::kActive) {
        Serial.println(F("audio_already_active"));
        return true;
    }
    if (!audio_config_complete()) {
        print_missing_audio_config();
        return false;
    }
    if (!audio_server_url_supported()) {
        Serial.println(F("error audio server url must use http:// in this build"));
        return false;
    }
    if (!ensure_network_resources()) {
        Serial.println(F("error audio network resources unavailable"));
        return false;
    }
    if (!install_pdm_input()) {
        Serial.println(F("error pdm microphone unavailable"));
        return false;
    }

    runtime.chunker.reset();
    runtime.stopped_queue_deadline_ms = 0;
    ++stream_start_count;
    make_stream_id(runtime.stream_id, sizeof(runtime.stream_id));
    sent_chunks.store(0);
    post_errors.store(0);
    post_error_bytes.store(0);
    read_errors.store(0);
    runtime.phase.store(AudioStreamPhase::kActive);
    Serial.print(F("audio_started stream="));
    Serial.println(runtime.stream_id);
    return true;
}

void stop_audio_stream() {
    if (runtime.phase.load() != AudioStreamPhase::kActive) {
        Serial.println(F("audio_not_running"));
        return;
    }

    if (runtime.chunker.finish(&output_chunk.chunk)) {
        enqueue_output_chunk();
    }
    uninstall_pdm_input();
    runtime.phase.store(AudioStreamPhase::kStopped);
    runtime.stopped_queue_deadline_ms = millis() + kStoppedQueueDrainTimeoutMs;
    Serial.println(F("audio_stopped"));
}

void print_audio_status() {
    const aida::audio::AudioChunkingStats stats = runtime.chunker.stats();
    Serial.print(F("audio_status state="));
    Serial.print(runtime.phase.load() == AudioStreamPhase::kActive ? F("active") : F("stopped"));
    Serial.print(F(" stream="));
    if (runtime.stream_id[0] == '\0') {
        Serial.print(F("-"));
    } else {
        Serial.print(runtime.stream_id);
    }
    Serial.print(F(" wifi="));
    Serial.print(WiFi.status() == WL_CONNECTED ? F("connected") : F("disconnected"));
    Serial.print(F(" config="));
    Serial.print(audio_config_complete() ? F("complete") : F("incomplete"));
    Serial.print(F(" next_sequence="));
    Serial.print(runtime.chunker.next_sequence());
    Serial.print(F(" pending_bytes="));
    Serial.print(runtime.chunker.pending_bytes());
    Serial.print(F(" captured_bytes="));
    Serial.print(static_cast<unsigned long>(stats.input_bytes));
    Serial.print(F(" chunks_produced="));
    Serial.print(stats.chunks_produced);
    Serial.print(F(" sent_chunks="));
    Serial.print(sent_chunks.load());
    Serial.print(F(" invalid_input_bytes="));
    Serial.print(static_cast<unsigned long>(stats.invalid_input_bytes));
    Serial.print(F(" queue_dropped_chunks="));
    Serial.print(stats.chunks_dropped);
    Serial.print(F(" dropped_bytes="));
    Serial.print(static_cast<unsigned long>(stats.dropped_bytes));
    Serial.print(F(" post_errors="));
    Serial.print(post_errors.load());
    Serial.print(F(" post_error_bytes="));
    Serial.print(post_error_bytes.load());
    Serial.print(F(" read_errors="));
    Serial.println(read_errors.load());
}

}  // namespace

void audio_setup() {
    boot_timestamp_ms = millis();
#if AIDA_AUDIO_AUTOSTART
    start_audio_stream();
#endif
}

void audio_loop() {
    if (runtime.phase.load() != AudioStreamPhase::kActive) {
        drop_expired_stopped_queue();
        return;
    }

    std::uint8_t pcm[kI2sReadCapacityBytes];
    std::size_t bytes_read = 0;
    if (!read_pdm_input(pcm, sizeof(pcm), &bytes_read, 0)) {
        read_errors.fetch_add(1);
        return;
    }
    if (bytes_read == 0) {
        return;
    }

    const std::uint32_t end_ms = millis();
    const std::uint32_t duration_ms = static_cast<std::uint32_t>(
        ((bytes_read / aida::audio::kBytesPerSample) * 1000) / aida::audio::kSampleRateHz);
    const std::uint32_t first_sample_timestamp_ms = end_ms - duration_ms;
    const aida::audio::AudioAppendResult result =
        runtime.chunker.append(pcm, bytes_read, first_sample_timestamp_ms, &output_chunk.chunk);
    if (result.chunk_ready) {
        enqueue_output_chunk();
    }
}

bool audio_serial_command(const char* command) {
    if (command == nullptr) {
        return false;
    }
    if (std::strcmp(command, "audiostart") == 0) {
        start_audio_stream();
        return true;
    }
    if (std::strcmp(command, "audiostop") == 0) {
        stop_audio_stream();
        return true;
    }
    if (std::strcmp(command, "audiostatus") == 0) {
        print_audio_status();
        return true;
    }
    return false;
}

bool audio_capture_active() {
    return runtime.phase.load() == AudioStreamPhase::kActive;
}

}  // namespace aida::camera_node
