"""HTTP client the dashboard uses to read Person A's REST API.

No Streamlit code here, so it can be unit-tested on its own.
Reads go through get_all/get_json. Every write goes through `send`, which calls an existing backend
endpoint: the backend applies all the rules (roles, municipality scope, human approval, on-chain checks),
the dashboard only shows what the backend answered, including its refusals.
"""

import requests

LOGIN_PATH = "/api/auth/login/"
REFRESH_PATH = "/api/auth/refresh/"
READY_PATH = "/api/ready/"
REGISTER_PATH = "/api/auth/register/"
MUNICIPALITIES_PATH = "/api/auth/municipalities/"
PUBLIC_PROJECTS_PATH = "/api/v1/public/projects/"
MAX_PAGES = 40  # safety stop: 40 pages x 25 rows = 1000 rows per resource


class ApiError(Exception):
    """Something went wrong talking to the backend."""


class BackendDown(ApiError):
    """The backend could not be reached or answered with a server error."""


class AuthFailed(ApiError):
    """Wrong credentials, or the session can no longer be renewed."""


class TokenExpired(ApiError):
    """The access token was refused (HTTP 401); a refresh may fix it."""


class RegistrationFailed(ApiError):
    """The backend rejected a sign-up; `errors` maps field name -> list of messages."""

    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(f"{field}: {' '.join(msgs)}" for field, msgs in errors.items()))


class Forbidden(ApiError):
    """HTTP 403: this account's role or municipality may not do this."""


class ServiceUnavailable(ApiError):
    """HTTP 503 from a dependency the backend reports honestly (e.g. the blockchain node)."""


def error_message(body):
    """One readable sentence out of a DRF error body ({'detail': ...} or {'field': [msgs]})."""
    if isinstance(body, dict):
        if set(body) == {"detail"}:
            return error_message(body["detail"])
        parts = []
        for field, msgs in body.items():
            text = error_message(msgs)
            parts.append(text if field in ("detail", "non_field_errors") else f"{field.replace('_', ' ')}: {text}")
        return "; ".join(parts)
    if isinstance(body, (list, tuple)):
        return " ".join(error_message(m) for m in body)
    return str(body)


def _field_errors(body):
    """Turn a DRF 400 body into {field: [messages]} whatever its exact shape."""
    if not isinstance(body, dict):
        return {"detail": [str(body)]}
    out = {}
    for field, msgs in body.items():
        if isinstance(msgs, (list, tuple)):
            out[field] = [str(m) for m in msgs]
        else:
            out[field] = [str(msgs)]
    return out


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

    def public_municipalities(self):
        """Active municipalities a citizen can register in: [{'id', 'name', 'governorate'}]."""
        r = self._call("GET", MUNICIPALITIES_PATH)
        if r.status_code != 200:
            raise ApiError(f"GET {MUNICIPALITIES_PATH} answered HTTP {r.status_code}.")
        body = r.json()
        return body if isinstance(body, list) else body.get("results", [])

    def register(self, username, email, password, municipality_id, first_name="", last_name=""):
        """Create a citizen (COOP_MEMBER) account; raises RegistrationFailed with field errors."""
        payload = {
            "username": username,
            "email": email,
            "password": password,
            "first_name": first_name,
            "last_name": last_name,
            "municipality_id": municipality_id,
        }
        r = self._call("POST", REGISTER_PATH, json=payload)
        if r.status_code != 201:
            try:
                body = r.json()
            except ValueError:
                body = f"HTTP {r.status_code}"
            raise RegistrationFailed(_field_errors(body))
        return r.json()

    def public_projects(self):
        """Public, aggregate project list for visitors (no login)."""
        r = self._call("GET", PUBLIC_PROJECTS_PATH)
        if r.status_code != 200:
            raise ApiError(f"GET {PUBLIC_PROJECTS_PATH} answered HTTP {r.status_code}.")
        body = r.json()
        return body if isinstance(body, list) else body.get("results", [])

    def send(self, method, path, access_token, payload=None):
        """Call a backend action and return its JSON body.

        Raises TokenExpired (401), Forbidden (403), ServiceUnavailable (503, with the backend's reason),
        BackendDown (unreachable / other 5xx) or ApiError (400/404/409, with the backend's message).
        """
        url = self.base_url + path
        headers = {"Authorization": f"Bearer {access_token}"}
        try:
            r = self.session.request(method, url, timeout=max(self.timeout, 60.0), headers=headers,
                                     **({"json": payload} if payload is not None else {}))
        except requests.RequestException as exc:
            raise BackendDown(f"Cannot reach the backend at {self.base_url} ({exc.__class__.__name__}).") from None
        try:
            body = r.json()
        except ValueError:
            body = {"detail": f"HTTP {r.status_code}"}
        if r.status_code in (200, 201):
            return body
        if r.status_code == 401:
            raise TokenExpired("Access token refused.")
        if r.status_code == 403:
            raise Forbidden(error_message(body) or "Your role may not do this.")
        if r.status_code == 503:
            raise ServiceUnavailable(error_message(body))
        if r.status_code >= 500:
            raise BackendDown(f"The backend answered HTTP {r.status_code}.")
        raise ApiError(error_message(body))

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
