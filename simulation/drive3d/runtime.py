"""Closed-loop runtime coupling MuJoCo/MJX physics to the production body controller."""

from __future__ import annotations

import contextlib
import io
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import mujoco
import numpy as np

from .config import Drive3DParameters, magnet_gap_force_scale
from .control import ControlObservation, VelocityCommandPolicy
from .firmware import BodyControllerBridge
from .mjcf import generate_mjcf, wheel_geometry
from .smooth_inner import register_smooth_inner_surface_collisions, smooth_shell_clearance_metrics

try:
    import jax
    import jax.numpy as jnp

    # MJX probes the optional mujoco_warp backend and prints when it is absent;
    # that probe noise must not corrupt machine-readable CLI stdout.
    with contextlib.redirect_stdout(io.StringIO()):
        from mujoco import mjx
except ImportError:  # pragma: no cover - exercised only on minimal hosts
    jax = None
    jnp = None
    mjx = None


def quat_to_matrix(quat_wxyz: np.ndarray) -> np.ndarray:
    w, x, y, z = np.asarray(quat_wxyz, dtype=float)
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def rotation_error_roll_pitch(matrix: np.ndarray) -> tuple[float, float]:
    # Chassis z-axis tilt decomposed into roll about x and pitch about y.
    zx, zy, zz = matrix[:, 2]
    roll = math.atan2(zy, zz)
    pitch = math.atan2(-zx, math.sqrt(zy * zy + zz * zz))
    return roll, pitch


def normalized_command_yaw_dps(command: tuple[float, ...]) -> float:
    return float(command[2]) if len(command) > 2 else 0.0


def set_controller_velocity_command(controller: Any, command: tuple[float, ...]) -> None:
    if len(command) > 2:
        controller.set_velocity_yaw(command[0], command[1], normalized_command_yaw_dps(command))
    else:
        controller.set_velocity(command[0], command[1])


_GPU_SCAN_CACHE: dict[int, Any] = {}


def gpu_scan(substeps: int):
    if jax is None:
        raise RuntimeError("jax is required for GPU stepping")
    if substeps not in _GPU_SCAN_CACHE:
        def scan_steps(mx, dx):
            def one_step(carry, _unused):
                return mjx.step(mx, carry), None

            return jax.lax.scan(one_step, dx, None, length=substeps)[0]

        _GPU_SCAN_CACHE[substeps] = jax.jit(scan_steps)
    return _GPU_SCAN_CACHE[substeps]


