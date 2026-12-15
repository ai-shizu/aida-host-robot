import os
import re
from pathlib import Path

Import("env")  # noqa: F821
env = globals()["env"]

KEY_NAMES = ("AIDA_ESP_NOW_PMK", "AIDA_ESP_NOW_LMK")
AUDIO_VALUE_NAMES = (
    "AIDA_AUDIO_WIFI_SSID",
    "AIDA_AUDIO_WIFI_PASSWORD",
    "AIDA_AUDIO_SERVER_BASE_URL",
    "AIDA_AUDIO_SESSION_ID",
    "AIDA_AUDIO_OPERATOR_TOKEN",
)
AUDIO_REQUIRED_NAMES = (
    "AIDA_AUDIO_WIFI_SSID",
    "AIDA_AUDIO_SERVER_BASE_URL",
    "AIDA_AUDIO_SESSION_ID",
    "AIDA_AUDIO_OPERATOR_TOKEN",
)
KEY_PATTERN = re.compile(r"^[0-9a-fA-F]{32}$")
TRUTHY_VALUES = {"1", "true", "yes", "on"}
FALSY_VALUES = {"", "0", "false", "no", "off"}


def read_key_file(path):
    values = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        name, separator, value = stripped.partition("=")
        if separator:
            values[name.strip()] = value.strip()
    return values


def configured_value(name, file_values):
    if name in os.environ:
        return os.environ[name]
    return file_values.get(name, "")


def cpp_string(value):
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return '\\"' + escaped + '\\"'


def c_string_literal(value):
    pieces = []
    for byte in value.encode("utf-8"):
        if byte == 0x22:
            pieces.append('\\"')
        elif byte == 0x5C:
            pieces.append("\\\\")
        elif 0x20 <= byte <= 0x7E:
            pieces.append(chr(byte))
        else:
            pieces.append(f"\\{byte:03o}")
    return '"' + "".join(pieces) + '"'


def write_audio_config_header(path, audio_values, audio_autostart):
    lines = [
        "#pragma once",
        "",
        f"#define AIDA_AUDIO_WIFI_SSID {c_string_literal(audio_values['AIDA_AUDIO_WIFI_SSID'])}",
        f"#define AIDA_AUDIO_WIFI_PASSWORD {c_string_literal(audio_values['AIDA_AUDIO_WIFI_PASSWORD'])}",
        f"#define AIDA_AUDIO_SERVER_BASE_URL {c_string_literal(audio_values['AIDA_AUDIO_SERVER_BASE_URL'])}",
        f"#define AIDA_AUDIO_SESSION_ID {c_string_literal(audio_values['AIDA_AUDIO_SESSION_ID'])}",
        f"#define AIDA_AUDIO_OPERATOR_TOKEN {c_string_literal(audio_values['AIDA_AUDIO_OPERATOR_TOKEN'])}",
        f"#define AIDA_AUDIO_AUTOSTART {1 if audio_autostart else 0}",
        "",
    ]
    content = "\n".join(lines)
    if not path.exists() or path.read_text(encoding="utf-8") != content:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


project_dir = Path(env.subst("$PROJECT_DIR"))
file_values = read_key_file(project_dir / "secrets.env")
values = {name: configured_value(name, file_values) for name in KEY_NAMES}
missing = [name for name, value in values.items() if not value]
invalid = [name for name, value in values.items() if value and not KEY_PATTERN.fullmatch(value)]

if missing or invalid:
    for name in missing:
        print(f"provision_espnow_keys: {name} is not set")
    for name in invalid:
        print(f"provision_espnow_keys: {name} must be 32 hexadecimal characters")
    print("provision_espnow_keys: copy firmware/head/secrets.env.example to firmware/head/secrets.env")
    print("provision_espnow_keys: or set the variables in the build environment")
    env.Exit(1)

audio_values = {name: configured_value(name, file_values) for name in AUDIO_VALUE_NAMES}
autostart_text = configured_value("AIDA_AUDIO_AUTOSTART", file_values)
autostart_normalized = autostart_text.strip().lower()
if autostart_normalized not in TRUTHY_VALUES | FALSY_VALUES:
    print("provision_espnow_keys: AIDA_AUDIO_AUTOSTART must be a boolean value")
    env.Exit(1)
audio_autostart = autostart_normalized in TRUTHY_VALUES
audio_firmware_env = env.subst("$PIOENV") == "xiao_camera"
if audio_autostart and audio_firmware_env:
    missing_audio = [name for name in AUDIO_REQUIRED_NAMES if not audio_values[name]]
    if missing_audio:
        print("provision_espnow_keys: audio autostart is enabled but required values are missing:")
        for name in missing_audio:
            print(f"provision_espnow_keys: {name} is not set")
        env.Exit(1)
    if not audio_values["AIDA_AUDIO_SERVER_BASE_URL"].lower().startswith("http://"):
        print("provision_espnow_keys: AIDA_AUDIO_SERVER_BASE_URL must use http:// in this firmware")
        env.Exit(1)

generated_dir = Path(env.subst("$BUILD_DIR")) / "generated"
write_audio_config_header(generated_dir / "aida_audio_config.h", audio_values, audio_autostart)

env.Append(
    CPPDEFINES=[
        ("AIDA_ESP_NOW_PMK", cpp_string(values["AIDA_ESP_NOW_PMK"])),
        ("AIDA_ESP_NOW_LMK", cpp_string(values["AIDA_ESP_NOW_LMK"])),
    ],
    CPPPATH=[str(generated_dir)],
)
