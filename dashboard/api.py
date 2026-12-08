"""HTTP client the dashboard uses to read Person A's REST API.

No Streamlit code here, so it can be unit-tested on its own.
Reads go through get_all/get_json. Every write goes through `send`, which calls an existing backend
endpoint: the backend applies all the rules (roles, municipality scope, human approval, on-chain checks),
the dashboard only shows what the backend answered, including its refusals.
"""

import logging

import requests

log = logging.getLogger("baladiya.dashboard.api")  # method, path and status only: never bodies or tokens

LOGIN_PATH = "/api/auth/login/"
REFRESH_PATH = "/api/auth/refresh/"
READY_PATH = "/api/ready/"
REGISTER_PATH = "/api/auth/register/"
MUNICIPALITIES_PATH = "/api/auth/municipalities/"
PUBLIC_PROJECTS_PATH = "/api/v1/public/projects/"
LOGOUT_PATH = "/api/auth/logout/"
RESET_PATH = "/api/auth/password/reset/"
RESET_CONFIRM_PATH = "/api/auth/password/reset/confirm/"
GRAPHQL_PATH = "/graphql/"
MAX_PAGES = 40  # safety stop: 40 pages x 25 rows = 1000 rows per resource


class ApiError(Exception):
    """Something went wrong talking to the backend."""


class BackendDown(ApiError):
    """The backend could not be reached or answered with a server error."""


class AuthFailed(ApiError):
    """Wrong credentials, or the session can no longer be renewed.

    `code` is set when the backend explains a refusal to someone who gave the right password:
    account_pending, account_not_approved or service_account_unavailable."""

    def __init__(self, message, code=""):
        super().__init__(message)
        self.code = code


EXPLAINED_LOGIN_CODES = ("account_pending", "account_not_approved", "service_account_unavailable")


class TokenExpired(ApiError):
    """The access token was refused (HTTP 401); a refresh may fix it."""


class RegistrationFailed(ApiError):
    """The backend rejected a sign-up; `errors` maps field name -> list of messages."""

    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(f"{field}: {' '.join(msgs)}" for field, msgs in errors.items()))


