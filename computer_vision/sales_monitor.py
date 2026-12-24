import argparse
import base64
from dataclasses import dataclass
from datetime import datetime
import logging
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4

from computer_vision.camera_api import (
    authenticate as _authenticate,
    get_calibration,
    post_preview,
    request as _request,
)


LOGGER = logging.getLogger("ai_sales_monitor")


def _reconnect_delay(
    attempt: int,
    reconnect_delay: float,
    max_reconnect_delay: float,
) -> float:
    return min(
        max_reconnect_delay,
        reconnect_delay * (2 ** min(max(0, attempt - 1), 5)),
    )


def _camera_health(
    *,
    camera_id: str,
    device_index: int,
    api_url: str,
    location_id: str,
    cookie: str | None,
) -> None:
    _request(
        api_url,
        "/api/ai-sales/camera-health",
        {
            "location_id": location_id,
            "camera_id": camera_id,
            "device_index": device_index,
            "status": "reconnecting",
        },
        cookie,
    )


def _report_camera_healthy(
    *,
    camera_id: str,
    device_index: int,
    api_url: str,
    location_id: str,
    cookie: str | None,
) -> None:
    _request(
        api_url,
        "/api/ai-sales/camera-health",
        {
            "location_id": location_id,
            "camera_id": camera_id,
            "device_index": device_index,
            "status": "healthy",
        },
        cookie,
    )


@dataclass
class TrackState:
    center_x: float
    center_y: float
    side: str
    last_seen_frame: int
    last_crossing_time: float | None = None


@dataclass(frozen=True)
class CounterCrossing:
    event_type: str
    direction: str
    center_x: float
    center_y: float


