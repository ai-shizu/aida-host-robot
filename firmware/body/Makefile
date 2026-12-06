CXX ?= g++
CXXFLAGS ?= -std=c++17 -O2 -Wall -Wextra -Werror -pedantic
CPPFLAGS ?= -Icore -Ibridge -I../head/lib/aida_core/include
BUILD_DIR := build
CORE_SOURCES := $(filter-out core/control_constants.h,$(wildcard core/*.cpp))
BRIDGE_SOURCES := bridge/body_bridge.cpp
PROTOCOL_SOURCES := ../head/lib/aida_core/src/crc.cpp ../head/lib/aida_core/src/protocol.cpp
TEST_SOURCES := $(wildcard tests/*.cpp)
TEST_BINARY := $(BUILD_DIR)/body_tests
SANITIZED_TEST_BINARY := $(BUILD_DIR)/body_tests_sanitized

.PHONY: test test-sanitized clean check-generated

test: $(TEST_BINARY)
	./$(TEST_BINARY)

$(TEST_BINARY): $(CORE_SOURCES) $(TEST_SOURCES) $(wildcard core/*.h bridge/*.h)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(CORE_SOURCES) $(BRIDGE_SOURCES) $(PROTOCOL_SOURCES) $(TEST_SOURCES) -o $@

test-sanitized: $(SANITIZED_TEST_BINARY)
	ASAN_OPTIONS=detect_leaks=1 ./$(SANITIZED_TEST_BINARY)

$(SANITIZED_TEST_BINARY): $(CORE_SOURCES) $(TEST_SOURCES) $(wildcard core/*.h bridge/*.h)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) -std=c++17 -O1 -g -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -fno-omit-frame-pointer $(CORE_SOURCES) $(BRIDGE_SOURCES) $(PROTOCOL_SOURCES) $(TEST_SOURCES) -o $@

check-generated:
	python3 ../../scripts/sync_body_control_constants.py --check

clean:
	rm -rf $(BUILD_DIR)