class RateLimited(ApiError):
    """HTTP 429: too many attempts in a short time."""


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
        log.info("%s %s -> %s", method, url.split("?")[0].replace(self.base_url, ""), r.status_code)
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
        if r.status_code == 429:
            raise RateLimited("Too many sign-in attempts. Wait a minute and try again.")
        if r.status_code != 200:
            # A wrong password always gets the same answer (no account probing). With the right password the
            # backend may explain why there is no access yet (pending request, revoked service account).
            try:
                body = r.json()
            except ValueError:
                body = {}
            code = body.get("code", "") if isinstance(body, dict) else ""
            if code in EXPLAINED_LOGIN_CODES:
                raise AuthFailed(error_message(body.get("detail", "")), code=code)
            raise AuthFailed("Wrong username/email or password, or the account is inactive.")
        data = r.json()
        return {"access": data["access"], "refresh": data["refresh"], "user": data.get("user") or {}}

    def public_municipalities(self):
        """Active municipalities a citizen can register in: [{'id', 'name', 'governorate'}]."""
        r = self._call("GET", MUNICIPALITIES_PATH)
        if r.status_code != 200:
            raise ApiError(f"GET {MUNICIPALITIES_PATH} answered HTTP {r.status_code}.")
        body = r.json()
        return body if isinstance(body, list) else body.get("results", [])

    def register(self, username, email, password, municipality_id, first_name="", last_name="", preferred_dialect=None,
                 accept_terms=True):
        """Create a citizen (COOP_MEMBER) account; raises RegistrationFailed with field errors."""
        payload = {
            "username": username,
            "email": email,
            "password": password,
            "first_name": first_name,
            "last_name": last_name,
            "municipality_id": municipality_id,
            "accept_terms": bool(accept_terms),
        }
        if preferred_dialect:
            payload["preferred_dialect"] = preferred_dialect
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

    def send(self, method, path, access_token, payload=None, params=None, data=None, files=None):
        """Call a backend action and return its JSON body.

        Raises TokenExpired (401), Forbidden (403), ServiceUnavailable (503, with the backend's reason),
        BackendDown (unreachable / other 5xx) or ApiError (400/404/409, with the backend's message).
        """
        url = self.base_url + path
        headers = {"Authorization": f"Bearer {access_token}"} if access_token else {}
        try:
            kwargs = {"params": params}
            if files is not None:
                kwargs.update(files=files, data=data or {})
            elif payload is not None:
                kwargs["json"] = payload
            r = self.session.request(method, url, timeout=max(self.timeout, 60.0), headers=headers, **kwargs)
        except requests.Timeout:
            raise BackendDown("The backend took too long to answer. Please try again.") from None
        except requests.RequestException as exc:
            raise BackendDown(f"Cannot reach the backend at {self.base_url} ({exc.__class__.__name__}).") from None
        log.info("%s %s -> %s", method, path, r.status_code)
        if r.status_code == 204:
            return {}
        try:
            body = r.json()
        except ValueError:
            body = {"detail": f"HTTP {r.status_code}"}
        if r.status_code in (200, 201, 202, 205):
            return body
        if r.status_code == 429:
            raise RateLimited("Too many requests. Wait a minute and try again.")
        if r.status_code == 401:
            raise TokenExpired("Access token refused.")
        if r.status_code == 403:
            raise Forbidden(error_message(body) or "Your role may not do this.")
        if r.status_code == 503:
            raise ServiceUnavailable(error_message(body))
        if r.status_code >= 500:
            raise BackendDown(f"The backend answered HTTP {r.status_code}.")
        raise ApiError(error_message(body))

    def public(self, method, path, payload=None, data=None, files=None):
        """Call a public endpoint (no token): account requests, their status, bootstrap."""
        return self.send(method, path, None, payload=payload, data=data, files=files)

    def get_bytes(self, path, access_token):
        """Download a protected file (e.g. a request's supporting document). Returns (bytes, content_type)."""
        r = self._call("GET", path, headers={"Authorization": f"Bearer {access_token}"})
        if r.status_code == 401:
            raise TokenExpired("Access token refused.")
        if r.status_code == 403:
            raise Forbidden("Your role may not do this.")
        if r.status_code != 200:
            raise ApiError(f"HTTP {r.status_code}")
        return r.content, r.headers.get("Content-Type", "application/octet-stream")

    def logout(self, access_token, refresh_token):
        """Blacklist the refresh token on the server (best effort: the local session is cleared anyway)."""
        try:
            self._call("POST", LOGOUT_PATH, json={"refresh": refresh_token},
                       headers={"Authorization": f"Bearer {access_token}"})
        except BackendDown:
            pass

    def password_reset(self, email):
        r = self._call("POST", RESET_PATH, json={"email": email})
        if r.status_code == 429:
            raise RateLimited("Too many requests. Wait a minute and try again.")
        if r.status_code != 200:
            raise ApiError(error_message(r.json()) if r.content else f"HTTP {r.status_code}")
        return r.json().get("detail", "")

    def password_reset_confirm(self, uid, token, new_password):
        r = self._call("POST", RESET_CONFIRM_PATH, json={"uid": uid, "token": token, "new_password": new_password})
        if r.status_code == 429:
            raise RateLimited("Too many attempts. Wait a minute and try again.")
        if r.status_code != 200:
            raise ApiError(error_message(r.json()) if r.content else f"HTTP {r.status_code}")
        return r.json().get("detail", "")

    def get_json(self, path, access_token, params=None):
        """GET one resource or one page (no pagination following)."""
        return self.send("GET", path, access_token, params=params)

    def post(self, path, access_token, payload=None):
        return self.send("POST", path, access_token, payload)

    def patch(self, path, access_token, payload):
        return self.send("PATCH", path, access_token, payload)

    def put(self, path, access_token, payload):
        return self.send("PUT", path, access_token, payload)

    def delete(self, path, access_token):
        return self.send("DELETE", path, access_token)

    def upload(self, path, access_token, files, data=None):
        """multipart/form-data upload (e.g. inspection evidence)."""
        return self.send("POST", path, access_token, data=data, files=files)

    def graphql(self, query, access_token, variables=None):
        body = self.send("POST", GRAPHQL_PATH, access_token, {"query": query, "variables": variables or {}})
        if body.get("errors"):
            raise ApiError("; ".join(e.get("message", "GraphQL error") for e in body["errors"]))
        return body.get("data") or {}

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