class CounterCrossingDetector:
    def __init__(
        self,
        roi: list[list[float]],
        *,
        crossing_axis: str = "vertical",
        exit_direction: str = "left-to-right",
        line_position: float = 0.5,
        min_area: int = 500,
        max_distance: float = 100,
        cooldown_seconds: float = 1.0,
        stale_after_frames: int = 12,
    ) -> None:
        if crossing_axis not in {"vertical", "horizontal"}:
            raise ValueError("crossing_axis must be vertical or horizontal")
        valid_directions = (
            {"left-to-right", "right-to-left"}
            if crossing_axis == "vertical"
            else {"top-to-bottom", "bottom-to-top"}
        )
        if exit_direction not in valid_directions:
            raise ValueError(
                f"exit_direction must be one of {sorted(valid_directions)}"
            )
        if not 0 < line_position < 1:
            raise ValueError("line_position must be greater than 0 and less than 1")
        if min_area <= 0 or max_distance <= 0 or cooldown_seconds < 0:
            raise ValueError(
                "min_area, max_distance, and cooldown_seconds must be positive"
            )
        self.roi = roi
        self.crossing_axis = crossing_axis
        self.exit_direction = exit_direction
        self.line_position = line_position
        self.min_area = min_area
        self.max_distance = max_distance
        self.cooldown_seconds = cooldown_seconds
        self.stale_after_frames = stale_after_frames
        self._previous_gray = None
        self._frame_shape: tuple[int, int] | None = None
        self._cached_roi_shape: tuple[int, int] | None = None
        self._cached_roi_mask = None
        self._open_kernel = None
        self._close_kernel = None
        self._tracks: dict[int, TrackState] = {}
        self._next_track_id = 1

    def observe(
        self,
        frame,
        frame_number: int,
        now: float | None = None,
    ) -> CounterCrossing | None:
        import cv2
        import numpy as np

        current_time = monotonic() if now is None else now
        self._frame_shape = frame.shape[:2]
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (5, 5), 0)
        if self._previous_gray is None:
            self._previous_gray = gray
            return None

        difference = cv2.absdiff(self._previous_gray, gray)
        self._previous_gray = gray
        _, motion = cv2.threshold(difference, 24, 255, cv2.THRESH_BINARY)
        if self._open_kernel is None:
            self._open_kernel = np.ones((3, 3), dtype=np.uint8)
            self._close_kernel = np.ones((7, 7), dtype=np.uint8)
        motion = cv2.morphologyEx(
            motion,
            cv2.MORPH_OPEN,
            self._open_kernel,
        )
        motion = cv2.morphologyEx(
            motion,
            cv2.MORPH_CLOSE,
            self._close_kernel,
        )
        frame_shape = frame.shape[:2]
        if self._cached_roi_mask is None or self._cached_roi_shape != frame_shape:
            self._cached_roi_mask = self._roi_mask(frame_shape)
            self._cached_roi_shape = frame_shape
        motion = cv2.bitwise_and(motion, motion, mask=self._cached_roi_mask)

        contours, _ = cv2.findContours(
            motion,
            cv2.RETR_EXTERNAL,
            cv2.CHAIN_APPROX_SIMPLE,
        )
        candidates = []
        for contour in contours:
            area = cv2.contourArea(contour)
            if area < self.min_area:
                continue
            moments = cv2.moments(contour)
            if moments["m00"] <= 0:
                continue
            center_x = moments["m10"] / moments["m00"]
            center_y = moments["m01"] / moments["m00"]
            candidates.append((center_x, center_y, area))

        if not candidates:
            self._prune(frame_number)
            return None

        candidates.sort(key=lambda candidate: candidate[2], reverse=True)
        track_id = self._nearest_track(candidates)
        if track_id is None:
            center_x, center_y, _ = candidates[0]
            track_id = self._next_track_id
            self._next_track_id += 1
            side = self._side(center_x, center_y)
            self._tracks[track_id] = TrackState(
                center_x,
                center_y,
                side,
                frame_number,
            )
            self._prune(frame_number)
            return None

        state = self._tracks[track_id]
        # absdiff yields both the old-position ghost and the new-position contour;
        # pick the farthest candidate so the track advances to the new position.
        center_x, center_y, _ = max(
            candidates,
            key=lambda candidate: (
                (state.center_x - candidate[0]) ** 2
                + (state.center_y - candidate[1]) ** 2
            )
            ** 0.5,
        )
        previous_side = state.side
        current_side = self._side(center_x, center_y)
        state.center_x = center_x
        state.center_y = center_y
        state.side = current_side
        state.last_seen_frame = frame_number
        if previous_side == current_side:
            self._prune(frame_number)
            return None
        if (
            state.last_crossing_time is not None
            and current_time - state.last_crossing_time
            <= self.cooldown_seconds
        ):
            self._prune(frame_number)
            return None

        direction = self._direction(previous_side, current_side)
        if direction is None:
            self._prune(frame_number)
            return None
        state.last_crossing_time = current_time
        self._prune(frame_number)
        return CounterCrossing(
            event_type=(
                "counter_exit"
                if direction == self.exit_direction
                else "counter_return"
            ),
            direction=direction,
            center_x=center_x,
            center_y=center_y,
        )

    def _roi_mask(self, frame_shape: tuple[int, int]) -> object:
        import cv2
        import numpy as np

        height, width = frame_shape
        points = np.array(
            [
                [
                    int(float(point[0]) * width),
                    int(float(point[1]) * height),
                ]
                for point in self.roi
            ],
            dtype=np.int32,
        )
        mask = np.zeros((height, width), dtype=np.uint8)
        cv2.fillPoly(mask, [points], 255)
        return mask

    def _side(self, center_x: float, center_y: float) -> str:
        height, width = self._roi_bounds()
        if self.crossing_axis == "vertical":
            line_x = width[0] + (width[1] - width[0]) * self.line_position
            return "left" if center_x < line_x else "right"
        line_y = height[0] + (height[1] - height[0]) * self.line_position
        return "top" if center_y < line_y else "bottom"

    def _direction(self, previous_side: str, current_side: str) -> str | None:
        if self.crossing_axis == "vertical":
            if previous_side == "left" and current_side == "right":
                return "left-to-right"
            if previous_side == "right" and current_side == "left":
                return "right-to-left"
        else:
            if previous_side == "top" and current_side == "bottom":
                return "top-to-bottom"
            if previous_side == "bottom" and current_side == "top":
                return "bottom-to-top"
        return None

    def _roi_bounds(self) -> tuple[tuple[float, float], tuple[float, float]]:
        if self._frame_shape is None:
            raise RuntimeError("Frame dimensions are not initialized")
        height, width = self._frame_shape
        x_values = [float(point[0]) * width for point in self.roi]
        y_values = [float(point[1]) * height for point in self.roi]
        return (min(y_values), max(y_values)), (min(x_values), max(x_values))

    def _nearest_track(
        self,
        candidates: list[tuple[float, float, float]],
    ) -> int | None:
        closest_id = None
        closest_distance = self.max_distance
        for track_id, state in self._tracks.items():
            distance = min(
                (
                    (state.center_x - center_x) ** 2
                    + (state.center_y - center_y) ** 2
                )
                ** 0.5
                for center_x, center_y, _ in candidates
            )
            if distance <= closest_distance:
                closest_id = track_id
                closest_distance = distance
        return closest_id

    def _prune(self, frame_number: int) -> None:
        stale = [
            track_id
            for track_id, state in self._tracks.items()
            if frame_number - state.last_seen_frame > self.stale_after_frames
        ]
        for track_id in stale:
            del self._tracks[track_id]


