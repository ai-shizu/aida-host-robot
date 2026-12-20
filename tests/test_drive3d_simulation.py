from __future__ import annotations

import os

import mujoco
import numpy as np
import pytest

import simulation.drive3d.runtime as drive3d_runtime
from scripts.probe_diff_drive_contact_geometry import (
    contact_geometry_audit,
    inner_bead_surface_audit,
    run_case,
)
from scripts.validate_diff_drive_head_retention import operational_metrics
from simulate_drive3d import resolve_duration_s
from simulation.drive3d.config import DEFAULT_PARAMETERS, MAGNET_SPECS, magnet_gap_force_scale
from simulation.drive3d.firmware import BodyControllerBridge
from simulation.drive3d.mjcf import generate_mjcf, wheel_geometry
from simulation.drive3d.runtime import Drive3DSimulator


def test_standard_sweep_duration_includes_post_startup_travel() -> None:
    startup_s = DEFAULT_PARAMETERS.controller_head_retention_startup_time_s
    release_s = DEFAULT_PARAMETERS.controller_head_retention_release_time_s
    kwargs = {"startup_time_s": startup_s, "release_time_s": release_s}
    assert resolve_duration_s(None, sweep=True, fast=False, **kwargs) == pytest.approx(startup_s + release_s + 2.0)
    assert resolve_duration_s(None, sweep=False, fast=False, **kwargs) == pytest.approx(2.0)
    assert resolve_duration_s(1.0, sweep=True, fast=False, **kwargs) == pytest.approx(1.0)
    assert resolve_duration_s(None, sweep=True, fast=True, **kwargs) == pytest.approx(0.35)


def test_command_change_is_sent_once(monkeypatch: pytest.MonkeyPatch) -> None:
    velocity_calls = []

    class FakeBridge:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def __enter__(self) -> FakeBridge:
            return self

        def __exit__(self, *_args: object) -> None:
            pass

        def reset(self) -> None:
            pass

        def set_velocity(self, x: float, y: float) -> None:
            velocity_calls.append((x, y))

        def update(self, *_args: object) -> np.ndarray:
            return np.zeros(27, dtype=np.float32)

    monkeypatch.setattr(drive3d_runtime, "BodyControllerBridge", FakeBridge)
    params = DEFAULT_PARAMETERS.with_overrides(
        drive_layout="differential2",
        traction_effectiveness=0.0,
        inner_bead_count=64,
        settle_time_s=0.0,
    )
    simulator = Drive3DSimulator(params, seed=0)
    simulator.run(
        0.2,
        velocity_command_xy=(0.5, 0.0),
        command_change_time_s=0.1,
        command_after_xy=(0.0, 0.0),
    )

    assert velocity_calls == [(0.5, 0.0), (0.0, 0.0)]


def test_drive3d_model_loads_with_production_geometry() -> None:
    model = mujoco.MjModel.from_xml_string(generate_mjcf(DEFAULT_PARAMETERS))
    assert model.nbody == 8
    assert model.nu == 4
    assert model.npair == 4
    wheels = wheel_geometry(DEFAULT_PARAMETERS)
    assert len(wheels) == 4
    assert np.allclose(wheels[0]["axle"], -wheels[1]["axle"])
    assert np.allclose(wheels[2]["axle"], -wheels[3]["axle"])
    assert np.isclose(float(np.dot(wheels[0]["axle"], wheels[2]["axle"])), 0.0)
    assert np.isclose(DEFAULT_PARAMETERS.inner_radius_m, 0.0725)
    assert np.isclose(abs(float(wheels[0]["sphere_relative"][2])), 0.00928, atol=0.0002)


def test_wheel_allocation_hinge_and_encoder_signs_match_drive_axes() -> None:
    wheels = wheel_geometry(DEFAULT_PARAMETERS)
    assert [wheel["angle_deg"] for wheel in wheels] == [0.0, 180.0, 90.0, 270.0]
    assert np.allclose(wheels[0]["axle"], [0.0, 1.0, 0.0])
    assert np.allclose(wheels[1]["axle"], [0.0, -1.0, 0.0])
    assert np.allclose(wheels[2]["axle"], [1.0, 0.0, 0.0])
    assert np.allclose(wheels[3]["axle"], [-1.0, 0.0, 0.0])

    params = DEFAULT_PARAMETERS.with_overrides(encoder_noise_rad_s=0.0)
    simulator = Drive3DSimulator(params, seed=2)
    simulator.reset()
    qpos = np.array(simulator.data.qpos, copy=True)
    qvel = np.zeros(simulator.model.nv)

    x_traction, x_actuator_torque, _ = simulator.traction_state(qpos, qvel, np.array([1.0, 1.0, 0.0, 0.0]))
    assert np.all(x_actuator_torque[:2] > 0.0)
    assert x_traction[4] > 0.0  # positive torque about +y rolls the sphere toward +x
    assert abs(x_traction[3]) < 1e-12

    y_traction, y_actuator_torque, _ = simulator.traction_state(qpos, qvel, np.array([0.0, 0.0, 1.0, 1.0]))
    assert np.all(y_actuator_torque[2:] > 0.0)
    assert y_traction[3] < 0.0  # negative torque about +x rolls the sphere toward +y
    assert abs(y_traction[4]) < 1e-12

    shell_qvel = qvel.copy()
    shell_qvel[simulator.qveladr["shell"]] = 0.1
    _accel, _gyro, _imu_valid, wheel_speed = simulator.sensor_sample(qpos, shell_qvel)
    assert wheel_speed[0] > 0.0
    assert wheel_speed[1] > 0.0

    shell_qvel = qvel.copy()
    shell_qvel[simulator.qveladr["shell"] + 1] = 0.1
    _accel, _gyro, _imu_valid, wheel_speed = simulator.sensor_sample(qpos, shell_qvel)
    assert wheel_speed[2] > 0.0
    assert wheel_speed[3] > 0.0


