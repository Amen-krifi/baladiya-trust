"""Bridge from backend domain events to the WebSocket groups (Person D).

Two sources feed the live dashboard:

1. ``publish_domain_event`` (Person A's shared service layer): proposals,
   anomalies, settlements, agent runs, ...
2. A ``post_save`` hook on ``Inspection``: every new field report, whatever
   path created it (REST, the gRPC telemetry server, or the service layer).
   Inspections come only from this hook, so the service-layer
   ``INSPECTION_RECORDED`` event is skipped to avoid sending it twice.

Each event goes to the WebSocket groups and, when configured, to n8n
(``apps/realtime/n8n.py``). Events are sent after the database transaction
commits, so a rolled-back write never reaches a screen or an alert. A Redis problem is logged and never breaks the write.
Inspection events carry no coordinates: positions stay behind the REST API's
role checks.
"""

import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.utils import timezone

from apps.integrations.contracts import DomainEventDTO, sanitize_non_pii_dict
from apps.realtime import n8n

logger = logging.getLogger("baladiya.realtime")

INSPECTION_EVENT = "INSPECTION_RECORDED"


def group_name(municipality_id) -> str:
    """Channel-layer group of one municipality (same name the consumer joins)."""
    return f"baladiya.muni.{municipality_id}"


def send_to_group(event: DomainEventDTO) -> bool:
    """Send one event to its municipality group now. Returns False if it was not sent."""
    if event.municipality_id is None:
        return False
    layer = get_channel_layer()
    if layer is None:
        return False
    message = {"type": "domain_event", "payload": event.model_dump(mode="json")}
    try:
        async_to_sync(layer.group_send)(group_name(event.municipality_id), message)
    except Exception:  # noqa: BLE001 - live updates are best effort; the write already succeeded
        logger.exception("realtime: could not send %s to the channel layer", event.event_type)
        return False
    return True


def deliver(event: DomainEventDTO) -> None:
    """Hand one committed event to every output: dashboards (WebSocket groups) and n8n."""
    send_to_group(event)
    try:
        n8n.notify(event)
    except Exception:  # noqa: BLE001 - alerts are best effort
        logger.exception("realtime: n8n forwarding failed for %s", event.event_type)


def forward_domain_event(event: DomainEventDTO) -> None:
    """Subscriber for ``publish_domain_event``: forward after the transaction commits."""
    if event.event_type == INSPECTION_EVENT:
        return  # sent by the Inspection post_save hook instead (covers every path)
    transaction.on_commit(lambda: deliver(event))


def inspection_event(inspection) -> DomainEventDTO:
    """Public, coordinate-free summary of a new inspection."""
    return DomainEventDTO(
        event_type=INSPECTION_EVENT,
        municipality_id=inspection.municipality_id,
        entity_type="INSPECTION",
        entity_id=inspection.id,
        payload=sanitize_non_pii_dict({
            "project_id": str(inspection.project_id),
            "milestone_id": str(inspection.milestone_id),
            "within_worksite_radius": inspection.within_worksite_radius,
            "distance_to_worksite_m": round(float(inspection.distance_to_worksite_m or 0), 1),
            "progress_percentage": inspection.progress_percentage,
            "review_status": inspection.review_status,
            "source": inspection.source,
        }),
        emitted_at=timezone.now(),
    )


def on_inspection_saved(sender, instance, created, raw=False, **kwargs):
    """post_save receiver: announce new inspections only (not edits or fixture loads)."""
    if not created or raw:
        return
    event = inspection_event(instance)
    transaction.on_commit(lambda: deliver(event))