def _roi_crop(frame, polygon: list[list[float]]):
    import cv2
    import numpy as np

    height, width = frame.shape[:2]
    points = [
        [int(float(point[0]) * width), int(float(point[1]) * height)]
        for point in polygon
    ]
    mask = np.zeros((height, width), dtype="uint8")
    cv2.fillPoly(mask, [np.array(points, dtype="int32")], 255)
    x_values = [point[0] for point in points]
    y_values = [point[1] for point in points]
    x0, x1 = max(0, min(x_values)), min(width, max(x_values))
    y0, y1 = max(0, min(y_values)), min(height, max(y_values))
    if x1 <= x0 or y1 <= y0:
        raise RuntimeError("The configured counter ROI is empty.")
    cropped = frame[y0:y1, x0:x1]
    cropped_mask = mask[y0:y1, x0:x1]
    return cv2.bitwise_and(cropped, cropped, mask=cropped_mask)


def _encode_llm_frame(frame) -> bytes:
    import cv2

    height, width = frame.shape[:2]
    largest_dimension = max(height, width)
    if largest_dimension > 1024:
        scale = 1024 / largest_dimension
        frame = cv2.resize(
            frame,
            (max(1, int(width * scale)), max(1, int(height * scale))),
            interpolation=cv2.INTER_AREA,
        )
    for quality in (70, 55, 40):
        ok, encoded = cv2.imencode(
            ".jpg",
            frame,
            [cv2.IMWRITE_JPEG_QUALITY, quality],
        )
        if ok and len(encoded) <= 700 * 1024:
            return encoded.tobytes()
    raise RuntimeError("The camera crop exceeds the AI image size limit.")