def test_differential2_model_loads_with_pr34_geometry() -> None:
    params = DEFAULT_PARAMETERS.with_overrides(drive_layout="differential2")
    model = mujoco.MjModel.from_xml_string(generate_mjcf(params))
    assert model.nbody == 6
    assert model.nu == 2
    assert model.pair_dim[0] == 6
    assert np.allclose(model.pair_friction[0], [0.9, 0.9, 0.01, 0.001, 0.001])
    wheels = wheel_geometry(params)
    assert len(wheels) == 2
    assert np.isclose(float(wheels[0]["position"][1]), 0.025)
    assert np.isclose(float(wheels[1]["position"][1]), -0.025)
    assert np.isclose(float(wheels[0]["position"][0]), 0.0065)
    assert np.isclose(float(wheels[1]["position"][0]), -0.0065)
    assert np.allclose(wheels[0]["axle"], wheels[1]["axle"])
    assert np.allclose(wheels[0]["axle"], [0.0, 1.0, 0.0])
    assert np.isclose(params.active_wheel_radius_m, 0.016)
    # Both wheels touch the lower inner shell, unlike the cross layout's
    # near-equatorial contact elevation.
    assert wheels[0]["sphere_relative"][2] < -0.05


def test_differential2_contact_geometry_matches_cad_envelope() -> None:
    params = DEFAULT_PARAMETERS.with_overrides(drive_layout="differential2")
    model = mujoco.MjModel.from_xml_string(generate_mjcf(params))

    for wheel in range(2):
        names = [
            mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_GEOM, geom_id)
            for geom_id in range(model.ngeom)
            if (mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_GEOM, geom_id) or "").startswith(f"wheel_{wheel}_contact")
        ]
        assert names == [f"wheel_{wheel}_contact_center"]
        geom_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, names[0])
        assert model.geom_type[geom_id] == mujoco.mjtGeom.mjGEOM_CYLINDER
        assert model.geom_size[geom_id, 0] == pytest.approx(0.016)
        assert model.geom_size[geom_id, 1] == pytest.approx(params.differential_wheel_half_width_m)
        assert abs(model.geom_pos[geom_id, 2]) + model.geom_size[geom_id, 1] <= params.differential_wheel_half_width_m + 1e-9
        assert model.geom_solref[geom_id, 0] == pytest.approx(params.internal_contact_time_constant_s)

    spec = params.magnet_spec
    center_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "mast_cap_center")
    assert model.geom_type[center_id] == mujoco.mjtGeom.mjGEOM_BOX
    assert model.geom_size[center_id, 0] == pytest.approx((spec.cap_length_m - spec.cap_width_m) / 2.0)
    assert model.geom_size[center_id, 1] == pytest.approx(spec.cap_width_m / 2.0)
    for sign, name in ((1.0, "mast_cap_xpos"), (-1.0, "mast_cap_xneg")):
        geom_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, name)
        assert model.geom_type[geom_id] == mujoco.mjtGeom.mjGEOM_CYLINDER
        assert model.geom_size[geom_id, 0] == pytest.approx(spec.cap_width_m / 2.0)
        assert model.geom_size[geom_id, 1] == pytest.approx(spec.cap_height_m / 2.0)
        assert model.geom_pos[geom_id, 0] == pytest.approx(sign * (spec.cap_length_m - spec.cap_width_m) / 2.0)


def test_cross4_mast_cap_keeps_box_end_approximation() -> None:
    model = mujoco.MjModel.from_xml_string(generate_mjcf(DEFAULT_PARAMETERS))
    for name in ("mast_cap_xpos", "mast_cap_xneg"):
        geom_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, name)
        assert model.geom_type[geom_id] == mujoco.mjtGeom.mjGEOM_BOX


