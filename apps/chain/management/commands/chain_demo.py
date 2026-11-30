"""python manage.py chain_demo -- scripted Person C demonstration on the LOCAL Anvil chain.

Creates a fresh demo municipality with Person A's models, then shows, step by step, with real transactions:
residency credential, eligibility check, anonymous participation, a refused double vote, a refused AI-only
approval, a human-approved settlement, idempotent replay, independent verification and revocation.

Refuses to run unless DEBUG=True and the chain id is 31337 (Anvil): it creates demo users and data.
"""
import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounts.models import User, UserRole
from apps.budgeting.models import BudgetEnvelope, Contribution, FundingRound, FundingRoundStatus, Proposal
from apps.chain import services
from apps.chain.services import IntegrationError
from apps.governance.models import ApprovalDecision, ApprovalRecord, ApprovalTargetType, Municipality
from apps.integrations.models import OnChainReceipt
from apps.works.models import Inspection, InspectionReviewStatus, Milestone, Tranche, TrancheApprovalStatus, WorkProject
from blockchain import ContractRevertError

LOCAL_CHAIN_ID = 31337


class Command(BaseCommand):
    help = "Run the scripted blockchain demonstration (local Anvil + DEBUG only)."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("chain_demo creates demo users and data: it only runs with DJANGO_DEBUG=True")
        ledger = services.get_ledger()
        info = ledger.network_info()
        if info["chain_id"] != LOCAL_CHAIN_ID:
            raise CommandError(f"chain_demo only runs on the local Anvil chain ({LOCAL_CHAIN_ID}), not {info['chain_id']}")

        self.step(1, "Network", f"chain {info['chain_id']} | contract {info['contract_address']} | block {info['latest_block']}")
        w = self.create_world()
        self.ok(f"Demo municipality {w['muni'].code}: round, proposal, project, milestone, approved tranche of "
                f"{w['tranche'].approved_amount_tnd} TND, accepted in-radius inspection")

        self.step(2, "Residency credential (issuer = NATIONAL_ADMIN, after an off-chain registry check)")
        cred = services.issue_residency_credential(w["citizen"], w["muni"], w["admin"], "demo-registry-check")
        self.ok(f"Only a commitment goes on-chain: {cred.credential_commitment_hash}")
        self.ok(f"verify_residency (Person B's skill) -> {services.verify_residency(w['citizen'], w['muni'])['reason']}")

        self.step(3, "Anonymous participation (round-specific nullifier)")
        contribution = services.record_contribution_participation(Contribution.objects.create(
            funding_round=w["round"], proposal=w["proposal"], participant=w["citizen"], credential_ref=cred,
            idempotency_key=f"demo-contrib-{uuid.uuid4()}", amount_tnd=Decimal("20.000")))
        self.ok(f"{contribution.eligibility_status}, nullifier {contribution.nullifier_hash}")

        self.step(4, "Double vote: replay the same nullifier directly on the contract")
        try:
            ledger.record_participation(w["round"].id, cred.credential_commitment_hash, contribution.nullifier_hash,
                                        w["proposal"].id)
            self.fail_line("UNEXPECTED: the contract accepted a duplicate nullifier")
        except ContractRevertError as exc:
            self.ok(f"Refused by the contract during simulation, nothing sent: {exc.error_name}")

        self.step(5, "AI agent tries to authorize the payment on its own")
        try:
            services.create_settlement_request(w["tranche"], self.approval(w, w["agent"]))
            self.fail_line("UNEXPECTED: an AGENT_SERVICE approval was accepted")
        except IntegrationError as exc:
            self.ok(f"Refused before any transaction: {exc}")

        self.step(6, "Human auditor approval -> settlement -> real transaction")
        approval = self.approval(w, w["auditor"])
        settlement = services.create_settlement_request(w["tranche"], approval, w["auditor"])
        self.ok(f"SettlementRecord {settlement.id} {settlement.status}, commitment {settlement.commitment_hash}")
        settlement = services.execute_settlement(settlement)
        receipt = OnChainReceipt.objects.get(settlement=settlement)
        self.ok(f"{settlement.status}: tx {receipt.transaction_hash} block {receipt.block_number} "
                f"event {receipt.event_name} ({receipt.confirmation_status})")
        w["envelope"].refresh_from_db()
        self.ok(f"Budget envelope disbursed (booked by Person A's service): {w['envelope'].disbursed_amount_tnd} TND")

        self.step(7, "Same settlement executed again (retry / replay)")
        services.execute_settlement(settlement)
        w["envelope"].refresh_from_db()
        self.ok(f"Receipts: {OnChainReceipt.objects.filter(settlement=settlement).count()}, "
                f"on-chain releases: {len(ledger.get_project_settlement_history(w['project'].id))}, "
                f"disbursed still {w['envelope'].disbursed_amount_tnd} TND")

        self.step(8, "Independent verification (auditor / Person D's verifier)")
        report = services.verify_settlement_record(settlement)
        self.ok(f"consistent={report['consistent']} commitment_matches_evidence={report['commitment_matches_evidence']} "
                f"transaction={report['transaction']} on-chain amount={report['onchain']['amount_tnd']} TND")

        self.step(9, "Revocation")
        services.revoke_residency_credential(cred, w["admin"], "demo: moved to another municipality")
        self.ok(f"on-chain status {ledger.credential_status(cred.credential_commitment_hash)}, "
                f"verify_residency -> {services.verify_residency(w['citizen'], w['muni'])['reason']}")

        self.stdout.write(self.style.SUCCESS(f"\nDemo complete. Show it on the dashboard / in cast with tx {receipt.transaction_hash}"))

    # ------------------------------------------------------------------ helpers
    def step(self, number, title, detail=""):
        self.stdout.write(self.style.MIGRATE_HEADING(f"\n[{number}] {title}"))
        if detail:
            self.stdout.write(f"    {detail}")

    def ok(self, text):
        self.stdout.write(f"    {self.style.SUCCESS('OK')} {text}")

    def fail_line(self, text):
        self.stdout.write(self.style.ERROR(f"    {text}"))

    @staticmethod
    def approval(w, approver):
        return ApprovalRecord.objects.create(municipality=w["muni"], target_type=ApprovalTargetType.TRANCHE,
                                             target_id=w["tranche"].id, decision=ApprovalDecision.APPROVED,
                                             approver=approver, reason="Milestone verified on site (demo)")

    @staticmethod
    def create_world():
        """Person A's objects for one approved tranche (same shape as tests/blockchain/test_django_integration.py)."""
        now, tag = timezone.now(), uuid.uuid4().hex[:6]
        muni = Municipality.objects.create(code=f"DEMO-{tag}", name=f"Demo {tag}", governorate="Tunis")

        def user(name, role, **extra):  # no password given -> unusable: demo accounts cannot log in
            return User.objects.create_user(username=f"demo_{name}_{tag}", role=role, municipality=muni,
                                            email=f"demo_{name}_{tag}@example.test", **extra)

        w = {"muni": muni, "admin": user("admin", UserRole.NATIONAL_ADMIN),
             "auditor": user("auditor", UserRole.REGIONAL_AUDITOR), "agent": user("agent", UserRole.AGENT_SERVICE),
             "citizen": user("citizen", UserRole.COOP_MEMBER),
             "contractor": user("contractor", UserRole.COOP_MEMBER, is_contractor=True)}
        w["envelope"] = BudgetEnvelope.objects.create(municipality=muni, fiscal_year=now.year,
                                                      total_amount_tnd=Decimal("500000.000"),
                                                      allocated_amount_tnd=Decimal("100000.000"))
        w["round"] = FundingRound.objects.create(
            municipality=muni, budget_envelope=w["envelope"], title="Demo QF round", matching_pool_tnd=Decimal("10000.000"),
            budget_cap_tnd=Decimal("100000.000"), status=FundingRoundStatus.OPEN, starts_at=now - timedelta(hours=1),
            ends_at=now + timedelta(days=30))
        w["proposal"] = Proposal.objects.create(municipality=muni, funding_round=w["round"], submitter=w["citizen"],
                                                title="Route près de l'école", description="Nids de poule")
        w["project"] = WorkProject.objects.create(
            municipality=muni, proposal=w["proposal"], budget_envelope=w["envelope"], title="Réfection route école",
            scope_summary="400 m2 de goudronnage", contractor_name="Demo Voirie SARL", contractor_user=w["contractor"],
            contract_value_tnd=Decimal("25000.000"), worksite_latitude=Decimal("36.806500"),
            worksite_longitude=Decimal("10.181500"))
        w["milestone"] = Milestone.objects.create(project=w["project"], sequence_number=1, title="Préparation")
        w["tranche"] = Tranche.objects.create(
            project=w["project"], milestone=w["milestone"], amount_tnd=Decimal("10000.000"),
            approved_amount_tnd=Decimal("10000.000"), approval_status=TrancheApprovalStatus.APPROVED,
            approved_by=w["auditor"], approved_at=now)
        Inspection.objects.create(
            event_id=uuid.uuid4(), municipality=muni, project=w["project"], milestone=w["milestone"],
            inspector=w["auditor"], captured_at=now, latitude=Decimal("36.806600"), longitude=Decimal("10.181600"),
            progress_percentage=35, within_worksite_radius=True, evidence_ref="demo://evidence/insp-1.jpg",
            evidence_hash="sha256:demo-evidence", review_status=InspectionReviewStatus.ACCEPTED)
        return w
