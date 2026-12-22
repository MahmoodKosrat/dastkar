"""Firebase Cloud Messaging, HTTP v1: one message to one installation. google-auth signs the worker in, and the calls
go through urllib, so nothing else is needed. Redirects are not followed: the credential goes only where it was sent."""

import http.client
import json
import urllib.error
import urllib.request
from typing import NamedTuple

from google.auth import exceptions, transport
from google.oauth2 import service_account

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
TIMEOUT = 10  # seconds


class Result(NamedTuple):
    kind: str  # sent, gone (forget the phone), bad (this push), retry, refused (this server)
    code: str = ""
    retry_after: int | None = None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


_open = urllib.request.build_opener(_NoRedirect).open


def _http(url, method="GET", body=None, headers=None, timeout=TIMEOUT):
    """(status, headers, body) of any answer; OSError or HTTPException when there is none."""
    request = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with _open(request, timeout=timeout) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.headers, error.read()


class _Response(transport.Response):
    def __init__(self, status, headers, data):
        self._status, self._headers, self._data = status, headers, data

    status = property(lambda self: self._status)
    headers = property(lambda self: self._headers)
    data = property(lambda self: self._data)


class _Transport(transport.Request):
    """What google-auth uses to fetch an access token."""

    def __call__(self, url, method="GET", body=None, headers=None, timeout=TIMEOUT, **kwargs):
        try:
            return _Response(*_http(url, method, body, headers, timeout or TIMEOUT))
        except (OSError, http.client.HTTPException) as error:
            raise exceptions.TransportError(error) from error


class Sender:
    def __init__(self, project, credentials_file, base_url):
        self.url = f"{base_url}/v1/projects/{project}/messages:send"
        self.credentials = service_account.Credentials.from_service_account_file(credentials_file, scopes=[SCOPE])

    def send(self, message):
        try:
            if not self.credentials.valid:
                self.credentials.refresh(_Transport())
            headers = {"Authorization": f"Bearer {self.credentials.token}", "Content-Type": "application/json"}
            status, headers, body = _http(self.url, "POST", json.dumps({"message": message}).encode(), headers)
        except exceptions.RefreshError as error:
            return Result("retry", "TOKEN_UNAVAILABLE") if error.retryable else Result("refused", "TOKEN_REFUSED")
        except (exceptions.TransportError, OSError, http.client.HTTPException):
            return Result("retry", "NO_ANSWER")
        return _judge(status, headers, body)


def _judge(status, headers, body):
    if status == 200:
        return Result("sent")
    code = _error_code(body)
    # A phone is forgotten only when FCM says so about that phone.
    if code in ("UNREGISTERED", "SENDER_ID_MISMATCH"):
        return Result("gone", code)
    if code == "THIRD_PARTY_AUTH_ERROR":  # Apple's key, so this iPhone only
        return Result("bad", code)
    # Only a refusal of the credential itself stops everyone. Anything about one installation must not: a bare 403 or
    # 404 is retried a few times and given up.
    if status == 401:
        return Result("refused", code or str(status))
    if status in (403, 404, 429) or status >= 500:
        after = headers.get("Retry-After", "")
        return Result("retry", code or str(status), int(after) if after.isdigit() else None)
    return Result("bad", code or str(status))


def _error_code(body):
    try:
        for detail in json.loads(body)["error"].get("details", []):
            if detail.get("@type", "").endswith("FcmError"):
                return str(detail["errorCode"])[:40]
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return ""