def test_differential2_contact_compliance_overrides_reach_mjcf() -> None:
    params = DEFAULT_PARAMETERS.with_overrides(
        drive_layout="differential2",
        differential_tire_contact_half_width_m=0.0025,
        differential_tire_radial_compression_m=0.0002,
        internal_contact_time_constant_s=0.05,
        mast_cap_friction=0.12,
    )
    nominal = DEFAULT_PARAMETERS.with_overrides(drive_layout="differential2")
    model = mujoco.MjModel.from_xml_string(generate_mjcf(params))
    wheel_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "wheel_0_contact_center")
    cap_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "mast_cap_center")
    bead_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "inner_bead_0")
    assert model.geom_size[wheel_id, 1] == pytest.approx(0.0025)
    assert model.geom_solref[wheel_id, 0] == pytest.approx(0.05)
    assert model.geom_solref[cap_id, 0] == pytest.approx(0.05)
    assert model.geom_priority[cap_id] == 1
    assert model.geom_friction[cap_id, 0] == pytest.approx(0.12)
    assert model.geom_solref[bead_id, 0] == pytest.approx(0.05)
    assert wheel_geometry(params)[0]["sphere_relative"][2] == pytest.approx(
        wheel_geometry(nominal)[0]["sphere_relative"][2] - 0.0002
    )


def test_geom_priority_controls_low_friction_contact_mixing() -> None:
    xml = """
    <mujoco>
      <worldbody>
        <geom name="floor" type="plane" pos="0 0 0" size="1 1 0.1" friction="0.5 0.01 0.001"/>
        <body name="ball" pos="0 0 0.0099">
          <freejoint/>
          <geom name="ball" type="sphere" size="0.01" friction="0.1 0.01 0.001" priority="1"/>
        </body>
      </worldbody>
    </mujoco>
    """
    model = mujoco.MjModel.from_xml_string(xml)
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)
    assert data.ncon == 1
    assert data.contact.friction[0][0] == pytest.approx(0.1)


def test_stop_performance_is_marked_unevaluable_when_detached_first() -> None:
    base = {
        "time_s": np.array([0.0, 1.0, 2.0, 3.0]),
        "shell_xyz_m": np.zeros((4, 3)),
        "shell_velocity_xy_m_s": np.zeros((4, 2)),
        "roll_pitch_rad": np.zeros((4, 2)),
        "head_lateral_m": np.zeros(4),
    }
    early = dict(base, head_detached=np.array([False, True, True, True]))
    late = dict(base, head_detached=np.array([False, False, False, True]))
    early_metrics = operational_metrics(early, 2.0, 2.0)
    late_metrics = operational_metrics(late, 2.0, 2.0)
    assert early_metrics["startup_retained"] is False
    assert early_metrics["detached_before_stop_command"] is True
    assert early_metrics["stop_performance_evaluable"] is False
    assert late_metrics["startup_retained"] is True
    assert late_metrics["detached_before_stop_command"] is False
    assert late_metrics["stop_performance_evaluable"] is True

    truncated = {
        "time_s": np.array([0.0, 1.0, 2.0]),
        "shell_xyz_m": np.zeros((3, 3)),
        "shell_velocity_xy_m_s": np.zeros((3, 2)),
        "roll_pitch_rad": np.zeros((3, 2)),
        "head_lateral_m": np.zeros(3),
        "head_detached": np.zeros(3, dtype=bool),
    }
    truncated_metrics = operational_metrics(truncated, 2.0, 2.0)
    assert truncated_metrics["post_stop_observation_s"] == pytest.approx(0.0)
    assert truncated_metrics["stop_performance_evaluable"] is False

    borderline = {
        "time_s": np.array([0.0, 1.0, 2.0, 2.4999999999999996]),
        "shell_xyz_m": np.zeros((4, 3)),
        "shell_velocity_xy_m_s": np.zeros((4, 2)),
        "roll_pitch_rad": np.zeros((4, 2)),
        "head_lateral_m": np.zeros(4),
        "head_detached": np.zeros(4, dtype=bool),
    }
    borderline_metrics = operational_metrics(borderline, 2.0, 2.0)
    assert borderline_metrics["post_stop_observation_s"] == pytest.approx(0.5)
    assert borderline_metrics["stop_performance_evaluable"] is True

    shell = np.zeros((6, 3))
    shell[:, 0] = [0.0, 0.0, 0.0, 1.0, 3.0, 6.0]
    shell_velocity = np.zeros((6, 2))
    shell_velocity[:, 0] = [0.0, 0.0, 1.0, 2.0, 99.0, 100.0]
    detached_mid_stop = {
        "time_s": np.array([0.0, 1.0, 2.0, 3.0, 4.0, 5.0]),
        "shell_xyz_m": shell,
        "shell_velocity_xy_m_s": shell_velocity,
        "roll_pitch_rad": np.zeros((6, 2)),
        "head_lateral_m": np.zeros(6),
        "head_detached": np.array([False, False, False, False, True, True]),
    }
    detached_mid_metrics = operational_metrics(detached_mid_stop, 2.0, 2.0)
    assert detached_mid_metrics["path_after_stop_command_mm"] == pytest.approx(6000.0)
    assert detached_mid_metrics["path_after_stop_while_attached_mm"] == pytest.approx(3000.0)
    assert detached_mid_metrics["net_displacement_after_stop_while_attached_mm"] == pytest.approx(3000.0)
    assert detached_mid_metrics["post_detach_path_after_stop_command_mm"] == pytest.approx(3000.0)
    assert detached_mid_metrics["attached_post_stop_observation_s"] == pytest.approx(2.0)
    assert detached_mid_metrics["max_speed_after_stop_while_attached_m_s"] == pytest.approx(2.0)
    assert detached_mid_metrics["mean_speed_after_stop_while_attached_m_s"] == pytest.approx(1.5)
    assert detached_mid_metrics["final_speed_while_attached_m_s"] == pytest.approx(2.0)


