import math

import numpy as np

from simulation.drive_architectures import (
    ActuatorGeometry,
    MagneticCoupling,
    architecture_specs,
    compare_architectures,
    evaluate_planar_run,
    magnetic_head_yaw_step,
    production_plant_params,
    shell_ground_yaw_resistance_nm,
    simulate_planar_waypoint,
    yaw_time_s,
)


def test_architecture_yaw_authority_matches_mechanism():
    plant = production_plant_params()
    specs = architecture_specs(plant, ActuatorGeometry())
    ground = shell_ground_yaw_resistance_nm(plant, ActuatorGeometry())

    assert specs["cross_omni"].planar_axis_torque_nm > 0.1
    assert specs["cross_omni"].yaw_torque_nm < ground
    assert not specs["cross_omni"].controlled_yaw
    assert specs["sphero_diff"].yaw_torque_nm > 5.0 * ground
    assert specs["sphero_diff"].controlled_yaw
    assert specs["pendulum"].yaw_torque_nm == 0.0


def test_holonomic_waypoint_is_finite_and_tracks():
    plant = production_plant_params()
    spec = architecture_specs(plant)["cross_omni"]
    run = simulate_planar_waypoint(
        spec,
        plant,
        (0.08, -0.04),
        move_duration_s=3.0,
        duration_s=4.2,
        sample_rate_hz=120.0,
    )
    metrics = evaluate_planar_run(run, plant, 0.03)

    assert metrics.final_position_error_mm < 1.0
    assert metrics.max_total_tilt_deg < 2.0
    assert metrics.max_acceleration_m_s2 < 0.08
    assert metrics.max_head_shear_n < 0.005


def test_yaw_time_is_torque_limited_and_infinite_without_torque():
    elapsed, peak = yaw_time_s(math.pi / 2.0, 0.0015, 0.08, 12.0)
    assert 0.2 < elapsed < 0.5
    assert peak < 12.0
    assert yaw_time_s(math.pi / 2.0, 0.0015, 0.0, 12.0)[0] == math.inf


def test_magnetic_yaw_nominal_pair_cannot_break_static_friction():
    coupling = MagneticCoupling()
    assert coupling.yaw_torque_nm(0.0) == 0.0
    assert coupling.yaw_torque_nm(math.radians(30.0)) > 0.0
    assert abs(coupling.yaw_torque_nm(math.radians(90.0))) < 1e-12
    result = magnetic_head_yaw_step(coupling)

    assert not result["followed"]
    assert result["stuck_fraction"] == 1.0
    assert result["final_head_yaw_deg"] == 0.0


def test_compare_architectures_outputs_all_rows():
    result = compare_architectures(move_duration_s=3.0)
    assert set(result["translation"]) == {"cross_omni", "sphero_diff", "pendulum"}
    assert np.isfinite(result["translation"]["cross_omni"]["metrics"]["task_time_s"])
    assert result["translation"]["sphero_diff"]["max_face_error_without_mast_yaw_deg"] > 20.0
    assert result["yaw_authority"]["cross_omni"]["turn_90_time_s"] == math.inf
    assert result["yaw_authority"]["sphero_diff"]["turn_90_time_s"] < 0.5
    assert not result["mast_yaw_head_follow"]["nominal_total_pair_r12mm"]["followed"]
