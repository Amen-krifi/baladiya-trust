"""Create (or rotate the password of) an AGENT_SERVICE machine account. Server shell only.

    python manage.py create_service_account agent_service --municipality SBEITLA
The password is read from the AGENT_SERVICE_PASSWORD environment variable, never from the command line
(it would end up in the shell history) and never printed.
"""

import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.governance.models import Municipality


class Command(BaseCommand):
    help = "Create or update an AGENT_SERVICE account (password from AGENT_SERVICE_PASSWORD)."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--municipality", help="municipality code the service acts for (optional)")

    def handle(self, username, municipality=None, **opts):
        password = os.environ.get("AGENT_SERVICE_PASSWORD", "")
        if len(password) < 12:
            raise CommandError("Set AGENT_SERVICE_PASSWORD (12+ characters) in the environment first.")
        muni = None
        if municipality:
            muni = Municipality.objects.filter(code=municipality).first()
            if muni is None:
                raise CommandError(f"Unknown municipality code {municipality!r}.")
        User = get_user_model()
        user, created = User.objects.get_or_create(username=username, defaults={"role": "AGENT_SERVICE"})
        if not created and user.role != "AGENT_SERVICE":
            raise CommandError(f"{username!r} exists and is a {user.role}, not a service account.")
        user.municipality = muni
        if muni:
            user.governorate = muni.governorate
        user.set_password(password)
        user.save()
        self.stdout.write(self.style.SUCCESS(f"Service account {username!r} {'created' if created else 'updated'}."))
