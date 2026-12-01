"""python manage.py chain_status -- network, contract and settlement counts (no keys printed)."""
import json

from django.core.management.base import BaseCommand
from django.db.models import Count

from apps.chain.services import get_ledger
from apps.integrations.models import OnChainReceipt, SettlementRecord


class Command(BaseCommand):
    help = "Show the blockchain connection and the status of settlements stored in Django."

    def handle(self, *args, **options):
        info = get_ledger().network_info()
        self.stdout.write(json.dumps(info, indent=2))
        for label, model, field in (("Settlements", SettlementRecord, "status"),
                                    ("Receipts", OnChainReceipt, "confirmation_status")):
            counts = dict(model.objects.values_list(field).annotate(n=Count("pk")).values_list(field, "n"))
            self.stdout.write(f"{label}: {counts or 'none'}")
