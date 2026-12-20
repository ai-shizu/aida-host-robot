"""ctypes bridge to the production C++ body controller."""

from __future__ import annotations

import ctypes
import subprocess
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
CORE_DIR = ROOT / "firmware" / "body" / "core"
BRIDGE_CPP = Path(__file__).with_name("firmware_bridge.cpp")
BUILD_DIR = Path(__file__).with_name("build")
LIB_PATH = BUILD_DIR / "libaida_body_control.so"
OUTPUT_FLOAT_COUNT = 27


def build_firmware_bridge(force: bool = False) -> Path:
    """Compile the body-control core as a host shared library."""
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    sources = sorted(CORE_DIR.glob("*.cpp")) + [BRIDGE_CPP]
    dependencies = sources + sorted(CORE_DIR.glob("*.h"))
    if LIB_PATH.exists() and not force:
        library_mtime = LIB_PATH.stat().st_mtime
        if all(library_mtime >= source.stat().st_mtime for source in dependencies):
            return LIB_PATH
    command = [
        "g++",
        "-shared",
        "-fPIC",
        "-std=c++17",
        "-O2",
        f"-I{CORE_DIR}",
        *(str(source) for source in sources),
        "-o",
        str(LIB_PATH),
    ]
    subprocess.run(command, check=True)
    return LIB_PATH


class BodyControllerBridge:
    """Stateful handle to the exact production ``BodyController`` implementation."""

    def __init__(
        self,
        *,
        encoder_stall_fault: bool = True,
        max_speed_m_s: float = 0.20,
        normal_acceleration_m_s2: float = 0.12,
        head_retention_startup_time_s: float = 10.0,
        head_retention_torque_ramp_s: float = 10.0,
        head_retention_acceleration_limit_m_s2: float = 0.002,
        head_retention_speed_limit_m_s: float = 0.01,
        head_retention_torque_limit_nm: float = 0.0005,
        head_retention_position_gain_scale: float = 0.0,
        head_retention_velocity_gain_scale: float = 0.0,
        head_retention_tilt_gain_scale: float = 0.05,
        head_retention_tilt_rate_gain_scale: float = 0.05,
        head_retention_centering_x_gain_m_s_per_rad: float = 0.1,
        head_retention_centering_y_gain_m_s_per_rad: float = 0.1,
        head_retention_tilt_damping_x_gain_m_per_rad: float = 0.0,
        head_retention_tilt_damping_y_gain_m_per_rad: float = 0.0,
        head_retention_release_time_s: float = 3.0,
        head_retention_operation_acceleration_limit_m_s2: float = 0.06,
        head_retention_operation_speed_limit_m_s: float = 0.055,
        head_retention_operation_torque_limit_nm: float = 0.005,
        drive_layout: str = "cross4",
    ) -> None:
        library_path = build_firmware_bridge()
        self._lib = ctypes.CDLL(str(library_path))
        self._lib.aida_body_controller_create.argtypes = [ctypes.c_float] * 19 + [ctypes.c_int]
        self._lib.aida_body_controller_create.restype = ctypes.c_void_p
        self._lib.aida_body_controller_create_without_encoder_stall_fault.argtypes = [ctypes.c_float] * 19 + [ctypes.c_int]
        self._lib.aida_body_controller_create_without_encoder_stall_fault.restype = ctypes.c_void_p
        self._lib.aida_body_controller_destroy.argtypes = [ctypes.c_void_p]
        self._lib.aida_body_controller_reset.argtypes = [ctypes.c_void_p]
        self._lib.aida_body_controller_set_velocity.argtypes = [ctypes.c_void_p, ctypes.c_float, ctypes.c_float]
        self._lib.aida_body_controller_set_velocity_yaw.argtypes = [
            ctypes.c_void_p,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
        ]
        self._lib.aida_body_controller_start_motion.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_float,
            ctypes.c_uint32,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_int,
            ctypes.c_uint32,
        ]
        self._lib.aida_body_controller_start_motion.restype = ctypes.c_int
        self._lib.aida_body_controller_stop_motion.argtypes = [ctypes.c_void_p]
        self._lib.aida_body_controller_update.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_int,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_int,
            ctypes.c_float,
            ctypes.POINTER(ctypes.c_float),
        ]
        create = (
            self._lib.aida_body_controller_create
            if encoder_stall_fault
            else self._lib.aida_body_controller_create_without_encoder_stall_fault
        )
        self._handle = create(
            max_speed_m_s,
            normal_acceleration_m_s2,
            head_retention_startup_time_s,
            head_retention_torque_ramp_s,
            head_retention_acceleration_limit_m_s2,
            head_retention_speed_limit_m_s,
            head_retention_torque_limit_nm,
            head_retention_position_gain_scale,
            head_retention_velocity_gain_scale,
            head_retention_tilt_gain_scale,
            head_retention_tilt_rate_gain_scale,
            head_retention_centering_x_gain_m_s_per_rad,
            head_retention_centering_y_gain_m_s_per_rad,
            head_retention_tilt_damping_x_gain_m_per_rad,
            head_retention_tilt_damping_y_gain_m_per_rad,
            head_retention_release_time_s,
            head_retention_operation_acceleration_limit_m_s2,
            head_retention_operation_speed_limit_m_s,
            head_retention_operation_torque_limit_nm,
            1 if drive_layout == "differential2" else 0,
        )
        if not self._handle:
            raise RuntimeError("failed to allocate body controller")

    def close(self) -> None:
        if self._handle:
            self._lib.aida_body_controller_destroy(self._handle)
            self._handle = None

    def __enter__(self) -> BodyControllerBridge:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def reset(self) -> None:
        self._lib.aida_body_controller_reset(self._handle)

    def set_velocity(self, x: float, y: float) -> None:
        self._lib.aida_body_controller_set_velocity(self._handle, x, y)

    def set_velocity_yaw(self, x: float, y: float, yaw_rate_dps: float) -> None:
        self._lib.aida_body_controller_set_velocity_yaw(self._handle, x, y, yaw_rate_dps)

    def start_motion(
        self,
        action: int,
        intensity: float,
        duration_ms: int,
        linear_x: float,
        linear_y: float,
        head_yaw_rate_dps: float,
        keep_face_direction: bool,
        now_us: int,
    ) -> bool:
        return bool(
            self._lib.aida_body_controller_start_motion(
                self._handle,
                action,
                intensity,
                duration_ms,
                linear_x,
                linear_y,
                head_yaw_rate_dps,
                int(keep_face_direction),
                now_us,
            )
        )

    def update(
        self,
        timestamp_us: int,
        accel_m_s2: np.ndarray,
        gyro_rad_s: np.ndarray,
        imu_valid: bool,
        wheel_speed_rad_s: np.ndarray,
        encoders_valid: bool,
        dt_s: float,
    ) -> np.ndarray:
        output = (ctypes.c_float * OUTPUT_FLOAT_COUNT)()
        self._lib.aida_body_controller_update(
            self._handle,
            timestamp_us,
            *(float(value) for value in accel_m_s2),
            *(float(value) for value in gyro_rad_s),
            int(imu_valid),
            *(float(value) for value in wheel_speed_rad_s),
            int(encoders_valid),
            dt_s,
            output,
        )
        return np.array(output, dtype=np.float32)
