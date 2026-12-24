import argparse
import base64
from datetime import datetime
import logging
import os
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep

from computer_vision.camera_api import (
    authenticate,
    get_calibration,
    post_camera_status,
    post_preview,
    request,
)
from computer_vision.customer_counter import LineCrossingCounter
from computer_vision.sales_monitor import (
    CounterCrossingDetector,
    _encode_llm_frame,
    _roi_crop,
)
from computer_vision.video_source import SharedVideoSource, VideoSourcePool
from database.core import DB_PATH
from database.cameras import list_enabled_camera_sources
from database.local_db import init_db, record_crossing, save_zone_occupancy
from computer_vision.zones import CameraZone, ZoneCounter


LOGGER = logging.getLogger("camera_worker")
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = PROJECT_ROOT / "yolo11n.pt"
DEFAULT_TRACKER = Path(__file__).resolve().with_name("cafe_tracker.yaml")


def _observed_at() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _counter_regions(calibration: dict | None) -> list[list[float]] | None:
    if not isinstance(calibration, dict):
        return None
    region = calibration.get("counter_region")
    if isinstance(region, list) and len(region) >= 3:
        return region
    return None


class CameraProcessor:
    def __init__(
        self,
        camera: dict,
        api_url: str,
        cookie: str | None,
        db_path: str | Path,
        model_path: Path,
        tracker_path: Path,
        stop: Event,
        frame_skip: int,
        preview_interval: float,
    ) -> None:
        self.camera = camera
        self.api_url = api_url
        self.cookie = cookie
        self.db_path = db_path
        self.model_path = model_path
        self.tracker_path = tracker_path
        self.stop = stop
        self.frame_skip = frame_skip
        self.preview_interval = preview_interval
        self.frame_number = 0
        self._last_calibration_check = 0.0
        self._last_status_post = 0.0
        self._last_preview = 0.0
        self._last_heartbeat = 0.0
        self._calibration: dict | None = None
        self._calibration_updated_at: str | None = None
        self._model = None
        self._line_counter: LineCrossingCounter | None = None
        self._zone_counter: ZoneCounter | None = None
        self._sales_detector: CounterCrossingDetector | None = None
        self._last_zone_counts: dict[str, int] | None = None
        self._last_zone_save = 0.0
        self._sales_roi_missing_reported = False

    def run(self, source: SharedVideoSource) -> None:
        if self.camera["purpose"] in {"entrance", "seating"}:
            if not self.model_path.is_file():
                raise FileNotFoundError(f"YOLO model file not found: {self.model_path}")
            if not self.tracker_path.is_file():
                raise FileNotFoundError(
                    f"Tracker configuration not found: {self.tracker_path}"
                )
            from ultralytics import YOLO

            self._model = YOLO(str(self.model_path))

        sequence = 0
        while not self.stop.is_set():
            sequence, frame, status, last_frame_at = source.read_after(
                sequence,
                timeout=1.0,
            )
            now = monotonic()
            if frame is None:
                self._post_status_if_due(status, last_frame_at, now)
                continue

            self._refresh_calibration(now)
            self._post_status_if_due("healthy", last_frame_at, now)
            if now - self._last_preview >= self.preview_interval:
                self._send_preview(frame, last_frame_at)
                self._last_preview = now

            self.frame_number += 1
            settings = self.camera["processing_settings"]
            skip = settings.get("frame_skip", self.frame_skip)
            if type(skip) is not int or not 1 <= skip <= 30:
                skip = self.frame_skip
            if self.frame_number % skip == 0:
                if self.camera["purpose"] == "ai_sales":
                    self._process_ai_sales(frame, now, last_frame_at)
                else:
                    self._process_people(frame, now)

            if (
                self.camera["purpose"] == "ai_sales"
                and now - self._last_heartbeat >= 3
            ):
                try:
                    request(
                        self.api_url,
                        "/api/ai-sales/heartbeat",
                        {
                            "location_id": self.camera["location_id"],
                            "camera_id": self.camera["camera_id"],
                            "seen_at": last_frame_at or _observed_at(),
                        },
                        self.cookie,
                    )
                except RuntimeError as error:
                    LOGGER.warning(
                        "%s heartbeat failed: %s",
                        self.camera["camera_id"],
                        error,
                    )
                self._last_heartbeat = now

    def _refresh_calibration(self, now: float) -> None:
        if now - self._last_calibration_check < 3:
            return
        self._last_calibration_check = now
        try:
            next_calibration = get_calibration(
                self.api_url,
                self.camera["location_id"],
                self.camera["camera_id"],
                self.cookie,
            )
        except RuntimeError as error:
            LOGGER.warning(
                "%s calibration refresh failed: %s",
                self.camera["camera_id"],
                error,
            )
            return
        updated_at = (
            next_calibration.get("updated_at")
            if isinstance(next_calibration, dict)
            else None
        )
        if updated_at == self._calibration_updated_at:
            return
        self._calibration = next_calibration
        self._calibration_updated_at = updated_at
        self._line_counter = None
        self._zone_counter = None
        self._sales_detector = None
        self._sales_roi_missing_reported = False

    def _post_status_if_due(
        self,
        status: str,
        last_frame_at: str | None,
        now: float,
    ) -> None:
        if now - self._last_status_post < 2:
            return
        try:
            post_camera_status(
                self.api_url,
                self.camera["location_id"],
                self.camera["camera_id"],
                status,
                last_frame_at,
                self.cookie,
            )
        except RuntimeError as error:
            LOGGER.warning(
                "%s status update failed: %s",
                self.camera["camera_id"],
                error,
            )
        self._last_status_post = now

    def _send_preview(self, frame, captured_at: str | None) -> None:
        import cv2

        ok, encoded = cv2.imencode(
            ".jpg",
            frame,
            [cv2.IMWRITE_JPEG_QUALITY, 65],
        )
        if not ok:
            return
        try:
            post_preview(
                self.api_url,
                self.camera["location_id"],
                self.camera["camera_id"],
                base64.b64encode(encoded.tobytes()).decode("ascii"),
                {},
                captured_at or _observed_at(),
                self.cookie,
            )
        except RuntimeError as error:
            LOGGER.warning(
                "%s preview update failed: %s",
                self.camera["camera_id"],
                error,
            )

    def _process_people(self, frame, now: float) -> None:
        results = self._model.track(
            frame,
            persist=True,
            tracker=str(self.tracker_path),
            classes=[0],
            conf=0.4,
            imgsz=416,
            device=os.environ.get("CAFE_YOLO_DEVICE", "").strip() or "cpu",
            verbose=False,
        )
        result = results[0]
        boxes = result.boxes
        if boxes is None or boxes.id is None:
            return
        height, width = frame.shape[:2]
        track_ids = boxes.id.int().cpu().tolist()
        coordinates = boxes.xyxy.cpu().tolist()
        centers = []
        if self.camera["purpose"] == "entrance":
            entrance = (
                self._calibration.get("entrance")
                if isinstance(self._calibration, dict)
                else None
            )
            axis = entrance.get("axis", "vertical") if isinstance(entrance, dict) else "vertical"
            direction = (
                entrance.get("entry_direction", "left-to-right")
                if isinstance(entrance, dict)
                else "left-to-right"
            )
            line = entrance.get("line") if isinstance(entrance, dict) else None
            position = (
                sum(point[0 if axis == "vertical" else 1] for point in line) / 2
                if isinstance(line, list) and len(line) == 2
                else 0.5
            )
            line_px = int((width if axis == "vertical" else height) * position)
            if (
                self._line_counter is None
                or self._line_counter.line_x != line_px
                or self._line_counter.axis != axis
                or self._line_counter.enter_direction != direction
            ):
                self._line_counter = LineCrossingCounter(
                    line_px,
                    enter_direction=direction,
                    axis=axis,
                )
            for track_id, box in zip(track_ids, coordinates):
                center_x = (box[0] + box[2]) / 2
                center_y = (box[1] + box[3]) / 2
                direction_result = self._line_counter.observe_point(
                    track_id,
                    center_x,
                    center_y,
                    self.frame_number,
                    now,
                )
                if direction_result:
                    record_crossing(
                        track_id,
                        direction_result,
                        camera_id=self.camera["camera_id"],
                        db_path=self.db_path,
                        location_id=self.camera["location_id"],
                    )
        elif self.camera["purpose"] == "seating":
            zones = (
                self._calibration.get("seating_zones", [])
                if isinstance(self._calibration, dict)
                else []
            )
            if not zones:
                return
            if self._zone_counter is None:
                self._zone_counter = ZoneCounter(
                    [
                        CameraZone(
                            zone["id"],
                            zone["name"],
                            tuple(tuple(point) for point in zone["polygon"]),
                        )
                        for zone in zones
                    ]
                )
            centers = [
                (track_id, (box[0] + box[2]) / (2 * width), (box[1] + box[3]) / (2 * height))
                for track_id, box in zip(track_ids, coordinates)
            ]
            counts = self._zone_counter.count(centers)
            if (
                counts != self._last_zone_counts
                or now - self._last_zone_save >= 10
            ):
                save_zone_occupancy(
                    self.camera["camera_id"],
                    [
                        {
                            "zone_id": zone.id,
                            "name": zone.name,
                            "occupancy": counts[zone.id],
                        }
                        for zone in self._zone_counter.zones
                    ],
                    self.db_path,
                    location_id=self.camera["location_id"],
                )
                self._last_zone_counts = counts.copy()
                self._last_zone_save = now

    def _process_ai_sales(
        self,
        frame,
        now: float,
        observed_at: str | None,
    ) -> None:
        region = _counter_regions(self._calibration)
        if region is None:
            if not self._sales_roi_missing_reported:
                LOGGER.info(
                    "%s needs counter-region calibration before AI Sales processing",
                    self.camera["camera_id"],
                )
                self._sales_roi_missing_reported = True
            return
        if self._sales_detector is None:
            settings = self._calibration or {}
            entrance = settings.get("entrance") or {}
            axis = entrance.get("axis", "vertical")
            line = entrance.get("line") or []
            position = (
                sum(point[0 if axis == "vertical" else 1] for point in line) / 2
                if isinstance(line, list) and len(line) == 2
                else 0.5
            )
            entry_direction = entrance.get("entry_direction", "left-to-right")
            exit_direction = (
                "right-to-left"
                if entry_direction == "left-to-right"
                else "left-to-right"
                if entry_direction == "right-to-left"
                else "bottom-to-top"
                if entry_direction == "top-to-bottom"
                else "top-to-bottom"
            )
            self._sales_detector = CounterCrossingDetector(
                region,
                crossing_axis=axis,
                exit_direction=exit_direction,
                line_position=position,
                min_area=500,
            )
        crossing = self._sales_detector.observe(frame, self.frame_number, now)
        if crossing is None:
            return
        try:
            crop = _roi_crop(frame, region)
            frame_base64 = base64.b64encode(_encode_llm_frame(crop)).decode("ascii")
        except RuntimeError as error:
            LOGGER.warning(
                "%s AI Sales frame encoding failed: %s",
                self.camera["camera_id"],
                error,
            )
            return
        try:
            request(
                self.api_url,
                "/api/ai-sales/events",
                {
                    "location_id": self.camera["location_id"],
                    "camera_id": self.camera["camera_id"],
                    "observed_at": observed_at or _observed_at(),
                    "observations": [
                        {
                            "source": "counter_camera",
                            "detected_event_type": crossing.event_type,
                            "movement_direction": crossing.direction,
                            "crossing_axis": self._sales_detector.crossing_axis,
                            "frame": "jpeg_counter_roi",
                        }
                    ],
                    "frame_base64": frame_base64,
                },
                self.cookie,
            )
        except RuntimeError as error:
            LOGGER.warning(
                "%s AI Sales event was not accepted: %s",
                self.camera["camera_id"],
                error,
            )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Start all enabled configured cafe cameras.",
    )
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--tracker", type=Path, default=DEFAULT_TRACKER)
    parser.add_argument("--frame-skip", type=int, default=2)
    parser.add_argument("--preview-interval", type=float, default=2.0)
    args = parser.parse_args()
    if not 1 <= args.frame_skip <= 30:
        parser.error("--frame-skip must be between 1 and 30")
    if args.preview_interval < 1:
        parser.error("--preview-interval must be at least one second")
    return args


