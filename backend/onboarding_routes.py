from database.local_db import (
    complete_onboarding,
    get_cafe_settings,
    get_location_source_readiness,
    get_onboarding_state,
    save_cafe_settings,
    save_onboarding_step,
    select_onboarding_cafe,
)


class OnboardingRoutesMixin:
    def _handle_onboarding_get(
        self,
        request_path: str,
        query: dict[str, list[str]],
    ) -> bool:
        db_path = self._database_path()
        if request_path == "/api/onboarding":
            try:
                state = get_onboarding_state(
                    db_path,
                    query.get("cafe_id", [None])[0],
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, state)
            return True

        if request_path == "/api/source-readiness":
            try:
                readiness = get_location_source_readiness(
                    db_path,
                    query.get("location_id", ["main"])[0],
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, {"source_readiness": readiness})
            return True

        if request_path == "/api/settings":
            try:
                settings = get_cafe_settings(
                    db_path,
                    query.get("cafe_id", ["default-cafe"])[0],
                )
            except ValueError as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, {"settings": settings})
            return True

        return False

    def _handle_onboarding_post(self, request_path: str) -> bool:
        db_path = self._database_path()
        if request_path == "/api/onboarding/select-cafe":
            try:
                payload = self._read_json(max_size=64_000)
                state = select_onboarding_cafe(payload.get("cafe_id"), db_path)
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, state)
            return True

        if request_path == "/api/onboarding/step":
            try:
                payload = self._read_json(max_size=64_000)
                state = save_onboarding_step(
                    payload.get("cafe_id"),
                    payload.get("step"),
                    payload.get("data"),
                    payload.get("next_step"),
                    db_path,
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, state)
            return True

        if request_path == "/api/onboarding/complete":
            try:
                payload = self._read_json()
                state = complete_onboarding(payload.get("cafe_id"), db_path)
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, state)
            return True

        if request_path == "/api/settings":
            try:
                payload = self._read_json(max_size=64_000)
                settings = save_cafe_settings(
                    payload.get("cafe_id"),
                    payload.get("owner_profile"),
                    payload.get("settings"),
                    db_path,
                )
            except (TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return True
            self._send(200, {"settings": settings})
            return True

        return False
