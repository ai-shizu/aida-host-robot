import json
import unittest
from dataclasses import replace

import numpy as np

from simulate_bb8 import json_ready
from simulation.controller import DecoupledLQRController
from simulation.model import PhysicalParameters, linearized_plant, motor_torques_nm, planar_dynamics
from simulation.scenarios import (
    evaluate_result,
    parameter_sweep_cases,
    run_disturbance_scenario,
    run_waypoint_scenario,
)


class BB8SimulationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.params = PhysicalParameters()
        cls.controller = DecoupledLQRController(cls.params)

    def test_lqr_closed_loop_is_stable(self):
        self.assertLess(np.max(np.real(self.controller.closed_loop_eigenvalues)), 0.0)

    def test_linearization_matches_nonlinear_dynamics_near_equilibrium(self):
        state = np.array([0.0, 1e-5, 1e-5, 1e-5])
        torque = 1e-5
        nonlinear = planar_dynamics(state, torque, self.params)
        a_matrix, b_matrix = linearized_plant(self.params)
        linear = a_matrix @ state + b_matrix.reshape(-1) * torque
        np.testing.assert_allclose(nonlinear, linear, rtol=0.0, atol=3e-8)

    def test_forward_shell_torque_reaction_tilts_internal_mass_forward(self):
        derivative = planar_dynamics(np.zeros(4), 1e-3, self.params)

        self.assertGreater(derivative[1], 0.0)
        self.assertGreater(derivative[3], 0.0)

    def test_zero_translational_input_coefficient_still_tracks_waypoint(self):
        singular_inertia = (
            self.params.internal_mass_kg
            * self.params.com_offset_m
            * (self.params.radius_m - self.params.com_offset_m)
        )
        singular_params = replace(self.params, internal_inertia_kgm2=singular_inertia)
        _, b_matrix = linearized_plant(singular_params)
        self.assertEqual(float(b_matrix[1, 0]), 0.0)

        controller = DecoupledLQRController(singular_params)
        result = run_waypoint_scenario(
            singular_params,
            controller,
            duration_s=5.0,
            sample_rate_hz=200.0,
        )
        metrics = evaluate_result(result)

        self.assertTrue(metrics.finite)
        self.assertLess(metrics.final_position_error_mm, 1.0)
        self.assertLess(metrics.max_total_tilt_deg, 5.0)

    def test_waypoint_tracks_and_stays_stable(self):
        result = run_waypoint_scenario(
            self.params,
            self.controller,
            duration_s=5.0,
            sample_rate_hz=250.0,
        )
        metrics = evaluate_result(result)
        center_radius = np.linalg.norm(result.state[:, [0, 4]], axis=1)

        self.assertTrue(metrics.finite)
        self.assertLess(metrics.final_position_error_mm, 1.0)
        self.assertLess(metrics.settling_time_s, 0.8)
        self.assertLess(metrics.max_total_tilt_deg, 5.0)
        self.assertLess(metrics.max_speed_m_s, 0.055)
        self.assertLess(metrics.max_acceleration_m_s2, 0.06)
        self.assertLess(metrics.overshoot_mm, 10.0)
        self.assertLessEqual(metrics.max_axis_torque_nm, self.params.torque_limit_nm + 1e-12)
        self.assertLess(metrics.motor_torque_rated_fraction, 0.10)
        self.assertLess(float(np.max(center_radius)) + self.params.radius_m, 0.175)

    def test_truncated_waypoint_settling_is_unknown(self):
        result = run_waypoint_scenario(
            self.params,
            self.controller,
            duration_s=2.7,
            sample_rate_hz=100.0,
        )
        metrics = evaluate_result(result)

        self.assertLess(result.time_s[-1], result.reference_end_time_s)
        self.assertTrue(np.isnan(metrics.settling_time_s))

    def test_json_ready_writes_nonfinite_numbers_as_null(self):
        payload = json_ready(
            {
                "settling_time_s": float("nan"),
                "positive_infinity": np.inf,
                "finite": np.float64(1.25),
            }
        )
        encoded = json.dumps(payload, allow_nan=False)
        decoded = json.loads(encoded)

        self.assertIsNone(decoded["settling_time_s"])
        self.assertIsNone(decoded["positive_infinity"])
        self.assertEqual(decoded["finite"], 1.25)

    def test_disturbance_is_actively_damped(self):
        active = run_disturbance_scenario(
            self.params,
            self.controller,
            duration_s=4.0,
            sample_rate_hz=250.0,
        )
        passive = run_disturbance_scenario(
            self.params,
            self.controller,
            duration_s=4.0,
            sample_rate_hz=250.0,
            passive=True,
        )
        active_metrics = evaluate_result(active)
        passive_metrics = evaluate_result(passive)

        self.assertTrue(active_metrics.finite)
        self.assertLess(active_metrics.final_position_error_mm, 0.2)
        self.assertLess(active_metrics.final_window_max_tilt_deg, 0.05)
        self.assertGreater(
            passive_metrics.final_window_max_tilt_deg,
            10.0 * active_metrics.final_window_max_tilt_deg,
        )
        self.assertLessEqual(active_metrics.max_axis_torque_nm, self.params.torque_limit_nm + 1e-12)

    def test_fixed_controller_survives_representative_parameter_errors(self):
        cases = dict(parameter_sweep_cases(self.params))
        for label in (
            "COM offset -20%",
            "internal mass +15%",
            "damping -50%",
            "corner: heavy, low COM, low damping",
        ):
            with self.subTest(label=label):
                result = run_waypoint_scenario(
                    cases[label],
                    self.controller,
                    duration_s=4.5,
                    sample_rate_hz=200.0,
                )
                metrics = evaluate_result(result)
                self.assertTrue(metrics.finite)
                self.assertLess(metrics.final_position_error_mm, 2.0)
                self.assertLess(metrics.settling_time_s, 1.0)
                self.assertLess(metrics.max_total_tilt_deg, 5.0)

    def test_cross_drive_motor_allocation_has_large_rated_margin(self):
        motor_torques = motor_torques_nm(
            self.params.torque_limit_nm,
            -self.params.torque_limit_nm,
            self.params,
        )
        self.assertEqual(motor_torques.shape, (4,))
        self.assertLess(float(np.max(np.abs(motor_torques))), 0.15 * self.params.motor_rated_torque_nm)
        self.assertAlmostEqual(motor_torques[0], motor_torques[1])
        self.assertAlmostEqual(motor_torques[2], motor_torques[3])
        self.assertEqual(np.sign(motor_torques[0]), 1.0)
        self.assertEqual(np.sign(motor_torques[2]), -1.0)


if __name__ == "__main__":
    unittest.main()
