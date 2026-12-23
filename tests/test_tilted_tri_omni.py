import numpy as np
import pytest

from simulation.model import PhysicalParameters
from simulation.tilted_tri_omni import (
    TriOmniActuator,
    allocate_sphere_torque,
    compare_tilted_tri_omni,
    diff_drive_rated_center_speed_m_s,
    directional_torque_capacity_nm,
    forward_kinematics,
    liquid_ballast_metrics,
    pure_axis_force_ratios,
    rated_center_speed_m_s,
    simulate_tri_forward,
    torque_jacobian,
    tri_wheel_layout,
)


def test_layout_is_120_degree_45_degree_and_actuation_rank_three():
    wheels = tri_wheel_layout()
    assert len(wheels) == 3
    normals = [wheel.normal for wheel in wheels]
    for left, right in zip(normals, normals[1:] + normals[:1], strict=True):
        assert np.dot(left, right) == pytest.approx(0.25)
        assert (left[0] * right[0] + left[2] * right[2]) / 0.5 == pytest.approx(-0.5)
    for wheel in wheels:
        assert np.dot(wheel.normal, wheel.axle) < 1e-12
        assert np.linalg.norm(wheel.rolling) == 1.0
        assert abs(wheel.rolling[1]) < 1e-12
    assert np.linalg.matrix_rank(torque_jacobian()) == 3


def test_forward_force_and_speed_pattern_are_physically_consistent():
    forces = pure_axis_force_ratios(0.0)
    assert abs(forces[0]) < 1e-12
    assert forces[1] < 0.0
    assert forces[2] > 0.0
    assert abs(forces[1] + forces[2]) < 1e-12

    speeds = forward_kinematics(0.0)["normalized_wheel_speeds"]
    assert abs(speeds[0]) < 1e-12
    assert speeds[1] == -1.0
    assert speeds[2] == pytest.approx(1.0)

    actuator = TriOmniActuator()
    plant = PhysicalParameters()
    capacity = directional_torque_capacity_nm(actuator, plant.internal_mass_kg, 0.0)
    assert 0.15 < capacity < 0.21
    assert rated_center_speed_m_s(actuator) > 0.5
    assert diff_drive_rated_center_speed_m_s(actuator) == pytest.approx(0.31199265)


def test_allocation_preserves_zero_yaw_and_saturates_per_wheel():
    actuator = TriOmniActuator()
    plant = PhysicalParameters()
    allocation = allocate_sphere_torque(actuator, plant.internal_mass_kg, 0.02, 0.0)
    assert not allocation.saturated
    assert allocation.sphere_torque_xyz_nm[0] == pytest.approx(0.02)
    assert abs(allocation.sphere_torque_xyz_nm[1]) < 1e-12

    saturated = allocate_sphere_torque(actuator, plant.internal_mass_kg, 1.0, 0.0)
    assert saturated.saturated
    assert np.max(np.abs(saturated.wheel_forces_n)) <= actuator.force_limit_n(plant.internal_mass_kg) + 1e-12


def test_forward_closed_loop_tracks_without_lateral_motion():
    actuator = TriOmniActuator()
    plant = PhysicalParameters()
    run = simulate_tri_forward(
        plant,
        actuator,
        move_duration_s=3.0,
        duration_s=4.2,
        sample_rate_hz=120.0,
    )
    forward_error = abs(run.target_xz_m[0] - run.state[-1, 0])
    assert forward_error < 0.001
    assert np.max(np.abs(run.state[:, 4])) < 1e-9
    assert not np.any(run.saturated)
    assert np.max(np.abs(run.motor_torques_nm)) < 0.008


def test_comparison_contains_head_safe_and_liquid_numbers():
    result = compare_tilted_tri_omni()
    tri = result["tri_omni"]
    assert tri["forward_runs"]["normal_1p5s"]["metrics"]["tracks_forward"]
    head_safe = tri["forward_runs"]["head_safe_4s"]["metrics"]
    assert head_safe["max_speed_m_s"] < 0.055
    assert head_safe["max_acceleration_m_s2"] < 0.06
    assert tri["torque_capacity"]["min_nm"] < result["production_diff"]["torque_capacity_nm"]
    assert tri["torque_capacity"]["min_over_max"] == pytest.approx(np.sqrt(3.0) / 2.0, abs=0.001)
    liquid = result["liquid_ballast"]
    assert liquid["max_static_torque_mnm"] == liquid_ballast_metrics(PhysicalParameters())["max_static_torque_mnm"]
    assert liquid["max_static_torque_mnm"] == pytest.approx(2.801736)
    assert liquid["system_cg_shift_mm"] == pytest.approx(0.312077, abs=1e-6)
    assert liquid["fraction_of_30mnm_drive_budget"] < 0.1