def test_inner_bead_surface_audit_quantifies_discretization_gap() -> None:
    coarse = inner_bead_surface_audit(DEFAULT_PARAMETERS.with_overrides(inner_bead_count=3072), sample_count=4096)
    fine = inner_bead_surface_audit(DEFAULT_PARAMETERS.with_overrides(inner_bead_count=12288), sample_count=4096)

    assert coarse["covered_fraction"] == pytest.approx(1.0)
    assert 1.5 < coarse["max_radial_gap_mm"] < 3.0
    assert 0.0 < fine["max_radial_gap_mm"] < coarse["max_radial_gap_mm"] / 2.0
    assert contact_geometry_audit(256)["inner_bead_surface"]["bead_count"] == 256


def test_contact_geometry_probe_smoke() -> None:
    audit = contact_geometry_audit()
    assert audit["continuous_sphere_capsule_pitch_onset_deg"] == pytest.approx(4.865, abs=0.01)
    result = run_case((0.0035, 0.02, 0.001, 1.0, 0.0, 1, 0.2, 0.1, 256))
    undriven = run_case((0.0035, 0.02, 0.001, 1.0, 0.0, 1, 0.0, 0.1, 256))
    assert result["duration_s"] == pytest.approx(0.2)
    assert np.isfinite(result["x_final_mm"])
    assert result["wheel_normal_after_settle_n"] == pytest.approx(undriven["wheel_normal_after_settle_n"])
    assert result["cap_normal_after_settle_n"] == pytest.approx(undriven["cap_normal_after_settle_n"])
    assert result["contact_penetration_after_settle_mm"] == pytest.approx(undriven["contact_penetration_after_settle_mm"])
    assert result["max_contact_penetration_mm"] >= result["contact_penetration_after_settle_mm"]


def test_differential2_traction_rolls_forward_and_steers_in_yaw() -> None:
    params = DEFAULT_PARAMETERS.with_overrides(drive_layout="differential2", encoder_noise_rad_s=0.0)
    simulator = Drive3DSimulator(params, seed=7)
    simulator.reset()
    qpos = np.array(simulator.data.qpos, copy=True)
    qvel = np.zeros(simulator.model.nv)

    forward_traction, forward_torque, _ = simulator.traction_state(qpos, qvel, np.array([1.0, 1.0]))
    assert np.all(forward_torque > 0.0)
    assert forward_traction[4] > 0.0  # positive torque about +y rolls the sphere toward +x
    assert abs(forward_traction[3]) < 1e-12
    assert abs(forward_traction[11]) < 1e-9  # symmetric drive produces no yaw torque

    yaw_traction, yaw_torque, _ = simulator.traction_state(qpos, qvel, np.array([-1.0, 1.0]))
    assert yaw_torque[0] < 0.0 < yaw_torque[1]
    assert yaw_traction[11] > 0.0  # right wheel faster than left steers the cart toward +yaw
    assert abs(yaw_traction[4]) < 1e-9  # pure yaw produces no net forward torque

    shell_qvel = qvel.copy()
    shell_qvel[simulator.qveladr["shell"]] = 0.1
    _accel, _gyro, _imu_valid, wheel_speed = simulator.sensor_sample(qpos, shell_qvel)
    assert wheel_speed[0] > 0.0
    assert wheel_speed[1] > 0.0
    assert wheel_speed[2] == 0.0
    assert wheel_speed[3] == 0.0


def test_firmware_bridge_differential2_allocates_only_two_wheels() -> None:
    with BodyControllerBridge(
        head_retention_startup_time_s=0.0,
        head_retention_torque_ramp_s=0.0,
        head_retention_acceleration_limit_m_s2=0.0,
        head_retention_speed_limit_m_s=0.0,
        head_retention_torque_limit_nm=0.0,
        head_retention_position_gain_scale=1.0,
        head_retention_velocity_gain_scale=1.0,
        head_retention_tilt_gain_scale=1.0,
        head_retention_tilt_rate_gain_scale=1.0,
        head_retention_centering_x_gain_m_s_per_rad=0.0,
        head_retention_centering_y_gain_m_s_per_rad=0.0,
        drive_layout="differential2",
    ) as controller:
        controller.set_velocity(0.5, 0.0)
        output = controller.update(
            0,
            np.array([0.0, 0.0, 9.81]),
            np.zeros(3),
            True,
            np.zeros(4),
            True,
            0.005,
        )
    assert output[0] > 0.0  # left wheel target speed
    assert output[1] > 0.0  # right wheel target speed
    assert output[2] == 0.0
    assert output[3] == 0.0
    assert output[6] == 0.0  # unpopulated motor slots receive no duty
    assert output[7] == 0.0