@dataclass
class Drive3DLog:
    time_s: list[float] = field(default_factory=list)
    shell_xyz_m: list[np.ndarray] = field(default_factory=list)
    chassis_xyz_m: list[np.ndarray] = field(default_factory=list)
    head_xyz_m: list[np.ndarray] = field(default_factory=list)
    shell_velocity_xy_m_s: list[np.ndarray] = field(default_factory=list)
    roll_pitch_rad: list[np.ndarray] = field(default_factory=list)
    wheel_speed_rad_s: list[np.ndarray] = field(default_factory=list)
    imu_accel_m_s2: list[np.ndarray] = field(default_factory=list)
    imu_gyro_rad_s: list[np.ndarray] = field(default_factory=list)
    command_normalized_xy: list[np.ndarray] = field(default_factory=list)
    command_yaw_rate_dps: list[float] = field(default_factory=list)
    motor_duty: list[np.ndarray] = field(default_factory=list)
    target_wheel_speed_rad_s: list[np.ndarray] = field(default_factory=list)
    controller_torque_nm: list[np.ndarray] = field(default_factory=list)
    estimated_roll_pitch_rad: list[np.ndarray] = field(default_factory=list)
    reference_xy_m: list[np.ndarray] = field(default_factory=list)
    reference_velocity_xy_m_s: list[np.ndarray] = field(default_factory=list)
    estimated_xy_m: list[np.ndarray] = field(default_factory=list)
    estimated_velocity_xy_m_s: list[np.ndarray] = field(default_factory=list)
    slip_severity: list[float] = field(default_factory=list)
    drive_state: list[float] = field(default_factory=list)
    head_lateral_m: list[float] = field(default_factory=list)
    head_gap_m: list[float] = field(default_factory=list)
    magnet_force_n: list[float] = field(default_factory=list)
    head_detached: list[bool] = field(default_factory=list)
    contact_count: list[int] = field(default_factory=list)
    qpos: list[np.ndarray] = field(default_factory=list)

    def append(
        self,
        t: float,
        shell_xyz: np.ndarray,
        chassis_xyz: np.ndarray,
        head_xyz: np.ndarray,
        shell_velocity_xy: np.ndarray,
        roll_pitch: np.ndarray,
        wheel_speed: np.ndarray,
        accel: np.ndarray,
        gyro: np.ndarray,
        command_xy: tuple[float, ...],
        control_output: np.ndarray,
        head_lateral: float,
        head_gap: float,
        magnet_force: float,
        detached: bool,
        contacts: int,
        qpos_snapshot: np.ndarray,
    ) -> None:
        self.time_s.append(t)
        self.shell_xyz_m.append(shell_xyz.copy())
        self.chassis_xyz_m.append(chassis_xyz.copy())
        self.head_xyz_m.append(head_xyz.copy())
        self.shell_velocity_xy_m_s.append(shell_velocity_xy.copy())
        self.roll_pitch_rad.append(roll_pitch.copy())
        self.wheel_speed_rad_s.append(wheel_speed.copy())
        self.imu_accel_m_s2.append(accel.copy())
        self.imu_gyro_rad_s.append(gyro.copy())
        self.command_normalized_xy.append(np.asarray(command_xy[:2], dtype=float))
        self.command_yaw_rate_dps.append(float(command_xy[2]) if len(command_xy) > 2 else 0.0)
        self.motor_duty.append(control_output[4:8].copy())
        self.target_wheel_speed_rad_s.append(control_output[0:4].copy())
        self.reference_xy_m.append(control_output[8:10].copy())
        self.reference_velocity_xy_m_s.append(control_output[10:12].copy())
        self.estimated_xy_m.append(control_output[12:14].copy())
        self.estimated_velocity_xy_m_s.append(control_output[14:16].copy())
        self.controller_torque_nm.append(control_output[16:18].copy())
        self.estimated_roll_pitch_rad.append(control_output[18:20].copy())
        self.slip_severity.append(float(control_output[20]))
        self.drive_state.append(float(control_output[21]))
        self.head_lateral_m.append(float(head_lateral))
        self.head_gap_m.append(float(head_gap))
        self.magnet_force_n.append(float(magnet_force))
        self.head_detached.append(bool(detached))
        self.contact_count.append(int(contacts))
        # Full generalized positions are kept at control rate so CPU or GPU runs
        # can be rendered offline through the same MuJoCo model.
        self.qpos.append(qpos_snapshot.copy())

    def arrays(self) -> dict[str, np.ndarray]:
        return {
            "time_s": np.asarray(self.time_s),
            "shell_xyz_m": np.asarray(self.shell_xyz_m),
            "chassis_xyz_m": np.asarray(self.chassis_xyz_m),
            "head_xyz_m": np.asarray(self.head_xyz_m),
            "shell_velocity_xy_m_s": np.asarray(self.shell_velocity_xy_m_s),
            "roll_pitch_rad": np.asarray(self.roll_pitch_rad),
            "wheel_speed_rad_s": np.asarray(self.wheel_speed_rad_s),
            "imu_accel_m_s2": np.asarray(self.imu_accel_m_s2),
            "imu_gyro_rad_s": np.asarray(self.imu_gyro_rad_s),
            "command_normalized_xy": np.asarray(self.command_normalized_xy),
            "command_yaw_rate_dps": np.asarray(self.command_yaw_rate_dps),
            "motor_duty": np.asarray(self.motor_duty),
            "target_wheel_speed_rad_s": np.asarray(self.target_wheel_speed_rad_s),
            "controller_torque_nm": np.asarray(self.controller_torque_nm),
            "estimated_roll_pitch_rad": np.asarray(self.estimated_roll_pitch_rad),
            "reference_xy_m": np.asarray(self.reference_xy_m),
            "reference_velocity_xy_m_s": np.asarray(self.reference_velocity_xy_m_s),
            "estimated_xy_m": np.asarray(self.estimated_xy_m),
            "estimated_velocity_xy_m_s": np.asarray(self.estimated_velocity_xy_m_s),
            "slip_severity": np.asarray(self.slip_severity),
            "drive_state": np.asarray(self.drive_state),
            "head_lateral_m": np.asarray(self.head_lateral_m),
            "head_gap_m": np.asarray(self.head_gap_m),
            "magnet_force_n": np.asarray(self.magnet_force_n),
            "head_detached": np.asarray(self.head_detached, dtype=bool),
            "contact_count": np.asarray(self.contact_count),
            "qpos": np.asarray(self.qpos),
        }


