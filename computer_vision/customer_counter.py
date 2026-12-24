import argparse
import base64
from dataclasses import dataclass
from datetime import datetime
import logging
import os
from pathlib import Path
import time

from database.local_db import (
    DB_PATH,
    get_occupancy,
    init_db,
    record_crossing,
    save_zone_occupancy,
)
from computer_vision.camera_api import (
    authenticate,
    get_calibration,
    post_preview,
)
from computer_vision.zones import CameraZone, ZoneCounter, load_zones


LOGGER = logging.getLogger("cafe_counter")
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = PROJECT_ROOT / "yolo11n.pt"
DEFAULT_TRACKER = Path(__file__).resolve().with_name("cafe_tracker.yaml")


@dataclass
class TrackState:
    side: str
    last_seen_frame: int
    last_crossing_time: float | None = None


class LineCrossingCounter:
    def __init__(
        self,
        line_x: int,
        margin: int = 15,
        cooldown_seconds: float = 1.5,
        stale_after_frames: int = 1800,
        enter_direction: str = "left-to-right",
        axis: str = "vertical",
    ) -> None:
        if line_x < 0 or margin < 0 or cooldown_seconds < 0:
            raise ValueError("line_x, margin, and cooldown must be non-negative")
        if axis not in {"vertical", "horizontal"}:
            raise ValueError("axis must be vertical or horizontal")
        valid_directions = (
            {"left-to-right", "right-to-left"}
            if axis == "vertical"
            else {"top-to-bottom", "bottom-to-top"}
        )
        if enter_direction not in valid_directions:
            raise ValueError("enter_direction is invalid for the selected axis")
        self.line_x = line_x
        self.margin = margin
        self.cooldown_seconds = cooldown_seconds
        self.stale_after_frames = stale_after_frames
        self.enter_direction = enter_direction
        self.axis = axis
        self._tracks: dict[int, TrackState] = {}

    def observe(
        self,
        track_id: int,
        center_x: float,
        frame_number: int,
        now: float | None = None,
    ) -> str | None:
        return self.observe_point(
            track_id,
            center_x,
            0.0,
            frame_number,
            now,
        )

    def observe_point(
        self,
        track_id: int,
        center_x: float,
        center_y: float,
        frame_number: int,
        now: float | None = None,
    ) -> str | None:
        current_time = time.monotonic() if now is None else now
        self._prune(frame_number)
        coordinate = center_x if self.axis == "vertical" else center_y
        before = "left" if self.axis == "vertical" else "top"
        after = "right" if self.axis == "vertical" else "bottom"
        if coordinate < self.line_x - self.margin:
            side = before
        elif coordinate > self.line_x + self.margin:
            side = after
        else:
            state = self._tracks.get(track_id)
            if state is not None:
                state.last_seen_frame = frame_number
            return None

        state = self._tracks.get(track_id)
        if state is None:
            self._tracks[track_id] = TrackState(side, frame_number)
            return None

        state.last_seen_frame = frame_number
        previous_side = state.side
        state.side = side
        if previous_side == side or (
            state.last_crossing_time is not None
            and current_time - state.last_crossing_time <= self.cooldown_seconds
        ):
            self._prune(frame_number)
            return None

        state.last_crossing_time = current_time
        self._prune(frame_number)
        entered = previous_side == (
            before
            if self.enter_direction in {"left-to-right", "top-to-bottom"}
            else after
        )
        return "ENTER" if entered else "EXIT"

    def _prune(self, frame_number: int) -> None:
        stale = [
            track_id
            for track_id, state in self._tracks.items()
            if frame_number - state.last_seen_frame > self.stale_after_frames
        ]
        for track_id in stale:
            del self._tracks[track_id]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Count anonymous entrance crossings.")
    parser.add_argument("--camera", type=int, default=0, help="Local camera device index.")
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--tracker", type=Path, default=DEFAULT_TRACKER)
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument(
        "--location-id",
        default="main",
        help="Registered cafe location ID; defaults to the local main location.",
    )
    parser.add_argument(
        "--zones",
        type=Path,
        help="Optional JSON file describing seating zones in normalized frame coordinates.",
    )
    parser.add_argument("--line-x", type=float, default=0.5,
                        help="Entrance-line position as a fraction of frame width.")
    parser.add_argument("--enter-direction", choices=("left-to-right", "right-to-left"),
                        default="left-to-right")
    parser.add_argument("--margin", type=int, default=15)
    parser.add_argument("--frame-skip", type=int, default=2)
    parser.add_argument("--confidence", type=float, default=0.4)
    parser.add_argument("--no-display", action="store_true",
                        help="Run without opening the preview window.")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--camera-id")
    parser.add_argument("--preview-interval", type=float, default=2.0)
    args = parser.parse_args()
    if not 0 < args.line_x < 1:
        parser.error("--line-x must be greater than 0 and less than 1")
    if args.frame_skip < 1:
        parser.error("--frame-skip must be at least 1")
    if not 0 <= args.confidence <= 1:
        parser.error("--confidence must be between 0 and 1")
    if args.margin < 0:
        parser.error("--margin cannot be negative")
    if args.preview_interval < 1:
        parser.error("--preview-interval must be at least 1 second")
    return args


