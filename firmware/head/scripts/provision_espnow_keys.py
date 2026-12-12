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


def cpp_string(value):
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return '\\"' + escaped + '\\"'


project_dir = Path(env.subst("$PROJECT_DIR"))
file_values = read_key_file(project_dir / "secrets.env")
values = {name: os.environ.get(name) or file_values.get(name, "") for name in KEY_NAMES}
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

audio_values = {name: os.environ.get(name) or file_values.get(name, "") for name in AUDIO_VALUE_NAMES}
autostart_text = os.environ.get("AIDA_AUDIO_AUTOSTART") or file_values.get("AIDA_AUDIO_AUTOSTART", "")
autostart_normalized = autostart_text.strip().lower()
if autostart_normalized not in TRUTHY_VALUES | FALSY_VALUES:
    print("provision_espnow_keys: AIDA_AUDIO_AUTOSTART must be 0 or 1")
    env.Exit(1)
audio_autostart = autostart_normalized in TRUTHY_VALUES
if audio_autostart:
    missing_audio = [name for name in AUDIO_REQUIRED_NAMES if not audio_values[name]]
    if missing_audio:
        print("provision_espnow_keys: audio autostart is enabled but required values are missing:")
        for name in missing_audio:
            print(f"provision_espnow_keys: {name} is not set")
        env.Exit(1)

env.Append(
    CPPDEFINES=[
        ("AIDA_ESP_NOW_PMK", cpp_string(values["AIDA_ESP_NOW_PMK"])),
        ("AIDA_ESP_NOW_LMK", cpp_string(values["AIDA_ESP_NOW_LMK"])),
        ("AIDA_AUDIO_WIFI_SSID", cpp_string(audio_values["AIDA_AUDIO_WIFI_SSID"])),
        ("AIDA_AUDIO_WIFI_PASSWORD", cpp_string(audio_values["AIDA_AUDIO_WIFI_PASSWORD"])),
        ("AIDA_AUDIO_SERVER_BASE_URL", cpp_string(audio_values["AIDA_AUDIO_SERVER_BASE_URL"])),
        ("AIDA_AUDIO_SESSION_ID", cpp_string(audio_values["AIDA_AUDIO_SESSION_ID"])),
        ("AIDA_AUDIO_OPERATOR_TOKEN", cpp_string(audio_values["AIDA_AUDIO_OPERATOR_TOKEN"])),
        ("AIDA_AUDIO_AUTOSTART", 1 if audio_autostart else 0),
    ]
)
