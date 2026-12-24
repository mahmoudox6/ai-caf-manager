from datetime import date
from pathlib import Path

from database.core import _connection
from database.local_db import (
    get_cafes,
    get_daily_summary,
    get_financial_summary,
    get_operational_summary,
    get_sales_report,
    get_zone_occupancy,
)


def build_daily_report(
    report_date: date | str | None = None,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    report = get_daily_summary(report_date, db_path, location_id)
    busiest_hours = sorted(
        (hour for hour in report["hourly"] if hour["entries"]),
        key=lambda hour: (-hour["entries"], hour["hour"]),
    )
    report["peak_hours"] = busiest_hours[:3]
    return report


def build_financial_report(
    report_date: date | str | None = None,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    return get_financial_summary(report_date, db_path, location_id)


def build_operational_report(
    report_date: date | str | None = None,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    return get_operational_summary(report_date, db_path, location_id)


def build_sales_report(
    report_date: date | str | None = None,
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    return get_sales_report(report_date, db_path, location_id)


def build_zone_report(
    db_path: str | Path | None = None,
    location_id: str = "main",
) -> dict:
    return {"zones": get_zone_occupancy(db_path, location_id)}


def build_owner_overview(
    report_date: date | str | None = None,
    db_path: str | Path | None = None,
) -> dict:
    selected_date = (
        date.today()
        if report_date is None
        else date.fromisoformat(report_date)
        if isinstance(report_date, str)
        else report_date
    )
    cafes = get_cafes(db_path)
    for cafe in cafes:
        for location in cafe["locations"]:
            location_id = location["location_id"]
            with _connection(db_path) as connection:
                traffic_data = bool(
                    connection.execute(
                        """
                        SELECT EXISTS(
                            SELECT 1 FROM crossing_events WHERE location_id = ?
                        )
                        """,
                        (location_id,),
                    ).fetchone()[0]
                )
                occupancy_data = bool(
                    connection.execute(
                        """
                        SELECT EXISTS(
                            SELECT 1 FROM crossing_events WHERE location_id = ?
                            UNION ALL
                            SELECT 1 FROM occupancy_adjustments WHERE location_id = ?
                            UNION ALL
                            SELECT 1 FROM zone_occupancy WHERE location_id = ?
                        )
                        """,
                        (location_id, location_id, location_id),
                    ).fetchone()[0]
                )
                camera_data = traffic_data or occupancy_data
                pos_data = bool(
                    connection.execute(
                        "SELECT EXISTS(SELECT 1 FROM pos_orders WHERE location_id = ?)",
                        (location_id,),
                    ).fetchone()[0]
                )
                ai_sales_data = bool(
                    connection.execute(
                        "SELECT EXISTS(SELECT 1 FROM ai_sales_events WHERE location_id = ?)",
                        (location_id,),
                    ).fetchone()[0]
                )
            location["data_status"] = (
                "local_data"
                if camera_data or pos_data or ai_sales_data
                else "not_connected"
            )
            customers = (
                build_daily_report(selected_date, db_path, location_id)
                if camera_data
                else None
            )
            if customers is not None:
                if not traffic_data:
                    customers["entries"] = None
                    customers["exits"] = None
                    customers["peak_occupancy"] = None
                if not occupancy_data:
                    customers["live_occupancy"] = None
            location["metrics"] = (
                {
                    "customers": customers,
                    "finance": (
                        build_financial_report(selected_date, db_path, location_id)
                        if pos_data
                        else None
                    ),
                    "operations": (
                        build_operational_report(selected_date, db_path, location_id)
                        if pos_data
                        else None
                    ),
                }
                if camera_data or pos_data or ai_sales_data
                else None
            )
    return {
        "date": selected_date.isoformat(),
        "deployment_mode": "local_demo",
        "authentication": "not_configured",
        "billing": "not_configured",
        "plan_options": [
            {"id": "starter", "name": "Starter", "price": None},
            {"id": "growth", "name": "Growth", "price": None},
            {"id": "enterprise", "name": "Enterprise", "price": None},
        ],
        "cafes": cafes,
        "camera_zones": get_zone_occupancy(db_path),
    }