def run_counter(args: argparse.Namespace) -> None:
    import cv2
    from ultralytics import YOLO

    if not args.model.is_file():
        raise FileNotFoundError(f"YOLO model file not found: {args.model}")
    if not args.tracker.is_file():
        raise FileNotFoundError(f"Tracker configuration not found: {args.tracker}")

    init_db(args.db)
    occupancy = get_occupancy(args.db, args.location_id)
    calibration = getattr(args, "calibration", None)
    zones = (
        [
            CameraZone(
                zone["id"],
                zone["name"],
                tuple(tuple(point) for point in zone["polygon"]),
            )
            for zone in calibration.get("seating_zones", [])
        ]
        if isinstance(calibration, dict)
        else []
    )
    zone_counter = (
        ZoneCounter(zones)
        if zones
        else ZoneCounter(load_zones(args.zones))
        if args.zones
        else None
    )
    model = YOLO(str(args.model))
    capture = cv2.VideoCapture(args.camera)
    if not capture.isOpened():
        capture.release()
        raise RuntimeError(f"Could not open camera device {args.camera}")

    frame_number = 0
    entries = 0
    exits = 0
    latest_result = None
    crossing_counter: LineCrossingCounter | None = None
    zone_counts: dict[str, int] = {}
    last_saved_zone_counts: dict[str, int] | None = None
    last_zone_save_time = 0.0
    last_preview = 0.0
    camera_id = args.camera_id or f"camera-{args.camera}"
    entrance = calibration.get("entrance") if isinstance(calibration, dict) else None
    axis = entrance.get("axis", "vertical") if isinstance(entrance, dict) else "vertical"
    enter_direction = (
        entrance.get("entry_direction", args.enter_direction)
        if isinstance(entrance, dict)
        else args.enter_direction
    )
    line_position = args.line_x
    if isinstance(entrance, dict) and isinstance(entrance.get("line"), list):
        line = entrance["line"]
        line_position = (
            (line[0][0] + line[1][0]) / 2
            if axis == "vertical"
            else (line[0][1] + line[1][1]) / 2
        )
    try:
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        LOGGER.info("Customer counter running. Press q in the preview to stop.")
        while True:
            success, frame = capture.read()
            if not success:
                raise RuntimeError("Camera stopped returning frames")
            frame_number += 1
            height, width = frame.shape[:2]
            line_position_px = int(
                (height if axis == "horizontal" else width) * line_position
            )
            if (
                crossing_counter is None
                or crossing_counter.line_x != line_position_px
                or crossing_counter.axis != axis
                or crossing_counter.enter_direction != enter_direction
            ):
                crossing_counter = LineCrossingCounter(
                    line_position_px,
                    args.margin,
                    enter_direction=enter_direction,
                    axis=axis,
                )

            if frame_number % args.frame_skip == 0:
                results = model.track(
                    frame,
                    persist=True,
                    tracker=str(args.tracker),
                    classes=[0],
                    conf=args.confidence,
                    imgsz=416,
                    device=os.environ.get("CAFE_YOLO_DEVICE", "").strip() or "cpu",
                    verbose=False,
                )
                latest_result = results[0]
                boxes = latest_result.boxes
                tracked_centers = []
                if boxes is not None and boxes.id is not None:
                    track_ids = boxes.id.int().cpu().tolist()
                    coordinates = boxes.xyxy.cpu().tolist()
                    for track_id, box in zip(track_ids, coordinates):
                        center_x = (box[0] + box[2]) / 2
                        center_y = (box[1] + box[3]) / 2
                        tracked_centers.append(
                            (track_id, center_x / width, center_y / height)
                        )
                        direction = crossing_counter.observe_point(
                            track_id,
                            center_x,
                            center_y,
                            frame_number,
                        )
                        if direction is None:
                            continue
                        if direction == "ENTER":
                            entries += 1
                        else:
                            exits += 1
                        occupancy = record_crossing(
                            track_id,
                            direction,
                            camera_id=camera_id,
                            db_path=args.db,
                            location_id=args.location_id,
                        )
                        LOGGER.info(
                            "%s crossing: track=%s occupancy=%s",
                            direction.lower(),
                            track_id,
                            occupancy,
                        )
                if zone_counter is not None:
                    zone_counts = zone_counter.count(tracked_centers)
                    now = time.monotonic()
                    if (
                        zone_counts != last_saved_zone_counts
                        or now - last_zone_save_time >= 10
                    ):
                        save_zone_occupancy(
                            camera_id,
                            [
                                {
                                    "zone_id": zone.id,
                                    "name": zone.name,
                                    "occupancy": zone_counts[zone.id],
                                }
                                for zone in zone_counter.zones
                            ],
                            args.db,
                            location_id=args.location_id,
                        )
                        last_zone_save_time = now
                        last_saved_zone_counts = zone_counts.copy()

            now = time.monotonic()
            if now - last_preview >= args.preview_interval:
                ok, encoded = cv2.imencode(
                    ".jpg",
                    frame,
                    [cv2.IMWRITE_JPEG_QUALITY, 70],
                )
                if ok:
                    try:
                        post_preview(
                            args.api_url,
                            args.location_id,
                            camera_id,
                            base64.b64encode(encoded.tobytes()).decode("ascii"),
                            {
                                "entries": entries,
                                "exits": exits,
                                "occupancy": occupancy,
                                "zones": zone_counts,
                            },
                            datetime.now().astimezone().isoformat(timespec="seconds"),
                            args.cookie,
                        )
                        last_preview = now
                    except RuntimeError as error:
                        LOGGER.warning("%s preview update failed: %s", camera_id, error)

            if not args.no_display:
                display = latest_result.plot() if latest_result is not None else frame.copy()
                if axis == "vertical":
                    cv2.line(
                        display,
                        (line_position_px, 0),
                        (line_position_px, height),
                        (0, 0, 255),
                        2,
                    )
                else:
                    cv2.line(
                        display,
                        (0, line_position_px),
                        (width, line_position_px),
                        (0, 0, 255),
                        2,
                    )
                cv2.putText(display, f"Session entries: {entries}", (20, 35),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
                cv2.putText(display, f"Session exits: {exits}", (20, 65),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 165, 255), 2)
                cv2.putText(display, f"Occupancy: {occupancy}", (20, 95),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2)
                for index, (zone_id, count) in enumerate(list(zone_counts.items())[:8]):
                    cv2.putText(
                        display,
                        f"{zone_id}: {count}",
                        (20, 125 + index * 24),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.6,
                        (255, 255, 0),
                        2,
                    )
                cv2.imshow("AI Cafe Manager - Entrance Counter", display)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    finally:
        capture.release()
        if not args.no_display:
            cv2.destroyAllWindows()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = parse_args()
    args.camera_id = args.camera_id or f"camera-{args.camera}"
    args.cookie = authenticate(args.api_url)
    try:
        args.calibration = get_calibration(
            args.api_url,
            args.location_id,
            args.camera_id,
            args.cookie,
        )
    except RuntimeError as error:
        LOGGER.warning("Could not load camera calibration: %s", error)
        args.calibration = None
    run_counter(args)


if __name__ == "__main__":
    main()
