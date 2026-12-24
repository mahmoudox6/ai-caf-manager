from backend.ai_provider import get_model_status
from database.ai_usage import (
    get_ai_usage_admin_state,
    get_cafe_id_for_location,
    get_cafe_usage_summary,
)


class AIUsageRoutesMixin:
    def _handle_ai_usage_get(
        self,
        request_path: str,
        query: dict[str, list[str]],
    ) -> bool:
        db_path = self._database_path()
        if request_path == "/api/ai-usage":
            location_id = query.get("location_id", ["main"])[0]
            try:
                cafe_id = get_cafe_id_for_location(location_id, db_path)
                summary = get_cafe_usage_summary(
                    cafe_id,
                    location_id=location_id,
                    db_path=db_path,
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, {"usage": summary})
            return True

        if request_path == "/api/ai-usage/admin":
            self._send(
                200,
                {
                    "admin": get_ai_usage_admin_state(db_path),
                    "model": get_model_status(),
                },
            )
            return True

        return False
