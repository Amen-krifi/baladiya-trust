"""Forward selected live events to n8n (Person D's automation boundary).

n8n decides what needs a human and writes the alert; Django only hands over
the same PII-free event the dashboard receives, plus display names (municipality
and project titles are public information). No coordinates are ever sent.

* Off unless ``N8N_WEBHOOK_URL`` is set (tests and plain local runs stay quiet).
* ``N8N_WEBHOOK_SECRET`` travels in the ``X-Baladiya-Secret`` header; the n8n
  workflow rejects calls without it.
* Sent from a small background pool with a short timeout, so a slow or stopped
  n8n never slows down a request. Failures are logged, never raised.
"""

from concurrent.futures import ThreadPoolExecutor
import logging
import os

import requests

logger = logging.getLogger("baladiya.realtime")

FORWARDED_EVENT_TYPES = frozenset({
    "INSPECTION_RECORDED",
    "ANOMALY_RECORDED",
    "SETTLEMENT_RECEIPT_UPDATED",
    "PROPOSAL_CREATED",
})
SECRET_HEADER = "X-Baladiya-Secret"
TIMEOUT_SECONDS = 3.0

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="baladiya-n8n")


def webhook_settings():
    """(url, secret) from the environment, or None when n8n forwarding is off."""
    url = os.environ.get("N8N_WEBHOOK_URL", "").strip()
    if not url:
        return None
    return url, os.environ.get("N8N_WEBHOOK_SECRET", "").strip()


def display_context(event):
    """Human-readable names for the alert text (looked up after commit)."""
    from apps.governance.models import Municipality
    from apps.works.models import WorkProject

    context = {}
    if event.municipality_id:
        name = Municipality.objects.filter(id=event.municipality_id).values_list("name", flat=True).first()
        if name:
            context["municipality"] = name
    project_id = (event.payload or {}).get("project_id")
    if project_id:
        title = WorkProject.objects.filter(id=project_id).values_list("title", flat=True).first()
        if title:
            context["project"] = title
    return context


def build_body(event, context):
    body = event.model_dump(mode="json")
    body["context"] = context
    return body


def post(url, secret, body):
    """Send one event to n8n. Returns the HTTP status code, or None if n8n was unreachable."""
    headers = {SECRET_HEADER: secret} if secret else {}
    try:
        response = requests.post(url, json=body, headers=headers, timeout=TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        logger.warning("n8n: %s not delivered (%s)", body.get("event_type"), exc.__class__.__name__)
        return None
    if response.status_code >= 400:
        logger.warning("n8n: %s answered HTTP %s", body.get("event_type"), response.status_code)
    return response.status_code


def notify(event):
    """Queue the event for n8n if forwarding is on and the type is relevant. Returns a Future or None."""
    config = webhook_settings()
    if config is None or event.event_type not in FORWARDED_EVENT_TYPES:
        return None
    try:
        body = build_body(event, display_context(event))
    except Exception:  # noqa: BLE001 - never break the caller over an alert
        logger.exception("n8n: could not prepare %s", event.event_type)
        return None
    url, secret = config
    return _pool.submit(post, url, secret, body)
