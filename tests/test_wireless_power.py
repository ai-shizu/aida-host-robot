import unittest

import numpy as np

from simulation.wireless_power import (
    AxiGrid,
    AxisymmetricSolver,
    capacitive_reactive_voltage_rms,
    cylindrical_magnet_field,
    evaluate_link_impedance,
    free_space_self_inductance,
    interpolate_axi,
    make_scenarios,
    mutual_inductance_coaxial_loops,
    mutual_inductance_offset_loops,
    mutual_inductance_turns,
    simulate_series_series_link,
)


class WirelessPowerTest(unittest.TestCase):
    def test_offset_loop_mutual_inductance_reduces_to_coaxial_result(self):
        numerical = mutual_inductance_offset_loops(
            0.020,
            0.002,
            0.020,
            -0.002,
            lateral_offset_m=0.0,
            angular_samples=256,
        )
        exact = mutual_inductance_coaxial_loops(0.020, 0.020, 0.004)

        self.assertAlmostEqual(numerical / exact, 1.0, places=10)

    def test_magnet_surface_charge_model_matches_external_axis_field(self):
        radius = 0.010
        thickness = 0.005
        remanence = 1.17

        def exact_axis_field(z):
            return (
                remanence
                / 2.0
                * (
                    (z + thickness / 2.0) / np.sqrt(radius**2 + (z + thickness / 2.0) ** 2)
                    - (z - thickness / 2.0) / np.sqrt(radius**2 + (z - thickness / 2.0) ** 2)
                )
            )

        for z in (thickness / 2.0 + 0.003, thickness / 2.0 + 0.010):
            numerical = cylindrical_magnet_field(
                np.array([[0.0, 0.0, z]]),
                (0.0, 0.0, 0.0),
                radius,
                thickness,
                remanence,
                radial_samples=20,
                angular_samples=32,
            )[0, 2]
            self.assertAlmostEqual(numerical / exact_axis_field(z), 1.0, delta=0.02)

    def test_axisymmetric_solver_matches_free_space_loop_mutual_inductance(self):
        grid = AxiGrid.create(rmax_m=0.10, zmax_m=0.07, zmin_m=-0.07, step_m=0.001)
        solver = AxisymmetricSolver(
            grid,
            np.ones(grid.shape, dtype=complex),
            np.zeros(grid.shape),
            frequency_hz=0.0,
        )
        a_phi = solver.solve_loops([(0.020, 0.004, 1.0)])
        a_at_receiver = interpolate_axi(grid, a_phi, np.array([[0.020, -0.004]]))[0]
        finite_element_mutual = (2.0 * np.pi * 0.020 * a_at_receiver).real
        exact = mutual_inductance_coaxial_loops(0.020, 0.020, 0.008)

        self.assertAlmostEqual(finite_element_mutual / exact, 1.0, delta=0.10)

    def test_recommended_geometry_meets_two_watt_power_budget(self):
        scenario = make_scenarios()["phi15_curved_ferrite"]
        impedance = evaluate_link_impedance(
            AxiGrid.create(step_m=0.00075),
            scenario,
            110.0e3,
        )
        circuit = simulate_series_series_link(
            impedance,
            110.0e3,
            output_power_dc_w=2.0,
            output_voltage_v=5.0,
            tuning_frequency_hz=110.0e3,
        )

        self.assertAlmostEqual(circuit.output_power_dc_w, 2.0, places=9)
        self.assertGreater(circuit.efficiency, 0.55)
        self.assertLess(circuit.input_power_w, 4.0)
        self.assertLess(circuit.inverter_voltage_rms_v, 24.0)
        self.assertLess(circuit.inverter_current_rms_a, 1.0)
        self.assertLess(circuit.magnet_eddy_loss_w_estimate, 0.75)

    def test_flat_rigid_coil_is_materially_worse_than_curved_coil(self):
        scenarios = make_scenarios()

        def filament_coupling(scenario):
            tx_turns = scenario.coil.turn_positions(scenario.shell, "tx")
            rx_turns = scenario.coil.turn_positions(scenario.shell, "rx")
            mutual = mutual_inductance_turns(tx_turns, rx_turns)
            self_tx = free_space_self_inductance(tx_turns, scenario.coil.wire_radius_m)
            self_rx = free_space_self_inductance(rx_turns, scenario.coil.wire_radius_m)
            return mutual / np.sqrt(self_tx * self_rx)

        curved = filament_coupling(scenarios["phi15_curved_ferrite"])
        flat = filament_coupling(scenarios["phi15_flat_ferrite"])

        self.assertLess(flat, 0.6 * curved)

    def test_capacitive_shell_crossing_requires_impractical_voltage(self):
        voltage = capacitive_reactive_voltage_rms(
            output_power_w=2.0,
            frequency_hz=2.0e6,
            plate_area_m2=6.0e-4,
            shell_thickness_m=0.0025,
            total_air_gap_m=0.001,
        )

        self.assertGreater(voltage, 300.0)


if __name__ == "__main__":
    unittest.main()
