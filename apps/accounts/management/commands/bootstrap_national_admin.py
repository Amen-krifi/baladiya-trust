"""Create the FIRST national administrator (server shell only, works once).

Needs BOOTSTRAP_ADMIN_SECRET in the server environment (the same secret the /api/auth/bootstrap-admin/
endpoint checks) and the new admin's password in BOOTSTRAP_ADMIN_PASSWORD (12+ characters). Neither is
ever taken from the command line or printed. Refused once a national admin exists or was bootstrapped.

  python manage.py bootstrap_national_admin <username> <email>
"""

import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import APIException

from apps.accounts.registration import bootstrap_first_admin


class Command(BaseCommand):
    help = "Create the first NATIONAL_ADMIN (one time; secret and password from the environment)."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("email")

    def handle(self, *args, username, email, **options):
        try:
            user = bootstrap_first_admin(secret=settings.BOOTSTRAP_ADMIN_SECRET, username=username, email=email,
                                         password=os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", ""))
        except APIException as exc:
            raise CommandError(str(exc.detail)) from exc
        self.stdout.write(self.style.SUCCESS(f"First national administrator created: {user.username}"))