class Drive3DSimulator:
    """Closed-loop simulator with CPU MuJoCo or GPU MJX stepping."""

    def __init__(
        self,
        params: Drive3DParameters,
        *,
        use_gpu: bool = False,
        seed: int = 0,
        xml_output_path: Path | None = None,
    ) -> None:
        self.params = params
        self.xml = generate_mjcf(params)
        if xml_output_path is not None:
            xml_output_path.parent.mkdir(parents=True, exist_ok=True)
            xml_output_path.write_text(self.xml)
        self.model = mujoco.MjModel.from_xml_string(self.xml)
        self.data = mujoco.MjData(self.model)
        self.use_gpu = bool(use_gpu)
        if self.params.inner_surface_model == "smooth" and not self.use_gpu:
            raise RuntimeError(
                "smooth inner surface comparison requires --gpu: MuJoCo CPU SDF collision is not reliable for interior containment"
            )
        self.rng = np.random.default_rng(seed)
        if params.physics_dt_s <= 0.0:
            raise ValueError("physics_dt_s must be positive")
        control_physics_ratio = params.control_dt_s / params.physics_dt_s
        control_steps = round(control_physics_ratio)
        if control_steps < 1 or not math.isclose(control_physics_ratio, control_steps, rel_tol=1e-9, abs_tol=1e-12):
            raise ValueError("physics_dt_s must evenly divide control_dt_s")
        self.control_steps_per_update = control_steps
        self.nq = self.model.nq
        self.nv = self.model.nv

        self.joint_qposadr = {
            "shell": int(mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, "shell_free")),
            "chassis": int(mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, "chassis_free")),
            "head": int(mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, "head_free")),
        }
        self.qposadr = {name: int(self.model.jnt_qposadr[joint]) for name, joint in self.joint_qposadr.items()}
        self.qveladr = {name: int(self.model.jnt_dofadr[joint]) for name, joint in self.joint_qposadr.items()}
        self.wheel_qveladr = np.array(
            [
                int(
                    self.model.jnt_dofadr[
                        mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, f"wheel_{index}_spin")
                    ]
                )
                for index in range(params.wheel_count)
            ],
            dtype=int,
        )
        self.shell_body = int(mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_BODY, "shell"))
        self.chassis_body = int(mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_BODY, "chassis"))
        self.head_body = int(mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_BODY, "head"))
        geometry = wheel_geometry(params)
        self.wheel_positions_chassis = np.array([entry["position"] for entry in geometry], dtype=float)
        self.wheel_axles_chassis = np.array([entry["axle"] for entry in geometry], dtype=float)

        self.motor_speed_state_rad_s = np.zeros(params.wheel_count)
        self.head_detached_latch = False
        self.previous_chassis_linear_velocity: np.ndarray | None = None
        self._gpu_model: Any | None = None
        self._gpu_data: Any | None = None
        self._gpu_scan: Any | None = None
        self._gpu_device: Any | None = None
        if self.use_gpu:
            if mjx is None or jax is None:
                raise RuntimeError("mujoco-mjx and jax are required for GPU stepping")
            if self.params.inner_surface_model == "smooth":
                register_smooth_inner_surface_collisions()
                # The CPU XML carries enough SDF samples for MuJoCo's generic
                # concave collision path.  MJX instead uses the exact analytic
                # collider registered above, which emits one contact per pair.
                self.model.opt.sdf_iterations = 1
                self.model.opt.sdf_initpoints = 1
            gpu_devices = [device for device in jax.devices() if device.platform == "gpu"]
            if not gpu_devices:
                raise RuntimeError("--gpu requested but JAX does not see a CUDA GPU")
            self._gpu_device = gpu_devices[0]
            with jax.default_device(self._gpu_device):
                self._gpu_model = mjx.put_model(self.model)
                self._gpu_data = mjx.put_data(self.model, self.data, naconmax=128, njmax=512)
            self._gpu_scan = gpu_scan(self.control_steps_per_update)

    def _state_from_cpu(self) -> tuple[np.ndarray, np.ndarray]:
        return np.asarray(self.data.qpos), np.asarray(self.data.qvel)

    def _state_from_gpu(self) -> tuple[np.ndarray, np.ndarray]:
        return np.asarray(self._gpu_data.qpos), np.asarray(self._gpu_data.qvel)

    def state(self) -> tuple[np.ndarray, np.ndarray]:
        return self._state_from_gpu() if self.use_gpu else self._state_from_cpu()

    def body_positions(self, qpos: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        shell = qpos[self.qposadr["shell"] : self.qposadr["shell"] + 3]
        chassis = qpos[self.qposadr["chassis"] : self.qposadr["chassis"] + 3]
        head = qpos[self.qposadr["head"] : self.qposadr["head"] + 3]
        return shell.copy(), chassis.copy(), head.copy()

    def body_quats(self, qpos: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        shell = qpos[self.qposadr["shell"] + 3 : self.qposadr["shell"] + 7]
        chassis = qpos[self.qposadr["chassis"] + 3 : self.qposadr["chassis"] + 7]
        head = qpos[self.qposadr["head"] + 3 : self.qposadr["head"] + 7]
        return shell.copy(), chassis.copy(), head.copy()

    def magnetic_state(
        self,
        shell_xyz: np.ndarray,
        chassis_xyz: np.ndarray,
        chassis_quat: np.ndarray,
        head_xyz: np.ndarray,
        head_quat: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, float, float, float]:
        # The coupling magnets ride on the moving chassis mast, not on the
        # shell.  Their effective anchor therefore tilts and translates with
        # the chassis; the equal and opposite force on the mast also creates
        # torque through the cap's lever arm.
        chassis_rotation = quat_to_matrix(chassis_quat)
        head_rotation = quat_to_matrix(head_quat)
        anchor_local = np.array([0.0, 0.0, self.params.mast_magnet_anchor_above_chassis_origin_m])
        anchor = chassis_xyz + chassis_rotation @ anchor_local
        radial = head_xyz - shell_xyz
        center_distance = float(np.linalg.norm(radial))
        head_face = head_xyz + head_rotation @ np.array([0.0, 0.0, -self.params.head_magnet_face_below_com_m])
        toward_anchor = anchor - head_face
        anchor_distance = float(np.linalg.norm(toward_anchor))
        if anchor_distance < 1e-9:
            force_direction = np.array([0.0, 0.0, -1.0])
        else:
            force_direction = toward_anchor / anchor_distance
        chassis_z_axis = chassis_rotation @ np.array([0.0, 0.0, 1.0])
        anchor_to_head = head_face - anchor
        magnet_normal_distance = float(np.dot(anchor_to_head, chassis_z_axis))
        lateral_vector = anchor_to_head - magnet_normal_distance * chassis_z_axis
        lateral = float(np.linalg.norm(lateral_vector))
        nominal_center_distance = self.params.sphere_radius_m + self.params.head_com_above_shell_top_m
        gap = max(0.0, center_distance - nominal_center_distance)
        if self.head_detached_latch and lateral > self.params.head_detach_lateral_m * 0.6:
            force = 0.0
        else:
            lateral_scale = math.exp(-lateral / max(self.params.magnet_lateral_decay_m, 1e-6))
            magnet_gap = max(0.0, magnet_normal_distance)
            spec = self.params.magnet_spec
            gap_scale = magnet_gap_force_scale(spec, magnet_gap, self.params.magnet_gap_power)
            force = self.params.magnet_nominal_force_n * lateral_scale * gap_scale
        if lateral > self.params.head_detach_lateral_m or gap > 0.020:
            self.head_detached_latch = True
            force = 0.0
        normal_force = force * float(np.dot(force_direction, -chassis_z_axis))
        normal_force = max(0.0, normal_force)
        if lateral > 1e-9:
            lateral_direction = lateral_vector / lateral
            shear_force = float(
                np.interp(
                    lateral,
                    np.asarray(self.params.magnet_lateral_offsets_m),
                    np.asarray(self.params.magnet_lateral_forces_n),
                    left=0.0,
                    right=self.params.magnet_lateral_forces_n[-1],
                )
            ) * self.params.magnet_lateral_force_scale * self.params.magnet_force_scale
        else:
            lateral_direction = np.zeros(3)
            shear_force = 0.0
        if force == 0.0:
            shear_force = 0.0
        force_head = -normal_force * chassis_z_axis - shear_force * lateral_direction
        force_chassis = -force_head
        chassis_com = chassis_xyz + chassis_rotation @ np.array([0.0, 0.0, self.params.chassis_com_local_z_m])
        torque_chassis = np.cross(anchor - chassis_com, force_chassis)
        torque_head = np.cross(head_face - head_xyz, force_head)
        return force_head, force_chassis, torque_chassis, torque_head, lateral, gap, force

    def traction_state(
        self,
        qpos: np.ndarray,
        qvel: np.ndarray,
        commanded_wheel_speed_rad_s: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Approximate roller-traction torque transfer without rigid cross-axis lockup."""
        shell_xyz, chassis_xyz, _head_xyz = self.body_positions(qpos)
        shell_quat, chassis_quat, _head_quat = self.body_quats(qpos)
        chassis_rotation = quat_to_matrix(chassis_quat)
        wheel_speed = qvel[self.wheel_qveladr]
        actuator_gain = 0.01
        actuator_torque = actuator_gain * (commanded_wheel_speed_rad_s - wheel_speed)
        actuator_torque = np.clip(
            actuator_torque,
            -self.params.motor_rated_torque_nm,
            self.params.motor_rated_torque_nm,
        )
        traction_torque_limit = (
            self.params.omni_drive_friction
            * self.params.traction_normal_force_n
            * self.params.active_wheel_radius_m
        )
        actuator_torque = np.clip(actuator_torque, -traction_torque_limit, traction_torque_limit)
        x_axis_torque = float(np.mean(actuator_torque[:2])) * self.params.x_traction_sign
        chassis_x_axis = chassis_rotation @ np.array([1.0, 0.0, 0.0])
        chassis_y_axis = chassis_rotation @ np.array([0.0, 1.0, 0.0])
        chassis_z_axis = chassis_rotation @ np.array([0.0, 0.0, 1.0])
        if self.params.drive_layout == "differential2":
            y_axis_torque = 0.0
            # Positive yaw is left-turning: the right (-y) wheel drives faster
            # than the left (+y) wheel.  The reduced-order z torque steers the
            # internal cart; contact physics still supplies the shell reaction.
            yaw_axis_torque = (
                float(actuator_torque[1] - actuator_torque[0])
                * self.params.differential_contact_half_track_m
                / self.params.active_wheel_radius_m
            )
        else:
            y_axis_torque = float(np.mean(actuator_torque[2:])) * self.params.y_traction_sign
            yaw_axis_torque = 0.0
        # The ground contact supplies the external reaction in the real roller.
        # Applying the net drive torque to the shell is therefore a reduced-order
        # traction model rather than a momentum-conserving internal torque pair.
        # Its scale is a calibration factor until rolling resistance and wheel
        # preload are measured on the physical prototype.
        shell_torque_total = (
            chassis_y_axis * x_axis_torque + chassis_x_axis * y_axis_torque
        ) * self.params.traction_effectiveness
        # MuJoCo's joint actuators already apply the equal and opposite motor
        # reaction to the chassis.  Cross-layout yaw coupling is unmeasured and
        # remains zero; differential yaw is the layout's primary steering DOF.
        chassis_torque_total = chassis_z_axis * yaw_axis_torque * self.params.traction_effectiveness
        mean_axis = chassis_x_axis + chassis_y_axis
        traction = np.zeros(12)
        traction[3:6] = shell_torque_total
        traction[9:12] = chassis_torque_total
        return traction, actuator_torque.copy(), mean_axis

    def compose_xfrc(
        self,
        force_head: np.ndarray,
        force_chassis: np.ndarray,
        torque_chassis: np.ndarray,
        torque_head: np.ndarray,
        traction: np.ndarray | None,
    ) -> np.ndarray:
        # MuJoCo xfrc rows are force(3), then torque(3), in world coordinates.
        xfrc = np.zeros((self.model.nbody, 6), dtype=np.float64)
        xfrc[self.head_body, :3] = force_head
        xfrc[self.head_body, 3:6] += torque_head
        xfrc[self.chassis_body, :3] += force_chassis
        xfrc[self.chassis_body, 3:6] += torque_chassis
        if traction is not None:
            xfrc[self.shell_body, :3] += traction[0:3]
            xfrc[self.shell_body, 3:6] += traction[3:6]
            xfrc[self.chassis_body, :3] += traction[6:9]
            xfrc[self.chassis_body, 3:6] += traction[9:12]
        return xfrc

    def _apply_inputs_cpu(self, control: np.ndarray, xfrc: np.ndarray) -> None:
        self.data.ctrl[:] = control
        self.data.xfrc_applied[:] = xfrc

    def _apply_inputs_gpu(self, control: np.ndarray, xfrc: np.ndarray) -> None:
        self._gpu_data = self._gpu_data.replace(
            ctrl=jax.device_put(jnp.asarray(control), self._gpu_device),
            xfrc_applied=jax.device_put(jnp.asarray(xfrc), self._gpu_device),
        )

    def step_physics(
        self,
        control: np.ndarray,
        force_head: np.ndarray,
        force_chassis: np.ndarray,
        torque_chassis: np.ndarray,
        torque_head: np.ndarray,
        traction: np.ndarray | None = None,
    ) -> int:
        xfrc = self.compose_xfrc(force_head, force_chassis, torque_chassis, torque_head, traction)
        if self.use_gpu:
            self._apply_inputs_gpu(control, xfrc)
            self._gpu_data = self._gpu_scan(self._gpu_model, self._gpu_data)
            return -1
        self._apply_inputs_cpu(control, xfrc)
        for _ in range(self.control_steps_per_update):
            mujoco.mj_step(self.model, self.data)
        return int(self.data.ncon)

    def sensor_sample(self, qpos: np.ndarray, qvel: np.ndarray) -> tuple[np.ndarray, np.ndarray, bool, np.ndarray]:
        chassis_qvel = qvel[self.qveladr["chassis"] : self.qveladr["chassis"] + 6]
        linear_velocity = chassis_qvel[:3]
        if self.previous_chassis_linear_velocity is None:
            acceleration_world = np.zeros(3)
        else:
            acceleration_world = (linear_velocity - self.previous_chassis_linear_velocity) / self.params.control_dt_s
        self.previous_chassis_linear_velocity = linear_velocity.copy()

        _shell_quat, chassis_quat, _head_quat = self.body_quats(qpos)
        rotation = quat_to_matrix(chassis_quat)
        proper_acceleration_world = acceleration_world - np.array([0.0, 0.0, -self.params.gravity_m_s2])
        accel_body = rotation.T @ proper_acceleration_world
        gyro_body = chassis_qvel[3:6].copy()

        imu_valid = self.rng.random() >= self.params.imu_dropout_probability
        accel_noise = self.rng.normal(0.0, self.params.accel_noise_m_s2, size=3)
        gyro_noise = self.rng.normal(0.0, self.params.gyro_noise_rad_s, size=3)
        shell_velocity_xy = qvel[self.qveladr["shell"] : self.qveladr["shell"] + 2]
        rolling_encoder = np.zeros(4)
        if self.params.drive_layout == "differential2":
            rolling_encoder[:2] = shell_velocity_xy[0] / self.params.active_wheel_radius_m
        else:
            rolling_encoder[:] = [
                shell_velocity_xy[0] / self.params.active_wheel_radius_m,
                shell_velocity_xy[0] / self.params.active_wheel_radius_m,
                shell_velocity_xy[1] / self.params.active_wheel_radius_m,
                shell_velocity_xy[1] / self.params.active_wheel_radius_m,
            ]
        joint_encoder = np.zeros(4)
        joint_encoder[: self.params.wheel_count] = qvel[self.wheel_qveladr]
        traction_fraction = self.params.encoder_traction_fraction
        wheel_speed = traction_fraction * rolling_encoder + (1.0 - traction_fraction) * joint_encoder
        if self.params.simulated_encoder_stall:
            wheel_speed[:] = 0.0
        wheel_speed += self.rng.normal(0.0, self.params.encoder_noise_rad_s, size=4)
        return accel_body + accel_noise, gyro_body + gyro_noise, imu_valid, wheel_speed

    def reset(self) -> None:
        mujoco.mj_resetData(self.model, self.data)
        self.motor_speed_state_rad_s[:] = 0.0
        self.head_detached_latch = False
        self.previous_chassis_linear_velocity = None
        if self.use_gpu:
            with jax.default_device(self._gpu_device):
                self._gpu_data = mjx.put_data(self.model, self.data, naconmax=128, njmax=512)

    def run(
        self,
        duration_s: float,
        *,
        velocity_command_xy: tuple[float, ...] = (0.0, 0.0),
        command_change_time_s: float | None = None,
        command_after_xy: tuple[float, ...] = (0.0, 0.0),
        velocity_command_policy: VelocityCommandPolicy | None = None,
    ) -> tuple[Drive3DLog, dict[str, float | bool | str | None]]:
        log = Drive3DLog()
        self.reset()
        # Let preload, bead contacts, and the magnetic head find a static contact
        # state before enabling the firmware.  This removes the artificial
        # encoder transient that would otherwise be interpreted as motion.
        settle_steps = int(round(self.params.settle_time_s / self.params.control_dt_s))
        zero_input = np.zeros(self.model.nu)
        for _ in range(settle_steps):
            qpos, _qvel = self.state()
            shell_xyz, chassis_xyz, head_xyz = self.body_positions(qpos)
            _shell_quat, chassis_quat, _head_quat = self.body_quats(qpos)
            force_head, force_chassis, torque_chassis, torque_head, _lateral, _gap, _force = self.magnetic_state(
                shell_xyz,
                chassis_xyz,
                chassis_quat,
                head_xyz,
                _head_quat,
            )
            self.step_physics(zero_input, force_head, force_chassis, torque_chassis, torque_head)
        self.head_detached_latch = False
        self.previous_chassis_linear_velocity = None
        start_wall = time.perf_counter()
        with BodyControllerBridge(
            encoder_stall_fault=self.params.encoder_stall_fault_enabled,
            max_speed_m_s=self.params.controller_max_speed_m_s,
            normal_acceleration_m_s2=self.params.controller_normal_acceleration_m_s2,
            head_retention_startup_time_s=self.params.controller_head_retention_startup_time_s,
            head_retention_torque_ramp_s=self.params.controller_head_retention_torque_ramp_s,
            head_retention_acceleration_limit_m_s2=self.params.controller_head_retention_acceleration_limit_m_s2,
            head_retention_speed_limit_m_s=self.params.controller_head_retention_speed_limit_m_s,
            head_retention_torque_limit_nm=self.params.controller_head_retention_torque_limit_nm,
            head_retention_position_gain_scale=self.params.controller_head_retention_position_gain_scale,
            head_retention_velocity_gain_scale=self.params.controller_head_retention_velocity_gain_scale,
            head_retention_tilt_gain_scale=self.params.controller_head_retention_tilt_gain_scale,
            head_retention_tilt_rate_gain_scale=self.params.controller_head_retention_tilt_rate_gain_scale,
            head_retention_centering_x_gain_m_s_per_rad=self.params.controller_head_retention_centering_x_gain_m_s_per_rad,
            head_retention_centering_y_gain_m_s_per_rad=self.params.controller_head_retention_centering_y_gain_m_s_per_rad,
            head_retention_tilt_damping_x_gain_m_per_rad=self.params.controller_head_retention_tilt_damping_x_gain_m_per_rad,
            head_retention_tilt_damping_y_gain_m_per_rad=self.params.controller_head_retention_tilt_damping_y_gain_m_per_rad,
            head_retention_release_time_s=self.params.controller_head_retention_release_time_s,
            head_retention_operation_acceleration_limit_m_s2=self.params.controller_head_retention_operation_acceleration_limit_m_s2,
            head_retention_operation_speed_limit_m_s=self.params.controller_head_retention_operation_speed_limit_m_s,
            head_retention_operation_torque_limit_nm=self.params.controller_head_retention_operation_torque_limit_nm,
            drive_layout=self.params.drive_layout,
        ) as controller:
            controller.reset()
            initial_command_xy = velocity_command_xy
            if velocity_command_policy is not None:
                initial_command_xy = velocity_command_policy.command(0.0, None)
            set_controller_velocity_command(controller, initial_command_xy)
            last_command_xy = initial_command_xy
            command_changed = False
            control_output = None
            steps = int(round(duration_s / self.params.control_dt_s))
            for step in range(steps + 1):
                t = step * self.params.control_dt_s
                qpos, qvel = self.state()
                shell_xyz, chassis_xyz, head_xyz = self.body_positions(qpos)
                _shell_quat, chassis_quat, _head_quat = self.body_quats(qpos)
                chassis_rotation = quat_to_matrix(chassis_quat)
                roll_pitch = np.array(rotation_error_roll_pitch(chassis_rotation))
                shell_velocity_xy = qvel[self.qveladr["shell"] : self.qveladr["shell"] + 2].copy()
                force_head, force_chassis, torque_chassis, torque_head, lateral, gap, magnet_force = self.magnetic_state(
                    shell_xyz,
                    chassis_xyz,
                    chassis_quat,
                    head_xyz,
                    _head_quat,
                )
                accel, gyro, imu_valid, wheel_speed = self.sensor_sample(qpos, qvel)
                if velocity_command_policy is not None:
                    observation = None
                    if step and control_output is not None:
                        observation = ControlObservation(
                            estimated_x_m=float(control_output[12]),
                            estimated_vx_m_s=float(control_output[14]),
                            estimated_pitch_rad=float(control_output[19]),
                            reference_x_m=float(control_output[8]),
                            shell_x_m=float(shell_xyz[0]),
                            shell_vx_m_s=float(shell_velocity_xy[0]),
                            estimated_roll_rad=float(control_output[18]),
                            imu_yaw_rate_rad_s=float(gyro[2]),
                            imu_pitch_rate_rad_s=float(gyro[1]),
                        )
                    next_command_xy = velocity_command_policy.command(t, observation)
                    if next_command_xy != last_command_xy:
                        set_controller_velocity_command(controller, next_command_xy)
                        last_command_xy = next_command_xy
                elif command_change_time_s is not None and not command_changed and t >= command_change_time_s:
                    set_controller_velocity_command(controller, command_after_xy)
                    last_command_xy = command_after_xy
                    command_changed = True
                control_output = controller.update(
                    int(round(t * 1_000_000.0)),
                    accel,
                    gyro,
                    imu_valid,
                    wheel_speed,
                    True,
                    self.params.control_dt_s,
                )
                contacts = int(self.data.ncon) if not self.use_gpu else -1
                log.append(
                    t,
                    shell_xyz,
                    chassis_xyz,
                    head_xyz,
                    shell_velocity_xy,
                    roll_pitch,
                    wheel_speed,
                    accel,
                    gyro,
                    last_command_xy,
                    control_output,
                    lateral,
                    gap,
                    magnet_force,
                    self.head_detached_latch,
                    contacts,
                    qpos,
                )
                if step == steps:
                    break

                if self.params.wheel_motor_actuators_enabled:
                    duties = np.asarray(control_output[4 : 4 + self.params.wheel_count], dtype=float)
                    target_wheel_speed = duties * self.params.motor_rated_speed_rad_s * self.params.motor_torque_scale
                    alpha = min(1.0, self.params.control_dt_s / max(self.params.motor_time_constant_s, 1e-5))
                    self.motor_speed_state_rad_s += alpha * (target_wheel_speed - self.motor_speed_state_rad_s)
                    if control_output[26] > 0.5:
                        # BodyFirmware writes the motor driver brake input instead
                        # of relying on the PID output to unwind through its normal
                        # motor time constant.
                        self.motor_speed_state_rad_s[:] = 0.0
                    traction, _force_magnitudes, _direction = self.traction_state(
                        qpos,
                        qvel,
                        self.motor_speed_state_rad_s,
                    )
                    control_input = self.motor_speed_state_rad_s.copy()
                else:
                    traction = None
                    control_input = np.zeros(self.model.nu)
                self.step_physics(
                    control_input,
                    force_head,
                    force_chassis,
                    torque_chassis,
                    torque_head,
                    traction,
                )

        metrics = evaluate_log(log, self.params)
        metrics["wall_time_s"] = time.perf_counter() - start_wall
        metrics["backend"] = "mjx-cuda" if self.use_gpu else "mujoco-cpu"
        if velocity_command_policy is not None:
            metrics.update(velocity_command_policy.metrics())
        return log, metrics


def evaluate_log(log: Drive3DLog, params: Drive3DParameters) -> dict[str, float | bool]:
    arrays = log.arrays()
    if len(arrays["time_s"]) == 0:
        raise ValueError("empty simulation log")
    shell_xyz = arrays["shell_xyz_m"]
    roll_pitch = arrays["roll_pitch_rad"]
    head_lateral = arrays["head_lateral_m"]
    detached = arrays["head_detached"]
    velocity = arrays["shell_velocity_xy_m_s"]
    distance = float(np.linalg.norm(shell_xyz[-1, :2] - shell_xyz[0, :2]))
    final_window = arrays["time_s"] >= arrays["time_s"][-1] - 1.0
    final_tilt = float(np.rad2deg(np.max(np.linalg.norm(roll_pitch[final_window], axis=1))))
    max_tilt = float(np.rad2deg(np.max(np.linalg.norm(roll_pitch, axis=1))))
    upright = bool(np.all(np.linalg.norm(roll_pitch, axis=1) < math.radians(45.0)))
    finite = bool(np.all(np.isfinite(shell_xyz)) and np.all(np.isfinite(roll_pitch)))
    detach_count = int(np.count_nonzero(detached & ~np.roll(detached, 1)))
    if len(detached) and detached[0]:
        detach_count = max(1, detach_count)
    detach_indices = np.flatnonzero(detached)
    first_detach_time_s = float(arrays["time_s"][detach_indices[0]]) if len(detach_indices) else -1.0
    metrics = {
        "finite": finite,
        "upright": upright,
        "horizontal_distance_m": distance,
        "chassis_min_z_m": float(np.min(arrays["chassis_xyz_m"][:, 2])),
        "max_speed_m_s": float(np.max(np.linalg.norm(velocity, axis=1))),
        "max_tilt_deg": max_tilt,
        "final_window_max_tilt_deg": final_tilt,
        "max_head_lateral_mm": float(np.max(head_lateral) * 1000.0),
        "final_head_lateral_mm": float(head_lateral[-1] * 1000.0),
        "head_travel_mm": float(np.sum(np.linalg.norm(np.diff(arrays["head_xyz_m"], axis=0), axis=1)) * 1000.0),
        "head_detach_count": detach_count,
        "first_detach_time_s": first_detach_time_s,
        "head_detached_final": bool(detached[-1]),
        "max_abs_duty": float(np.max(np.abs(arrays["motor_duty"]))),
        "max_control_torque_mnm": float(np.max(np.abs(arrays["controller_torque_nm"])) * 1000.0),
        "max_slip_severity": float(np.max(arrays["slip_severity"])),
        "fault_state_seen": bool(np.any(arrays["drive_state"] >= 6.0)),
    }
    metrics.update(smooth_shell_clearance_metrics(log, params))
    return metrics
