#include <cctype>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

#include "tls_validity.h"
#include "tls_validity_fixtures.h"

namespace {

using namespace aida::body::audio;

void expect(bool condition, const std::string& message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

void run(const std::string& name, void (*test)()) {
    test();
    std::cout << "PASS " << name << '\n';
}

int base64Value(char character) {
    if (character >= 'A' && character <= 'Z') {
        return character - 'A';
    }
    if (character >= 'a' && character <= 'z') {
        return character - 'a' + 26;
    }
    if (character >= '0' && character <= '9') {
        return character - '0' + 52;
    }
    if (character == '+') {
        return 62;
    }
    if (character == '/') {
        return 63;
    }
    return -1;
}

std::vector<std::uint8_t> pemCertificateToDer(const char* pem) {
    const std::string text(pem);
    const std::string begin = "-----BEGIN CERTIFICATE-----\n";
    const std::string end = "-----END CERTIFICATE-----";
    const std::size_t content_begin = text.find(begin);
    const std::size_t content_end = text.find(end);
    expect(content_begin == 0 && content_end != std::string::npos, "fixture has certificate PEM markers");
    std::string base64;
    for (std::size_t index = begin.size(); index < content_end; ++index) {
        if (!std::isspace(static_cast<unsigned char>(text[index]))) {
            base64.push_back(text[index]);
        }
    }
    expect(base64.size() % 4 == 0, "fixture base64 length is aligned");
    std::vector<std::uint8_t> der;
    for (std::size_t index = 0; index < base64.size(); index += 4) {
        int values[4]{};
        int padding = 0;
        for (std::size_t digit = 0; digit < 4; ++digit) {
            const char character = base64[index + digit];
            if (character == '=') {
                values[digit] = 0;
                ++padding;
            } else {
                expect(padding == 0, "fixture base64 padding is terminal");
                values[digit] = base64Value(character);
                expect(values[digit] >= 0, "fixture base64 characters are valid");
            }
        }
        const std::uint32_t block =
            (static_cast<std::uint32_t>(values[0]) << 18U) |
            (static_cast<std::uint32_t>(values[1]) << 12U) |
            (static_cast<std::uint32_t>(values[2]) << 6U) |
            static_cast<std::uint32_t>(values[3]);
        der.push_back(static_cast<std::uint8_t>((block >> 16U) & 0xffU));
        if (padding < 2) {
            der.push_back(static_cast<std::uint8_t>((block >> 8U) & 0xffU));
        }
        if (padding < 1) {
            der.push_back(static_cast<std::uint8_t>(block & 0xffU));
        }
    }
    return der;
}

constexpr std::int64_t kTrustedEpoch = 1767225600;
constexpr std::int64_t k2020Epoch = 1577836800;
constexpr std::int64_t k2021Epoch = 1609459200;
constexpr std::int64_t k2030Epoch = 1893456000;
constexpr std::int64_t k2040Epoch = 2208988800;
constexpr std::int64_t k2060Epoch = 2840140800;

CertificateTimeStatus validatePem(const char* pem, std::int64_t trusted_epoch, CertificateValidity* validity = nullptr) {
    const std::vector<std::uint8_t> der = pemCertificateToDer(pem);
    expect(!der.empty(), "fixture decodes to certificate DER");
    return validateCertificateTime(der.data(), der.size(), trusted_epoch, validity);
}

void test_dummy_valid_certificate_is_accepted_at_trusted_time() {
    CertificateValidity validity;
    expect(validatePem(test::kValidServerCertPem, kTrustedEpoch, &validity) == CertificateTimeStatus::kValid, "valid dummy certificate is accepted");
    expect(validity.not_before_epoch == k2020Epoch, "valid certificate notBefore is exact");
    expect(validity.not_after_epoch == k2040Epoch, "valid certificate notAfter is exact");
}

void test_dummy_expired_certificate_is_rejected() {
    CertificateValidity validity;
    expect(validatePem(test::kExpiredServerCertPem, kTrustedEpoch, &validity) == CertificateTimeStatus::kExpired, "expired dummy certificate is rejected");
    expect(validity.not_after_epoch == k2021Epoch, "expired certificate notAfter is exact");
}

void test_dummy_not_yet_valid_certificate_is_rejected() {
    CertificateValidity validity;
    expect(validatePem(test::kNotYetValidServerCertPem, kTrustedEpoch, &validity) == CertificateTimeStatus::kNotYetValid, "not-yet-valid dummy certificate is rejected");
    expect(validity.not_before_epoch == k2030Epoch, "not-yet-valid certificate notBefore is exact");
}

void test_generalized_time_certificate_is_accepted() {
    CertificateValidity validity;
    expect(validatePem(test::kGeneralizedTimeServerCertPem, kTrustedEpoch, &validity) == CertificateTimeStatus::kValid, "generalized-time dummy certificate is accepted");
    expect(validity.not_after_epoch == k2060Epoch, "generalized-time certificate notAfter is exact");
}

void test_missing_trusted_time_is_fail_closed() {
    expect(validatePem(test::kValidServerCertPem, 0) == CertificateTimeStatus::kMissingTrustedTime, "zero trusted time is missing");
    expect(validatePem(test::kValidServerCertPem, -1) == CertificateTimeStatus::kMissingTrustedTime, "negative trusted time is missing");
}

void test_mutated_certificate_is_rejected() {
    std::vector<std::uint8_t> der = pemCertificateToDer(test::kValidServerCertPem);
    expect(!der.empty(), "mutation fixture decodes");
    der[4] ^= 0x01U;
    expect(validateCertificateTime(der.data(), der.size(), kTrustedEpoch) == CertificateTimeStatus::kInvalidCertificate, "mutated certificate DER is invalid");
}

}  // namespace

void run_tls_validity_tests() {
    run("dummy valid certificate is accepted at trusted time", test_dummy_valid_certificate_is_accepted_at_trusted_time);
    run("dummy expired certificate is rejected", test_dummy_expired_certificate_is_rejected);
    run("dummy not yet valid certificate is rejected", test_dummy_not_yet_valid_certificate_is_rejected);
    run("generalized time certificate is accepted", test_generalized_time_certificate_is_accepted);
    run("missing trusted time is fail closed", test_missing_trusted_time_is_fail_closed);
    run("mutated certificate is rejected", test_mutated_certificate_is_rejected);
}
