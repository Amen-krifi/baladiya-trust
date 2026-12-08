"""Load every Tunisian municipality (24 governorates, 350 municipalities) so citizens can pick theirs.

Idempotent: a municipality whose code already exists is left alone, and a name that already exists in the
same governorate (accents, case and "(demo)" ignored) is skipped, so the demo records are not duplicated.
No coordinates are set: the maps skip a municipality until a national admin gives it a center.

  python manage.py load_municipalities            # show what would be added
  python manage.py load_municipalities --apply    # add them
"""

import json
import re
import unicodedata
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.governance.models import Municipality

DATA = Path(__file__).resolve().parents[2] / "data" / "tunisia_municipalities.json"


def norm(text: str) -> str:
    text = re.sub(r"\(.*?\)", "", text or "")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def rows():
    """(code, name, governorate) for every municipality in the data file, in a stable order."""
    doc = json.loads(DATA.read_text(encoding="utf-8"))
    for gov in doc["governorates"]:
        for i, name in enumerate(gov["municipalities"], start=1):
            yield f"{gov['iso_code']}-{i:03d}", name, gov["governorate"]


class Command(BaseCommand):
    help = "Add all 350 Tunisian municipalities (skips codes and names that already exist)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Write to the database (default: dry run).")

    def handle(self, *args, apply=False, **options):
        codes = set(Municipality.objects.values_list("code", flat=True))
        known = {(norm(g), norm(n)) for n, g in Municipality.objects.values_list("name", "governorate")}
        new = [Municipality(code=c, name=n, governorate=g, is_active=True)
               for c, n, g in rows() if c not in codes and (norm(g), norm(n)) not in known]
        skipped = sum(1 for _ in rows()) - len(new)
        if apply:
            with transaction.atomic():
                Municipality.objects.bulk_create(new)
        verb = "Added" if apply else "Would add"
        self.stdout.write(self.style.SUCCESS(f"{verb} {len(new)} municipalities; {skipped} already present."))
