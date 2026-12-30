"""CRM access: a client interface, a mock implementation, and the tool wrapping it."""

import json
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from pydantic import ValidationError

from wealth_advisor.errors import NotFoundError, ToolError, TransientToolError
from wealth_advisor.models import CRMProfile
from wealth_advisor.tools.base import Tool
from wealth_advisor.tools.client_data import ClientQuery


class CRMClient(Protocol):
    """Implement this against a real CRM to replace the mock."""

    def get_profile(self, client_id: str) -> dict[str, Any] | None:
        """Return the raw profile, or None if there is none. Raise OSError on network failure."""


class CRMMode(StrEnum):
    OK = "ok"
    FLAKY = "flaky"
    DOWN = "down"


class MockCRMClient:
    """Serves profiles from a file and can simulate an unreliable service."""

    FLAKY_FAILURES = 2

    def __init__(self, path: Path, mode: CRMMode = CRMMode.OK) -> None:
        self._path = path
        self._mode = mode
        self._calls = 0

    def get_profile(self, client_id: str) -> dict[str, Any] | None:
        self._calls += 1
        if self._mode is CRMMode.DOWN:
            raise ConnectionError("CRM returned 503 Service Unavailable")
        if self._mode is CRMMode.FLAKY and self._calls <= self.FLAKY_FAILURES:
            raise TimeoutError("CRM request timed out")
        profiles = json.loads(self._path.read_text(encoding="utf-8"))["profiles"]
        return next((p for p in profiles if p.get("client_id") == client_id), None)


class CRMProfileTool(Tool):
    name = "fetch_crm_profile"
    description = "Fetch a client's risk profile, goals and contact history from the CRM."
    input_model = ClientQuery

    def __init__(self, client: CRMClient) -> None:
        self._client = client

    def run(self, params: ClientQuery) -> CRMProfile:
        try:
            raw = self._client.get_profile(params.client_id)
        except OSError as exc:  # Includes ConnectionError and TimeoutError.
            raise TransientToolError(str(exc)) from exc
        if raw is None:
            raise NotFoundError(f"No CRM profile for client {params.client_id}")
        try:
            return CRMProfile.model_validate(raw)
        except ValidationError as exc:
            raise ToolError(
                f"CRM returned an invalid profile: {exc.error_count()} error(s)"
            ) from exc
