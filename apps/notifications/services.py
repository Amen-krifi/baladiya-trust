"""Who gets told about what. Called from signals; never raises into the write that triggered it."""

import logging

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q

from apps.accounts.models import UserRole
from apps.notifications.models import Notification

logger = logging.getLogger("baladiya.notifications")


def reviewers(municipality_id):
    """Active human reviewers of a municipality: its regional auditors and every national admin."""
    users = get_user_model().objects.filter(is_active=True)
    return users.filter(Q(role=UserRole.NATIONAL_ADMIN)
                        | Q(role=UserRole.REGIONAL_AUDITOR, municipality_id=municipality_id))


def citizens(municipality_id):
    return get_user_model().objects.filter(is_active=True, role=UserRole.COOP_MEMBER,
                                           municipality_id=municipality_id)


def notify(recipients, kind, title, body="", severity="INFO", municipality_id=None,
           target_type="", target_id=""):
    """Create one notification per recipient. Errors are logged, never raised (best effort)."""
    try:
        users = list(recipients)
        if not users:
            return 0
        with transaction.atomic():  # savepoint: a failure here cannot break the caller's transaction
            Notification.objects.bulk_create([
                Notification(recipient=u, kind=kind, title=title[:200], body=body, severity=severity,
                             municipality_id=municipality_id, target_type=target_type,
                             target_id=str(target_id or ""))
                for u in users
            ])
        return len(users)
    except Exception:  # noqa: BLE001
        logger.exception("notifications: could not create %s", kind)
        return 0
