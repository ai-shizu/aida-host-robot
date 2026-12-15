#include "tls_validity.h"

namespace aida::body::audio {
namespace {

struct Tlv {
    std::uint8_t tag = 0;
    std::size_t content = 0;
    std::size_t length = 0;
    std::size_t next = 0;
};

bool readTlv(
    const std::uint8_t* der,
    std::size_t length,
    std::size_t offset,
    std::size_t end,
    Tlv* tlv
) {
    if (der == nullptr || tlv == nullptr || offset > end || end > length || end - offset < 2) {
        return false;
    }
    const std::uint8_t tag = der[offset];
    const std::uint8_t first_length = der[offset + 1];
    std::size_t cursor = offset + 2;
    std::size_t content_length = first_length;
    if ((first_length & 0x80U) != 0) {
        const std::uint8_t length_octets = first_length & 0x7fU;
        if (length_octets == 0 || length_octets > 4 || end - cursor < length_octets) {
            return false;
        }
        content_length = 0;
        for (std::uint8_t index = 0; index < length_octets; ++index) {
            content_length = (content_length << 8U) | der[cursor + index];
        }
        cursor += length_octets;
    }
    if (content_length > end - cursor) {
        return false;
    }
    tlv->tag = tag;
    tlv->content = cursor;
    tlv->length = content_length;
    tlv->next = cursor + content_length;
    return true;
}

bool parseDecimal(const std::uint8_t* bytes, std::size_t length, std::uint32_t* value) {
    if (bytes == nullptr || value == nullptr || length == 0) {
        return false;
    }
    std::uint32_t result = 0;
    for (std::size_t index = 0; index < length; ++index) {
        if (bytes[index] < '0' || bytes[index] > '9') {
            return false;
        }
        result = result * 10U + static_cast<std::uint32_t>(bytes[index] - '0');
    }
    *value = result;
    return true;
}

bool leapYear(std::uint32_t year) {
    return year % 4U == 0U && (year % 100U != 0U || year % 400U == 0U);
}

bool validDate(std::uint32_t year, std::uint32_t month, std::uint32_t day) {
    static constexpr std::uint8_t kDaysInMonth[] = {
        31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31,
    };
    if (year < 1950 || month < 1 || month > 12 || day < 1) {
        return false;
    }
    std::uint32_t limit = kDaysInMonth[month - 1];
    if (month == 2 && leapYear(year)) {
        ++limit;
    }
    return day <= limit;
}

std::int64_t daysFromCivil(std::uint32_t year, std::uint32_t month, std::uint32_t day) {
    std::int64_t adjusted_year = static_cast<std::int64_t>(year) - (month <= 2 ? 1 : 0);
    const std::int64_t era = adjusted_year / 400;
    const std::int64_t year_of_era = adjusted_year - era * 400;
    const std::int64_t month_index = month > 2 ? static_cast<std::int64_t>(month) - 3 : static_cast<std::int64_t>(month) + 9;
    const std::int64_t day_of_year = (153 * month_index + 2) / 5 + static_cast<std::int64_t>(day) - 1;
    const std::int64_t day_of_era = year_of_era * 365 + year_of_era / 4 - year_of_era / 100 + day_of_year;
    return era * 146097 + day_of_era - 719468;
}

bool parseAsn1Time(const Tlv& tlv, const std::uint8_t* der, std::int64_t* epoch) {
    if (epoch == nullptr) {
        return false;
    }
    std::size_t year_digits = 0;
    if (tlv.tag == 0x17 && tlv.length == 13) {
        year_digits = 2;
    } else if (tlv.tag == 0x18 && tlv.length == 15) {
        year_digits = 4;
    } else {
        return false;
    }
    const std::uint8_t* bytes = der + tlv.content;
    if (bytes[tlv.length - 1] != 'Z') {
        return false;
    }
    std::uint32_t year = 0;
    std::uint32_t month = 0;
    std::uint32_t day = 0;
    std::uint32_t hour = 0;
    std::uint32_t minute = 0;
    std::uint32_t second = 0;
    if (!parseDecimal(bytes, year_digits, &year) ||
        !parseDecimal(bytes + year_digits, 2, &month) ||
        !parseDecimal(bytes + year_digits + 2, 2, &day) ||
        !parseDecimal(bytes + year_digits + 4, 2, &hour) ||
        !parseDecimal(bytes + year_digits + 6, 2, &minute) ||
        !parseDecimal(bytes + year_digits + 8, 2, &second)) {
        return false;
    }
    if (tlv.tag == 0x17) {
        year += year <= 49 ? 2000U : 1900U;
    }
    if (!validDate(year, month, day) || hour > 23 || minute > 59 || second > 59) {
        return false;
    }
    const std::int64_t days = daysFromCivil(year, month, day);
    *epoch = days * 86400 + static_cast<std::int64_t>(hour) * 3600 +
        static_cast<std::int64_t>(minute) * 60 + static_cast<std::int64_t>(second);
    return true;
}

}  // namespace

bool parseCertificateValidityDer(
    const std::uint8_t* der,
    std::size_t length,
    CertificateValidity* validity
) {
    if (der == nullptr || validity == nullptr) {
        return false;
    }
    Tlv certificate;
    if (!readTlv(der, length, 0, length, &certificate) || certificate.tag != 0x30 || certificate.next != length) {
        return false;
    }
    Tlv tbs;
    const std::size_t certificate_end = certificate.content + certificate.length;
    if (!readTlv(der, length, certificate.content, certificate_end, &tbs) || tbs.tag != 0x30) {
        return false;
    }

    const std::size_t tbs_end = tbs.content + tbs.length;
    Tlv first_field;
    if (!readTlv(der, length, tbs.content, tbs_end, &first_field)) {
        return false;
    }
    const std::size_t validity_index = first_field.tag == 0xa0 ? 4 : 3;
    std::size_t cursor = tbs.content;
    Tlv validity_sequence;
    for (std::size_t index = 0; index <= validity_index; ++index) {
        Tlv field;
        if (!readTlv(der, length, cursor, tbs_end, &field)) {
            return false;
        }
        if (index == validity_index) {
            validity_sequence = field;
            break;
        }
        cursor = field.next;
    }
    if (validity_sequence.tag != 0x30) {
        return false;
    }

    const std::size_t validity_end = validity_sequence.content + validity_sequence.length;
    Tlv not_before;
    Tlv not_after;
    if (!readTlv(der, length, validity_sequence.content, validity_end, &not_before) ||
        !readTlv(der, length, not_before.next, validity_end, &not_after) ||
        not_after.next != validity_end) {
        return false;
    }
    CertificateValidity parsed;
    if (!parseAsn1Time(not_before, der, &parsed.not_before_epoch) ||
        !parseAsn1Time(not_after, der, &parsed.not_after_epoch) ||
        parsed.not_before_epoch > parsed.not_after_epoch) {
        return false;
    }
    *validity = parsed;
    return true;
}

CertificateTimeStatus validateCertificateTime(
    const std::uint8_t* der,
    std::size_t length,
    std::int64_t trusted_epoch,
    CertificateValidity* validity
) {
    if (trusted_epoch <= 0) {
        return CertificateTimeStatus::kMissingTrustedTime;
    }
    CertificateValidity parsed;
    if (!parseCertificateValidityDer(der, length, &parsed)) {
        return CertificateTimeStatus::kInvalidCertificate;
    }
    if (validity != nullptr) {
        *validity = parsed;
    }
    if (trusted_epoch < parsed.not_before_epoch) {
        return CertificateTimeStatus::kNotYetValid;
    }
    if (trusted_epoch > parsed.not_after_epoch) {
        return CertificateTimeStatus::kExpired;
    }
    return CertificateTimeStatus::kValid;
}

}  // namespace aida::body::audio
