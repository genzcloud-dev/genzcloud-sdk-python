"""Official hosted API read-only client using only the Python standard library."""

from __future__ import annotations

import json
import re
import ssl
from http.client import HTTPException
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)

_ORIGIN = "https://genzcloud.site"
_BASE_URL = _ORIGIN + "/api"
_USER_AGENT = "genzcloud-sdk-python/0.1.0"
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_SCOPED_TOKEN = re.compile(r"gzc_cli_[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
_MAX_BODY_BYTES = 8 * 1024 * 1024
_PAGE_SIZE = 100
_MAX_PAGES = 100

JsonObject = dict[str, Any]


class GenzcloudError(Exception):
    """An SDK error with a safe message, machine-readable code and optional HTTP status."""

    def __init__(self, message: str, *, code: str = "SDK_ERROR", status: int | None = None):
        super().__init__(message)
        self.code = code
        self.status = status


class _RejectRedirect(HTTPRedirectHandler):
    """The API origin is fixed; never replay authorization on any redirect."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _fail(message: str, code: str = "INVALID_ARGUMENT", status: int | None = None):
    raise GenzcloudError(message, code=code, status=status)


def _object(value: Any) -> JsonObject:
    if not isinstance(value, dict):
        _fail("Unexpected GENZCLOUD response.", "INVALID_RESPONSE")
    return value


def _validate_id(value: Any, label: str) -> str:
    if not isinstance(value, str) or _UUID.fullmatch(value) is None:
        _fail(label + " must be a UUID.")
    return value.lower()


def _http_failure(status: int):
    # Never include server body, headers, URL, token, reason phrase, or underlying exception.
    if 300 <= status < 400:
        _fail("Unexpected API redirect; credentials were not forwarded.", "REDIRECT", status)
    if status == 401:
        _fail("Authentication failed. Obtain a valid authorized scoped session.", "UNAUTHENTICATED", status)
    if status == 403:
        _fail("Permission denied. Developer approval or verification may be required.", "FORBIDDEN", status)
    if status == 404:
        _fail("The requested GENZCLOUD resource was not found.", "NOT_FOUND", status)
    if status == 429:
        _fail("Rate limit reached. Wait before trying again.", "RATE_LIMIT", status)
    _fail("GENZCLOUD API request failed.", "HTTP_" + str(status), status)


class GenzcloudClient:
    """Explicit, read-only SDK client for the official hosted Developer Beta API."""

    __slots__ = ("_token", "_timeout", "_opener")

    def __init__(self, *, token: str | None = None, timeout: float = 30.0):
        if token is not None and (
            not isinstance(token, str)
            or len(token) > 4096
            or _SCOPED_TOKEN.fullmatch(token) is None
        ):
            _fail("Hosted authentication requires an authorized GENZCLOUD CLI-scoped session token.")
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not 1 <= timeout <= 60
        ):
            _fail("Timeout must be between 1 and 60 seconds.")
        self._token = token
        self._timeout = float(timeout)
        # Direct HTTPS with certificate verification. No environment proxy or redirect handling.
        self._opener = build_opener(
            ProxyHandler({}),
            HTTPSHandler(context=ssl.create_default_context()),
            _RejectRedirect(),
        )

    @property
    def api_url(self) -> str:
        return _BASE_URL

    def _get(self, route: str, *, auth: bool = True) -> JsonObject:
        headers = {
            "Accept": "application/json",
            "Accept-Encoding": "identity",
            "User-Agent": _USER_AGENT,
        }
        if auth:
            if self._token is None:
                _fail("An authorized GENZCLOUD session token is required.", "UNAUTHENTICATED")
            headers["Authorization"] = "Bearer " + self._token
        req = Request(_BASE_URL + route, headers=headers, method="GET")
        try:
            with self._opener.open(req, timeout=self._timeout) as response:
                status = response.getcode()
                if not isinstance(status, int) or not 100 <= status <= 599:
                    _fail("Invalid API response.", "INVALID_RESPONSE")
                if not 200 <= status < 300:
                    _http_failure(status)
                mime = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                if mime != "application/json":
                    _fail("Expected a JSON API response. Browser verification may be required.", "NON_JSON", status)
                body = response.read(_MAX_BODY_BYTES + 1)
                if len(body) > _MAX_BODY_BYTES:
                    _fail("API response exceeds the SDK size limit. Inspect the dashboard.", "RESPONSE_TOO_LARGE", status)
        except HTTPError as error:
            status = error.code
            try:
                error.close()
            except Exception:
                pass
            if not isinstance(status, int) or not 100 <= status <= 599:
                raise GenzcloudError("Invalid API response.", code="INVALID_RESPONSE") from None
            try:
                _http_failure(status)
            except GenzcloudError as safe_error:
                raise safe_error from None
        except (URLError, OSError, HTTPException):
            raise GenzcloudError(
                "Could not reach GENZCLOUD. Check connection and system status.",
                code="NETWORK_ERROR",
            ) from None
        try:
            return _object(json.loads(body.decode("utf-8")))
        except (UnicodeError, ValueError, RecursionError):
            raise GenzcloudError("Invalid GENZCLOUD JSON response.", code="INVALID_RESPONSE") from None

    def _list(self, route: str) -> list[JsonObject]:
        rows: list[JsonObject] = []
        for page in range(1, _MAX_PAGES + 1):
            result = self._get(route + "?" + urlencode({"page": page, "pageSize": _PAGE_SIZE}))
            data, total = result.get("data"), result.get("total")
            if (
                not isinstance(data, list)
                or len(data) > _PAGE_SIZE
                or isinstance(total, bool)
                or not isinstance(total, int)
                or total < 0
            ):
                _fail("Invalid paginated API response.", "INVALID_RESPONSE")
            rows.extend(_object(item) for item in data)
            if len(rows) >= total:
                return rows
            if not data:
                _fail("Incomplete paginated API response.", "INVALID_RESPONSE")
        _fail("Too many results; use the GENZCLOUD dashboard.", "PAGINATION_LIMIT")

    def health(self) -> JsonObject:
        """Check public API health without sending credentials."""
        return self._get("/health", auth=False)

    def get_current_user(self) -> JsonObject:
        """Get the current authenticated user."""
        return _object(self._get("/auth/me").get("user"))

    def get_project_defaults(self) -> JsonObject:
        """Get existing project defaults, including the current upload limit."""
        return self._get("/projects/defaults")

    def list_projects(self) -> list[JsonObject]:
        """Read available projects with bounded pagination."""
        rows = self._list("/projects")
        for item in rows:
            if not isinstance(item.get("id"), str) or _UUID.fullmatch(item["id"]) is None:
                _fail("Unexpected project response.", "INVALID_RESPONSE")
        return rows

    def list_deployments(self, project_id: str) -> list[JsonObject]:
        """Read deployments belonging to one authorized project."""
        project = _validate_id(project_id, "Project ID")
        rows = self._list("/projects/" + project + "/deployments")
        for item in rows:
            self._validate_deployment(item, project)
        return rows

    @staticmethod
    def _validate_deployment(value: Any, project_id: str, deployment_id: str | None = None) -> JsonObject:
        item = _object(value)
        item_id = item.get("id")
        if (
            not isinstance(item_id, str)
            or _UUID.fullmatch(item_id) is None
            or not isinstance(item.get("status"), str)
            or ("projectId" in item and (not isinstance(item["projectId"], str) or item["projectId"].lower() != project_id))
            or (deployment_id is not None and item_id.lower() != deployment_id)
        ):
            _fail("Unexpected deployment response.", "INVALID_RESPONSE")
        return item

    def get_deployment_detail(self, project_id: str, deployment_id: str) -> JsonObject:
        """Read a deployment and any included build logs; never calls a log-stream endpoint."""
        project = _validate_id(project_id, "Project ID")
        deployment = _validate_id(deployment_id, "Deployment ID")
        detail = self._get("/projects/" + project + "/deployments/" + deployment)
        self._validate_deployment(detail.get("deployment"), project, deployment)
        return detail

    def get_deployment(self, project_id: str, deployment_id: str) -> JsonObject:
        """Get one deployment status and metadata."""
        return self.get_deployment_detail(project_id, deployment_id)["deployment"]

    def get_deployment_logs(self, project_id: str, deployment_id: str) -> list[JsonObject]:
        """Read logs included in the supported deployment-detail response."""
        detail = self.get_deployment_detail(project_id, deployment_id)
        logs = detail.get("logs", [])
        if not isinstance(logs, list):
            _fail("Unexpected deployment logs.", "INVALID_RESPONSE")
        return [_object(entry) for entry in logs]
