#include <unity.h>

#include <cstdint>

#include "aida/power_schedule.h"

using aida::power::PeakLoad;
using aida::power::PeakStartStatus;
using aida::power::PowerPeakArbiter;

namespace {

void test_capture_window_starts_and_ends_when_idle() {
    PowerPeakArbiter arbiter;

    TEST_ASSERT_EQUAL(PeakStartStatus::kStarted, arbiter.try_begin_camera_capture(100));
    TEST_ASSERT_TRUE(arbiter.active(PeakLoad::kCameraCapture));
    TEST_ASSERT_FALSE(arbiter.active(PeakLoad::kTofRanging));

    TEST_ASSERT_TRUE(arbiter.end_camera_capture(140));
    TEST_ASSERT_TRUE(arbiter.idle());
}

void test_tof_request_is_deferred_while_camera_capture_is_active() {
    PowerPeakArbiter arbiter;

    TEST_ASSERT_EQUAL(PeakStartStatus::kStarted, arbiter.try_begin_camera_capture(100));
    TEST_ASSERT_EQUAL(PeakStartStatus::kDeferred, arbiter.try_begin_tof_ranging(110));

    TEST_ASSERT_TRUE(arbiter.active(PeakLoad::kCameraCapture));
    TEST_ASSERT_FALSE(arbiter.active(PeakLoad::kTofRanging));
}

void test_camera_request_is_deferred_while_tof_ranging_is_active() {
    PowerPeakArbiter arbiter;

    TEST_ASSERT_EQUAL(PeakStartStatus::kStarted, arbiter.try_begin_tof_ranging(200));
    TEST_ASSERT_EQUAL(PeakStartStatus::kDeferred, arbiter.try_begin_camera_capture(210));

    TEST_ASSERT_TRUE(arbiter.active(PeakLoad::kTofRanging));
    TEST_ASSERT_FALSE(arbiter.active(PeakLoad::kCameraCapture));
}

void test_guard_gap_must_elapse_before_switching_peak_loads() {
    PowerPeakArbiter arbiter(20);

    TEST_ASSERT_EQUAL(PeakStartStatus::kStarted, arbiter.try_begin_camera_capture(100));
    TEST_ASSERT_TRUE(arbiter.end_camera_capture(140));

    TEST_ASSERT_EQUAL(PeakStartStatus::kDeferred, arbiter.try_begin_tof_ranging(159));
    TEST_ASSERT_FALSE(arbiter.active(PeakLoad::kTofRanging));
    TEST_ASSERT_EQUAL(PeakStartStatus::kStarted, arbiter.try_begin_tof_ranging(160));
}

void test_guard_gap_applies_in_both_directions() {
    PowerPeakArbiter arbiter(20);

    TEST_ASSERT_EQUAL(PeakStartStatus::kStarted, arbiter.try_begin_tof_ranging(500));
    TEST_ASSERT_TRUE(arbiter.end_tof_ranging(520));

    TEST_ASSERT_EQUAL(PeakStartStatus::kDeferred, arbiter.try_begin_camera_capture(539));
    TEST_ASSERT_EQUAL(PeakStartStatus::kStarted, arbiter.try_begin_camera_capture(540));
}

void test_guard_gap_comparison_survives_millis_wraparound() {
    PowerPeakArbiter arbiter(20);
    constexpr std::uint32_t end_ms = 0xFFFFFFF5u;

    TEST_ASSERT_EQUAL(PeakStartStatus::kStarted, arbiter.try_begin_camera_capture(end_ms - 10));
    TEST_ASSERT_TRUE(arbiter.end_camera_capture(end_ms));

    TEST_ASSERT_EQUAL(PeakStartStatus::kDeferred, arbiter.try_begin_tof_ranging(end_ms + 19));
    TEST_ASSERT_EQUAL(PeakStartStatus::kStarted, arbiter.try_begin_tof_ranging(end_ms + 20));
}

void test_repeated_request_reports_already_active_not_deferred() {
    PowerPeakArbiter arbiter;

    TEST_ASSERT_EQUAL(PeakStartStatus::kStarted, arbiter.try_begin_camera_capture(100));
    TEST_ASSERT_EQUAL(PeakStartStatus::kAlreadyActive, arbiter.try_begin_camera_capture(110));
    TEST_ASSERT_TRUE(arbiter.active(PeakLoad::kCameraCapture));
}

void test_mismatched_end_does_not_clear_active_window() {
    PowerPeakArbiter arbiter;

    TEST_ASSERT_EQUAL(PeakStartStatus::kStarted, arbiter.try_begin_camera_capture(100));
    TEST_ASSERT_FALSE(arbiter.end_tof_ranging(110));
    TEST_ASSERT_TRUE(arbiter.active(PeakLoad::kCameraCapture));
    TEST_ASSERT_EQUAL(PeakStartStatus::kDeferred, arbiter.try_begin_tof_ranging(111));
}

void run_power_schedule_tests() {
    RUN_TEST(test_capture_window_starts_and_ends_when_idle);
    RUN_TEST(test_tof_request_is_deferred_while_camera_capture_is_active);
    RUN_TEST(test_camera_request_is_deferred_while_tof_ranging_is_active);
    RUN_TEST(test_guard_gap_must_elapse_before_switching_peak_loads);
    RUN_TEST(test_guard_gap_applies_in_both_directions);
    RUN_TEST(test_guard_gap_comparison_survives_millis_wraparound);
    RUN_TEST(test_repeated_request_reports_already_active_not_deferred);
    RUN_TEST(test_mismatched_end_does_not_clear_active_window);
}

}  // namespace

int main(int argc, char** argv) {
    (void)argc;
    (void)argv;
    UNITY_BEGIN();
    run_power_schedule_tests();
    return UNITY_END();
}
