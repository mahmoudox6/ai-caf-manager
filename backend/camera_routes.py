from collections.abc import Callable

from database.local_db import (
    get_camera_calibration,
    list_camera_calibrations,
    list_cameras,
)


class CameraRoutesMixin:
    def _handle_camera_get(
        self,
        request_path: str,
        query: dict[str, list[str]],
        preview_status: Callable[[str, str], dict],
    ) -> bool:
        db_path = self._database_path()
        if request_path == "/api/camera-calibration":
            location_id = query.get("location_id", ["main"])[0]
            camera_id = query.get("camera_id", [None])[0]
            try:
                if camera_id is not None:
                    settings = get_camera_calibration(camera_id, db_path, location_id)
                    self._send(200, {"calibration": settings})
                else:
                    self._send(
                        200,
                        {"calibrations": list_camera_calibrations(db_path, location_id)},
                    )
            except ValueError as error:
                self._send(400, {"error": str(error)})
            return True

        if request_path == "/api/cameras":
            try:
                cameras = list_cameras(
                    db_path,
                    query.get("location_id", ["main"])[0],
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, {"cameras": cameras})
            return True

        if request_path == "/api/camera-calibration/preview":
            location_id = query.get("location_id", ["main"])[0]
            camera_id = query.get("camera_id", [None])[0]
            if not camera_id:
                self._send(400, {"error": "camera_id is required"})
                return True
            self._send(200, {"preview": preview_status(location_id, camera_id)})
            return True

        return False
