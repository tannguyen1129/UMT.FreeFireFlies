#!/usr/bin/env python3

import math
import unittest

from build_road_context import clipped_segment_length, numeric_lanes, point_segment_distance


class RoadContextGeometryTests(unittest.TestCase):
    def test_segment_fully_inside_circle(self) -> None:
        self.assertAlmostEqual(clipped_segment_length((-3, 0), (4, 0), 10), 7)

    def test_segment_crossing_circle_is_clipped(self) -> None:
        self.assertAlmostEqual(clipped_segment_length((-20, 0), (20, 0), 10), 20)

    def test_segment_outside_circle_has_zero_length(self) -> None:
        self.assertEqual(clipped_segment_length((20, 0), (30, 0), 10), 0)

    def test_point_to_segment_distance(self) -> None:
        self.assertTrue(math.isclose(point_segment_distance((0, 0), (3, -2), (3, 2)), 3))

    def test_lane_parser_does_not_impute(self) -> None:
        self.assertEqual(numeric_lanes("2;3"), 3)
        self.assertIsNone(numeric_lanes(None))
        self.assertIsNone(numeric_lanes("unknown"))


if __name__ == "__main__":
    unittest.main()
