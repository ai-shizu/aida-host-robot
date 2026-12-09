"""Spherical-contact geometry for omni wheels inside the AIDA shell."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


def _unit(vector: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vector))
    if norm < 1e-12:
        raise ValueError("cannot normalize a zero vector")
    return vector / norm


def wrap_angle_rad(angle: float) -> float:
    return math.atan2(math.sin(angle), math.cos(angle))


def orientation_angle_modulo_pi_rad(angle: float) -> float:
    """Fold a wheel direction into the signless mount orientation in [-90, 90] deg."""
    wrapped = wrap_angle_rad(angle)
    if wrapped > math.pi / 2.0:
        return wrapped - math.pi
    if wrapped < -math.pi / 2.0:
        return wrapped + math.pi
    return wrapped


@dataclass(frozen=True)
class OmniSphericalContact:
    """Tangent-plane directions for one omni wheel on the inner spherical shell.

    ``traction_direction`` is the signed shell-force direction for positive motor
    torque.  ``axle_direction`` is signless as a physical axle direction, but is
    kept as a unit vector for convenient projections.  The mount orientation is
    measured in the tangent plane from the production radial-drive orientation
    toward the circumferential direction.
    """

    contact_point_m: np.ndarray
    normal_direction: np.ndarray
    traction_direction: np.ndarray
    axle_direction: np.ndarray
    mount_orientation_rad: float
    traction_horizontal_projection: float
    traction_horizontal_angle_rad: float
    axle_horizontal_projection: float
    required_axle_pitch_rad: float
    meridional_roller_slip: float
    horizontal_mount_tangency_error_rad: float

    def rolling_torque_per_motor_torque(self, wheel_radius_m: float) -> np.ndarray:
        """Sphere torque r x F per unit motor torque, before reduction to planar rows."""
        return np.cross(self.contact_point_m, self.traction_direction) / wheel_radius_m

    def reduced_wrench_column(self, wheel_radius_m: float) -> np.ndarray:
        """Map a spherical-contact wheel torque to the reduced x/y/yaw wrench rows.

        Rolling in x is driven by sphere torque about y, and rolling in y by
        torque about x.  The sign convention matches the reduced planar model;
        a uniform motor wiring inversion is immaterial because torque limits are
        symmetric.
        """
        torque = self.rolling_torque_per_motor_torque(wheel_radius_m)
        return np.array([torque[1], -torque[0], torque[2]])


def omni_spherical_contact(
    x_m: float,
    y_m: float,
    horizontal_drive_angle_rad: float,
    *,
    contact_elevation_deg: float,
    shell_inner_radius_m: float,
) -> OmniSphericalContact:
    """Construct the tangent contact basis for an omni wheel.

    ``horizontal_drive_angle_rad`` is the positive horizontal projection of the
    shell-force direction used by the reduced layout model.  On a spherical side
    contact this is not the same angle as rotation in the tangent plane: the
    meridional traction direction has only a small horizontal projection at the
    CAD contact elevation.  The required tangent-plane mount rotation is
    therefore solved so the horizontal projection matches this input angle.
    """
    horizontal_radius = math.hypot(x_m, y_m)
    if horizontal_radius < 1e-12:
        raise ValueError("omni side contacts need a nonzero horizontal contact azimuth")
    phi = math.atan2(y_m, x_m)
    beta = math.radians(contact_elevation_deg)
    radial = np.array([math.cos(phi), math.sin(phi), 0.0])
    azimuth = np.array([-math.sin(phi), math.cos(phi), 0.0])
    vertical = np.array([0.0, 0.0, 1.0])

    normal = math.cos(beta) * radial + math.sin(beta) * vertical
    meridional = -math.sin(beta) * radial + math.cos(beta) * vertical
    relative_angle = horizontal_drive_angle_rad - phi
    horizontal_orientation = orientation_angle_modulo_pi_rad(relative_angle)
    meridional_horizontal_scale = -math.sin(beta)
    if abs(meridional_horizontal_scale) < 1e-9:
        raise ValueError("horizontal-drive inversion is singular at an equatorial side contact")
    mount_orientation = math.atan2(
        meridional_horizontal_scale * math.sin(horizontal_orientation),
        math.cos(horizontal_orientation),
    )
    unsigned_traction = (
        math.cos(mount_orientation) * meridional + math.sin(mount_orientation) * azimuth
    )
    desired_horizontal = np.array(
        [math.cos(horizontal_drive_angle_rad), math.sin(horizontal_drive_angle_rad)]
    )
    horizontal_projection = unsigned_traction[:2]
    traction_sign = 1.0
    if float(horizontal_projection @ desired_horizontal) < 0.0:
        traction_sign = -1.0
    traction = traction_sign * unsigned_traction
    axle = _unit(np.cross(traction, normal))
    # Axle sign is arbitrary; choose the sign whose horizontal projection best
    # matches the perpendicular horizontal axle direction used by the planar model.
    planar_axle = np.array([-desired_horizontal[1], desired_horizontal[0]])
    if float(axle[:2] @ planar_axle) < 0.0:
        axle = -axle

    traction_horizontal_norm = float(np.linalg.norm(traction[:2]))
    if traction_horizontal_norm > 1e-12:
        traction_horizontal_angle = math.atan2(traction[1], traction[0])
    else:
        traction_horizontal_angle = 0.0
    axle_horizontal_norm = float(np.linalg.norm(axle[:2]))
    required_pitch = math.asin(min(1.0, abs(float(axle[2]))))
    meridional_slip = abs(float(axle @ meridional))
    horizontal_axle = np.array(
        [-math.sin(horizontal_drive_angle_rad), math.cos(horizontal_drive_angle_rad), 0.0]
    )
    horizontal_error = math.asin(min(1.0, abs(float(horizontal_axle @ normal))))

    return OmniSphericalContact(
        contact_point_m=shell_inner_radius_m * normal,
        normal_direction=normal,
        traction_direction=traction,
        axle_direction=axle,
        mount_orientation_rad=mount_orientation,
        traction_horizontal_projection=traction_horizontal_norm,
        traction_horizontal_angle_rad=traction_horizontal_angle,
        axle_horizontal_projection=axle_horizontal_norm,
        required_axle_pitch_rad=required_pitch,
        meridional_roller_slip=meridional_slip,
        horizontal_mount_tangency_error_rad=horizontal_error,
    )
