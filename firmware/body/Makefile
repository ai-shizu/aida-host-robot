CXX ?= g++
CXXFLAGS ?= -std=c++17 -O2 -Wall -Wextra -Werror -pedantic
CPPFLAGS ?= -Icore -Irl_policy -I../head/lib/aida_core/include
BUILD_DIR := build
CORE_SOURCES := $(filter-out core/control_constants.h core/head_link_receiver.cpp core/tts_audio_player.cpp core/camera_bridge_packetizer.cpp core/wifi_control_bridge.cpp core/rl_policy_bridge.cpp core/fusion_goal_bridge.cpp,$(wildcard core/*.cpp))
HEAD_CODEC_SOURCES := ../head/lib/aida_core/src/crc.cpp ../head/lib/aida_core/src/protocol.cpp ../head/lib/aida_core/src/camera_stream.cpp
TEST_SOURCES := $(filter-out tests/test_head_link_receiver.cpp tests/test_tts_audio_player.cpp tests/test_camera_bridge_packetizer.cpp tests/test_wifi_control_bridge.cpp tests/test_rl_policy_bridge.cpp tests/test_fusion_goal_bridge.cpp,$(wildcard tests/*.cpp))
TEST_BINARY := $(BUILD_DIR)/body_tests
SANITIZED_TEST_BINARY := $(BUILD_DIR)/body_tests_sanitized
LINK_CORE_SOURCES := core/head_link_receiver.cpp $(HEAD_CODEC_SOURCES)
LINK_TEST_SOURCES := tests/test_head_link_receiver.cpp
LINK_TEST_BINARY := $(BUILD_DIR)/head_link_tests
SANITIZED_LINK_TEST_BINARY := $(BUILD_DIR)/head_link_tests_sanitized
LINK_HEADERS := core/head_link_receiver.h $(wildcard ../head/lib/aida_core/include/aida/*.h)

TTS_CORE_SOURCES := core/tts_audio_player.cpp
TTS_TEST_SOURCES := tests/test_tts_audio_player.cpp
TTS_TEST_BINARY := $(BUILD_DIR)/tts_audio_tests
SANITIZED_TTS_TEST_BINARY := $(BUILD_DIR)/tts_audio_tests_sanitized
TTS_TOOL_SOURCE := tools/tts_audio_decode.cpp
TTS_TOOL_BINARY := $(BUILD_DIR)/tts_audio_decode
TTS_HEADERS := core/tts_audio_player.h

# Body -> operator PC camera frame bridge (ACAM UDP). Built separately so the
# drive-control test binary keeps its own sources.

CAM_CORE_SOURCES := core/camera_bridge_packetizer.cpp
CAM_TEST_SOURCES := tests/test_camera_bridge_packetizer.cpp
CAM_TEST_BINARY := $(BUILD_DIR)/camera_bridge_tests
SANITIZED_CAM_TEST_BINARY := $(BUILD_DIR)/camera_bridge_tests_sanitized
CAM_TOOL_SOURCE := tools/camera_bridge_emit.cpp
CAM_TOOL_BINARY := $(BUILD_DIR)/camera_bridge_emit
CAM_HEADERS := core/camera_bridge_packetizer.h

# Operator PC -> body Wi-Fi UDP control framing/link watchdog. Built separately
# because the normal control test binary intentionally excludes adapters with
# optional network behavior.
WIFICTL_CORE_SOURCES := core/wifi_control_bridge.cpp
WIFICTL_TEST_SOURCES := tests/test_wifi_control_bridge.cpp
WIFICTL_TEST_BINARY := $(BUILD_DIR)/wifi_control_tests
SANITIZED_WIFICTL_TEST_BINARY := $(BUILD_DIR)/wifi_control_tests_sanitized
WIFICTL_HEADERS := core/wifi_control_bridge.h
WIFICTL_TOOL_SOURCE := tools/wifi_control_body_emu.cpp
WIFICTL_TOOL_BINARY := $(BUILD_DIR)/wifi_control_body_emu

# Head camera/ToF fusion summary -> RlPolicyController goal conversion.
FUSION_CORE_SOURCES := core/fusion_goal_bridge.cpp core/rl_policy_bridge.cpp
FUSION_TEST_SOURCES := tests/test_fusion_goal_bridge.cpp
FUSION_TEST_BINARY := $(BUILD_DIR)/fusion_goal_tests
SANITIZED_FUSION_TEST_BINARY := $(BUILD_DIR)/fusion_goal_tests_sanitized
FUSION_HEADERS := core/fusion_goal_bridge.h core/rl_policy_bridge.h

# MJX RL policy observation builder, action decoder, mode machine, and safety
# watchdogs. Built separately because the generated policy header is large and
# the main control test binary must keep its historical source set.
RL_CORE_SOURCES := core/rl_policy_bridge.cpp
RL_TEST_SOURCES := tests/test_rl_policy_bridge.cpp
RL_TEST_BINARY := $(BUILD_DIR)/rl_policy_tests
SANITIZED_RL_TEST_BINARY := $(BUILD_DIR)/rl_policy_tests_sanitized
RL_HEADERS := core/rl_policy_bridge.h rl_policy/aida_policy.hpp

$(FUSION_TEST_BINARY): $(FUSION_CORE_SOURCES) $(FUSION_TEST_SOURCES) $(FUSION_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(FUSION_CORE_SOURCES) $(FUSION_TEST_SOURCES) -o $@

$(SANITIZED_FUSION_TEST_BINARY): $(FUSION_CORE_SOURCES) $(FUSION_TEST_SOURCES) $(FUSION_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) -std=c++17 -O1 -g -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -fno-omit-frame-pointer $(FUSION_CORE_SOURCES) $(FUSION_TEST_SOURCES) -o $@

fusion-goal-tests: $(FUSION_TEST_BINARY)
	./$(FUSION_TEST_BINARY)

fusion-goal-tests-sanitized: $(SANITIZED_FUSION_TEST_BINARY)
	ASAN_OPTIONS=detect_leaks=1 ./$(SANITIZED_FUSION_TEST_BINARY)

.PHONY: fusion-goal-tests fusion-goal-tests-sanitized

$(RL_TEST_BINARY): $(RL_CORE_SOURCES) $(RL_TEST_SOURCES) $(RL_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(RL_CORE_SOURCES) $(RL_TEST_SOURCES) -o $@

$(SANITIZED_RL_TEST_BINARY): $(RL_CORE_SOURCES) $(RL_TEST_SOURCES) $(RL_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) -std=c++17 -O1 -g -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -fno-omit-frame-pointer $(RL_CORE_SOURCES) $(RL_TEST_SOURCES) -o $@

rl-policy-tests: $(RL_TEST_BINARY)
	./$(RL_TEST_BINARY)

rl-policy-tests-sanitized: $(SANITIZED_RL_TEST_BINARY)
	ASAN_OPTIONS=detect_leaks=1 ./$(SANITIZED_RL_TEST_BINARY)

.PHONY: rl-policy-tests rl-policy-tests-sanitized

$(WIFICTL_TOOL_BINARY): $(WIFICTL_CORE_SOURCES) $(WIFICTL_TOOL_SOURCE) $(WIFICTL_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(WIFICTL_CORE_SOURCES) $(WIFICTL_TOOL_SOURCE) -o $@

wifi-control-tool: $(WIFICTL_TOOL_BINARY)

.PHONY: wifi-control-tool

$(WIFICTL_TEST_BINARY): $(WIFICTL_CORE_SOURCES) $(WIFICTL_TEST_SOURCES) $(WIFICTL_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(WIFICTL_CORE_SOURCES) $(WIFICTL_TEST_SOURCES) -o $@

$(SANITIZED_WIFICTL_TEST_BINARY): $(WIFICTL_CORE_SOURCES) $(WIFICTL_TEST_SOURCES) $(WIFICTL_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) -std=c++17 -O1 -g -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -fno-omit-frame-pointer $(WIFICTL_CORE_SOURCES) $(WIFICTL_TEST_SOURCES) -o $@

$(CAM_TEST_BINARY): $(CAM_CORE_SOURCES) $(CAM_TEST_SOURCES) $(CAM_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(CAM_CORE_SOURCES) $(CAM_TEST_SOURCES) -o $@

$(SANITIZED_CAM_TEST_BINARY): $(CAM_CORE_SOURCES) $(CAM_TEST_SOURCES) $(CAM_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) -std=c++17 -O1 -g -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -fno-omit-frame-pointer $(CAM_CORE_SOURCES) $(CAM_TEST_SOURCES) -o $@

# Host emitter CLI for Python<->C++ interoperability tests.
$(CAM_TOOL_BINARY): $(CAM_CORE_SOURCES) $(CAM_TOOL_SOURCE) $(CAM_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(CAM_CORE_SOURCES) $(CAM_TOOL_SOURCE) -o $@

camera-tool: $(CAM_TOOL_BINARY)

.PHONY: camera-tool

.PHONY: test test-sanitized clean check-generated

test: $(TEST_BINARY) $(LINK_TEST_BINARY) $(TTS_TEST_BINARY) $(TTS_TOOL_BINARY) $(CAM_TEST_BINARY) $(CAM_TOOL_BINARY) $(WIFICTL_TEST_BINARY) $(WIFICTL_TOOL_BINARY) $(RL_TEST_BINARY) $(FUSION_TEST_BINARY)
	./$(FUSION_TEST_BINARY)
	./$(RL_TEST_BINARY)
	./$(TTS_TEST_BINARY)
	./$(CAM_TEST_BINARY)
	./$(WIFICTL_TEST_BINARY)
	./$(TEST_BINARY)
	./$(LINK_TEST_BINARY)

$(LINK_TEST_BINARY): $(LINK_CORE_SOURCES) $(LINK_TEST_SOURCES) $(LINK_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(LINK_CORE_SOURCES) $(LINK_TEST_SOURCES) -o $@

$(TEST_BINARY): $(CORE_SOURCES) $(TEST_SOURCES) $(wildcard core/*.h)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(CORE_SOURCES) $(TEST_SOURCES) -o $@

test-sanitized: $(SANITIZED_TEST_BINARY) $(SANITIZED_LINK_TEST_BINARY) $(SANITIZED_TTS_TEST_BINARY) $(SANITIZED_CAM_TEST_BINARY) $(SANITIZED_WIFICTL_TEST_BINARY) $(SANITIZED_RL_TEST_BINARY) $(SANITIZED_FUSION_TEST_BINARY)
	ASAN_OPTIONS=detect_leaks=1 ./$(SANITIZED_FUSION_TEST_BINARY)
	ASAN_OPTIONS=detect_leaks=1 ./$(SANITIZED_RL_TEST_BINARY)
	ASAN_OPTIONS=detect_leaks=1 ./$(SANITIZED_WIFICTL_TEST_BINARY)
	ASAN_OPTIONS=detect_leaks=1 ./$(SANITIZED_CAM_TEST_BINARY)
	ASAN_OPTIONS=detect_leaks=1 ./$(SANITIZED_TTS_TEST_BINARY)
	ASAN_OPTIONS=detect_leaks=1 ./$(SANITIZED_TEST_BINARY)
	ASAN_OPTIONS=detect_leaks=1 ./$(SANITIZED_LINK_TEST_BINARY)

$(SANITIZED_LINK_TEST_BINARY): $(LINK_CORE_SOURCES) $(LINK_TEST_SOURCES) $(LINK_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) -std=c++17 -O1 -g -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -fno-omit-frame-pointer $(LINK_CORE_SOURCES) $(LINK_TEST_SOURCES) -o $@

$(SANITIZED_TEST_BINARY): $(CORE_SOURCES) $(TEST_SOURCES) $(wildcard core/*.h)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) -std=c++17 -O1 -g -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -fno-omit-frame-pointer $(CORE_SOURCES) $(TEST_SOURCES) -o $@

check-generated:
	python3 ../../scripts/sync_body_control_constants.py --check

clean:
	rm -rf $(BUILD_DIR)

# Body TTS audio player (operator PC -> MAX98357A). Built separately so the
# drive-control test binary keeps its own sources.

$(TTS_TEST_BINARY): $(TTS_CORE_SOURCES) $(TTS_TEST_SOURCES) $(TTS_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(TTS_CORE_SOURCES) $(TTS_TEST_SOURCES) -o $@

$(SANITIZED_TTS_TEST_BINARY): $(TTS_CORE_SOURCES) $(TTS_TEST_SOURCES) $(TTS_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) -std=c++17 -O1 -g -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -fno-omit-frame-pointer $(TTS_CORE_SOURCES) $(TTS_TEST_SOURCES) -o $@

# Host decoder CLI for Python<->C++ interoperability tests.
$(TTS_TOOL_BINARY): $(TTS_CORE_SOURCES) $(TTS_TOOL_SOURCE) $(TTS_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(TTS_CORE_SOURCES) $(TTS_TOOL_SOURCE) -o $@

tts-tool: $(TTS_TOOL_BINARY)

.PHONY: tts-tool