def test_drive3d_tilt_damping_defaults_to_zero() -> None:
    assert DEFAULT_PARAMETERS.controller_head_retention_tilt_damping_x_gain_m_per_rad == 0.0
    assert DEFAULT_PARAMETERS.controller_head_retention_tilt_damping_y_gain_m_per_rad == 0.0


def test_firmware_bridge_passes_differential_tilt_damping() -> None:
    kwargs = dict(
        encoder_stall_fault=False,
        head_retention_startup_time_s=0.0,
        head_retention_torque_ramp_s=0.0,
        head_retention_centering_x_gain_m_s_per_rad=0.0,
        head_retention_centering_y_gain_m_s_per_rad=0.0,
        drive_layout="differential2",
    )
    imu = np.array([0.0, 0.0, 9.81])
    gyro = np.array([0.0, 1.0, 0.0])
    with BodyControllerBridge(
        head_retention_tilt_damping_x_gain_m_per_rad=0.0, **kwargs
    ) as undamped, BodyControllerBridge(**kwargs) as default, BodyControllerBridge(
        head_retention_tilt_damping_x_gain_m_per_rad=0.10, **kwargs
    ) as damped:
        for step in range(200):
            undamped_output = undamped.update(step * 5000, imu, gyro, True, np.zeros(4), True, 0.005)
            default_output = default.update(step * 5000, imu, gyro, True, np.zeros(4), True, 0.005)
            damped_output = damped.update(step * 5000, imu, gyro, True, np.zeros(4), True, 0.005)
    assert damped_output[0] < undamped_output[0] - 1.0
    assert damped_output[1] < undamped_output[1] - 1.0
    assert np.allclose(default_output, undamped_output)


def test_closed_loop_differential2_is_finite_upright_and_keeps_head() -> None:
    params = DEFAULT_PARAMETERS.with_overrides(
        drive_layout="differential2",
        controller_head_retention_startup_time_s=0.0,
        controller_head_retention_torque_ramp_s=0.0,
    )
    simulator = Drive3DSimulator(params, seed=8)
    log, metrics = simulator.run(0.5, velocity_command_xy=(0.5, 0.0))
    arrays = log.arrays()
    assert metrics["finite"]
    assert metrics["upright"]
    assert not metrics["head_detached_final"]
    assert metrics["head_detach_count"] == 0
    assert metrics["max_abs_duty"] > 0.0
    assert metrics["chassis_min_z_m"] > 0.02
    assert arrays["qpos"].shape[1] == simulator.model.nq
    assert arrays["motor_duty"].shape[1] == 4  # fixed ABI width; slots 2/3 stay zero
    assert np.allclose(arrays["motor_duty"][:, 2:], 0.0)


def test_differential2_contact_constant_spin_does_not_sustain_travel() -> None:
    """Pure contact physics validation: constant forward wheel spin starts in
    the correct direction but is a bounded transient in the corrected model,
    not sustained travel. This is a purchase-blocking plant limitation, not a
    passing controller requirement."""
    import mujoco

    params = DEFAULT_PARAMETERS.with_overrides(
        drive_layout="differential2",
        traction_effectiveness=0.0,
        shell_floor_rolling_friction=0.001,
    )
    model = mujoco.MjModel.from_xml_string(generate_mjcf(params))
    data = mujoco.MjData(model)
    x_early = None
    x_peak = 0.0
    for step in range(12000):
        data.ctrl[:] = [10.0, 10.0]
        mujoco.mj_step(model, data)
        x = float(data.qpos[0])
        x_peak = max(x_peak, x)
        if step == 1999:
            x_early = x
    x_final = float(data.qpos[0])
    assert x_early is not None
    assert x_early > 0.005  # forward direction is correct after 2 s
    assert x_peak > 0.008
    assert x_final < x_peak - 0.002  # the transient reverses instead of sustaining travel

    mujoco.mj_resetData(model, data)
    for _step in range(2000):
        data.ctrl[:] = [-10.0, -10.0]
        mujoco.mj_step(model, data)
    x_reverse = float(data.qpos[0])
    assert x_reverse < -0.003  # equal negative wheel speeds drive reverse
    assert abs(float(data.qpos[1])) < abs(x_reverse)


