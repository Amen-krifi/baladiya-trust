"""python manage.py chain_anchor_round <funding_round_uuid> -- register a round, its projects and tranches on-chain."""
from django.core.management.base import BaseCommand, CommandError

from apps.budgeting.models import FundingRound
from apps.chain.services import IntegrationError, anchor_funding_round, anchor_tranche, anchor_work_project
from apps.works.models import Tranche, WorkProject


class Command(BaseCommand):
    help = "Anchor a funding round, its work projects and their tranches on BaladiyaTrustLedger (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("round_id")

    def handle(self, *args, round_id, **options):
        try:
            funding_round = FundingRound.objects.get(pk=round_id)
            created = [r for r in [anchor_funding_round(funding_round)] if r]
            for project in WorkProject.objects.filter(proposal__funding_round=funding_round):
                created += [r for r in [anchor_work_project(project)] if r]
                for tranche in Tranche.objects.filter(project=project):
                    created += [r for r in [anchor_tranche(tranche)] if r]
        except (FundingRound.DoesNotExist, IntegrationError) as exc:
            raise CommandError(str(exc)) from exc
        for result in created:
            self.stdout.write(f"{result.event_name}: {result.tx_hash} (block {result.block_number})")
        self.stdout.write(self.style.SUCCESS(f"{len(created)} new on-chain registrations (existing ones skipped)."))
