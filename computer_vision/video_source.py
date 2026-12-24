import logging
from threading import Condition, Event, Lock, Thread
from time import monotonic, sleep
from typing import Callable


LOGGER = logging.getLogger("camera_video_source")


def source_key(camera: dict) -> tuple[str, str | int]:
    if camera["source_type"] == "usb":
        return "usb", camera["device_index"]
    return "dvr_nvr", camera["source_reference"]


class SharedVideoSource:
    def __init__(
        self,
        source_type: str,
        source: str | int,
        *,
        reconnect_delay: float = 1.0,
        max_reconnect_delay: float = 30.0,
        capture_factory: Callable | None = None,
    ) -> None:
        if source_type not in {"usb", "dvr_nvr"}:
            raise ValueError("source_type must be usb or dvr_nvr")
        if reconnect_delay <= 0 or max_reconnect_delay < reconnect_delay:
            raise ValueError("Reconnect delays are invalid")
        self.source_type = source_type
        self.source = source
        self.reconnect_delay = reconnect_delay
        self.max_reconnect_delay = max_reconnect_delay
        self.capture_factory = capture_factory
        self._condition = Condition()
        self._stop = Event()
        self._capture_lock = Lock()
        self._capture = None
        self._frame = None
        self._sequence = 0
        self._status = "offline"
        self._last_frame_at: str | None = None
        self._thread = Thread(
            target=self._run,
            name=f"video-source-{source_type}",
            daemon=True,
        )
        self._thread.start()

    @property
    def status(self) -> str:
        with self._condition:
            return self._status

    @property
    def last_frame_at(self) -> str | None:
        with self._condition:
            return self._last_frame_at

    def read_after(
        self,
        sequence: int,
        timeout: float = 1.0,
    ) -> tuple[int, object | None, str, str | None]:
        with self._condition:
            if self._sequence == sequence and not self._stop.is_set():
                self._condition.wait(timeout=max(0.0, timeout))
            frame = self._frame
            if frame is not None:
                frame = frame.copy()
            return (
                self._sequence,
                frame if self._sequence != sequence else None,
                self._status,
                self._last_frame_at,
            )

    def close(self) -> None:
        self._stop.set()
        with self._condition:
            self._condition.notify_all()
        if self._thread.is_alive():
            self._thread.join(timeout=3)
        with self._capture_lock:
            if self._capture is not None:
                try:
                    self._capture.release()
                except Exception:
                    pass
                self._capture = None

    def _set_status(self, status: str) -> None:
        with self._condition:
            changed = self._status != status
            self._status = status
            self._condition.notify_all()
        if changed:
            LOGGER.info("Video source status changed: %s", status)

    def _new_capture(self):
        if self.capture_factory is not None:
            return self.capture_factory(self.source)
        import cv2

        if self.source_type == "dvr_nvr":
            parameters = [
                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
                5000,
                cv2.CAP_PROP_READ_TIMEOUT_MSEC,
                5000,
            ]
            try:
                return cv2.VideoCapture(
                    self.source,
                    cv2.CAP_FFMPEG,
                    parameters,
                )
            except (TypeError, cv2.error) as error:
                LOGGER.warning(
                    "OpenCV FFmpeg timeout settings unavailable; "
                    "using default RTSP capture backend: %s",
                    type(error).__name__,
                )
        return cv2.VideoCapture(self.source)

    def _run(self) -> None:
        attempt = 0
        while not self._stop.is_set():
            try:
                capture = self._new_capture()
            except Exception as error:
                self._set_status("reconnecting")
                LOGGER.warning("Could not create video capture: %s", type(error).__name__)
                attempt += 1
                self._stop.wait(self._retry_delay(attempt))
                continue

            if not capture.isOpened():
                capture.release()
                self._set_status("reconnecting")
                attempt += 1
                self._stop.wait(self._retry_delay(attempt))
                continue

            with self._capture_lock:
                self._capture = capture
            try:
                import cv2

                capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except (AttributeError, TypeError):
                LOGGER.debug("Capture backend does not support buffer-size control")

            attempt = 0
            while not self._stop.is_set():
                try:
                    success, frame = capture.read()
                except Exception as error:
                    LOGGER.warning("Video capture read error: %s", type(error).__name__)
                    self._set_status("reconnecting")
                    break
                if not success or frame is None:
                    self._set_status("reconnecting")
                    break
                from datetime import datetime

                observed_at = datetime.now().astimezone().isoformat(timespec="seconds")
                with self._condition:
                    self._frame = frame
                    self._sequence += 1
                    self._last_frame_at = observed_at
                    self._status = "healthy"
                    self._condition.notify_all()

            with self._capture_lock:
                if self._capture is capture:
                    try:
                        capture.release()
                    except Exception:
                        pass
                    self._capture = None
            if self._stop.is_set():
                self._set_status("offline")
                break
            with self._capture_lock:
                capture.release()
                if self._capture is capture:
                    self._capture = None
            if self._stop.is_set():
                break
            attempt += 1
            self._stop.wait(self._retry_delay(attempt))
        self._set_status("offline")

    def _retry_delay(self, attempt: int) -> float:
        return min(
            self.max_reconnect_delay,
            self.reconnect_delay * (2 ** min(max(attempt - 1, 0), 5)),
        )


class VideoSourcePool:
    def __init__(self, capture_factory: Callable | None = None) -> None:
        self._lock = Lock()
        self._sources: dict[tuple[str, str | int], tuple[SharedVideoSource, int]] = {}
        self.capture_factory = capture_factory

    def acquire(self, camera: dict) -> SharedVideoSource:
        key = source_key(camera)
        with self._lock:
            current = self._sources.get(key)
            if current is not None:
                source, users = current
                self._sources[key] = (source, users + 1)
                return source
            source_value = (
                camera["device_index"]
                if camera["source_type"] == "usb"
                else camera["source_reference"]
            )
            source = SharedVideoSource(
                camera["source_type"],
                source_value,
                capture_factory=self.capture_factory,
            )
            self._sources[key] = (source, 1)
            return source

    def release(self, camera: dict) -> None:
        key = source_key(camera)
        with self._lock:
            current = self._sources.get(key)
            if current is None:
                return
            source, users = current
            if users > 1:
                self._sources[key] = (source, users - 1)
                return
            del self._sources[key]
        source.close()

    def close(self) -> None:
        with self._lock:
            sources = [source for source, _ in self._sources.values()]
            self._sources.clear()
        for source in sources:
            source.close()
