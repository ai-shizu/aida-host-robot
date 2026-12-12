#!/usr/bin/env python3
"""Validate the production firmware pin contract without compiling C++."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BODY_CONFIG = ROOT / "firmware/body/esp32/board_config.h"
BRINGUP_CONFIG = ROOT / "firmware/body/esp32/bringup_config.h"
XIAO_CONFIG = ROOT / "firmware/head/lib/aida_embedded/include/aida_embedded/board_xiao.h"
CAMERA_NODE = ROOT / "firmware/head/src/camera_node/main.cpp"


def constant(text: str, name: str) -> int:
    match = re.search(rf"{re.escape(name)}\s*=\s*(-?\d+)", text)
    if match is None:
        raise AssertionError(f"missing constant {name}")
    return int(match.group(1))


def brace_values(text: str, name: str) -> list[int]:
    match = re.search(rf"{re.escape(name)}[^\n{{]*\{{([^}}]+)\}}", text, re.DOTALL)
    if match is None:
        raise AssertionError(f"missing array {name}")
    return [int(value) for value in re.findall(r"\d+", match.group(1))]


def pair_array(text: str, name: str) -> list[tuple[int, int]]:
    match = re.search(rf"{re.escape(name)}\s*\{{\{{(.*?)\}}\}}", text, re.DOTALL)
    if match is None:
        raise AssertionError(f"missing pair array {name}")
    pairs = [tuple(int(value) for value in pair) for pair in re.findall(r"\{(\d+),\s*(\d+)\}", match.group(1))]
    if not pairs:
        raise AssertionError(f"empty pair array {name}")
    return pairs


def main() -> None:
    body = BODY_CONFIG.read_text()
    bringup = BRINGUP_CONFIG.read_text()
    xiao = XIAO_CONFIG.read_text()
    camera = CAMERA_NODE.read_text()

    production_expected = {
        "kNeckServoPin": 12,
        "kI2sBclkPin": 13,
        "kI2sLrcPin": 14,
        "kI2sDinPin": 15,
        "kDriverFaultPin": 17,
        "kPackVoltageAdcPin": 1,
        "kTofSdaPin": 47,
        "kTofSclPin": 48,
    }
    for name, expected in production_expected.items():
        actual = constant(body, name)
        assert actual == expected, f"{name}: expected GPIO{expected}, got GPIO{actual}"

    conditional_blocks = re.findall(
        r"#if defined\(AIDA_DRIVE_LAYOUT_DIFFERENTIAL2\)\n(.*?)#else\n(.*?)#endif",
        body,
        re.DOTALL,
    )
    imu_blocks = [block for block in conditional_blocks if "kImuSckPin" in block[0]]
    assert len(imu_blocks) == 1, "expected one conditional IMU pin block"
    production_imu, prototype_imu = imu_blocks[0]
    for name, expected in {
        "kImuSckPin": 16,
        "kImuMisoPin": 21,
        "kImuMosiPin": 18,
        "kImuCsPin": 2,
        "kImuIntPin": 39,
    }.items():
        actual = constant(production_imu if name != "kImuIntPin" else body, name)
        assert actual == expected, f"production {name}: expected GPIO{expected}, got GPIO{actual}"
    for name, expected in {
        "kImuSckPin": 35,
        "kImuMisoPin": 37,
        "kImuMosiPin": 36,
        "kImuCsPin": 38,
    }.items():
        actual = constant(prototype_imu, name)
        assert actual == expected, f"cross4 {name}: expected GPIO{expected}, got GPIO{actual}"

    motor_pairs = pair_array(body, "kMotorPins")
    encoder_pairs = pair_array(body, "kEncoderPins")
    assert motor_pairs[:2] == [(4, 5), (6, 7)], f"production motor pins changed: {motor_pairs[:2]}"
    assert encoder_pairs[:2] == [(8, 9), (10, 11)], f"production encoder pins changed: {encoder_pairs[:2]}"
    xshut_pins = brace_values(body, "kTofXshutPins")
    assert xshut_pins == [40, 41, 42], f"ToF XSHUT pins changed: {xshut_pins}"

    production_pin_list = [
        *[pin for pair in motor_pairs[:2] for pin in pair],
        *[pin for pair in encoder_pairs[:2] for pin in pair],
        *[constant(body, name) for name in production_expected],
        16,
        21,
        18,
        2,
        39,
        *xshut_pins,
    ]
    production_pins = set(production_pin_list)
    assert len(production_pin_list) == len(production_pins), "duplicate production pins"
    assert len(production_pins) == 24, f"expected 24 production pins, got {len(production_pins)}"
    forbidden_production_pins = production_pins.intersection({33, 34, 35, 36, 37, 38})
    assert not forbidden_production_pins, f"production pins overlap N8R8/LED pins: {sorted(forbidden_production_pins)}"

    for name, expected in {
        "kNeckServoPin": 12,
        "kImuSckPin": 16,
        "kImuMisoPin": 21,
        "kImuMosiPin": 18,
        "kImuCsPin": 2,
        "kImuIntPin": 39,
    }.items():
        actual = constant(bringup, name)
        assert actual == expected, f"bringup {name}: expected GPIO{expected}, got GPIO{actual}"

    assert constant(xiao, "kPdmMicDataPin") == 41
    assert constant(xiao, "kPdmMicClockPin") == 42
    assert "bool streaming_enabled = false;" in camera
    assert "kMaxStreamingDurationMs = 10000" in camera
    print("firmware production pinout validation passed")


if __name__ == "__main__":
    main()
