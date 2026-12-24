from threading import Event, Lock
from time import monotonic, sleep
import unittest

import numpy as np

from computer_vision.video_source import VideoSourcePool


class _FakeCapture:
    def __init__(self) -> None:
        self._read_count = 0
        self._released = Event()

    def isOpened(self) -> bool:
        return True

    def set(self, _property: int, _value: int) -> bool:
        return True

    def read(self):
        if self._released.is_set():
            return False, None
        self._read_count += 1
        if self._read_count == 1:
            return True, np.zeros((2, 2, 3), dtype=np.uint8)
        return False, None

    def release(self) -> None:
        self._released.set()


class VideoSourceTests(unittest.TestCase):
    def test_pool_shares_capture_and_source_reconnects(self) -> None:
        factory_lock = Lock()
        captures: list[_FakeCapture] = []
        second_capture_created = Event()

        def capture_factory(_source):
            with factory_lock:
                capture = _FakeCapture()
                captures.append(capture)
                if len(captures) >= 2:
                    second_capture_created.set()
                return capture

        camera = {
            "source_type": "dvr_nvr",
            "source_reference": "rtsp://recorder.local/channel/1",
        }
        pool = VideoSourcePool(capture_factory)
        source = pool.acquire(camera)
        self.assertIs(source, pool.acquire(camera))
        try:
            self.assertTrue(second_capture_created.wait(timeout=2))
            deadline = monotonic() + 2
            last_frame_at = None
            while monotonic() < deadline and last_frame_at is None:
                _, frame, _, last_frame_at = source.read_after(0, timeout=0.05)
            self.assertIsNotNone(frame)
            self.assertIsNotNone(last_frame_at)
            self.assertEqual(len(captures), 2)
        finally:
            pool.release(camera)
            self.assertIs(source, pool.acquire(camera))
            pool.release(camera)
            pool.release(camera)

        deadline = monotonic() + 1
        while source.status != "offline" and monotonic() < deadline:
            sleep(0.01)
        self.assertEqual(source.status, "offline")
