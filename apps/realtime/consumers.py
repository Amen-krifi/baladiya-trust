"""Django Channels consumer enforcing municipal authorization and PII-safe events."""

from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.accounts.models import UserRole
from apps.accounts.permissions import user_can_access_municipality

_AUDITOR_ONLY_EVENT_TYPES = frozenset({"ANOMALY_RECORDED"})


def filter_event_for_user(user, event_dict: dict) -> dict | None:
    """Return event_dict only if the user is authorized for its municipality and event type."""
    if not user or not user.is_authenticated:
        return None
    muni_id = event_dict.get("municipality_id")
    if muni_id and not user_can_access_municipality(user, muni_id):
        return None
    if (
        event_dict.get("event_type") in _AUDITOR_ONLY_EVENT_TYPES
        and user.role == UserRole.COOP_MEMBER
    ):
        return None
    return event_dict


class MunicipalEventsConsumer(AsyncJsonWebsocketConsumer):
    """WebSocket consumer for `ws/municipalities/<municipality_id>/events/`."""

    async def connect(self):
        user = self.scope.get("user")
        municipality_id = self.scope["url_route"]["kwargs"]["municipality_id"]
        if not user_can_access_municipality(user, municipality_id):
            await self.close(code=4403)
            return
        self.municipality_id = str(municipality_id)
        self.group_name = f"baladiya.muni.{self.municipality_id}"
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def domain_event(self, event):
        user = self.scope.get("user")
        filtered = filter_event_for_user(user, event.get("payload", {}))
        if filtered is not None:
            await self.send_json(filtered)
