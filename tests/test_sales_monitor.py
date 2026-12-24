import unittest

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None
    np = None

from computer_vision.sales_monitor import CounterCrossingDetector


@unittest.skipUnless(cv2 is not None and np is not None, "OpenCV is unavailable")
class SalesMonitorTests(unittest.TestCase):
    def _frame(self, x0: int, x1: int) -> object:
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        cv2.rectangle(
            frame,
            (x0, 190),
            (x1, 290),
            (255, 255, 255),
            -1,
        )
        return frame

    def test_reconnect_delay_is_bounded_by_backoff(self) -> None:
        from computer_vision.sales_monitor import _reconnect_delay

        self.assertEqual(_reconnect_delay(1, 2, 30), 2)
        self.assertEqual(_reconnect_delay(4, 2, 30), 16)
        self.assertEqual(_reconnect_delay(20, 2, 30), 30)
    def test_detects_left_to_right_counter_exit(self) -> None:
        detector = CounterCrossingDetector(
            [[0, 0], [1, 0], [1, 1], [0, 1]],
            min_area=100,
            max_distance=200,
        )
        self.assertIsNone(detector.observe(self._frame(80, 180), 1, 1))
        self.assertIsNone(detector.observe(self._frame(230, 330), 2, 2))
        crossing = detector.observe(self._frame(370, 470), 3, 3)
        self.assertIsNotNone(crossing)
        self.assertEqual(crossing.event_type, "counter_exit")
        self.assertEqual(crossing.direction, "left-to-right")

    def test_detects_right_to_left_return(self) -> None:
        detector = CounterCrossingDetector(
            [[0, 0], [1, 0], [1, 1], [0, 1]],
            min_area=100,
            max_distance=200,
        )
        self.assertIsNone(detector.observe(self._frame(500, 600), 1, 1))
        self.assertIsNone(detector.observe(self._frame(350, 450), 2, 2))
        crossing = detector.observe(self._frame(210, 310), 3, 3)
        self.assertIsNotNone(crossing)
        self.assertEqual(crossing.event_type, "counter_return")
        self.assertEqual(crossing.direction, "right-to-left")

    def test_does_not_cross_when_motion_stays_on_one_side(self) -> None:
        detector = CounterCrossingDetector(
            [[0, 0], [1, 0], [1, 1], [0, 1]],
            min_area=100,
            max_distance=200,
        )
        self.assertIsNone(detector.observe(self._frame(80, 180), 1, 1))
        self.assertIsNone(detector.observe(self._frame(130, 230), 2, 2))
        self.assertIsNone(detector.observe(self._frame(180, 280), 3, 3))

    def test_rejects_exit_direction_that_does_not_match_axis(self) -> None:
        with self.assertRaisesRegex(ValueError, "exit_direction"):
            CounterCrossingDetector(
                [[0, 0], [1, 0], [1, 1], [0, 1]],
                crossing_axis="vertical",
                exit_direction="top-to-bottom",
            )


if __name__ == "__main__":
    unittest.main()
