CXX ?= g++
CXXFLAGS ?= -std=c++17 -O2 -Wall -Wextra -Werror -pedantic
CPPFLAGS ?= -Icore -I../head/lib/aida_core/include
BUILD_DIR := build
CORE_SOURCES := $(filter-out core/control_constants.h core/head_link_receiver.cpp,$(wildcard core/*.cpp))
HEAD_CODEC_SOURCES := ../head/lib/aida_core/src/crc.cpp ../head/lib/aida_core/src/protocol.cpp ../head/lib/aida_core/src/camera_stream.cpp
TEST_SOURCES := $(filter-out tests/test_head_link_receiver.cpp,$(wildcard tests/*.cpp))
TEST_BINARY := $(BUILD_DIR)/body_tests
SANITIZED_TEST_BINARY := $(BUILD_DIR)/body_tests_sanitized
LINK_CORE_SOURCES := core/head_link_receiver.cpp $(HEAD_CODEC_SOURCES)
LINK_TEST_SOURCES := tests/test_head_link_receiver.cpp
LINK_TEST_BINARY := $(BUILD_DIR)/head_link_tests
SANITIZED_LINK_TEST_BINARY := $(BUILD_DIR)/head_link_tests_sanitized
LINK_HEADERS := core/head_link_receiver.h $(wildcard ../head/lib/aida_core/include/aida/*.h)

.PHONY: test test-sanitized clean check-generated

test: $(TEST_BINARY) $(LINK_TEST_BINARY)
	./$(TEST_BINARY)
	./$(LINK_TEST_BINARY)

$(LINK_TEST_BINARY): $(LINK_CORE_SOURCES) $(LINK_TEST_SOURCES) $(LINK_HEADERS)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(LINK_CORE_SOURCES) $(LINK_TEST_SOURCES) -o $@

$(TEST_BINARY): $(CORE_SOURCES) $(TEST_SOURCES) $(wildcard core/*.h)
	mkdir -p $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(CORE_SOURCES) $(TEST_SOURCES) -o $@

test-sanitized: $(SANITIZED_TEST_BINARY) $(SANITIZED_LINK_TEST_BINARY)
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
