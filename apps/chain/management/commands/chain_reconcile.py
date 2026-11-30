"""python manage.py chain_reconcile -- re-check pending transactions and retry chain-unavailable settlements."""
from django.core.management.base import BaseCommand

from apps.chain.services import reconcile_all, verify_settlement_record
from apps.integrations.models import SettlementRecord, SettlementStatus


class Command(BaseCommand):
    help = "Reconcile Django settlement records with the chain (run periodically, e.g. from Celery beat or cron)."

    def add_arguments(self, parser):
        parser.add_argument("--verify-confirmed", action="store_true",
                            help="also re-verify every CONFIRMED settlement against the chain (detects a reset chain)")

    def handle(self, *args, verify_confirmed=False, **options):
        self.stdout.write(f"Pending/unavailable processed: {reconcile_all() or 'none'}")
        if verify_confirmed:
            for settlement in SettlementRecord.objects.filter(status=SettlementStatus.SETTLEMENT_CONFIRMED):
                report = verify_settlement_record(settlement)
                style = self.style.SUCCESS if report["consistent"] else self.style.ERROR
                self.stdout.write(style(f"{settlement.id}: consistent={report['consistent']}"))
