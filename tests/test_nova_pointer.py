"""Logik des Hinzeigens: Phasen, Flugbahn, Label-Platz, Pixel-Umrechnung."""
import math
import unittest

from core.nova import pointer as P


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.home = (100.0, 900.0)
        self.target = (1200.0, 300.0)
        self.plan = P.Plan(self.home, self.target, self.home)

    def test_phases_in_order(self):
        names = [n for n, _ in self.plan.phases]
        self.assertEqual(names, ["lift", "fly", "orbit", "back", "dive"])
        self.assertEqual(self.plan.phase_at(0.0)[0], "lift")
        self.assertEqual(self.plan.phase_at(self.plan.total + 1)[0], "done")
        self.assertAlmostEqual(self.plan.phase_at(self.plan.phase_start("orbit") + P.ORBIT_S / 2)[1], 0.5)

    def test_start_and_end_at_home(self):
        self.assertEqual(self.plan.position(0.0), self.home)
        self.assertEqual(self.plan.position(self.plan.total), self.home)
        self.assertEqual(self.plan.scale(0.0), 0.0)
        self.assertEqual(self.plan.scale(self.plan.total), 0.0)

    def test_middle_near_target(self):
        t = self.plan.phase_start("orbit") + P.ORBIT_S / 2
        self.assertLess(math.dist(self.plan.position(t), self.target), P.ORBIT_RADIUS + P.WOBBLE + 0.1)
        self.assertGreater(self.plan.ring_strength(t), 0.99)

    def test_position_is_continuous(self):
        step = 1 / 120
        last = self.plan.position(0.0)
        t = step
        while t < self.plan.total:
            now = self.plan.position(t)
            self.assertLess(math.dist(now, last), 60, f"Sprung bei t={t:.3f}")
            last, t = now, t + step

    def test_arc_bends_away_from_straight_line(self):
        t = self.plan.phase_start("fly") + self.plan.phases[1][1] / 2
        x, y = self.plan.position(t)
        (x0, y0), (x1, y1) = self.home, self.plan.p_orbit
        dist = abs((x1 - x0) * (y0 - y) - (x0 - x) * (y1 - y0)) / math.dist(self.home, self.plan.p_orbit)
        self.assertGreater(dist, 20)

    def test_not_animated_appears_at_target(self):
        plan = P.Plan(self.home, self.target, self.home, animated=False)
        self.assertNotIn("fly", [n for n, _ in plan.phases])
        self.assertLess(math.dist(plan.position(0.0), self.target), P.ORBIT_RADIUS + 1)
        self.assertLess(math.dist(plan.position(plan.total), self.target), P.ORBIT_RADIUS + 1)

    def test_cancel_plan_goes_straight_home(self):
        plan = P.Plan((800.0, 400.0), None, self.home, fast=True)
        self.assertEqual([n for n, _ in plan.phases], ["back", "dive"])
        self.assertLess(plan.total, 1.0)
        self.assertEqual(plan.position(plan.total), self.home)
        self.assertEqual(plan.ring_strength(0.1), 0.0)

    def test_retarget_starts_where_the_orb_is(self):
        here = (500.0, 500.0)
        plan = P.Plan(here, (900.0, 200.0), self.home, lift=0.0)
        self.assertEqual(plan.phases[0][0], "fly")
        self.assertEqual(plan.position(0.0), here)

    def test_ring_pulses(self):
        pulses = P.ring_pulses(0.3)
        self.assertEqual(len(pulses), 2)
        for radius, alpha in pulses:
            self.assertGreater(radius, 0)
            self.assertTrue(0.0 <= alpha <= 1.0)


class LabelTests(unittest.TestCase):
    screen = (0, 0, 1920, 1080)

    def fits(self, x, y, size):
        return x >= 0 and y >= 0 and x + size[0] <= 1920 and y + size[1] <= 1080

    def test_center_prefers_below_in_upper_half(self):
        x, y, side = P.label_placement((960, 300), (160, 34), self.screen)
        self.assertEqual(side, "unten")
        self.assertGreater(y, 300)

    def test_lower_half_goes_above(self):
        _x, y, side = P.label_placement((960, 900), (160, 34), self.screen)
        self.assertEqual(side, "oben")
        self.assertLess(y, 900)

    def test_edges_stay_on_screen(self):
        for target in ((5, 5), (1915, 5), (5, 1075), (1915, 1075), (960, 2), (2, 540)):
            x, y, _side = P.label_placement(target, (160, 34), self.screen)
            self.assertTrue(self.fits(x, y, (160, 34)), target)

    def test_second_screen_offset(self):
        x, y, _side = P.label_placement((2900, 100), (160, 34), (1920, 0, 1280, 720))
        self.assertGreaterEqual(x, 1920)
        self.assertLessEqual(x + 160, 3200)


class ConversionTests(unittest.TestCase):
    # Links 1920x1080 bei 100 %, rechts 2880x1620 physisch bei 150 % (logisch 1920x1080 ab x=1920)
    monitors = [((0, 0, 1920, 1080), (0, 0, 1920, 1080), 1.0),
                ((1920, 0, 2880, 1620), (1920, 0, 1920, 1080), 1.5)]

    def test_first_monitor_unchanged(self):
        self.assertEqual(P.physical_to_logical(500, 300, self.monitors), (500, 300))

    def test_second_monitor_scaled(self):
        x, y = P.physical_to_logical(1920 + 1500, 750, self.monitors)
        self.assertAlmostEqual(x, 1920 + 1000)
        self.assertAlmostEqual(y, 500)

    def test_origin_of_second_monitor(self):
        self.assertEqual(P.physical_to_logical(1920, 0, self.monitors), (1920, 0))

    def test_point_outside_snaps_to_nearest(self):
        x, y = P.physical_to_logical(-50, 10, self.monitors)
        self.assertEqual((x, y), (0, 10))

    def test_no_monitors(self):
        self.assertEqual(P.physical_to_logical(12, 34, []), (12.0, 34.0))


if __name__ == "__main__":
    unittest.main()