def test_phi15_magnetic_force_curve_matches_design_points() -> None:
    spec = MAGNET_SPECS["b15x3"]
    nominal = spec.measured_nominal_force_n
    power = DEFAULT_PARAMETERS.magnet_gap_power
    assert np.isclose(nominal * magnet_gap_force_scale(spec, 0.01801, power), 1.01, rtol=1e-6)
    assert nominal * magnet_gap_force_scale(spec, 0.01201, power) > nominal
    assert np.interp(
        [0.0, 0.005, 0.010, 0.015, 0.020],
        DEFAULT_PARAMETERS.magnet_lateral_offsets_m,
        DEFAULT_PARAMETERS.magnet_lateral_forces_n,
    ).tolist() == [0.0, 0.19, 0.30, 0.34, 0.36]


def test_phi20_comparison_uses_updated_dummy_gap_and_force() -> None:
    spec = MAGNET_SPECS["a20x5"]
    assert spec.total_gap_m == pytest.approx(0.019497200150442076)
    assert spec.measured_nominal_force_n == pytest.approx(4.03)


def test_small_head_offsets_have_continuous_magnetic_restoring_force() -> None:
    params = DEFAULT_PARAMETERS
    simulator = Drive3DSimulator(params, seed=6)
    identity = np.array([1.0, 0.0, 0.0, 0.0])

    def shear_at(offset_m: float) -> float:
        anchor_z = params.mast_magnet_anchor_above_chassis_origin_m
        head_xyz = np.array([offset_m, 0.0, anchor_z + params.head_magnet_face_below_com_m])
        force_head, _force_chassis, _torque_chassis, _torque_head, lateral, _gap, force = simulator.magnetic_state(
            np.zeros(3),
            np.zeros(3),
            identity,
            head_xyz,
            identity,
        )
        assert lateral == pytest.approx(offset_m)
        assert force > 0.0
        return -float(force_head[0])

    small_offset_shear = shear_at(0.001)
    assert small_offset_shear > 0.0
    assert small_offset_shear < shear_at(0.005)


def test_magnet_normal_force_scale_leaves_lateral_restore_unchanged() -> None:
    identity = np.array([1.0, 0.0, 0.0, 0.0])

    def force_head_for(scale: float) -> np.ndarray:
        params = DEFAULT_PARAMETERS.with_overrides(magnet_normal_force_scale=scale)
        simulator = Drive3DSimulator(params, seed=6)
        anchor_z = params.mast_magnet_anchor_above_chassis_origin_m
        head_xyz = np.array([0.005, 0.0, anchor_z + params.head_magnet_face_below_com_m + 0.012])
        force_head, *_rest = simulator.magnetic_state(
            np.zeros(3),
            np.zeros(3),
            identity,
            head_xyz,
            identity,
        )
        return force_head

    nominal = force_head_for(1.0)
    increased = force_head_for(1.5)
    assert nominal[2] < 0.0
    assert increased[0] == pytest.approx(nominal[0])
    assert increased[2] == pytest.approx(1.5 * nominal[2])


def test_low_keel_ballast_shifts_chassis_com_downward() -> None:
    params = DEFAULT_PARAMETERS.with_overrides(chassis_mass_kg=0.577, keel_ballast_mass_kg=0.177)
    model = mujoco.MjModel.from_xml_string(generate_mjcf(params))
    chassis_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "chassis")
    assert model.body_mass[chassis_id] == pytest.approx(0.577)
    assert model.body_ipos[chassis_id][2] < -0.009
    assert model.body_inertia[chassis_id][1] > model.body_inertia[chassis_id][0]


def test_firmware_bridge_executes_production_controller() -> None:
    with BodyControllerBridge() as controller:
        controller.set_velocity(0.5, 0.0)
        output = controller.update(
            0,
            np.array([0.0, 0.0, 9.81]),
            np.zeros(3),
            True,
            np.zeros(4),
            True,
            0.005,
        )
    assert output.shape == (27,)
    assert np.all(np.isfinite(output))
    assert output[21] == 1.0  # ManualVelocity
    assert output[10] == 0.0  # startup head-retention mode inhibits translation input


def test_firmware_bridge_can_restore_legacy_control_gains() -> None:
    with BodyControllerBridge(
        head_retention_startup_time_s=0.0,
        head_retention_torque_ramp_s=0.0,
        head_retention_acceleration_limit_m_s2=0.0,
        head_retention_speed_limit_m_s=0.0,
        head_retention_torque_limit_nm=0.0,
        head_retention_position_gain_scale=1.0,
        head_retention_velocity_gain_scale=1.0,
        head_retention_tilt_gain_scale=1.0,
        head_retention_tilt_rate_gain_scale=1.0,
        head_retention_centering_x_gain_m_s_per_rad=0.0,
        head_retention_centering_y_gain_m_s_per_rad=0.0,
    ) as controller:
        controller.set_velocity(0.5, 0.0)
        output = controller.update(
            0,
            np.array([0.0, 0.0, 9.81]),
            np.zeros(3),
            True,
            np.zeros(4),
            True,
            0.005,
        )
    assert output[10] > 0.0  # positive x reference velocity


