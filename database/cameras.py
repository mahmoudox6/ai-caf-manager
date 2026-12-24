import json
from pathlib import Path
from datetime import datetime
from urllib.parse import urlsplit
from uuid import uuid4

from database.core import (
    _connection,
    _required_text,
    _timestamp,
    _validate_location,
)


_PURPOSES = {"entrance", "seating", "ai_sales"}
_SOURCE_TYPES = {"usb", "dvr_nvr"}
_CONNECTION_STATUSES = {
    "healthy",
    "reconnecting",
    "offline",
    "disabled",
    "restart_required",
}


def _validate_rtsp_reference(value: object) -> str:
    reference = _required_text(value, "source_reference", 2048)
    if any(character.isspace() for character in reference):
        raise ValueError("source_reference must not contain whitespace")
    parsed = urlsplit(reference)
    if parsed.scheme not in {"rtsp", "rtsps"} or not parsed.hostname:
        raise ValueError("source_reference must be an RTSP or RTSPS URL with a host")
    if parsed.fragment:
        raise ValueError("source_reference must not contain a URL fragment")
    try:
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            raise ValueError("source_reference port must be between 1 and 65535")
    except ValueError as error:
        raise ValueError("source_reference contains an invalid port") from error
    return reference


def validate_camera_source(payload: object) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("Camera source settings must be an object")
    source_type = payload.get("source_type")
    if source_type == "usb":
        device_index = payload.get("device_index")
        if type(device_index) is not int or device_index < 0 or device_index > 999:
            raise ValueError("device_index must be an integer from 0 to 999")
        return {
            "source_type": "usb",
            "source": device_index,
            "device_index": device_index,
        }
    if source_type == "dvr_nvr":
        recorder_name = _required_text(
            payload.get("recorder_name"),
            "recorder_name",
            128,
        )
        channel_number = payload.get("channel_number")
        if (
            type(channel_number) is not int
            or channel_number < 1
            or channel_number > 4096
        ):
            raise ValueError("channel_number must be an integer from 1 to 4096")
        reference = _validate_rtsp_reference(payload.get("source_reference"))
        return {
            "source_type": "dvr_nvr",
            "source": reference,
            "recorder_name": recorder_name,
            "channel_number": channel_number,
        }
    raise ValueError("source_type must be usb or dvr_nvr")


def _public_camera(row: tuple) -> dict:
    (
        location_id,
        camera_id,
        camera_name,
        source_type,
        device_index,
        recorder_name,
        channel_number,
        source_reference,
        purpose,
        enabled,
        processing_settings,
        connection_status,
        last_frame_at,
        updated_at,
    ) = row
    public_status = "disabled" if not enabled else connection_status
    if enabled and connection_status in {"healthy", "reconnecting"}:
        try:
            updated_time = datetime.fromisoformat(updated_at)
            if updated_time.tzinfo is None:
                updated_time = updated_time.astimezone()
            stale = (
                datetime.now().astimezone() - updated_time
            ).total_seconds() > 15
            if last_frame_at:
                frame_time = datetime.fromisoformat(last_frame_at)
                if frame_time.tzinfo is None:
                    frame_time = frame_time.astimezone()
                stale = stale or (
                    datetime.now().astimezone() - frame_time
                ).total_seconds() > 15
            else:
                stale = True
            if stale:
                public_status = "offline"
        except ValueError:
            public_status = "offline"
    return {
        "location_id": location_id,
        "camera_id": camera_id,
        "camera_name": camera_name,
        "source_type": source_type,
        "device_index": device_index,
        "recorder_name": recorder_name,
        "channel_number": channel_number,
        "source_configured": bool(source_reference) if source_type == "dvr_nvr" else True,
        "purpose": purpose,
        "enabled": bool(enabled),
        "processing_settings": json.loads(processing_settings),
        "connection_status": public_status,
        "last_frame_at": last_frame_at,
        "updated_at": updated_at,
    }


def _select_camera(connection, location_id: str, camera_id: str) -> tuple | None:
    return connection.execute(
        """
        SELECT location_id, camera_id, camera_name, source_type, device_index,
               recorder_name, channel_number, source_reference, purpose, enabled,
               processing_settings, connection_status, last_frame_at, updated_at
        FROM camera_sources
        WHERE location_id = ? AND camera_id = ?
        """,
        (location_id, camera_id),
    ).fetchone()


