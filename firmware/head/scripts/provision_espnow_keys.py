Import("env")

import os
import re
from pathlib import Path

KEY_NAMES = ("AIDA_ESP_NOW_PMK", "AIDA_ESP_NOW_LMK")
KEY_PATTERN = re.compile(r"^[0-9a-fA-F]{32}$")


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

env.Append(
    CPPDEFINES=[
        ("AIDA_ESP_NOW_PMK", '\\"' + values["AIDA_ESP_NOW_PMK"] + '\\"'),
        ("AIDA_ESP_NOW_LMK", '\\"' + values["AIDA_ESP_NOW_LMK"] + '\\"'),
    ]
)
