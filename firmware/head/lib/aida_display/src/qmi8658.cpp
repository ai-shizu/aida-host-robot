#include "aida_display/qmi8658.h"

#include <algorithm>

namespace aida::embedded {
namespace {

constexpr std::uint8_t kWhoAmI = 0x00;
constexpr std::uint8_t kExpectedWhoAmI = 0x05;
constexpr std::uint8_t kCtrl1 = 0x02;
constexpr std::uint8_t kCtrl2 = 0x03;
constexpr std::uint8_t kCtrl3 = 0x04;
constexpr std::uint8_t kCtrl7 = 0x08;
constexpr std::uint8_t kTempLow = 0x33;
constexpr std::uint8_t kAccelerometerRange8gOdr = 0x23;
constexpr std::uint8_t kGyroRange512dpsOdr896Hz = 0x53;
constexpr std::uint8_t kEnableAccelerometerAndGyro = 0x03;
constexpr std::int32_t kAccelerometerLsbPerG = 4096;
constexpr std::int32_t kGyroLsbPerDps = 64;
constexpr std::uint8_t kMaxConsecutiveFailures = 5;

std::int16_t little_endian_i16(const std::uint8_t* data) {
    return static_cast<std::int16_t>(static_cast<std::uint16_t>(data[0]) |
                                     (static_cast<std::uint16_t>(data[1]) << 8));
}

std::int16_t scaled_i32(std::int16_t raw, std::int32_t divisor, std::int32_t multiplier) {
    const std::int32_t scaled = (static_cast<std::int32_t>(raw) * multiplier) / divisor;
    return static_cast<std::int16_t>(std::max<std::int32_t>(-32768, std::min<std::int32_t>(32767, scaled)));
}

}  // namespace

bool Qmi8658::begin(TwoWire& wire, int sda_pin, int scl_pin, std::uint8_t preferred_address) {
    wire_ = &wire;
    wire_->begin(sda_pin, scl_pin);
    wire_->setClock(400000);

    const std::uint8_t fallback = preferred_address == 0x6B ? 0x6A : 0x6B;
    if (probe(preferred_address) || probe(fallback)) {
        available_ = write_register(kCtrl1, 0x40) &&
                     write_register(kCtrl2, kAccelerometerRange8gOdr) &&
                     write_register(kCtrl3, kGyroRange512dpsOdr896Hz) &&
                     write_register(kCtrl7, kEnableAccelerometerAndGyro);
        consecutive_failures_ = 0;
        delay(10);
    }
    return available_;
}

bool Qmi8658::probe(std::uint8_t address) {
    address_ = address;
    std::uint8_t who_am_i = 0;
    return read_registers(kWhoAmI, &who_am_i, 1) && who_am_i == kExpectedWhoAmI;
}

bool Qmi8658::write_register(std::uint8_t reg, std::uint8_t value) {
    if (wire_ == nullptr || address_ == 0) {
        return false;
    }
    wire_->beginTransmission(address_);
    wire_->write(reg);
    wire_->write(value);
    return wire_->endTransmission() == 0;
}

bool Qmi8658::read_registers(std::uint8_t reg, std::uint8_t* out, std::size_t length) {
    if (wire_ == nullptr || address_ == 0 || out == nullptr || length == 0) {
        return false;
    }
    wire_->beginTransmission(address_);
    wire_->write(reg);
    if (wire_->endTransmission(false) != 0) {
        return false;
    }
    const std::size_t received = wire_->requestFrom(address_, static_cast<std::uint8_t>(length));
    if (received != length) {
        return false;
    }
    for (std::size_t index = 0; index < length; ++index) {
        if (!wire_->available()) {
            return false;
        }
        out[index] = static_cast<std::uint8_t>(wire_->read());
    }
    return true;
}

bool Qmi8658::read(protocol::ImuTelemetryPayload* out) {
    if (out == nullptr || !available_) {
        return false;
    }

    std::uint8_t data[14]{};
    if (!read_registers(kTempLow, data, sizeof(data))) {
        ++consecutive_failures_;
        if (consecutive_failures_ >= kMaxConsecutiveFailures) {
            available_ = false;
        }
        return false;
    }
    consecutive_failures_ = 0;

    const std::int16_t temperature_raw = little_endian_i16(data);
    const std::int16_t accel_x = little_endian_i16(data + 2);
    const std::int16_t accel_y = little_endian_i16(data + 4);
    const std::int16_t accel_z = little_endian_i16(data + 6);
    const std::int16_t gyro_x = little_endian_i16(data + 8);
    const std::int16_t gyro_y = little_endian_i16(data + 10);
    const std::int16_t gyro_z = little_endian_i16(data + 12);

    out->temperature_centi_c = static_cast<std::int16_t>((static_cast<std::int32_t>(temperature_raw) * 100) / 256);
    out->accel_mg_x = scaled_i32(accel_x, kAccelerometerLsbPerG, 1000);
    out->accel_mg_y = scaled_i32(accel_y, kAccelerometerLsbPerG, 1000);
    out->accel_mg_z = scaled_i32(accel_z, kAccelerometerLsbPerG, 1000);
    out->gyro_ddps_x = scaled_i32(gyro_x, kGyroLsbPerDps, 10);
    out->gyro_ddps_y = scaled_i32(gyro_y, kGyroLsbPerDps, 10);
    out->gyro_ddps_z = scaled_i32(gyro_z, kGyroLsbPerDps, 10);
    return true;
}

bool Qmi8658::available() const {
    return available_;
}

std::uint8_t Qmi8658::address() const {
    return address_;
}

}  // namespace aida::embedded