def test_closed_loop_cpu_ballasted_baseline_is_finite_and_upright() -> None:
    params = DEFAULT_PARAMETERS.with_overrides(
        chassis_mass_kg=0.577,
        keel_ballast_mass_kg=0.177,
        controller_normal_acceleration_m_s2=0.12,
    )
    simulator = Drive3DSimulator(params, seed=3)
    log, metrics = simulator.run(0.25, velocity_command_xy=(0.2, 0.0))
    arrays = log.arrays()
    assert metrics["finite"]
    assert metrics["upright"]
    assert metrics["chassis_min_z_m"] > 0.02
    assert arrays["qpos"].shape[1] == simulator.model.nq
    assert np.max(np.abs(arrays["motor_duty"])) <= 1.0


def test_zero_magnetic_force_detaches_head() -> None:
    params = DEFAULT_PARAMETERS.with_overrides(
        magnet_force_scale=0.0,
        controller_head_retention_startup_time_s=0.0,
        controller_head_retention_torque_ramp_s=0.0,
    )
    simulator = Drive3DSimulator(params, seed=4)
    _log, metrics = simulator.run(3.0, velocity_command_xy=(0.5, 0.0))
    assert metrics["finite"]
    assert metrics["head_detach_count"] >= 1
    assert 0.0 <= metrics["first_detach_time_s"] <= 3.0
    assert metrics["head_detached_final"]


@pytest.mark.skipif(os.environ.get("AIDA_RUN_GPU_TESTS") != "1", reason="GPU compile test is opt-in")
def test_mjx_cuda_backend_steps_on_gpu() -> None:
    jax = pytest.importorskip("jax")
    assert any(device.platform == "gpu" for device in jax.devices())
    simulator = Drive3DSimulator(DEFAULT_PARAMETERS, use_gpu=True, seed=5)
    _log, metrics = simulator.run(0.05)
    assert metrics["backend"] == "mjx-cuda"
    assert metrics["finite"]


def test_smooth_inner_shell_mjcf_replaces_beads_with_one_continuous_sdf() -> None:
    params = DEFAULT_PARAMETERS.with_overrides(drive_layout="differential2", inner_surface_model="smooth")
    model = mujoco.MjModel.from_xml_string(generate_mjcf(params))

    assert mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "inner_shell_smooth") >= 0
    assert mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "inner_bead_0") < 0
    assert np.count_nonzero(model.geom_type == int(mujoco.mjtGeom.mjGEOM_SDF)) == 1
    assert model.opt.sdf_initpoints == 20
    assert model.numeric_data[0] == pytest.approx(params.inner_radius_m)


def test_smooth_inner_shell_rejects_cross4_until_its_colliders_are_audited() -> None:
    params = DEFAULT_PARAMETERS.with_overrides(drive_layout="cross4", inner_surface_model="smooth")
    with pytest.raises(ValueError, match="differential2 only"):
        generate_mjcf(params)


def test_cylinder_inner_clearance_uses_exact_cylindrical_support() -> None:
    from simulation.drive3d.smooth_inner import cylinder_inner_clearance

    shell_center = np.zeros(3)
    assert cylinder_inner_clearance(
        np.zeros(3), np.array([0.0, 0.0, 1.0]), 0.016, 0.0035, shell_center, 0.0725
    ) == pytest.approx(0.0725 - np.hypot(0.016, 0.0035))
    assert cylinder_inner_clearance(
        np.array([0.02, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]), 0.016, 0.0035, shell_center, 0.0725
    ) == pytest.approx(0.0725 - np.hypot(0.036, 0.0035))
    assert cylinder_inner_clearance(
        np.array([0.02, 0.0, 0.0]), np.array([1.0, 0.0, 0.0]), 0.016, 0.0035, shell_center, 0.0725
    ) == pytest.approx(0.0725 - np.hypot(0.0235, 0.016))


def test_smooth_inner_shell_cpu_runtime_is_rejected() -> None:
    params = DEFAULT_PARAMETERS.with_overrides(drive_layout="differential2", inner_surface_model="smooth")
    with pytest.raises(RuntimeError, match="requires --gpu"):
        Drive3DSimulator(params, use_gpu=False)


def test_physics_dt_must_evenly_divide_control_dt() -> None:
    params = DEFAULT_PARAMETERS.with_overrides(physics_dt_s=0.002)
    with pytest.raises(ValueError, match="evenly divide"):
        Drive3DSimulator(params, use_gpu=False)