def _capture_camera(
    *,
    api_url: str,
    location_id: str,
    camera_id: str,
    device_index: int,
    roi: list[list[float]],
    heartbeat_interval: float,
    crossing_axis: str,
    exit_direction: str,
    line_position: float,
    motion_min_area: int,
    motion_max_distance: float,
    crossing_cooldown: float,
    reconnect_delay: float,
    max_reconnect_delay: float,
    cookie: str | None,
    preview_interval: float,
) -> None:
    import cv2

    capture: object | None = None
    reconnect_attempt = 0
    while capture is None:
        capture = cv2.VideoCapture(device_index)
        if capture.isOpened():
            break
        capture.release()
        capture = None
        reconnect_attempt += 1
        delay = _reconnect_delay(
            reconnect_attempt,
            reconnect_delay,
            max_reconnect_delay,
        )
        LOGGER.warning(
            "%s could not open camera %s; retrying in %.1fs",
            camera_id,
            device_index,
            delay,
        )
        try:
            _camera_health(
                camera_id=camera_id,
                device_index=device_index,
                api_url=api_url,
                location_id=location_id,
                cookie=cookie,
            )
        except RuntimeError as error:
            LOGGER.warning("%s health update failed: %s", camera_id, error)
        sleep(delay)
    detector = CounterCrossingDetector(
        roi,
        crossing_axis=crossing_axis,
        exit_direction=exit_direction,
        line_position=line_position,
        min_area=motion_min_area,
        max_distance=motion_max_distance,
        cooldown_seconds=crossing_cooldown,
    )
    last_heartbeat = 0.0
    last_preview = 0.0
    crossing_count = 0
    last_crossing: dict | None = None
    frame_number = 0
    try:
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        try:
            _report_camera_healthy(
                camera_id=camera_id,
                device_index=device_index,
                api_url=api_url,
                location_id=location_id,
                cookie=cookie,
            )
        except RuntimeError as error:
            LOGGER.warning("%s health update failed: %s", camera_id, error)
        while True:
            if capture is None:
                reconnect_attempt += 1
                delay = _reconnect_delay(
                    reconnect_attempt,
                    reconnect_delay,
                    max_reconnect_delay,
                )
                LOGGER.warning(
                    "%s could not open camera %s; retrying in %.1fs",
                    camera_id,
                    device_index,
                    delay,
                )
                try:
                    _camera_health(
                        camera_id=camera_id,
                        device_index=device_index,
                        api_url=api_url,
                        location_id=location_id,
                        cookie=cookie,
                    )
                except RuntimeError as error:
                    LOGGER.warning("%s health update failed: %s", camera_id, error)
                sleep(delay)
                capture = cv2.VideoCapture(device_index)
                if not capture.isOpened():
                    capture.release()
                    capture = None
                    continue
                capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
                capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
                capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                try:
                    _report_camera_healthy(
                        camera_id=camera_id,
                        device_index=device_index,
                        api_url=api_url,
                        location_id=location_id,
                        cookie=cookie,
                    )
                except RuntimeError as error:
                    LOGGER.warning("%s health update failed: %s", camera_id, error)
                detector = CounterCrossingDetector(
                    roi,
                    crossing_axis=crossing_axis,
                    exit_direction=exit_direction,
                    line_position=line_position,
                    min_area=motion_min_area,
                    max_distance=motion_max_distance,
                    cooldown_seconds=crossing_cooldown,
                )
                frame_number = 0
                reconnect_attempt = 0

            success, frame = capture.read()
            if not success:
                capture.release()
                capture = None
                continue
                continue
            frame_number += 1
            now = monotonic()
            observed_at = (
                datetime.now()
                .astimezone()
                .isoformat(timespec="seconds")
            )
            try:
                if now - last_heartbeat >= heartbeat_interval:
                    _request(api_url, "/api/ai-sales/heartbeat", {
                        "location_id": location_id,
                        "camera_id": camera_id,
                        "seen_at": observed_at,
                    }, cookie)
                    last_heartbeat = now

                crossing = detector.observe(frame, frame_number, now)
                if now - last_preview >= preview_interval:
                    ok, encoded = cv2.imencode(
                        ".jpg",
                        frame,
                        [cv2.IMWRITE_JPEG_QUALITY, 70],
                    )
                    if ok:
                        post_preview(
                            api_url,
                            location_id,
                            camera_id,
                            base64.b64encode(encoded.tobytes()).decode("ascii"),
                            {
                                "crossing_count": crossing_count,
                                "last_crossing": last_crossing,
                            },
                            observed_at,
                            cookie,
                        )
                        last_preview = now
                if crossing is None:
                    continue
                crossing_count += 1
                last_crossing = {
                    "event_type": crossing.event_type,
                    "direction": crossing.direction,
                    "observed_at": observed_at,
                }

                crop = _roi_crop(frame, roi)
                frame_bytes = _encode_llm_frame(crop)
                frame_base64 = base64.b64encode(frame_bytes).decode("ascii")
                payload = {
                    "location_id": location_id,
                    "camera_id": camera_id,
                    "observed_at": observed_at,
                    "observations": [
                        {
                            "source": "counter_camera",
                            "detected_event_type": crossing.event_type,
                            "movement_direction": crossing.direction,
                            "crossing_axis": crossing_axis,
                            "frame": "jpeg_counter_roi",
                        }
                    ],
                    "frame_base64": frame_base64,
                    "transaction_id": f"camera-{camera_id}-{uuid4().hex}",
                }
                _request(api_url, "/api/ai-sales/events", payload, cookie)
            except RuntimeError as error:
                LOGGER.warning("%s: %s", camera_id, error)
    finally:
        if capture is not None:
            capture.release()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Send counter ROI frames to AI Sales Monitor.",
    )
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--location-id", default="main")
    parser.add_argument("--camera-1-device", type=int, default=0)
    parser.add_argument("--camera-2-device", type=int, default=1)
    parser.add_argument(
        "--heartbeat-interval",
        "--interval",
        dest="heartbeat_interval",
        type=float,
        default=3.0,
    )
    parser.add_argument(
        "--camera-1-crossing-axis",
        choices=("vertical", "horizontal"),
        default="vertical",
    )
    parser.add_argument(
        "--camera-1-exit-direction",
        choices=(
            "left-to-right",
            "right-to-left",
            "top-to-bottom",
            "bottom-to-top",
        ),
        default="left-to-right",
    )
    parser.add_argument("--camera-1-line-position", type=float, default=0.5)
    parser.add_argument(
        "--camera-2-crossing-axis",
        choices=("vertical", "horizontal"),
        default="vertical",
    )
    parser.add_argument(
        "--camera-2-exit-direction",
        choices=(
            "left-to-right",
            "right-to-left",
            "top-to-bottom",
            "bottom-to-top",
        ),
        default="left-to-right",
    )
    parser.add_argument("--camera-2-line-position", type=float, default=0.5)
    parser.add_argument("--motion-min-area", type=int, default=500)
    parser.add_argument("--motion-max-distance", type=float, default=100)
    parser.add_argument("--crossing-cooldown", type=float, default=1.0)
    parser.add_argument("--reconnect-delay", type=float, default=2.0)
    parser.add_argument("--max-reconnect-delay", type=float, default=30.0)
    parser.add_argument("--preview-interval", type=float, default=2.0)
    args = parser.parse_args()
    if args.heartbeat_interval < 1:
        parser.error("--heartbeat-interval must be at least 1 second")
    if not 0 < args.camera_1_line_position < 1:
        parser.error("--camera-1-line-position must be between 0 and 1")
    if not 0 < args.camera_2_line_position < 1:
        parser.error("--camera-2-line-position must be between 0 and 1")
    if args.motion_min_area <= 0:
        parser.error("--motion-min-area must be positive")
    if args.motion_max_distance <= 0:
        parser.error("--motion-max-distance must be positive")
    if args.crossing_cooldown < 0:
        parser.error("--crossing-cooldown cannot be negative")
    if args.reconnect_delay <= 0:
        parser.error("--reconnect-delay must be positive")
    if args.max_reconnect_delay < args.reconnect_delay:
        parser.error("--max-reconnect-delay cannot be less than reconnect-delay")
    if args.preview_interval < 1:
        parser.error("--preview-interval must be at least 1 second")
    return args


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = parse_args()
    cookie = _authenticate(args.api_url)
    config_payload, _ = _request(
        args.api_url,
        f"/api/ai-sales/config?location_id={args.location_id}",
        cookie=cookie,
    )
    config = config_payload.get("config")
    if not isinstance(config, dict):
        raise RuntimeError("Configure the two cameras from the dashboard first.")
    roi_1 = config.get("roi_1")
    roi_2 = config.get("roi_2")
    if not isinstance(roi_1, list) or not isinstance(roi_2, list):
        raise RuntimeError("Camera counter regions are not configured.")

    cameras = [
        (
            config["camera_1_id"],
            args.camera_1_device,
            roi_1,
            args.camera_1_crossing_axis,
            args.camera_1_exit_direction,
            args.camera_1_line_position,
        ),
        (
            config["camera_2_id"],
            args.camera_2_device,
            roi_2,
            args.camera_2_crossing_axis,
            args.camera_2_exit_direction,
            args.camera_2_line_position,
        ),
    ]
    resolved_cameras = []
    for camera_id, device_index, roi, axis, direction, position in cameras:
        calibration = get_calibration(
            args.api_url,
            args.location_id,
            camera_id,
            cookie,
        )
        if calibration is not None:
            roi = calibration.get("counter_region", roi)
            entrance = calibration.get("entrance")
            if isinstance(entrance, dict):
                line = entrance.get("line")
                if isinstance(line, list) and len(line) == 2:
                    axis = entrance["axis"]
                    direction = entrance["entry_direction"]
                    position = (
                        (line[0][0] + line[1][0]) / 2
                        if axis == "vertical"
                        else (line[0][1] + line[1][1]) / 2
                    )
        resolved_cameras.append(
            (camera_id, device_index, roi, axis, direction, position)
        )
    cameras = resolved_cameras
    for _, _, roi, crossing_axis, exit_direction, line_position in cameras:
        CounterCrossingDetector(
            roi,
            crossing_axis=crossing_axis,
            exit_direction=exit_direction,
            line_position=line_position,
        )
    threads = [
        Thread(
            target=_capture_camera,
            kwargs={
                "api_url": args.api_url,
                "location_id": args.location_id,
                "camera_id": camera_id,
                "device_index": device_index,
                "roi": roi,
                "heartbeat_interval": args.heartbeat_interval,
                "crossing_axis": crossing_axis,
                "exit_direction": exit_direction,
                "line_position": line_position,
                "motion_min_area": args.motion_min_area,
                "motion_max_distance": args.motion_max_distance,
                "crossing_cooldown": args.crossing_cooldown,
                "reconnect_delay": args.reconnect_delay,
                "max_reconnect_delay": args.max_reconnect_delay,
                "cookie": cookie,
                "preview_interval": args.preview_interval,
            },
            daemon=True,
        )
        for (
            camera_id,
            device_index,
            roi,
            crossing_axis,
            exit_direction,
            line_position,
        ) in cameras
    ]
    for thread in threads:
        thread.start()
    LOGGER.info("AI Sales Monitor camera worker started.")
    for thread in threads:
        thread.join()


if __name__ == "__main__":
    main()
