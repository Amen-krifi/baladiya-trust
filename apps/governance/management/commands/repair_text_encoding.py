"""Repair text that was stored double-encoded ("RÃ©seau" instead of "Réseau").

Cause: a seed script was run with open(...).read() and no encoding, so Windows read the UTF-8 file as cp1252.
Only values that turn back into valid UTF-8 are changed; everything else is left as it is.

  python manage.py repair_text_encoding            # show what would change
  python manage.py repair_text_encoding --apply    # write the fixes
"""

from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import models, transaction

MARKERS = ("Ã", "Â", "â€", "Ø", "Ù")


def repair(value: str) -> str | None:
    """Return the repaired text, or None when the value is not double-encoded."""
    if not value or not any(m in value for m in MARKERS):
        return None
    fixed = value
    for _ in range(3):  # some values were double-encoded more than once
        try:
            candidate = fixed.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            break
        if candidate == fixed:
            break
        fixed = candidate
    return fixed if fixed != value else None


class Command(BaseCommand):
    help = "Find and repair double-encoded (mojibake) text in every text column of the project's apps."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Write the fixes (default: dry run).")

    def handle(self, *args, apply=False, **options):
        total = 0
        with transaction.atomic():
            for model in apps.get_models():
                if not model.__module__.startswith("apps."):
                    continue
                fields = [f for f in model._meta.concrete_fields if isinstance(f, (models.CharField, models.TextField))]
                if not fields:
                    continue
                for obj in model.objects.all().only("pk", *[f.name for f in fields]).iterator():
                    changed = {}
                    for f in fields:
                        new = repair(getattr(obj, f.attname))
                        if new is not None:
                            changed[f.attname] = new
                    if not changed:
                        continue
                    total += len(changed)
                    for name, new in changed.items():
                        self.stdout.write(f"{model.__name__}.{name} [{obj.pk}]: {new[:70]}")
                    if apply:
                        # update() skips save() and signals: this only fixes text, it must not notify anyone
                        model.objects.filter(pk=obj.pk).update(**changed)
        verb = "Repaired" if apply else "Would repair"
        self.stdout.write(self.style.SUCCESS(f"{verb} {total} value(s)."))
