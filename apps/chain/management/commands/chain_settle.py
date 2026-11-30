"""python manage.py chain_settle <settlement_uuid> | --pending -- execute human-approved settlements on-chain."""
from django.core.management.base import BaseCommand, CommandError

from apps.chain.services import IntegrationError, execute_settlement
from apps.integrations.models import OnChainReceipt, SettlementRecord, SettlementStatus


class Command(BaseCommand):
    help = "Release approved tranches on-chain and store the verified receipts."

    def add_arguments(self, parser):
        parser.add_argument("settlement_id", nargs="?")
        parser.add_argument("--pending", action="store_true", help="process every SETTLEMENT_PENDING record")

    def handle(self, *args, settlement_id=None, pending=False, **options):
        if not settlement_id and not pending:
            raise CommandError("Give a settlement id or --pending")
        qs = (SettlementRecord.objects.filter(pk=settlement_id) if settlement_id
              else SettlementRecord.objects.filter(status=SettlementStatus.SETTLEMENT_PENDING))
        for settlement in qs.order_by("created_at"):
            try:
                settlement = execute_settlement(settlement)
            except IntegrationError as exc:
                self.stdout.write(self.style.ERROR(f"{settlement.id}: blocked - {exc}"))
                continue
            receipt = OnChainReceipt.objects.filter(settlement=settlement).first()
            tx = f" tx {receipt.transaction_hash}" if receipt else ""
            style = self.style.SUCCESS if settlement.status == SettlementStatus.SETTLEMENT_CONFIRMED else self.style.WARNING
            self.stdout.write(style(f"{settlement.id}: {settlement.status}{tx}"))
