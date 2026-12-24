from database.local_db import (
    create_sale_product,
    evaluate_alerts,
    import_pos_batch,
    record_camera_sale,
)


def _records(value: object, field: str, limit: int = 1000) -> list[dict]:
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(f"{field} must be a list with at most {limit} records")
    if any(not isinstance(record, dict) for record in value):
        raise ValueError(f"Every {field} record must be an object")
    return value


class SalesRoutesMixin:
    def _handle_sales_post(self, request_path: str) -> bool:
        db_path = self._database_path()
        if request_path == "/api/sales/products":
            try:
                payload = self._read_json()
                product = create_sale_product(
                    payload.get("name"),
                    payload.get("category"),
                    payload.get("unit_price_cents"),
                    db_path,
                    payload.get("location_id", "main"),
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(201, {"product": product})
            return True

        if request_path == "/api/sales/camera":
            try:
                payload = self._read_json()
                sale = record_camera_sale(
                    payload.get("product_id"),
                    payload.get("camera_id"),
                    payload.get("quantity"),
                    db_path,
                    payload.get("sold_at"),
                    payload.get("location_id", "main"),
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(201, {"sale": sale})
            return True

        if request_path == "/api/pos/import":
            try:
                payload = self._read_json(max_size=1_000_000)
                location_id = payload.get("location_id", "main")
                result = import_pos_batch(
                    payload.get("source"),
                    _records(payload.get("orders", []), "orders"),
                    _records(payload.get("payments", []), "payments"),
                    _records(payload.get("refunds", []), "refunds"),
                    db_path,
                    location_id,
                )
                evaluate_alerts(db_path, location_id)
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, {"imported": result})
            return True

        return False
