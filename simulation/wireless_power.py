"""Wireless power transfer model for the AIDA magnetic head.

The model combines three levels of approximation:

* exact filament mutual inductance for parallel circular coil turns, used for
  lateral-misalignment sweeps;
* an axisymmetric magneto-quasistatic finite-difference solve, used for the
  curved shell, ferrite backing, and eddy currents induced in the permanent
  magnets;
* a linear series-series resonant circuit model, used to estimate efficiency
  and the inverter operating point.

The two off-center magnets on each side are represented in the axisymmetric
solve by azimuthally weighted annuli.  That approximation is useful for
system-level loss and coupling estimates, but it is not a replacement for a
final 3D finite-element model.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from scipy.interpolate import RegularGridInterpolator
from scipy.special import ellipe, ellipk

MU0 = 4.0e-7 * np.pi
NDFEB_CONDUCTIVITY_S_PER_M = 0.667e6
COPPER_RESISTIVITY_OHM_M = 1.72e-8
ACRYLIC_RELATIVE_PERMITTIVITY = 2.7
EPSILON0_F_PER_M = 8.8541878128e-12


@dataclass(frozen=True)
class ShellSpec:
    """Acrylic spherical shell dimensions in metres."""

    inner_radius_m: float = 0.0725
    thickness_m: float = 0.0025

    @property
    def outer_radius_m(self) -> float:
        return self.inner_radius_m + self.thickness_m

    def inner_z(self, horizontal_radius: np.ndarray | float) -> np.ndarray | float:
        rho = np.asarray(horizontal_radius)
        return np.sqrt(self.inner_radius_m**2 - rho**2)

    def outer_z(self, horizontal_radius: np.ndarray | float) -> np.ndarray | float:
        rho = np.asarray(horizontal_radius)
        return np.sqrt(self.outer_radius_m**2 - rho**2)


@dataclass(frozen=True)
class MagnetLayout:
    """Two off-center cylindrical coupling magnets on each side of the shell."""

    diameter_m: float
    thickness_m: float
    spacing_m: float
    total_gap_m: float
    remanence_t: float = 1.17  # typical N35 surface-remanence class value
    external_standoff_m: float = 0.0007

    @property
    def radius_m(self) -> float:
        return self.diameter_m / 2.0

    @property
    def center_radius_m(self) -> float:
        return self.spacing_m / 2.0

    @property
    def annulus_inner_radius_m(self) -> float:
        return max(0.0, self.center_radius_m - self.radius_m)

    @property
    def annulus_outer_radius_m(self) -> float:
        return self.center_radius_m + self.radius_m

    @property
    def annulus_fill_fraction(self) -> float:
        """Azimuthal fill fraction of the two discrete magnets in the annulus."""
        cylinder_area = 2.0 * np.pi * self.radius_m**2
        annulus_area = np.pi * (
            self.annulus_outer_radius_m**2 - self.annulus_inner_radius_m**2
        )
        return min(1.0, cylinder_area / annulus_area)


@dataclass(frozen=True)
class CoilSpec:
    """Annular multi-turn coil surrounding the off-center magnet pair."""

    inner_radius_m: float
    outer_radius_m: float
    turns: int
    conformal: bool
    wire_radius_m: float = 0.00025
    clearance_m: float = 0.0005
    ac_resistance_ohm: float = 0.25

    @property
    def radii_m(self) -> np.ndarray:
        return np.linspace(self.inner_radius_m, self.outer_radius_m, self.turns)

    @property
    def mean_wire_length_m(self) -> float:
        return float(np.sum(2.0 * np.pi * self.radii_m))

    @property
    def solid_copper_dc_resistance_ohm(self) -> float:
        area = np.pi * self.wire_radius_m**2
        return COPPER_RESISTIVITY_OHM_M * self.mean_wire_length_m / area

    def turn_positions(self, shell: ShellSpec, side: str) -> tuple[np.ndarray, np.ndarray]:
        """Return horizontal radii and z coordinates of coaxial circular turns."""
        radii = self.radii_m
        if self.conformal:
            if side == "tx":
                z = shell.inner_z(radii) - self.clearance_m
            elif side == "rx":
                z = shell.outer_z(radii) + self.clearance_m
            else:
                raise ValueError("side must be 'tx' or 'rx'")
        else:
            if side == "tx":
                # A rigid flat transmitter coil must clear the shell at its outer edge.
                z = np.full_like(
                    radii,
                    float(shell.inner_z(self.outer_radius_m)) - self.clearance_m,
                )
            elif side == "rx":
                # A flat receiver bottom is tangent to the top of the spherical shell.
                z = np.full_like(radii, shell.outer_radius_m + self.clearance_m)
            else:
                raise ValueError("side must be 'tx' or 'rx'")
        return radii, np.asarray(z, dtype=float)

    def z_at_radius(self, shell: ShellSpec, side: str, radius: np.ndarray) -> np.ndarray:
        radii, z = self.turn_positions(shell, side)
        return np.interp(radius, radii, z)


@dataclass(frozen=True)
class FerriteSpec:
    thickness_m: float = 0.0005
    relative_permeability_real: float = 120.0
    relative_permeability_imag: float = 5.0

    @property
    def complex_relative_permeability(self) -> complex:
        return complex(
            self.relative_permeability_real,
            -self.relative_permeability_imag,
        )


@dataclass(frozen=True)
class LinkScenario:
    name: str
    shell: ShellSpec
    magnet: MagnetLayout
    coil: CoilSpec
    ferrite: FerriteSpec | None
    description: str


@dataclass(frozen=True)
class AxiGrid:
    """Uniform cylindrical grid for the axisymmetric solve."""

    r: np.ndarray
    z: np.ndarray

    @classmethod
    def create(
        cls,
        rmax_m: float = 0.12,
        zmax_m: float = 0.13,
        step_m: float = 0.0005,
        zmin_m: float | None = -0.04,
    ) -> AxiGrid:
        nr = int(round(rmax_m / step_m)) + 1
        zmin = -zmax_m if zmin_m is None else zmin_m
        nz = int(round((zmax_m - zmin) / step_m)) + 1
        return cls(
            r=np.linspace(0.0, rmax_m, nr),
            z=np.linspace(zmin, zmax_m, nz),
        )

    @property
    def dr(self) -> float:
        return float(self.r[1] - self.r[0])

    @property
    def dz(self) -> float:
        return float(self.z[1] - self.z[0])

    @property
    def shape(self) -> tuple[int, int]:
        return len(self.r), len(self.z)

    def coordinates(self) -> tuple[np.ndarray, np.ndarray]:
        return self.r[:, None] * np.ones((1, len(self.z))), self.z[None, :] * np.ones(
            (len(self.r), 1)
        )


def mutual_inductance_coaxial_loops(
    radius_a_m: float,
    radius_b_m: np.ndarray | float,
    separation_m: np.ndarray | float,
) -> np.ndarray | float:
    """Mutual inductance of coaxial parallel circular filament loops."""
    a = float(radius_a_m)
    b = np.asarray(radius_b_m, dtype=float)
    z = np.asarray(separation_m, dtype=float)
    m = 4.0 * a * b / ((a + b) ** 2 + z**2)
    k = np.sqrt(m)
    result = MU0 * np.sqrt(a * b) * ((2.0 / k - k) * ellipk(m) - (2.0 / k) * ellipe(m))
    if np.isscalar(radius_b_m) and np.isscalar(separation_m):
        return float(result)
    return result


def circular_loop_vector_potential(
    source_radius_m: float,
    cylindrical_radius_m: np.ndarray,
    axial_separation_m: float,
) -> np.ndarray:
    """Azimuthal vector potential per ampere of a coaxial circular current loop."""
    rho = np.asarray(cylindrical_radius_m, dtype=float)
    out = np.zeros_like(rho)
    mask = rho > 1.0e-12
    mutual = mutual_inductance_coaxial_loops(
        source_radius_m,
        rho[mask],
        axial_separation_m,
    )
    out[mask] = mutual / (2.0 * np.pi * rho[mask])
    return out


def mutual_inductance_offset_loops(
    radius_a_m: float,
    z_a_m: float,
    radius_b_m: float,
    z_b_m: float,
    lateral_offset_m: float,
    angular_samples: int = 192,
) -> float:
    """Mutual inductance of parallel circular loops with a lateral x offset."""
    theta = (np.arange(angular_samples) + 0.5) * 2.0 * np.pi / angular_samples
    x = lateral_offset_m + radius_b_m * np.cos(theta)
    y = radius_b_m * np.sin(theta)
    rho = np.sqrt(x**2 + y**2)
    gamma = np.arctan2(y, x)
    a_phi = circular_loop_vector_potential(radius_a_m, rho, z_b_m - z_a_m)
    integrand = a_phi * radius_b_m * np.cos(theta - gamma)
    return float(np.sum(integrand) * (2.0 * np.pi / angular_samples))


def mutual_inductance_turns(
    tx_turns: tuple[np.ndarray, np.ndarray],
    rx_turns: tuple[np.ndarray, np.ndarray],
    lateral_offset_m: float = 0.0,
    angular_samples: int = 192,
) -> float:
    """Sum pair-wise mutual inductance for two coaxial multi-turn coils."""
    tx_r, tx_z = tx_turns
    rx_r, rx_z = rx_turns
    total = 0.0
    for ra, za in zip(tx_r, tx_z, strict=True):
        for rb, zb in zip(rx_r, rx_z, strict=True):
            if lateral_offset_m == 0.0:
                total += float(
                    mutual_inductance_coaxial_loops(ra, rb, zb - za)
                )
            else:
                total += mutual_inductance_offset_loops(
                    ra,
                    za,
                    rb,
                    zb,
                    lateral_offset_m,
                    angular_samples=angular_samples,
                )
    return total


def free_space_self_inductance(
    turns: tuple[np.ndarray, np.ndarray],
    wire_radius_m: float,
) -> float:
    """Approximate multi-turn self inductance from loop self and mutual terms."""
    radii, z = turns
    total = 0.0
    for i, radius in enumerate(radii):
        total += MU0 * radius * (np.log(8.0 * radius / wire_radius_m) - 2.0)
        for j in range(i + 1, len(radii)):
            total += 2.0 * float(
                mutual_inductance_coaxial_loops(
                    radius,
                    radii[j],
                    z[j] - z[i],
                )
            )
    return float(total)


def magnet_z_regions(scenario: LinkScenario) -> dict[str, tuple[float, float]]:
    """Axisymmetric internal/external magnet z ranges in metres."""
    shell = scenario.shell
    magnet = scenario.magnet
    rho = magnet.center_radius_m
    shell_outer_z = float(shell.outer_z(rho))
    inner_top_z = shell_outer_z - magnet.total_gap_m
    external_bottom_z = shell_outer_z + magnet.external_standoff_m
    return {
        "internal": (inner_top_z - magnet.thickness_m, inner_top_z),
        "external": (external_bottom_z, external_bottom_z + magnet.thickness_m),
    }


def material_matrices(
    grid: AxiGrid,
    scenario: LinkScenario,
    include_ferrite: bool = True,
    include_magnet_conductivity: bool = True,
) -> tuple[np.ndarray, np.ndarray, dict[str, np.ndarray]]:
    """Build complex permeability, conductivity, and region masks."""
    nr, nz = grid.shape
    rr, zz = grid.coordinates()
    mur = np.ones((nr, nz), dtype=complex)
    sigma = np.zeros((nr, nz), dtype=float)
    masks: dict[str, np.ndarray] = {}

    magnet = scenario.magnet
    annulus = (rr >= magnet.annulus_inner_radius_m) & (
        rr <= magnet.annulus_outer_radius_m
    )
    effective_sigma = NDFEB_CONDUCTIVITY_S_PER_M * magnet.annulus_fill_fraction
    for region_name, (zmin, zmax) in magnet_z_regions(scenario).items():
        mask = annulus & (zz >= zmin) & (zz <= zmax)
        masks[f"magnet_{region_name}"] = mask
        mur[mask] = 1.05
        if include_magnet_conductivity:
            sigma[mask] = effective_sigma

    if include_ferrite and scenario.ferrite is not None:
        ferrite_mask = np.zeros((nr, nz), dtype=bool)
        coil = scenario.coil
        for side in ("tx", "rx"):
            z_coil = coil.z_at_radius(scenario.shell, side, rr)
            in_radial_range = (rr >= coil.inner_radius_m) & (rr <= coil.outer_radius_m)
            direction = -1.0 if side == "tx" else 1.0
            z_ferrite_surface = z_coil + direction * coil.wire_radius_m
            if side == "tx":
                side_mask = (
                    in_radial_range
                    & (zz <= z_ferrite_surface)
                    & (zz >= z_ferrite_surface - scenario.ferrite.thickness_m)
                )
            else:
                side_mask = (
                    in_radial_range
                    & (zz >= z_ferrite_surface)
                    & (zz <= z_ferrite_surface + scenario.ferrite.thickness_m)
                )
            ferrite_mask |= side_mask
            masks[f"ferrite_{side}"] = side_mask
        # The annular coil/ferrite radial range leaves a central cutout for the
        # mechanical magnet pair.
        mur[ferrite_mask] = scenario.ferrite.complex_relative_permeability

    return mur, sigma, masks


def _harmonic_mean(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return 2.0 * a * b / (a + b)


def build_axisymmetric_system(
    grid: AxiGrid,
    mur: np.ndarray,
    sigma: np.ndarray,
    frequency_hz: float,
) -> sp.csr_matrix:
    """Build the finite-difference complex Aphi system.

    The azimuthal magneto-quasistatic equation is

        -d/dz((1/mu) dA/dz)
        -d/dr((1/mu) (dA/dr + A/r)) + j omega sigma A = Jphi.

    Dirichlet A=0 boundaries are used at the outer box and on the axis.  The
    outer box is several coil diameters away for the scenarios in this module.
    """
    r = grid.r
    z = grid.z
    nr = len(r)
    nz = len(z)
    dr = grid.dr
    dz = grid.dz
    invmu = 1.0 / (MU0 * mur)
    ni = nr - 2
    nj = nz - 2
    unknowns = ni * nj
    ii = np.arange(1, nr - 1)[:, None]
    jj = np.arange(1, nz - 1)[None, :]
    center = (ii - 1) * nj + (jj - 1)

    inv_zp = _harmonic_mean(invmu[1:-1, 2:], invmu[1:-1, 1:-1])
    inv_zm = _harmonic_mean(invmu[1:-1, 1:-1], invmu[1:-1, 0:-2])
    inv_rp = _harmonic_mean(invmu[1:-1, 1:-1], invmu[2:, 1:-1])
    inv_rm = _harmonic_mean(invmu[0:-2, 1:-1], invmu[1:-1, 1:-1])
    rhp = (r[1:-1, None] + r[2:, None]) / 2.0
    rhm = (r[0:-2, None] + r[1:-1, None]) / 2.0

    c_zp = -inv_zp / dz**2
    c_zm = -inv_zm / dz**2
    diag = (inv_zp + inv_zm) / dz**2

    coef_ip1 = inv_rp * (1.0 / dr + 1.0 / (2.0 * rhp))
    coef_i_plus = inv_rp * (-1.0 / dr + 1.0 / (2.0 * rhp))
    coef_i_minus = inv_rm * (1.0 / dr + 1.0 / (2.0 * rhm))
    coef_im1 = inv_rm * (-1.0 / dr + 1.0 / (2.0 * rhm))
    diag = diag - coef_i_plus / dr + coef_i_minus / dr
    c_ip = -coef_ip1 / dr
    c_im = coef_im1 / dr
    diag = diag + 1j * 2.0 * np.pi * frequency_hz * sigma[1:-1, 1:-1]

    rows: list[np.ndarray] = []
    cols: list[np.ndarray] = []
    vals: list[np.ndarray] = []

    def add_coefficients(offset_i: int, offset_j: int, coefficient: np.ndarray) -> None:
        local_i = np.arange(ni)[:, None] + offset_i
        local_j = np.arange(nj)[None, :] + offset_j
        valid = (local_i >= 0) & (local_i < ni) & (local_j >= 0) & (local_j < nj)
        rows.append(center[valid].ravel())
        cols.append((center + offset_i * nj + offset_j)[valid].ravel())
        vals.append(coefficient[valid].ravel())

    add_coefficients(0, 0, diag)
    add_coefficients(1, 0, c_ip)
    add_coefficients(-1, 0, c_im)
    add_coefficients(0, 1, c_zp)
    add_coefficients(0, -1, c_zm)

    return sp.csr_matrix(
        (
            np.concatenate(vals),
            (np.concatenate(rows), np.concatenate(cols)),
        ),
        shape=(unknowns, unknowns),
    )


class AxisymmetricSolver:
    """Factored axisymmetric solver reusable for multiple source coils."""

    def __init__(
        self,
        grid: AxiGrid,
        mur: np.ndarray,
        sigma: np.ndarray,
        frequency_hz: float,
    ) -> None:
        self.grid = grid
        self.frequency_hz = frequency_hz
        matrix = build_axisymmetric_system(grid, mur, sigma, frequency_hz)
        self.factorization = spla.splu(matrix.tocsc())

    def solve_loops(self, loops: Iterable[tuple[float, float, float]]) -> np.ndarray:
        """Solve for Aphi from ``(radius, z, current)`` circular filaments."""
        grid = self.grid
        current_density = np.zeros(grid.shape, dtype=float)
        for radius, z_position, current in loops:
            # Distribute each filament bilinearly over the adjacent grid nodes.
            # Nearest-neighbor snapping otherwise quantizes the closely spaced
            # spiral turns and biases the mutual inductance by much more than the
            # finite-boundary error of the solver itself.
            r_position = (radius - grid.r[0]) / grid.dr
            z_position_normalized = (z_position - grid.z[0]) / grid.dz
            ir_base = int(np.floor(r_position))
            iz_base = int(np.floor(z_position_normalized))
            r_fraction = r_position - ir_base
            z_fraction = z_position_normalized - iz_base
            for ir, r_weight in (
                (ir_base, 1.0 - r_fraction),
                (ir_base + 1, r_fraction),
            ):
                for iz, z_weight in (
                    (iz_base, 1.0 - z_fraction),
                    (iz_base + 1, z_fraction),
                ):
                    if 0 <= ir < len(grid.r) and 0 <= iz < len(grid.z):
                        current_density[ir, iz] += (
                            current * r_weight * z_weight / (grid.dr * grid.dz)
                        )
        rhs = current_density[1:-1, 1:-1].ravel()
        solution = self.factorization.solve(rhs)
        a_phi = np.zeros(grid.shape, dtype=complex)
        a_phi[1:-1, 1:-1] = solution.reshape((len(grid.r) - 2, len(grid.z) - 2))
        return a_phi


def interpolate_axi(
    grid: AxiGrid,
    values: np.ndarray,
    points_rz: np.ndarray,
) -> np.ndarray:
    """Bilinear interpolation of complex grid values at ``(r, z)`` points."""
    real_interp = RegularGridInterpolator(
        (grid.r, grid.z),
        values.real,
        bounds_error=False,
        fill_value=0.0,
    )
    imag_interp = RegularGridInterpolator(
        (grid.r, grid.z),
        values.imag,
        bounds_error=False,
        fill_value=0.0,
    )
    return real_interp(points_rz) + 1j * imag_interp(points_rz)


def flux_linkage(
    grid: AxiGrid,
    a_phi: np.ndarray,
    turns: tuple[np.ndarray, np.ndarray],
) -> complex:
    """Flux linkage per ampere for coaxial circular turns."""
    radii, z = turns
    points = np.column_stack([radii, z])
    a_values = interpolate_axi(grid, a_phi, points)
    return complex(np.sum(2.0 * np.pi * radii * a_values))


def volume_power_density_integral(
    grid: AxiGrid,
    a_phi: np.ndarray,
    sigma: np.ndarray,
    frequency_hz: float,
    mask: np.ndarray,
) -> float:
    """Eddy power at one ampere RMS excitation inside a conductive region."""
    rr, _ = grid.coordinates()
    omega = 2.0 * np.pi * frequency_hz
    volume = 2.0 * np.pi * rr * grid.dr * grid.dz
    density = sigma * (omega * np.abs(a_phi)) ** 2
    return float(np.sum(density[mask] * volume[mask]))


def volume_power_cross_integral(
    grid: AxiGrid,
    a_phi_first: np.ndarray,
    a_phi_second: np.ndarray,
    sigma: np.ndarray,
    frequency_hz: float,
    mask: np.ndarray,
) -> complex:
    """Cross-power coefficient for two one-ampere RMS field solutions."""
    rr, _ = grid.coordinates()
    omega = 2.0 * np.pi * frequency_hz
    volume = 2.0 * np.pi * rr * grid.dr * grid.dz
    density = sigma * omega**2 * a_phi_first * np.conj(a_phi_second)
    return complex(np.sum(density[mask] * volume[mask]))


@dataclass(frozen=True)
class LinkImpedance:
    frequency_hz: float
    inductance_tx_h: float
    inductance_rx_h: float
    mutual_inductance_h: complex
    coupling_coefficient: float
    copper_resistance_tx_ohm: float
    copper_resistance_rx_ohm: float
    magnetic_loss_resistance_tx_ohm: float
    magnetic_loss_resistance_rx_ohm: float
    magnet_power_tx_w_at_1a: float
    magnet_power_rx_w_at_1a: float
    magnet_power_cross_w_at_1a: complex


def evaluate_link_impedance(
    grid: AxiGrid,
    scenario: LinkScenario,
    frequency_hz: float,
) -> LinkImpedance:
    """Extract frequency-domain coupled-coil impedance parameters."""
    tx_turns = scenario.coil.turn_positions(scenario.shell, "tx")
    rx_turns = scenario.coil.turn_positions(scenario.shell, "rx")
    tx_loops = [(float(r), float(z), 1.0) for r, z in zip(*tx_turns, strict=True)]
    rx_loops = [(float(r), float(z), 1.0) for r, z in zip(*rx_turns, strict=True)]

    # The free-space filament calculation anchors the grid-dependent self term.
    # The axisymmetric solve supplies the ferrite/eddy correction and mutual term.
    mur_air, sigma_air, _ = material_matrices(
        grid,
        scenario,
        include_ferrite=False,
        include_magnet_conductivity=False,
    )
    air_solver = AxisymmetricSolver(grid, mur_air, sigma_air, frequency_hz)
    a_tx_air = air_solver.solve_loops(tx_loops)
    a_rx_air = air_solver.solve_loops(rx_loops)
    raw_l_tx_air = flux_linkage(grid, a_tx_air, tx_turns).real
    raw_l_rx_air = flux_linkage(grid, a_rx_air, rx_turns).real
    analytic_l_tx = free_space_self_inductance(tx_turns, scenario.coil.wire_radius_m)
    analytic_l_rx = free_space_self_inductance(rx_turns, scenario.coil.wire_radius_m)
    scale_tx = analytic_l_tx / raw_l_tx_air
    scale_rx = analytic_l_rx / raw_l_rx_air

    mur, sigma, masks = material_matrices(
        grid,
        scenario,
        include_ferrite=True,
        include_magnet_conductivity=True,
    )
    material_solver = AxisymmetricSolver(grid, mur, sigma, frequency_hz)
    a_tx = material_solver.solve_loops(tx_loops)
    a_rx = material_solver.solve_loops(rx_loops)
    flux_tx_tx = flux_linkage(grid, a_tx, tx_turns)
    flux_rx_rx = flux_linkage(grid, a_rx, rx_turns)
    flux_rx_tx = flux_linkage(grid, a_tx, rx_turns)
    flux_tx_rx = flux_linkage(grid, a_rx, tx_turns)
    mutual = (flux_rx_tx + flux_tx_rx) / 2.0

    omega = 2.0 * np.pi * frequency_hz
    inductance_tx = float(scale_tx * flux_tx_tx.real)
    inductance_rx = float(scale_rx * flux_rx_rx.real)
    magnetic_loss_tx = float(max(0.0, -omega * flux_tx_tx.imag))
    magnetic_loss_rx = float(max(0.0, -omega * flux_rx_rx.imag))
    coupling = float(abs(mutual) / np.sqrt(inductance_tx * inductance_rx))

    magnet_power_tx_excited = 0.0
    magnet_power_rx_excited = 0.0
    magnet_power_cross = 0.0 + 0.0j
    for region in ("internal", "external"):
        mask = masks[f"magnet_{region}"]
        magnet_power_tx_excited += volume_power_density_integral(
            grid,
            a_tx,
            sigma,
            frequency_hz,
            mask,
        )
        magnet_power_rx_excited += volume_power_density_integral(
            grid,
            a_rx,
            sigma,
            frequency_hz,
            mask,
        )
        magnet_power_cross += volume_power_cross_integral(
            grid,
            a_tx,
            a_rx,
            sigma,
            frequency_hz,
            mask,
        )

    return LinkImpedance(
        frequency_hz=frequency_hz,
        inductance_tx_h=inductance_tx,
        inductance_rx_h=inductance_rx,
        mutual_inductance_h=mutual,
        coupling_coefficient=coupling,
        copper_resistance_tx_ohm=scenario.coil.ac_resistance_ohm,
        copper_resistance_rx_ohm=scenario.coil.ac_resistance_ohm,
        magnetic_loss_resistance_tx_ohm=magnetic_loss_tx,
        magnetic_loss_resistance_rx_ohm=magnetic_loss_rx,
        magnet_power_tx_w_at_1a=magnet_power_tx_excited,
        magnet_power_rx_w_at_1a=magnet_power_rx_excited,
        magnet_power_cross_w_at_1a=magnet_power_cross,
    )


@dataclass(frozen=True)
class CircuitResult:
    frequency_hz: float
    output_power_dc_w: float
    input_power_w: float
    efficiency: float
    inverter_voltage_rms_v: float
    inverter_current_rms_a: float
    receiver_current_rms_a: float
    transmitter_copper_loss_w: float
    receiver_copper_loss_w: float
    magnetic_loss_w: float
    magnet_eddy_loss_w_estimate: float
    series_capacitance_tx_f: float
    series_capacitance_rx_f: float


def rectifier_equivalent_resistance(output_voltage_v: float, output_power_w: float) -> float:
    """Fundamental-equivalent resistance of a full-bridge rectifier load."""
    dc_resistance = output_voltage_v**2 / output_power_w
    return 8.0 / np.pi**2 * dc_resistance


def simulate_series_series_link(
    impedance: LinkImpedance,
    frequency_hz: float,
    output_power_dc_w: float = 2.0,
    output_voltage_v: float = 5.0,
    tuning_frequency_hz: float = 150.0e3,
    rectifier_efficiency: float = 0.88,
    mutual_scale: float = 1.0,
) -> CircuitResult:
    """Solve the linear fundamental-frequency series-series resonant link."""
    omega = 2.0 * np.pi * frequency_hz
    omega_tune = 2.0 * np.pi * tuning_frequency_hz
    c_tx = 1.0 / (omega_tune**2 * impedance.inductance_tx_h)
    c_rx = 1.0 / (omega_tune**2 * impedance.inductance_rx_h)
    r_load = rectifier_equivalent_resistance(output_voltage_v, output_power_dc_w)

    r_tx = (
        impedance.copper_resistance_tx_ohm
        + impedance.magnetic_loss_resistance_tx_ohm
    )
    r_rx = (
        impedance.copper_resistance_rx_ohm
        + impedance.magnetic_loss_resistance_rx_ohm
    )
    z_tx = r_tx + 1j * omega * impedance.inductance_tx_h + 1.0 / (1j * omega * c_tx)
    z_rx = (
        r_rx
        + r_load
        + 1j * omega * impedance.inductance_rx_h
        + 1.0 / (1j * omega * c_rx)
    )
    z_mutual = 1j * omega * impedance.mutual_inductance_h * mutual_scale
    mesh = np.array([[z_tx, z_mutual], [z_mutual, z_rx]], dtype=complex)
    currents_unit = np.linalg.solve(mesh, np.array([1.0 + 0.0j, 0.0 + 0.0j]))
    output_unit = abs(currents_unit[1]) ** 2 * r_load
    required_rectifier_input_w = output_power_dc_w / rectifier_efficiency
    scale = np.sqrt(required_rectifier_input_w / output_unit)
    currents = currents_unit * scale
    inverter_voltage = float(scale)

    input_power = float(np.real(inverter_voltage * np.conj(currents[0])))
    output_rectifier_input = abs(currents[1]) ** 2 * r_load
    output_dc = output_rectifier_input * rectifier_efficiency
    efficiency = float(output_dc / input_power) if input_power > 0.0 else 0.0

    tx_copper = float(abs(currents[0]) ** 2 * impedance.copper_resistance_tx_ohm)
    rx_copper = float(abs(currents[1]) ** 2 * impedance.copper_resistance_rx_ohm)
    # Complex mutual inductance makes the mesh include cross-coupled magnetic
    # loss, so the power-balance residual is the total ferrite/eddy loss.
    magnetic_loss = float(
        input_power - output_rectifier_input - tx_copper - rx_copper
    )
    # In the first-order misalignment sweep, scale the two-coil field
    # interaction with the same factor as the complex mutual impedance.
    magnet_eddy = float(
        abs(currents[0]) ** 2 * impedance.magnet_power_tx_w_at_1a
        + abs(currents[1]) ** 2 * impedance.magnet_power_rx_w_at_1a
        + 2.0
        * np.real(
            currents[0]
            * np.conj(currents[1])
            * impedance.magnet_power_cross_w_at_1a
            * mutual_scale
        )
    )

    return CircuitResult(
        frequency_hz=frequency_hz,
        output_power_dc_w=float(output_dc),
        input_power_w=input_power,
        efficiency=efficiency,
        inverter_voltage_rms_v=inverter_voltage,
        inverter_current_rms_a=float(abs(currents[0])),
        receiver_current_rms_a=float(abs(currents[1])),
        transmitter_copper_loss_w=tx_copper,
        receiver_copper_loss_w=rx_copper,
        magnetic_loss_w=magnetic_loss,
        magnet_eddy_loss_w_estimate=magnet_eddy,
        series_capacitance_tx_f=c_tx,
        series_capacitance_rx_f=c_rx,
    )


def cylindrical_magnet_field(
    points_xyz: np.ndarray,
    center_xyz: tuple[float, float, float],
    radius_m: float,
    thickness_m: float,
    remanence_t: float,
    radial_samples: int = 24,
    angular_samples: int = 32,
) -> np.ndarray:
    """Magnetic field of a uniformly z-magnetized cylinder by surface charges."""
    points = np.asarray(points_xyz, dtype=float)
    cx, cy, cz = center_xyz
    radial = (np.arange(radial_samples) + 0.5) * radius_m / radial_samples
    theta = (np.arange(angular_samples) + 0.5) * 2.0 * np.pi / angular_samples
    rr, tt = np.meshgrid(radial, theta, indexing="ij")
    area = rr * (radius_m / radial_samples) * (2.0 * np.pi / angular_samples)
    sx = cx + rr * np.cos(tt)
    sy = cy + rr * np.sin(tt)
    field = np.zeros_like(points)
    chunk = 256
    for start in range(0, len(points), chunk):
        stop = min(start + chunk, len(points))
        p = points[start:stop]
        accum = np.zeros_like(p)
        for z_sign in (1.0, -1.0):
            qx = sx.ravel()[:, None]
            qy = sy.ravel()[:, None]
            qz = cz + z_sign * thickness_m / 2.0
            dx = p[:, 0][None, :] - qx
            dy = p[:, 1][None, :] - qy
            dz = np.broadcast_to(p[:, 2][None, :] - qz, dx.shape)
            distance_cubed = np.sqrt(dx**2 + dy**2 + dz**2) ** 3
            weights = (z_sign * area.ravel())[:, None, None]
            accum += (remanence_t / (4.0 * np.pi)) * np.sum(
                weights
                * np.stack([dx, dy, dz], axis=2)
                / distance_cubed[:, :, None],
                axis=0,
            )
        field[start:stop] = accum
    return field


def magnet_centers(scenario: LinkScenario) -> list[tuple[str, tuple[float, float, float]]]:
    """Physical centers of the four cylindrical coupling magnets."""
    regions = magnet_z_regions(scenario)
    rho = scenario.magnet.center_radius_m
    centers: list[tuple[str, tuple[float, float, float]]] = []
    for side, x_sign in (("left", -1.0), ("right", 1.0)):
        for region, (zmin, zmax) in regions.items():
            centers.append(
                (
                    f"{region}_{side}",
                    (x_sign * rho, 0.0, (zmin + zmax) / 2.0),
                )
            )
    return centers


def combined_magnet_field(
    points_xyz: np.ndarray,
    scenario: LinkScenario,
    radial_samples: int = 24,
    angular_samples: int = 32,
) -> np.ndarray:
    """Sum the static field of the four coupling magnets."""
    total = np.zeros_like(points_xyz, dtype=float)
    for _, center in magnet_centers(scenario):
        total += cylindrical_magnet_field(
            points_xyz,
            center,
            scenario.magnet.radius_m,
            scenario.magnet.thickness_m,
            scenario.magnet.remanence_t,
            radial_samples=radial_samples,
            angular_samples=angular_samples,
        )
    return total


def capacitive_link_capacitance(
    plate_area_m2: float,
    shell_thickness_m: float,
    total_air_gap_m: float,
    acrylic_relative_permittivity: float = ACRYLIC_RELATIVE_PERMITTIVITY,
) -> float:
    """Series-equivalent capacitance of a two-capacitor shell crossing."""
    dielectric_length = total_air_gap_m + shell_thickness_m / acrylic_relative_permittivity
    one_capacitor = EPSILON0_F_PER_M * plate_area_m2 / dielectric_length
    return one_capacitor / 2.0


def capacitive_reactive_voltage_rms(
    output_power_w: float,
    frequency_hz: float,
    plate_area_m2: float,
    shell_thickness_m: float,
    total_air_gap_m: float,
) -> float:
    """Order-of-magnitude voltage for real power equal to capacitive reactive power.

    A practical capacitive coupler still needs resonant inductors and power-factor
    control, so this is a lower-bound scale estimate rather than a complete design.
    """
    capacitance = capacitive_link_capacitance(
        plate_area_m2,
        shell_thickness_m,
        total_air_gap_m,
    )
    return float(
        np.sqrt(output_power_w / (2.0 * np.pi * frequency_hz * capacitance))
    )


def make_scenarios() -> dict[str, LinkScenario]:
    """Create the geometry cases used by the report."""
    shell = ShellSpec()
    ferrite = FerriteSpec()
    scenarios: dict[str, LinkScenario] = {}

    def coil_for(magnet: MagnetLayout, conformal: bool) -> CoilSpec:
        inner = magnet.annulus_outer_radius_m + 0.0010
        outer = 0.0345
        width = outer - inner
        turns = max(8, int(np.floor(width / 0.00075)))
        return CoilSpec(
            inner_radius_m=inner,
            outer_radius_m=outer,
            turns=turns,
            conformal=conformal,
        )

    magnet_15 = MagnetLayout(
        diameter_m=0.015,
        thickness_m=0.003,
        spacing_m=0.0165,
        total_gap_m=0.00521,
    )
    magnet_20 = MagnetLayout(
        diameter_m=0.020,
        thickness_m=0.005,
        spacing_m=0.022,
        total_gap_m=0.00634,
    )

    scenarios["phi15_curved_ferrite"] = LinkScenario(
        name="φ15曲面コイル+フェライト",
        shell=shell,
        magnet=magnet_15,
        coil=coil_for(magnet_15, conformal=True),
        ferrite=ferrite,
        description="φ15×3磁石、球面追従コイル、フェライト裏打ち",
    )
    scenarios["phi20_curved_ferrite"] = LinkScenario(
        name="φ20曲面コイル+フェライト",
        shell=shell,
        magnet=magnet_20,
        coil=coil_for(magnet_20, conformal=True),
        ferrite=ferrite,
        description="φ20×5磁石、球面追従コイル、フェライト裏打ち",
    )
    scenarios["phi15_curved_no_ferrite"] = LinkScenario(
        name="φ15曲面コイルのみ",
        shell=shell,
        magnet=magnet_15,
        coil=coil_for(magnet_15, conformal=True),
        ferrite=None,
        description="φ15×3磁石、球面追従コイル、フェライトなし",
    )
    scenarios["phi15_flat_ferrite"] = LinkScenario(
        name="φ15平面コイル+フェライト",
        shell=shell,
        magnet=magnet_15,
        coil=coil_for(magnet_15, conformal=False),
        ferrite=ferrite,
        description="φ15×3磁石、剛体平面コイル、フェライト裏打ち",
    )
    return scenarios
