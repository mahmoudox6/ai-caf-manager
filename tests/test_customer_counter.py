import unittest

from computer_vision.customer_counter import LineCrossingCounter


class LineCrossingCounterTests(unittest.TestCase):
    def test_crosses_both_directions_and_obeys_cooldown(self) -> None:
        counter = LineCrossingCounter(320, margin=10, cooldown_seconds=1.5)
        self.assertIsNone(counter.observe(1, 100, 1, now=10.0))
        self.assertIsNone(counter.observe(1, 320, 2, now=10.5))
        self.assertEqual(counter.observe(1, 400, 3, now=11.0), "ENTER")
        self.assertIsNone(counter.observe(1, 400, 4, now=12.0))
        self.assertEqual(counter.observe(1, 100, 5, now=13.0), "EXIT")

    def test_direction_can_be_reversed_and_stale_tracks_are_removed(self) -> None:
        counter = LineCrossingCounter(
            320,
            margin=0,
            cooldown_seconds=0,
            stale_after_frames=2,
            enter_direction="right-to-left",
        )
        self.assertIsNone(counter.observe(1, 400, 1, now=1))
        self.assertIsNone(counter.observe(2, 400, 5, now=2))
        self.assertIsNone(counter.observe(1, 100, 6, now=3))
        self.assertEqual(counter.observe(2, 100, 7, now=4), "ENTER")

    def test_margin_does_not_change_the_tracked_side(self) -> None:
        counter = LineCrossingCounter(320, margin=15, cooldown_seconds=0)
        self.assertIsNone(counter.observe(1, 100, 1, now=1))
        self.assertIsNone(counter.observe(1, 320, 2, now=2))
        self.assertEqual(counter.observe(1, 400, 3, now=3), "ENTER")


if __name__ == "__main__":
    unittest.main()
