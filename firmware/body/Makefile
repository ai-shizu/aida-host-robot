CXX ?= g++
CXXFLAGS ?= -std=c++17 -O2 -Wall -Wextra -Werror -pedantic
CPPFLAGS ?= -Icore
ARDUINOJSON_INCLUDE := $(firstword $(wildcard .pio/libdeps/*/ArduinoJson/src))
COMPILE_GOALS := $(filter-out clean check-generated,$(MAKECMDGOALS))
ifeq ($(MAKECMDGOALS),)
COMPILE_GOALS := test
endif
ifneq ($(COMPILE_GOALS),)
ifeq ($(ARDUINOJSON_INCLUDE),)
$(error ArduinoJson headers not found; install PlatformIO, then run `python3 -m platformio pkg install --project-dir . --environment esp32-s3-devkitc-1-diff` from firmware/body)
endif
CPPFLAGS += -isystem $(ARDUINOJSON_INCLUDE)
endif
BUILD_DIR := build
CORE_SOURCES := $(filter-out core/control_constants.h,$(wildcard core/*.cpp))
TEST_SOURCES := $(wildcard tests/*.cpp)
TEST_BINARY := $(BUILD_DIR)/body_tests
SANITIZED_TEST_BINARY := $(BUILD_DIR)/body_tests_sanitized

.PHONY: test test-sanitized clean check-generated

test: $(TEST_BINARY)
	./$(TEST_BINARY)

$(TEST_BINARY): $(CORE_SOURCES) $(TEST_SOURCES) $(wildcard core/*.h)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(CORE_SOURCES) $(TEST_SOURCES) -o $@

test-sanitized: $(SANITIZED_TEST_BINARY)
	ASAN_OPTIONS=detect_leaks=1 ./$(SANITIZED_TEST_BINARY)

$(SANITIZED_TEST_BINARY): $(CORE_SOURCES) $(TEST_SOURCES) $(wildcard core/*.h)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) -std=c++17 -O1 -g -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -fno-omit-frame-pointer -Wno-maybe-uninitialized $(CORE_SOURCES) $(TEST_SOURCES) -o $@

check-generated:
	python3 ../../scripts/sync_body_control_constants.py --check

clean:
	rm -rf $(BUILD_DIR)
