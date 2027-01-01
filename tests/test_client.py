"""Mock-only contract and transport tests for the public Python SDK."""
import io
import json
import ssl
import traceback
import unittest
from email.message import Message
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, HTTPSHandler

import genzcloud
from genzcloud import GenzcloudClient, GenzcloudError
from genzcloud.client import _RejectRedirect, _MAX_BODY_BYTES

PROJECT = "11111111-1111-4111-8111-111111111111"
DEPLOYMENT = "22222222-2222-4222-8222-222222222222"
TOKEN = "gzc_cli_fixture.payload.signature"  # Synthetic token only.
API = "https://genzcloud.site/api"


class Response:
    def __init__(self, value=None, *, body=None, mime="application/json; charset=utf-8", status=200):
        self.headers = Message()
        if mime is not None:
            self.headers["Content-Type"] = mime
        self.status = status
        self.body = json.dumps(value).encode() if body is None else body
        self.closed = False

    def getcode(self):
        return self.status

    def read(self, size):
        return self.body[:size]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.opener = Mock()
        patcher = patch("genzcloud.client.build_opener", return_value=self.opener)
        self.build_opener = patcher.start()
        self.addCleanup(patcher.stop)
        self.cloud = GenzcloudClient(token=TOKEN)

    def request(self):
        return self.opener.open.call_args.args[0]

    def test_import_public_entry_point(self):
        self.assertEqual(genzcloud.__version__, "0.1.0")
        self.assertEqual(self.cloud.api_url, API)
        self.assertNotIn(TOKEN, repr(self.cloud))

    def test_public_health_never_sends_auth_even_with_token(self):
        response = Response({"ok": True, "version": "mock"})
        self.opener.open.return_value = response
        self.assertTrue(self.cloud.health()["ok"])
        request = self.request()
        self.assertEqual(request.full_url, API + "/health")
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.get_header("Authorization"))
        self.assertTrue(response.closed)

    def test_authenticated_user_and_defaults_exact_routes(self):
        self.opener.open.side_effect = [
            Response({"user": {"id": PROJECT, "email": "fixture@example.invalid"}}),
            Response({"maxZipMb": 50}),
        ]
        self.assertEqual(self.cloud.get_current_user()["id"], PROJECT)
        self.assertEqual(self.request().full_url, API + "/auth/me")
        self.assertEqual(self.request().get_header("Authorization"), "Bearer " + TOKEN)
        self.assertEqual(self.cloud.get_project_defaults()["maxZipMb"], 50)
        self.assertEqual(self.request().full_url, API + "/projects/defaults")

    def test_missing_or_wrong_credential_never_calls_network(self):
        with self.assertRaisesRegex(GenzcloudError, "authorized"):
            GenzcloudClient().list_projects()
        for token in ("ordinary_browser_token", "ghp_synthetic", TOKEN + "\n", TOKEN * 200):
            with self.assertRaises(GenzcloudError) as caught:
                GenzcloudClient(token=token)
            self.assertNotIn(token, str(caught.exception))
        self.opener.open.assert_not_called()

    def test_transport_tls_redirect_and_proxy_configuration(self):
        handlers = self.build_opener.call_args.args
        self.assertIsInstance(handlers[0], ProxyHandler)
        self.assertEqual(handlers[0].proxies, {})
        self.assertIsInstance(handlers[1], HTTPSHandler)
        self.assertEqual(handlers[1]._context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(handlers[1]._context.check_hostname)
        self.assertIsInstance(handlers[2], _RejectRedirect)
        self.assertIsNone(handlers[2].redirect_request(None, None, 302, "", {}, "https://evil.invalid"))
        for timeout in (0, 61, True, float("nan"), float("inf")):
            with self.assertRaises(GenzcloudError):
                GenzcloudClient(timeout=timeout)

    def test_projects_paginate_exact_paths(self):
        self.opener.open.side_effect = [
            Response({"data": [{"id": PROJECT, "name": "Example"}] * 100, "total": 101}),
            Response({"data": [{"id": PROJECT, "name": "Last"}], "total": 101}),
        ]
        rows = self.cloud.list_projects()
        self.assertEqual(len(rows), 101)
        self.assertEqual(rows[-1]["name"], "Last")
        paths = [call.args[0].full_url for call in self.opener.open.call_args_list]
        self.assertEqual(paths, [API + "/projects?page=1&pageSize=100", API + "/projects?page=2&pageSize=100"])
        self.assertTrue(all(call.args[0].get_method() == "GET" for call in self.opener.open.call_args_list))

    def test_deployment_status_detail_and_logs_use_documented_path(self):
        fixture = {"id": DEPLOYMENT, "projectId": PROJECT, "status": "live"}
        detail = {"deployment": fixture, "logs": [{"ts": "now", "step": "build", "line": "Complete"}]}
        self.opener.open.side_effect = [
            Response({"data": [fixture], "total": 1}), Response(detail), Response(detail), Response(detail),
        ]
        self.assertEqual(self.cloud.list_deployments(PROJECT)[0]["id"], DEPLOYMENT)
        self.assertEqual(self.request().full_url, API + "/projects/" + PROJECT + "/deployments?page=1&pageSize=100")
        self.assertEqual(self.cloud.get_deployment(PROJECT, DEPLOYMENT)["status"], "live")
        self.assertEqual(self.cloud.get_deployment_logs(PROJECT, DEPLOYMENT)[0]["line"], "Complete")
        self.assertEqual(self.cloud.get_deployment_detail(PROJECT, DEPLOYMENT), detail)
        self.assertEqual(self.request().full_url, API + "/projects/" + PROJECT + "/deployments/" + DEPLOYMENT)

    def test_ids_validated_before_network(self):
        for invalid in ("../admin", "https://evil.invalid", "invalid?query", ""):
            with self.assertRaises(GenzcloudError):
                self.cloud.list_deployments(invalid)
            with self.assertRaises(GenzcloudError):
                self.cloud.get_deployment(PROJECT, invalid)
        self.opener.open.assert_not_called()

    def test_invalid_pagination_and_bounded_page_count(self):
        for bad in (
            {"data": [], "total": 1}, {"data": [], "total": True}, {"data": None, "total": 1}
        ):
            self.opener.open.return_value = Response(bad)
            with self.assertRaises(GenzcloudError) as caught:
                self.cloud.list_projects()
            self.assertEqual(caught.exception.code, "INVALID_RESPONSE")
        self.opener.open.reset_mock()
        self.opener.open.side_effect = [
            Response({"data": [{"id": PROJECT}] * 100, "total": 10001}) for _ in range(100)
        ]
        with self.assertRaises(GenzcloudError) as caught:
            self.cloud.list_projects()
        self.assertEqual(caught.exception.code, "PAGINATION_LIMIT")
        self.assertEqual(self.opener.open.call_count, 100)

    def test_inconsistent_deployment_and_logs_rejected(self):
        self.opener.open.return_value = Response({"deployment": {"id": DEPLOYMENT, "projectId": DEPLOYMENT, "status": "live"}})
        with self.assertRaises(GenzcloudError) as caught:
            self.cloud.get_deployment(PROJECT, DEPLOYMENT)
        self.assertEqual(caught.exception.code, "INVALID_RESPONSE")
        self.opener.open.return_value = Response({"deployment": {"id": DEPLOYMENT, "status": "live"}, "logs": "wrong"})
        with self.assertRaises(GenzcloudError):
            self.cloud.get_deployment_logs(PROJECT, DEPLOYMENT)

    def test_http_redirect_auth_and_rate_limit_safe_no_retry(self):
        for status, code in [(302, "REDIRECT"), (401, "UNAUTHENTICATED"), (403, "FORBIDDEN"), (429, "RATE_LIMIT")]:
            self.opener.open.reset_mock()
            self.opener.open.side_effect = HTTPError("https://evil.invalid/?secret=" + TOKEN, status, TOKEN, {}, io.BytesIO(TOKEN.encode()))
            try:
                self.cloud.get_current_user()
                self.fail("Expected GenzcloudError")
            except GenzcloudError as error:
                self.assertEqual(error.status, status)
                self.assertEqual(error.code, code)
                self.assertNotIn(TOKEN, traceback.format_exc())
            self.assertEqual(self.opener.open.call_count, 1)

    def test_non_json_invalid_json_oversized_and_transport_failure(self):
        for bad, code in [
            (Response({"ok": True}, mime="text/html"), "NON_JSON"),
            (Response(body=b"{broken"), "INVALID_RESPONSE"),
            (Response(body=b"x" * (_MAX_BODY_BYTES + 1)), "RESPONSE_TOO_LARGE"),
        ]:
            self.opener.open.return_value = bad
            with self.assertRaises(GenzcloudError) as caught:
                self.cloud.health()
            self.assertEqual(caught.exception.code, code)
            self.assertTrue(bad.closed)
        self.opener.open.side_effect = URLError("synthetic secret " + TOKEN)
        try:
            self.cloud.health()
            self.fail("Expected GenzcloudError")
        except GenzcloudError as error:
            self.assertEqual(error.code, "NETWORK_ERROR")
            self.assertNotIn(TOKEN, traceback.format_exc())


if __name__ == "__main__":
    unittest.main()