def run_worker(args: argparse.Namespace) -> None:
    init_db(args.db)
    cameras = list_enabled_camera_sources(args.db)
    if not cameras:
        raise RuntimeError("Add and enable at least one camera before starting the worker.")

    cookie = authenticate(args.api_url)
    pool = VideoSourcePool()
    stop = Event()
    threads = []
    try:
        for camera in cameras:
            source = pool.acquire(camera)
            processor = CameraProcessor(
                camera,
                args.api_url,
                cookie,
                args.db,
                args.model,
                args.tracker,
                stop,
                args.frame_skip,
                args.preview_interval,
            )

            def run_camera(
                selected_camera: dict = camera,
                selected_source: SharedVideoSource = source,
                selected_processor: CameraProcessor = processor,
            ) -> None:
                while not stop.is_set():
                    try:
                        selected_processor.run(selected_source)
                    except Exception as error:
                        detail = str(error)
                        reference = selected_camera.get("source_reference")
                        if reference:
                            detail = detail.replace(reference, "[RTSP source redacted]")
                        LOGGER.error(
                            "%s worker failed: %s: %s",
                            selected_camera["camera_id"],
                            type(error).__name__,
                            detail,
                        )
                        try:
                            post_camera_status(
                                args.api_url,
                                selected_camera["location_id"],
                                selected_camera["camera_id"],
                                "offline",
                                selected_source.last_frame_at,
                                cookie,
                            )
                        except RuntimeError as status_error:
                            LOGGER.warning(
                                "%s offline status could not be reported: %s",
                                selected_camera["camera_id"],
                                status_error,
                            )
                        if stop.wait(5):
                            break

            thread = Thread(
                target=run_camera,
                name=f"camera-{camera['camera_id']}",
                daemon=True,
            )
            thread.start()
            threads.append(thread)
            LOGGER.info(
                "Started camera %s (%s: %s)",
                camera["camera_id"],
                camera["source_type"],
                camera.get("channel_number") or camera.get("device_index"),
            )
        LOGGER.info("Camera worker running for %s configured cameras.", len(threads))
        while any(thread.is_alive() for thread in threads):
            sleep(1)
    except KeyboardInterrupt:
        LOGGER.info("Stopping camera worker.")
    finally:
        stop.set()
        pool.close()
        for thread in threads:
            thread.join(timeout=3)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    run_worker(parse_args())


if __name__ == "__main__":
    main()