def test_smooth_shell_nominal_wheel_geometry_has_a_rigid_envelope_overlap() -> None:
    from simulation.drive3d.smooth_inner import internal_collider_clearances

    params = DEFAULT_PARAMETERS.with_overrides(drive_layout="differential2", inner_surface_model="smooth")
    shell_center = np.array([0.0, 0.0, params.sphere_radius_m])
    chassis_center = np.array([0.0, 0.0, params.sphere_radius_m - params.active_chassis_com_below_center_m])
    clearances = internal_collider_clearances(shell_center, chassis_center, np.array([1.0, 0.0, 0.0, 0.0]), params)

    assert clearances["wheel_0"] == pytest.approx(-0.001368218, abs=1e-8)
    assert clearances["wheel_1"] == pytest.approx(-0.001368218, abs=1e-8)


def test_mjx_inner_sphere_collision_functions_match_exact_numpy_support() -> None:
    jp = pytest.importorskip("jax.numpy")
    collision_types = pytest.importorskip("mujoco.mjx._src.collision_types")
    GeomInfo = collision_types.GeomInfo

    from simulation.drive3d.smooth_inner import _box_inner_sphere, _cylinder_inner_sphere

    shell = GeomInfo(pos=jp.zeros(3), mat=jp.eye(3), size=jp.zeros(3))
    cylinder_axis_y = jp.array(
        [
            [1.0, 0.0, 0.0],
            [0.0, 0.0, -1.0],
            [0.0, 1.0, 0.0],
        ]
    )
    cylinder = GeomInfo(
        pos=jp.array([0.0065, 0.025, -0.05174215821775978]),
        mat=cylinder_axis_y,
        size=jp.array([0.016, 0.0035, 0.0]),
    )
    distance, _position, frame = _cylinder_inner_sphere(cylinder, shell, jp.array(0.0725))
    assert float(distance) == pytest.approx(-0.001368218065758403, abs=1e-8)
    expected_witness = jp.array([0.00849429, 0.0285, -0.06761738])
    assert np.allclose(np.asarray(frame[0]), np.asarray(expected_witness / jp.linalg.norm(expected_witness)), atol=2e-5)

    box_center = jp.array([0.01, 0.02, 0.03])
    box_size = jp.array([0.028, 0.018, 0.008])
    box = GeomInfo(pos=box_center, mat=jp.eye(3), size=box_size)
    distance, _position, frame = _box_inner_sphere(box, shell, jp.array(0.0725))
    expected_box_witness = box_center + box_size
    assert float(distance) == pytest.approx(0.0725 - float(jp.linalg.norm(expected_box_witness)), abs=1e-8)
    assert np.allclose(
        np.asarray(frame[0]),
        np.asarray(expected_box_witness / jp.linalg.norm(expected_box_witness)),
        atol=1e-6,
    )


def test_stop_pair_consistency_compares_only_pre_stop_samples(tmp_path) -> None:
    from scripts.compare_smooth_inner_shell import stop_pair_consistency

    def write_case(path, shell_x: list[float]):
        shell = np.zeros((4, 3))
        shell[:, 0] = shell_x
        np.savez(
            path,
            time_s=np.array([0.0, 1.0, 2.0, 3.0]),
            reference_velocity_xy_m_s=np.zeros((4, 2)),
            wheel_speed_rad_s=np.zeros((4, 4)),
            motor_duty=np.zeros((4, 4)),
            shell_xyz_m=shell,
            head_lateral_m=np.zeros(4),
        )

    continuous_path = tmp_path / "continuous.npz"
    stopping_path = tmp_path / "stopping.npz"
    write_case(continuous_path, [0.0, 1.0, 2.0, 999.0])
    write_case(stopping_path, [0.0, 1.0, -2.0, -999.0])
    rows = [
        {"case": "forward", "seed": 1, "paths": {"npz": str(continuous_path)}, "metrics": {}},
        {
            "case": "forward_stop",
            "seed": 1,
            "paths": {"npz": str(stopping_path)},
            "metrics": {"stop_command_time_s": 2.0},
        },
    ]

    checks = stop_pair_consistency(rows, "unit")

    assert len(checks) == 1
    assert checks[0]["pre_stop_sample_count"] == 2
    assert checks[0]["continuous_seed"] == checks[0]["stop_seed"] == 1
    assert checks[0]["max_shell_position_diff_mm"] == pytest.approx(0.0)
    assert checks[0]["max_time_grid_diff_s"] == pytest.approx(0.0)


def test_box_inner_clearance_uses_exact_vertex_support() -> None:
    from simulation.drive3d.smooth_inner import box_inner_clearance

    half_sizes = np.array([0.028, 0.018, 0.008])
    assert box_inner_clearance(np.zeros(3), np.eye(3), half_sizes, np.zeros(3), 0.0725) == pytest.approx(
        0.0725 - np.linalg.norm(half_sizes)
    )
    rotated = np.array(
        [
            [0.0, -1.0, 0.0],
            [1.0, 0.0, 0.0],
            [0.0, 0.0, 1.0],
        ]
    )
    assert box_inner_clearance(np.zeros(3), rotated, half_sizes, np.zeros(3), 0.0725) == pytest.approx(
        0.0725 - np.linalg.norm(half_sizes)
    )
