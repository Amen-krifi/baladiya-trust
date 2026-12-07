"""HTTP client the dashboard uses to read Person A's REST API.

No Streamlit code here, so it can be unit-tested on its own.
The dashboard only READS: it never writes, approves or recalculates anything.
"""

import requests

LOGIN_PATH = "/api/auth/login/"
REFRESH_PATH = "/api/auth/refresh/"
READY_PATH = "/api/ready/"
MAX_PAGES = 40  # safety stop: 40 pages x 25 rows = 1000 rows per resource


class ApiError(Exception):
    """Something went wrong talking to the backend."""


class BackendDown(ApiError):
    """The backend could not be reached or answered with a server error."""


class AuthFailed(ApiError):
    """Wrong credentials, or the session can no longer be renewed."""


class TokenExpired(ApiError):
    """The access token was refused (HTTP 401); a refresh may fix it."""


class DashboardApi:
    def __init__(self, base_url, timeout=6.0, session=None):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()

    def _call(self, method, url, **kwargs):
        if not url.startswith("http"):
            url = self.base_url + url
        try:
            r = self.session.request(method, url, timeout=self.timeout, **kwargs)
        except requests.RequestException as exc:
            raise BackendDown(f"Cannot reach the backend at {self.base_url} ({exc.__class__.__name__}).") from None
        if r.status_code >= 500:
            raise BackendDown(f"The backend answered HTTP {r.status_code}.")
        return r

    def is_ready(self):
        try:
            return self._call("GET", READY_PATH).status_code == 200
        except BackendDown:
            return False

    def login(self, username, password):
        """Return {'access', 'refresh', 'user'}; raises AuthFailed on bad credentials."""
        r = self._call("POST", LOGIN_PATH, json={"username": username, "password": password})
        if r.status_code != 200:
            raise AuthFailed("Wrong username or password.")
        data = r.json()
        return {"access": data["access"], "refresh": data["refresh"], "user": data.get("user") or {}}

    def refresh(self, refresh_token):
        """Return a new access token (and maybe a rotated refresh token)."""
        r = self._call("POST", REFRESH_PATH, json={"refresh": refresh_token})
        if r.status_code != 200:
            raise AuthFailed("Your session has expired. Please sign in again.")
        data = r.json()
        return data["access"], data.get("refresh", refresh_token)

    def get_all(self, path, access_token):
        """GET every page of a paginated DRF list (follows 'next')."""
        headers = {"Authorization": f"Bearer {access_token}"}
        url, rows = path, []
        for _ in range(MAX_PAGES):
            r = self._call("GET", url, headers=headers)
            if r.status_code == 401:
                raise TokenExpired("Access token refused.")
            if r.status_code == 403:
                return []  # this role may not read this resource: show an empty state
            if r.status_code != 200:
                raise ApiError(f"GET {path} answered HTTP {r.status_code}.")
            body = r.json()
            if isinstance(body, list):  # unpaginated endpoint
                return body
            rows.extend(body.get("results", []))
            url = body.get("next")
            if not url:
                break
        return rows
