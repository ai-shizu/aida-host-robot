# Host build for the head audio frame encoder (no PlatformIO required).
#   make -C firmware/head test            host unit tests
#   make -C firmware/head test-sanitized  same tests with ASan + UBSan
#   make -C firmware/head emit            build the interop emitter tools/head_audio_emit

CXX ?= g++
CXXFLAGS ?= -std=c++17 -O2 -Wall -Wextra -Werror -pedantic
CPPFLAGS ?= -Ilib/aida_core/include
BUILD_DIR := build
CORE_SOURCES := lib/aida_core/src/crc.cpp lib/aida_core/src/head_audio_protocol.cpp
CORE_HEADERS := $(wildcard lib/aida_core/include/aida/*.h)
TEST_BINARY := $(BUILD_DIR)/head_audio_tests
SANITIZED_TEST_BINARY := $(BUILD_DIR)/head_audio_tests_sanitized
EMIT_BINARY := $(BUILD_DIR)/head_audio_emit
FUSION_TEST_BINARY := $(BUILD_DIR)/fusion_tests
FUSION_SOURCES := lib/aida_core/src/camera_tof_fusion.cpp lib/aida_core/src/protocol.cpp lib/aida_core/src/crc.cpp

.PHONY: test test-sanitized test-fusion emit clean

test: $(TEST_BINARY)
	./$(TEST_BINARY)

$(TEST_BINARY): $(CORE_SOURCES) test/test_head_audio/test_head_audio.cpp $(CORE_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(CORE_SOURCES) test/test_head_audio/test_head_audio.cpp -o $@


test-fusion: $(FUSION_TEST_BINARY)
	./$(FUSION_TEST_BINARY)

$(FUSION_TEST_BINARY): $(FUSION_SOURCES) test/test_fusion/test_fusion.cpp $(CORE_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(FUSION_SOURCES) test/test_fusion/test_fusion.cpp -o $@

test-sanitized: $(SANITIZED_TEST_BINARY)
	ASAN_OPTIONS=detect_leaks=1 ./$(SANITIZED_TEST_BINARY)

$(SANITIZED_TEST_BINARY): $(CORE_SOURCES) test/test_head_audio/test_head_audio.cpp $(CORE_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) -std=c++17 -O1 -g -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -fno-omit-frame-pointer $(CORE_SOURCES) test/test_head_audio/test_head_audio.cpp -o $@

emit: $(EMIT_BINARY)

$(EMIT_BINARY): $(CORE_SOURCES) tools/head_audio_emit.cpp $(CORE_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(CORE_SOURCES) tools/head_audio_emit.cpp -o $@

clean:
	rm -rf $(BUILD_DIR)