def list_cameras(
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> list[dict]:
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        rows = connection.execute(
            """
            SELECT location_id, camera_id, camera_name, source_type, device_index,
                   recorder_name, channel_number, source_reference, purpose, enabled,
                   processing_settings, connection_status, last_frame_at, updated_at
            FROM camera_sources
            WHERE location_id = ?
            ORDER BY camera_name COLLATE NOCASE, camera_id
            """,
            (location_id,),
        ).fetchall()
    return [_public_camera(row) for row in rows]


def get_camera_source(
    camera_id: str,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict | None:
    camera_id = _required_text(camera_id, "camera_id", 128)
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        row = _select_camera(connection, location_id, camera_id)
    if row is None:
        return None
    return {
        **_public_camera(row),
        "source_reference": row[7],
    }


def camera_has_purpose(
    camera_id: str,
    purpose: str,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> bool:
    if purpose not in _PURPOSES:
        raise ValueError("purpose must be entrance, seating, or ai_sales")
    camera_id = _required_text(camera_id, "camera_id", 128)
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        row = connection.execute(
            """
            SELECT 1 FROM camera_sources
            WHERE location_id = ? AND camera_id = ? AND purpose = ? AND enabled = 1
            """,
            (location_id, camera_id, purpose),
        ).fetchone()
    return row is not None


def list_enabled_camera_sources(
    db_path: str | Path | None = None,
    location_id: str | None = None,
) -> list[dict]:
    with _connection(db_path) as connection:
        if location_id is not None:
            location_id = _validate_location(connection, location_id)
            rows = connection.execute(
                """
                SELECT location_id, camera_id, camera_name, source_type, device_index,
                       recorder_name, channel_number, source_reference, purpose, enabled,
                       processing_settings, connection_status, last_frame_at, updated_at
                FROM camera_sources
                WHERE enabled = 1 AND location_id = ?
                ORDER BY location_id, camera_id
                """,
                (location_id,),
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT location_id, camera_id, camera_name, source_type, device_index,
                       recorder_name, channel_number, source_reference, purpose, enabled,
                       processing_settings, connection_status, last_frame_at, updated_at
                FROM camera_sources
                WHERE enabled = 1
                ORDER BY location_id, camera_id
                """
            ).fetchall()
    return [
        {
            **_public_camera(row),
            "source_reference": row[7],
        }
        for row in rows
    ]


def save_camera(
    payload: object,
    db_path: str | Path | None = None,
) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("Camera settings must be an object")

    location_id = _required_text(payload.get("location_id", "main"), "location_id")
    raw_camera_id = payload.get("camera_id")
    camera_id = (
        _required_text(raw_camera_id, "camera_id", 128)
        if raw_camera_id is not None
        else f"camera-{uuid4().hex}"
    )
    camera_name = _required_text(payload.get("camera_name"), "camera_name", 128)
    source_type = payload.get("source_type")
    if source_type not in _SOURCE_TYPES:
        raise ValueError("source_type must be usb or dvr_nvr")
    purpose = payload.get("purpose")
    if purpose not in _PURPOSES:
        raise ValueError("purpose must be entrance, seating, or ai_sales")
    enabled = payload.get("enabled", True)
    if type(enabled) is not bool:
        raise ValueError("enabled must be a boolean")

    processing_settings = payload.get("processing_settings", {})
    if not isinstance(processing_settings, dict):
        raise ValueError("processing_settings must be an object")
    processing_json = json.dumps(processing_settings, ensure_ascii=False)
    if len(processing_json) > 16_384:
        raise ValueError("processing_settings must be at most 16384 characters")

    device_index = None
    recorder_name = None
    channel_number = None
    source_reference = None
    timestamp = _timestamp()

    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        existing = _select_camera(connection, location_id, camera_id)

        if source_type == "usb":
            device_index = payload.get("device_index")
            if type(device_index) is not int or device_index < 0 or device_index > 999:
                raise ValueError("device_index must be an integer from 0 to 999")
        else:
            recorder_name = _required_text(
                payload.get("recorder_name"),
                "recorder_name",
                128,
            )
            channel_number = payload.get("channel_number")
            if (
                type(channel_number) is not int
                or channel_number < 1
                or channel_number > 4096
            ):
                raise ValueError("channel_number must be an integer from 1 to 4096")
            source_reference_value = payload.get("source_reference")
            if existing is not None and (
                source_reference_value is None
                or (
                    isinstance(source_reference_value, str)
                    and not source_reference_value.strip()
                )
            ):
                source_reference_value = existing[7]
            source_reference = _validate_rtsp_reference(source_reference_value)
            duplicate_channel = connection.execute(
                """
                SELECT camera_id FROM camera_sources
                WHERE location_id = ? AND recorder_name = ?
                  AND channel_number = ? AND camera_id != ?
                """,
                (location_id, recorder_name, channel_number, camera_id),
            ).fetchone()
            if duplicate_channel is not None:
                raise ValueError(
                    "That recorder channel is already registered for this location"
                )

        changed_source = existing is not None and (
            existing[3] != source_type
            or existing[4] != device_index
            or existing[5] != recorder_name
            or existing[6] != channel_number
            or existing[7] != source_reference
            or existing[8] != purpose
            or bool(existing[9]) != enabled
            or existing[10] != processing_json
        )
        status = (
            "disabled"
            if not enabled
            else "restart_required"
            if changed_source or existing is None
            else existing[11]
        )
        last_frame_at = existing[12] if existing is not None else None
        connection.execute(
            """
            INSERT INTO camera_sources (
                location_id, camera_id, camera_name, source_type, device_index,
                recorder_name, channel_number, source_reference, purpose, enabled,
                processing_settings, connection_status, last_frame_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(location_id, camera_id) DO UPDATE SET
                camera_name = excluded.camera_name,
                source_type = excluded.source_type,
                device_index = excluded.device_index,
                recorder_name = excluded.recorder_name,
                channel_number = excluded.channel_number,
                source_reference = excluded.source_reference,
                purpose = excluded.purpose,
                enabled = excluded.enabled,
                processing_settings = excluded.processing_settings,
                connection_status = excluded.connection_status,
                updated_at = excluded.updated_at
            """,
            (
                location_id,
                camera_id,
                camera_name,
                source_type,
                device_index,
                recorder_name,
                channel_number,
                source_reference,
                purpose,
                1 if enabled else 0,
                processing_json,
                status,
                last_frame_at,
                timestamp,
            ),
        )
        row = _select_camera(connection, location_id, camera_id)
    return _public_camera(row)


def set_camera_enabled(
    camera_id: str,
    enabled: bool,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    if type(enabled) is not bool:
        raise ValueError("enabled must be a boolean")
    camera_id = _required_text(camera_id, "camera_id", 128)
    timestamp = _timestamp()
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        cursor = connection.execute(
            """
            UPDATE camera_sources
            SET enabled = ?, connection_status = ?, updated_at = ?
            WHERE location_id = ? AND camera_id = ?
            """,
            (
                1 if enabled else 0,
                "restart_required" if enabled else "disabled",
                timestamp,
                location_id,
                camera_id,
            ),
        )
        if cursor.rowcount == 0:
            raise ValueError("Unknown camera_id for the selected location")
        row = _select_camera(connection, location_id, camera_id)
    return _public_camera(row)


def record_camera_state(
    camera_id: str,
    status: str,
    db_path: str | Path | None = None,
    location_id: str = "main",
    last_frame_at: str | None = None,
) -> dict:
    camera_id = _required_text(camera_id, "camera_id", 128)
    if status not in _CONNECTION_STATUSES - {"restart_required"}:
        raise ValueError("status must be healthy, reconnecting, offline, or disabled")
    timestamp = _timestamp()
    normalized_frame_time = _timestamp(last_frame_at) if last_frame_at else None
    with _connection(db_path) as connection:
        location_id = _validate_location(connection, location_id)
        row = _select_camera(connection, location_id, camera_id)
        if row is None:
            raise ValueError("Unknown camera_id for the selected location")
        if not bool(row[9]):
            status = "disabled"
        connection.execute(
            """
            UPDATE camera_sources
            SET connection_status = ?,
                last_frame_at = COALESCE(?, last_frame_at),
                updated_at = ?
            WHERE location_id = ? AND camera_id = ?
            """,
            (
                status,
                normalized_frame_time,
                timestamp,
                location_id,
                camera_id,
            ),
        )
        if row[8] == "ai_sales":
            sales_status = (
                status if status in {"healthy", "reconnecting"} else "offline"
            )
            connection.execute(
                """
                INSERT INTO ai_sales_camera_health (
                    location_id, camera_id, status, device_index, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(location_id, camera_id) DO UPDATE SET
                    status = excluded.status,
                    device_index = excluded.device_index,
                    updated_at = excluded.updated_at
                """,
                (
                    location_id,
                    camera_id,
                    sales_status,
                    row[4],
                    timestamp,
                ),
            )
        updated = _select_camera(connection, location_id, camera_id)
    return _public_camera(updated)
