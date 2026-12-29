#include <cmath>
#include <cstdio>
#include <cstring>

#include "../common/bench_logic.h"

namespace bench = aida::bench;
static int failures = 0;
#define CHECK(cond) do { if (!(cond)) { std::printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #cond); ++failures; } } while (0)

int main() {
    // 8.4 V pack -> midpoint 8.4 * 33/133 = 2.0842 V
    CHECK(std::fabs(bench::kDividerScale - 133.0f / 33.0f) < 1e-6f);
    CHECK(bench::packMillivoltsFromPinMillivolts(2084.2f) >= 8398 && bench::packMillivoltsFromPinMillivolts(2084.2f) <= 8402);
    // 6.8 V -> 1687.2 mV, 6.4 V -> 1588.0 mV
    CHECK(bench::packMillivoltsFromPinMillivolts(1687.2f) >= 6798 && bench::packMillivoltsFromPinMillivolts(1687.2f) <= 6802);
    CHECK(bench::packMillivoltsFromPinMillivolts(0.0f) == 0);
    CHECK(bench::packMillivoltsFromPinMillivolts(-5.0f) == 0);

    CHECK(bench::classifyPack(0) == bench::PackState::Absent);
    CHECK(bench::classifyPack(2999) == bench::PackState::Absent);
    CHECK(bench::classifyPack(6000) == bench::PackState::Stop);
    CHECK(bench::classifyPack(6400) == bench::PackState::Stop);
    CHECK(bench::classifyPack(6401) == bench::PackState::Warn);
    CHECK(bench::classifyPack(6800) == bench::PackState::Warn);
    CHECK(bench::classifyPack(6801) == bench::PackState::Ok);
    CHECK(bench::classifyPack(8400) == bench::PackState::Ok);
    CHECK(bench::classifyPack(8600) == bench::PackState::Ok);
    CHECK(bench::classifyPack(8601) == bench::PackState::Over);

    CHECK(bench::clampMotorDuty(0.2f) == 0.2f);
    CHECK(bench::clampMotorDuty(0.9f) == bench::kMotorMaxDuty);
    CHECK(bench::clampMotorDuty(-0.9f) == -bench::kMotorMaxDuty);
    CHECK(bench::clampMotorDuty(std::nanf("")) == 0.0f);
    CHECK(bench::clampMotorMs(0) == bench::kMotorDefaultMs);
    CHECK(bench::clampMotorMs(500) == 500);
    CHECK(bench::clampMotorMs(60000) == bench::kMotorMaxMs);

    CHECK(strcmp(bench::encoderDirection(0.2f, 300), "same_as_command") == 0);
    CHECK(strcmp(bench::encoderDirection(0.2f, -300), "opposite_to_command") == 0);
    CHECK(strcmp(bench::encoderDirection(-0.2f, -300), "same_as_command") == 0);
    CHECK(strcmp(bench::encoderDirection(-0.2f, 300), "opposite_to_command") == 0);
    CHECK(strcmp(bench::encoderDirection(0.2f, 5), "none") == 0);

    CHECK(bench::servoPulseUs(0.0f) == 1500);
    CHECK(bench::servoPulseUs(20.0f) == 1700);
    CHECK(bench::servoPulseUs(-20.0f) == 1300);
    CHECK(bench::servoPulseUs(90.0f) == 1700);
    CHECK(bench::servoPulseUs(-90.0f) == 1300);
    CHECK(bench::servoPulseUs(std::nanf("")) == 1500);

    CHECK(bench::clampToneHz(0) == 100);
    CHECK(bench::clampToneHz(1000) == 1000);
    CHECK(bench::clampToneHz(20000) == 4000);
    CHECK(bench::clampToneMs(0) == 500);
    CHECK(bench::clampToneMs(9999) == bench::kToneMaxMs);

    if (failures == 0) std::printf("bench_logic: all checks passed\n");
    return failures == 0 ? 0 : 1;
}
