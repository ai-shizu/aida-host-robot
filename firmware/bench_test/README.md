# AIDA bench-test firmware

Serial-menu firmware for checking each electronic part at home before assembly.
See docs/bench-test-2026-12-29.md (Japanese checklist).

- `pio run -e body_bench` — body, Waveshare ESP32-S3-DEV-KIT-N16R8
- `pio run -e head_bench` — head, Seeed XIAO ESP32S3 Sense
- Host unit test: `g++ -std=c++17 -Wall -Wextra -Werror -Icommon test/test_bench_logic/test_bench_logic.cpp -o /tmp/bench_logic_test && /tmp/bench_logic_test`

Pin maps are included from `firmware/body/esp32/board_config.h` and
`firmware/head/lib/aida_embedded/include/aida_embedded/board_xiao.h`.
All outputs start OFF and return to OFF after every test.
