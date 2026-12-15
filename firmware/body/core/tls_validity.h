#pragma once

#include <cstddef>
#include <cstdint>

namespace aida::body::audio {

enum class CertificateTimeStatus : std::uint8_t {
    kValid,
    kMissingTrustedTime,
    kNotYetValid,
    kExpired,
    kInvalidCertificate,
};

struct CertificateValidity {
    std::int64_t not_before_epoch = 0;
    std::int64_t not_after_epoch = 0;
};

bool parseCertificateValidityDer(
    const std::uint8_t* der,
    std::size_t length,
    CertificateValidity* validity
);

CertificateTimeStatus validateCertificateTime(
    const std::uint8_t* der,
    std::size_t length,
    std::int64_t trusted_epoch,
    CertificateValidity* validity = nullptr
);

}  // namespace aida::body::audio
