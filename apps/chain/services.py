"""Django integration of the blockchain layer (Person C) with Person A's models.

This module has no models of its own. It reads and updates Person A's records and calls the Web3.py service
(`blockchain.LedgerService`). Rules it enforces:

* Money only moves on-chain after a HUMAN approval (`governance.ApprovalRecord`, approver REGIONAL_AUDITOR or
  NATIONAL_ADMIN, never AGENT_SERVICE, never the project's contractor) and only for accepted, in-radius evidence.
* Django is updated only after the chain confirmed (receipt status 1 + expected event). Every outcome
  (confirmed, pending, reverted, chain unavailable, failed) is stored and written to `governance.AuditEvent`.
* Salts are never stored: they are recomputed as HMAC(server pepper, record id).
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import uuid
from datetime import timedelta


from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone
from eth_abi import encode
from eth_utils import keccak

from apps.accounts.models import UserRole
from apps.budgeting.models import Contribution, EligibilityStatus, FundingRound, FundingRoundStatus
from apps.governance.models import (
    ApprovalDecision,
    ApprovalRecord,
    ApprovalTargetType,
    AuditEvent,
    CredentialStatus,
    ResidencyCredentialRef,
)
from apps.integrations.contracts import ChainReceiptInput, SettlementRequestInput
from apps.integrations.models import ChainConfirmationStatus, OnChainReceipt, SettlementRecord, SettlementStatus
from apps.integrations.services import record_verified_chain_receipt, request_settlement
from apps.works.models import Inspection, InspectionReviewStatus, Tranche, TrancheApprovalStatus, TranchePaymentStatus
from rest_framework.exceptions import APIException

from blockchain import (
    ChainUnavailableError,
    ContractRevertError,
    LedgerError,
    LedgerService,
    TransactionPendingError,
    TransactionRevertedError,
    TxResult,
)
from blockchain.errors import TransactionNotFoundError
from blockchain.config import LedgerConfig
from blockchain.commitments import (
    credential_commitment,
    participation_nullifier,
    project_commitment,
    settlement_commitment,
    voter_secret,
)
from blockchain.ids import millimes_to_tnd, settlement_id_from_key, to_hex32, uuid_to_bytes32

logger = logging.getLogger(__name__)

HUMAN_APPROVER_ROLES = {UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN}
CREDENTIAL_ISSUER_ROLES = {UserRole.NATIONAL_ADMIN}
ANCHORABLE_ROUND_STATUSES = {FundingRoundStatus.OPEN, FundingRoundStatus.CLOSED, FundingRoundStatus.CALCULATED,
                             FundingRoundStatus.FINALIZED}
INELIGIBLE_REVERTS = {"CredentialNotValid", "WrongMunicipality", "RoundNotOpen", "RoundClosed", "NullifierAlreadyUsed"}


class IntegrationError(Exception):
    """A business precondition is not met (missing approval, AI approver, no evidence...). Nothing was sent."""


# ====================================================================== infrastructure
_ledger: LedgerService | None = None


def get_ledger() -> LedgerService:
    global _ledger
    if _ledger is None:
        _ledger = LedgerService.from_env()
    return _ledger


def set_ledger(ledger: LedgerService | None) -> None:
    """Inject a ledger (tests, management commands with a custom RPC)."""
    global _ledger
    _ledger = ledger


PEPPER_ENV_NAMES = ("BALADIYA_VOTER_PEPPER", "LEDGER_COMMITMENT_PEPPER")  # shared with Person B's skill; 2nd = old alias
_pepper_fallback_warned = False


def _pepper() -> bytes:
    """Server secret for voter secrets, nullifiers and derived salts.

    MUST be the same value as the one used by Person B's ZKSoulboundResidencyVoterSkill (env BALADIYA_VOTER_PEPPER),
    otherwise the two compute different nullifiers for the same vote. Outside DEBUG a missing pepper is an error
    (no silent fallback); in DEBUG only, a value derived from SECRET_KEY is used so local demos still run.
    """
    for name in PEPPER_ENV_NAMES:
        value = getattr(settings, name, None) or os.environ.get(name, "")
        if value and not value.startswith("replace-with"):
            if len(value) < 16:
                raise ImproperlyConfigured(f"{name} must be a long random secret (>= 16 characters)")
            return value.encode()
    if settings.DEBUG:
        global _pepper_fallback_warned
        if not _pepper_fallback_warned:
            logger.warning("BALADIYA_VOTER_PEPPER not set: using a SECRET_KEY-derived pepper (DEBUG only)")
            _pepper_fallback_warned = True
        return hmac.new(settings.SECRET_KEY.encode(), b"baladiya-ledger-pepper", hashlib.sha256).digest()
    raise ImproperlyConfigured("Set BALADIYA_VOTER_PEPPER (shared with Person B's ZKSoulboundResidencyVoterSkill)")


def _derived_salt(purpose: str, record_id: uuid.UUID) -> bytes:
    return hmac.new(_pepper(), f"{purpose}:{record_id}".encode(), hashlib.sha256).digest()


def _audit(action: str, target_type: str, target_id, municipality=None, actor=None, reason: str = "",
           before: dict | None = None, after: dict | None = None) -> None:
    AuditEvent.objects.create(municipality=municipality, actor=actor,
                              actor_role=getattr(actor, "role", "") or "SYSTEM:CHAIN", action=action,
                              target_type=target_type, target_id=str(target_id), reason=reason[:2000],
                              before_state=before or {}, after_state=after or {})


# ====================================================================== anchoring (treasury key)
def anchor_funding_round(funding_round: FundingRound, ledger: LedgerService | None = None) -> TxResult | None:
    """Register the round (budget cap + participation window) on-chain. Idempotent: returns None if present."""
    ledger = ledger or get_ledger()
    if funding_round.status not in ANCHORABLE_ROUND_STATUSES:
        raise IntegrationError(f"Funding round {funding_round.id} is {funding_round.status}; only open or later rounds go on-chain")
    if ledger.get_funding_round(funding_round.id)["exists"]:
        return None
    result = ledger.create_funding_round(funding_round.id, funding_round.municipality_id, funding_round.budget_cap_tnd,
                                         funding_round.starts_at, funding_round.ends_at)
    _audit("CHAIN_ROUND_ANCHORED", "FUNDING_ROUND", funding_round.id, funding_round.municipality,
           after={"tx_hash": result.tx_hash, "budget_cap_tnd": str(funding_round.budget_cap_tnd)})
    return result


def anchor_work_project(project, ledger: LedgerService | None = None) -> TxResult | None:
    """Register the project with its contract value as allocation inside its funding round. Idempotent."""
    ledger = ledger or get_ledger()
    funding_round = project.proposal.funding_round
    if funding_round is None:
        raise IntegrationError(f"Project {project.id} has no funding round (proposal.funding_round is empty)")
    anchor_funding_round(funding_round, ledger)
    if ledger.get_project(project.id)["status"] != "NONE":
        return None
    commitment = project_commitment(project.id, project.contractor_name, project.scope_summary)
    result = ledger.register_project(project.id, funding_round.id, project.contract_value_tnd, commitment)
    _audit("CHAIN_PROJECT_ANCHORED", "WORK_PROJECT", project.id, project.municipality,
           after={"tx_hash": result.tx_hash, "allocation_tnd": str(project.contract_value_tnd),
                  "project_commitment": to_hex32(commitment)})
    return result


def anchor_tranche(tranche: Tranche, ledger: LedgerService | None = None) -> TxResult | None:
    ledger = ledger or get_ledger()
    anchor_work_project(tranche.project, ledger)
    if ledger.get_tranche(tranche.id)["status"] != "NONE":
        return None
    result = ledger.register_tranche(tranche.id, tranche.project_id, tranche.milestone_id, tranche.amount_tnd)
    _audit("CHAIN_TRANCHE_ANCHORED", "TRANCHE", tranche.id, tranche.project.municipality,
           after={"tx_hash": result.tx_hash, "amount_tnd": str(tranche.amount_tnd)})
    return result


# ====================================================================== settlement
def _validate_human_approval(tranche: Tranche, approval: ApprovalRecord) -> None:
    if approval.target_type != ApprovalTargetType.TRANCHE or approval.target_id != tranche.id:
        raise IntegrationError("The approval record does not target this tranche")
    if approval.decision != ApprovalDecision.APPROVED:
        raise IntegrationError(f"The approval decision is {approval.decision}, not APPROVED")
    if approval.approver.role not in HUMAN_APPROVER_ROLES:
        raise IntegrationError(f"Approver role {approval.approver.role} cannot authorize payments (human auditor/admin required)")
    if tranche.project.contractor_user_id and approval.approver_id == tranche.project.contractor_user_id:
        raise IntegrationError("Conflict of interest: the contractor cannot approve its own tranche")
    if tranche.approval_status != TrancheApprovalStatus.APPROVED:
        raise IntegrationError(f"Tranche approval status is {tranche.approval_status}, not APPROVED")
    if not tranche.approved_amount_tnd or tranche.approved_amount_tnd <= 0 or tranche.approved_amount_tnd > tranche.amount_tnd:
        raise IntegrationError("Approved amount must be positive and not exceed the tranche amount")


def accepted_evidence(tranche: Tranche) -> list[str]:
    """Evidence hashes of accepted, in-radius inspections of the tranche's milestone."""
    return list(Inspection.objects.filter(milestone=tranche.milestone, review_status=InspectionReviewStatus.ACCEPTED,
                                          within_worksite_radius=True)
                .order_by("captured_at").values_list("evidence_hash", flat=True))


def _service_actor():
    """AGENT_SERVICE account used when the chain service writes through Person A's services.

    Configurable with CHAIN_SERVICE_USERNAME; created on first use with an unusable password (no login)."""
    from django.contrib.auth import get_user_model

    username = getattr(settings, "CHAIN_SERVICE_USERNAME", None) or os.environ.get("CHAIN_SERVICE_USERNAME", "chain-service")
    user, created = get_user_model().objects.get_or_create(username=username, defaults={"role": UserRole.AGENT_SERVICE})
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    if user.role != UserRole.AGENT_SERVICE:
        raise IntegrationError(f"Configured chain service account {username!r} is not an AGENT_SERVICE account")
    return user


def _network_defaults() -> dict:
    """Network fields for a new SettlementRecord, without requiring a live chain connection."""
    if _ledger is not None and _ledger.conn.chain_id:
        return {"network": _ledger.conn.config.network_name, "chain_id": _ledger.conn.chain_id,
                "contract_address": _ledger.contract.address}
    cfg = LedgerConfig.from_env()
    return {"network": cfg.network_name, "chain_id": cfg.expected_chain_id, "contract_address": cfg.contract_address or ""}


def settlement_salt(idempotency_key: str) -> bytes:
    """Deterministic, never-stored salt of a settlement commitment: HMAC(pepper, idempotency key)."""
    return hmac.new(_pepper(), f"settlement:{idempotency_key}".encode(), hashlib.sha256).digest()


def create_settlement_request(tranche: Tranche, approval: ApprovalRecord, actor=None) -> SettlementRecord:
    """Create (or return the existing) SettlementRecord for a human-approved tranche. Nothing is sent yet.

    Person C adds the checks that Person A's `request_settlement` does not make (contractor conflict of interest,
    approved <= planned amount, accepted in-radius evidence), computes the evidence commitment, then lets
    `request_settlement` create the record (single source of truth for settlement creation).
    """
    _validate_human_approval(tranche, approval)
    key = f"settle:{tranche.id}:{approval.id}"
    existing = SettlementRecord.objects.filter(idempotency_key=key).first()
    if existing:
        return existing
    evidence = accepted_evidence(tranche)
    if not evidence:
        raise IntegrationError("No accepted, in-radius inspection evidence for this milestone: payment refused")
    commitment = to_hex32(settlement_commitment(tranche.id, settlement_id_from_key(key), evidence, settlement_salt(key)))
    try:
        dto = request_settlement(SettlementRequestInput(tranche_id=tranche.id, approval_record_id=approval.id,
                                                        idempotency_key=key, commitment_hash=commitment,
                                                        **_network_defaults()), actor or _service_actor())
    except APIException as exc:
        raise IntegrationError(f"request_settlement refused: {exc.detail}") from exc
    settlement = SettlementRecord.objects.get(pk=dto.settlement_id)
    _audit("SETTLEMENT_EVIDENCE_COMMITTED", "SETTLEMENT", settlement.id, settlement.municipality, actor,
           after={"tranche": str(tranche.id), "commitment": commitment, "evidence_hashes": evidence})
    return settlement


def _record_receipt(settlement: SettlementRecord, status: str, tx_hash: str, result: TxResult | None,
                    ledger) -> SettlementRecord:
    """Persist a receipt through Person A's `record_verified_chain_receipt` (receipt + settlement + tranche +
    budget envelope + audit + real-time event, in one locked transaction)."""
    if result is not None:
        fields = result.to_receipt_fields()
    else:
        fields = {"network": ledger.conn.config.network_name, "chain_id": ledger.conn.chain_id,
                  "contract_address": ledger.contract.address, "transaction_hash": tx_hash}
    fields["confirmation_status"] = status
    record_verified_chain_receipt(ChainReceiptInput(settlement_id=settlement.id, **fields), _service_actor())
    settlement.refresh_from_db()
    return settlement


def _finish(settlement: SettlementRecord, settlement_status: str, payment_status: str | None, action: str,
            reason: str = "", after: dict | None = None) -> SettlementRecord:
    """Status update for outcomes WITHOUT a transaction (refused in simulation, chain unreachable):
    there is no receipt to record, so the receipt service does not apply."""
    settlement.status = settlement_status
    settlement.save(update_fields=["status", "updated_at"])
    if payment_status:
        settlement.tranche.payment_status = payment_status
        settlement.tranche.save(update_fields=["payment_status", "updated_at"])
    _audit(action, "SETTLEMENT", settlement.id, settlement.municipality, reason=reason, after=after or {})
    return settlement


def _apply_confirmed(settlement: SettlementRecord, result: TxResult, ledger) -> SettlementRecord:
    paid = millimes_to_tnd(int(result.event_args.get("amount", 0)))
    if paid != settlement.approved_amount_tnd:  # chain and backend disagree: never mark as paid
        settlement = _record_receipt(settlement, ChainConfirmationStatus.FAILED, result.tx_hash, result, ledger)
        _audit("CHAIN_INCONSISTENCY", "SETTLEMENT", settlement.id, settlement.municipality,
               reason=f"On-chain amount {paid} != approved {settlement.approved_amount_tnd}",
               after={"tx_hash": result.tx_hash})
        return settlement
    try:
        settlement = _record_receipt(settlement, ChainConfirmationStatus.CONFIRMED, result.tx_hash, result, ledger)
    except APIException as exc:
        # Paid on-chain but the backend refused to book it (e.g. envelope exceeded). Keep the tx hash as PENDING
        # so chain_reconcile retries, and alert: this needs a human decision.
        settlement = _record_receipt(settlement, ChainConfirmationStatus.PENDING, result.tx_hash, result, ledger)
        _audit("CHAIN_INCONSISTENCY", "SETTLEMENT", settlement.id, settlement.municipality,
               reason=f"Confirmed on-chain but not booked: {exc.detail}", after={"tx_hash": result.tx_hash})
        return settlement
    _audit("CHAIN_SETTLEMENT_CONFIRMED", "SETTLEMENT", settlement.id, settlement.municipality,
           after={"tx_hash": result.tx_hash, "block": result.block_number, "amount_tnd": str(paid),
                  "idempotent_replay": result.idempotent_replay})
    return settlement


def execute_settlement(settlement: SettlementRecord, ledger: LedgerService | None = None) -> SettlementRecord:
    """Send a pending settlement to the chain and record the verified outcome. Safe to call repeatedly."""
    settlement = (SettlementRecord.objects.select_related("tranche__project__municipality", "tranche__milestone",
                                                          "approval_record__approver", "municipality")
                  .get(pk=settlement.pk))
    if settlement.status == SettlementStatus.SETTLEMENT_CONFIRMED:
        return settlement
    if settlement.status not in (SettlementStatus.SETTLEMENT_PENDING, SettlementStatus.CHAIN_UNAVAILABLE):
        raise IntegrationError(f"Settlement {settlement.id} is {settlement.status}; it cannot be executed again")
    receipt = OnChainReceipt.objects.filter(settlement=settlement).first()
    if receipt and receipt.confirmation_status == ChainConfirmationStatus.PENDING:
        return reconcile_settlement(settlement, ledger)  # already sent: never send twice

    tranche = settlement.tranche
    _validate_human_approval(tranche, settlement.approval_record)
    if settlement.approved_amount_tnd != tranche.approved_amount_tnd:
        raise IntegrationError("Settlement amount differs from the tranche's approved amount")

    ledger = ledger or get_ledger()
    try:
        anchor_tranche(tranche, ledger)
        if ledger.get_settlement_status(tranche.id)["status"] == "REGISTERED":
            approval_tx = ledger.approve_tranche(tranche.id, tranche.approved_amount_tnd)
            _audit("CHAIN_TRANCHE_APPROVED", "TRANCHE", tranche.id, settlement.municipality,
                   settlement.approval_record.approver, after={"tx_hash": approval_tx.tx_hash,
                                                               "approval_record": str(settlement.approval_record_id)})
        result = ledger.release_tranche(tranche.id, settlement.idempotency_key, settlement.commitment_hash)
    except TransactionPendingError as exc:
        return _record_receipt(settlement, ChainConfirmationStatus.PENDING, exc.tx_hash, None, ledger)
    except TransactionRevertedError as exc:
        return _record_receipt(settlement, ChainConfirmationStatus.REVERTED, exc.tx_hash, None, ledger)
    except ContractRevertError as exc:  # refused during simulation: nothing was sent
        return _finish(settlement, SettlementStatus.SETTLEMENT_REVERTED, TranchePaymentStatus.REVERTED,
                       "CHAIN_SETTLEMENT_REFUSED", str(exc),
                       {"error": exc.error_name, "args": {k: str(v) for k, v in exc.args_dict.items()}})
    except ChainUnavailableError as exc:  # nothing sent: tranche stays SETTLEMENT_PENDING, retried by reconcile
        return _finish(settlement, SettlementStatus.CHAIN_UNAVAILABLE, None, "CHAIN_UNAVAILABLE", str(exc))
    except LedgerError as exc:
        return _finish(settlement, SettlementStatus.SETTLEMENT_FAILED, TranchePaymentStatus.FAILED,
                       "CHAIN_SETTLEMENT_FAILED", f"{exc.__class__.__name__}: {exc}")
    return _apply_confirmed(settlement, result, ledger)


def reconcile_settlement(settlement: SettlementRecord, ledger: LedgerService | None = None) -> SettlementRecord:
    """Re-check a settlement whose transaction was pending, or retry one that hit an unavailable chain."""
    ledger = ledger or get_ledger()
    settlement.refresh_from_db()
    receipt = OnChainReceipt.objects.filter(settlement=settlement).first()
    if receipt is None or receipt.confirmation_status != ChainConfirmationStatus.PENDING:
        if settlement.status in (SettlementStatus.CHAIN_UNAVAILABLE, SettlementStatus.SETTLEMENT_PENDING) and receipt is None:
            return execute_settlement(settlement, ledger)
        return settlement
    try:
        result = ledger.verify_transaction(receipt.transaction_hash, "TrancheReleased")
    except ChainUnavailableError:
        return settlement
    if result.confirmed:
        return _apply_confirmed(settlement, result, ledger)
    if result.confirmation_status.value in (ChainConfirmationStatus.REVERTED, ChainConfirmationStatus.FAILED):
        return _record_receipt(settlement, result.confirmation_status.value, receipt.transaction_hash, result, ledger)
    return settlement  # still pending


def reconcile_all(ledger: LedgerService | None = None) -> dict[str, int]:
    """Process every settlement that is pending or waiting for the chain (cron / management command)."""
    counts: dict[str, int] = {}
    for settlement in SettlementRecord.objects.filter(
            status__in=[SettlementStatus.SETTLEMENT_PENDING, SettlementStatus.CHAIN_UNAVAILABLE]).order_by("created_at"):
        try:
            outcome = reconcile_settlement(settlement, ledger).status
        except IntegrationError as exc:
            _audit("SETTLEMENT_BLOCKED", "SETTLEMENT", settlement.id, settlement.municipality, reason=str(exc))
            outcome = "BLOCKED"
        counts[outcome] = counts.get(outcome, 0) + 1
    return counts


def verify_settlement_record(settlement: SettlementRecord, ledger: LedgerService | None = None) -> dict:
    """Auditor check: recompute the commitment from the recorded evidence and compare with the chain."""
    ledger = ledger or get_ledger()
    committed = AuditEvent.objects.filter(action="SETTLEMENT_EVIDENCE_COMMITTED", target_id=str(settlement.id)).first()
    evidence = (committed.after_state or {}).get("evidence_hashes", []) if committed else []
    recomputed = to_hex32(settlement_commitment(settlement.tranche_id, settlement_id_from_key(settlement.idempotency_key),
                                                evidence, settlement_salt(settlement.idempotency_key)))
    onchain = ledger.verify_settlement(settlement.commitment_hash)
    receipt = OnChainReceipt.objects.filter(settlement=settlement).first()
    tx_check = None
    if receipt:
        try:
            tx_check = ledger.verify_transaction(receipt.transaction_hash, "TrancheReleased").confirmation_status.value
        except TransactionNotFoundError:
            tx_check = "NOT_FOUND"  # the stored hash does not exist on this chain: the receipt is not genuine
    consistent = (recomputed == settlement.commitment_hash and onchain["exists"] and tx_check == "CONFIRMED"
                  and onchain["amount_tnd"] == settlement.approved_amount_tnd
                  and onchain["tranche_id"] == to_hex32(uuid_to_bytes32(settlement.tranche_id)))
    return {"commitment_matches_evidence": recomputed == settlement.commitment_hash, "onchain": onchain,
            "transaction": tx_check, "consistent": consistent}


# ====================================================================== residency credentials (issuer key)
def _credential_reference(secret: bytes, credential_id: uuid.UUID) -> str:
    """Per-credential reference stored in ResidencyCredentialRef.nullifier_hash (unique). Round-level
    double-vote protection uses the participation nullifier, not this value."""
    return to_hex32(keccak(encode(["string", "bytes32", "bytes32"],
                                  ["baladiya.credential-ref.v1", secret, uuid_to_bytes32(credential_id)])))


def issue_residency_credential(user, municipality, issuer, verifier_reference: str,
                               valid_for: timedelta = timedelta(days=365),
                               ledger: LedgerService | None = None) -> ResidencyCredentialRef:
    """Called after an administrator verified residency OFF-chain. Stores only a commitment (no identity on-chain)."""
    if issuer.role not in CREDENTIAL_ISSUER_ROLES:
        raise IntegrationError(f"Role {issuer.role} cannot issue residency credentials")
    if user.role != UserRole.COOP_MEMBER:
        raise IntegrationError("Only citizen accounts (COOP_MEMBER) receive voter credentials")
    if not verifier_reference:
        raise IntegrationError("verifier_reference (the off-chain residency check) is required")
    now = timezone.now()
    if ResidencyCredentialRef.objects.filter(user=user, municipality=municipality, status=CredentialStatus.ACTIVE,
                                             expires_at__gt=now).exists():
        raise IntegrationError("This citizen already holds an active credential for this municipality")
    ledger = ledger or get_ledger()
    credential_id = uuid.uuid4()
    secret = voter_secret(_pepper(), user.id)
    commitment = credential_commitment(secret, municipality.id, _derived_salt("credential", credential_id))
    expires_at = now + valid_for
    result = ledger.issue_credential(commitment, municipality.id, expires_at)
    credential = ResidencyCredentialRef.objects.create(
        id=credential_id, user=user, municipality=municipality, credential_commitment_hash=to_hex32(commitment),
        nullifier_hash=_credential_reference(secret, credential_id), status=CredentialStatus.ACTIVE,
        verifier_reference=verifier_reference, issued_at=now, expires_at=expires_at)
    _audit("CREDENTIAL_ISSUED", "RESIDENCY_CREDENTIAL", credential.id, municipality, issuer,
           after={"tx_hash": result.tx_hash, "commitment": credential.credential_commitment_hash,
                  "expires_at": expires_at.isoformat()})
    return credential


def revoke_residency_credential(credential: ResidencyCredentialRef, actor, reason: str,
                                ledger: LedgerService | None = None) -> ResidencyCredentialRef:
    if actor.role not in CREDENTIAL_ISSUER_ROLES:
        raise IntegrationError(f"Role {actor.role} cannot revoke residency credentials")
    ledger = ledger or get_ledger()
    if ledger.credential_status(credential.credential_commitment_hash) in ("ACTIVE", "EXPIRED"):
        result = ledger.revoke_credential(credential.credential_commitment_hash)
        tx = result.tx_hash
    else:
        tx = None
    credential.status, credential.revoked_at = CredentialStatus.REVOKED, timezone.now()
    credential.save(update_fields=["status", "revoked_at"])
    _audit("CREDENTIAL_REVOKED", "RESIDENCY_CREDENTIAL", credential.id, credential.municipality, actor, reason,
           after={"tx_hash": tx})
    return credential


def verify_residency(user, municipality, ledger: LedgerService | None = None) -> dict:
    """Eligibility check for Person B's ZKSoulboundResidencyVoterSkill: database record AND on-chain status."""
    ledger = ledger or get_ledger()
    credential = (ResidencyCredentialRef.objects.filter(user=user, municipality=municipality,
                                                        status=CredentialStatus.ACTIVE)
                  .order_by("-issued_at").first())
    if credential is None:
        return {"eligible": False, "reason": "NO_ACTIVE_CREDENTIAL", "credential_id": None}
    onchain = ledger.credential_status(credential.credential_commitment_hash)
    if onchain in ("EXPIRED", "REVOKED") or credential.expires_at <= timezone.now():
        credential.status = CredentialStatus.REVOKED if onchain == "REVOKED" else CredentialStatus.EXPIRED
        credential.save(update_fields=["status"])
        return {"eligible": False, "reason": f"CREDENTIAL_{credential.status}", "credential_id": str(credential.id)}
    valid = ledger.is_credential_valid(credential.credential_commitment_hash, municipality.id)
    return {"eligible": valid, "reason": "OK" if valid else f"ONCHAIN_{onchain}", "credential_id": str(credential.id),
            "commitment": credential.credential_commitment_hash}


# ====================================================================== participation (relayer key)
def record_contribution_participation(contribution: Contribution, ledger: LedgerService | None = None) -> Contribution:
    """Anchor a contribution's round-specific nullifier. Marks it ELIGIBLE, or INELIGIBLE with the on-chain reason."""
    if contribution.eligibility_status == EligibilityStatus.ELIGIBLE and contribution.nullifier_hash:
        return contribution  # already recorded: replaying is a no-op
    ledger = ledger or get_ledger()
    funding_round, credential = contribution.funding_round, contribution.credential_ref

    def ineligible(reason: str, action: str = "PARTICIPATION_REJECTED") -> Contribution:
        contribution.eligibility_status = EligibilityStatus.INELIGIBLE
        contribution.save(update_fields=["nullifier_hash", "eligibility_status"])
        _audit(action, "CONTRIBUTION", contribution.id, funding_round.municipality, reason=reason)
        return contribution

    if credential is None:
        return ineligible("No residency credential attached")
    if credential.user_id != contribution.participant_id or credential.municipality_id != funding_round.municipality_id:
        return ineligible("Credential does not belong to this participant / municipality")
    secret = voter_secret(_pepper(), contribution.participant_id)
    nullifier = to_hex32(participation_nullifier(secret, funding_round.id, contribution.proposal_id))
    if contribution.nullifier_hash and contribution.nullifier_hash != nullifier:
        raise IntegrationError("Stored nullifier does not match the recomputed one (tampering?)")
    contribution.nullifier_hash = nullifier
    anchor_funding_round(funding_round, ledger)
    try:
        result = ledger.record_participation(funding_round.id, credential.credential_commitment_hash, nullifier,
                                             contribution.proposal_id)
    except ContractRevertError as exc:
        if exc.error_name not in INELIGIBLE_REVERTS:
            raise
        action = "DUPLICATE_PARTICIPATION" if exc.error_name == "NullifierAlreadyUsed" else "PARTICIPATION_REJECTED"
        return ineligible(f"On-chain: {exc}", action)
    contribution.eligibility_status = EligibilityStatus.ELIGIBLE
    contribution.save(update_fields=["nullifier_hash", "eligibility_status"])
    _audit("PARTICIPATION_RECORDED", "CONTRIBUTION", contribution.id, funding_round.municipality,
           after={"tx_hash": result.tx_hash, "nullifier": nullifier})
    return contribution


def project_settlement_history(project, ledger: LedgerService | None = None) -> list[dict]:
    """On-chain releases of a project joined with Django settlement records (for Person D's dashboard)."""
    ledger = ledger or get_ledger()
    by_tranche = {to_hex32(uuid_to_bytes32(s.tranche_id)): s for s in SettlementRecord.objects.filter(project=project)}
    rows = []
    for entry in ledger.get_project_settlement_history(project.id):
        settlement = by_tranche.get(entry["tranche_id"])
        rows.append({**entry, "amount_tnd": str(entry["amount_tnd"]),
                     "settlement_id": str(settlement.id) if settlement else None,
                     "settlement_status": settlement.status if settlement else "UNKNOWN_TO_BACKEND"})
    return rows


__all__ = [
    "IntegrationError", "accepted_evidence", "anchor_funding_round", "anchor_tranche", "anchor_work_project",
    "create_settlement_request", "execute_settlement", "get_ledger", "issue_residency_credential",
    "project_settlement_history", "reconcile_all", "reconcile_settlement", "record_contribution_participation",
    "revoke_residency_credential", "set_ledger", "verify_residency", "verify_settlement_record",
]



def participate(user, funding_round: FundingRound, proposal, amount_tnd, idempotency_key: str,
                ledger: LedgerService | None = None) -> Contribution:
    """A citizen supports a proposal with money, through Person A's rules AND the on-chain nullifier.

    1. The citizen must hold an ACTIVE residency credential that is also valid on-chain (`verify_residency`).
    2. Person A's `record_idempotent_contribution` applies the round rules (OPEN, time window, municipality,
       one contribution per citizen per proposal, idempotency key).
    3. The round-specific nullifier is recorded on-chain. The contract refuses a reused nullifier, so a double
       vote is refused even if the database were bypassed. A refusal marks the contribution INELIGIBLE.
    If the chain cannot be reached, everything is rolled back: no contribution is stored without its nullifier.
    """
    from apps.api.services import record_idempotent_contribution
    from apps.budgeting.models import ContributionType

    if user.role != UserRole.COOP_MEMBER:
        raise IntegrationError("Only citizen accounts (COOP_MEMBER) can support proposals")
    ledger = ledger or get_ledger()
    check = verify_residency(user, funding_round.municipality, ledger)
    if not check["eligible"]:
        raise IntegrationError(f"Not eligible to take part: {check['reason']}. A national admin must first issue "
                               "you a residency credential for this municipality.")
    credential = ResidencyCredentialRef.objects.get(id=check["credential_id"])
    nullifier = to_hex32(participation_nullifier(voter_secret(_pepper(), user.id), funding_round.id, proposal.id))
    with transaction.atomic():
        contribution, created = record_idempotent_contribution(
            funding_round_id=funding_round.id, proposal_id=proposal.id, actor=user, idempotency_key=idempotency_key,
            contribution_type=ContributionType.MONETARY_TND, amount_tnd=amount_tnd, support_weight=1,
            credential_ref_id=credential.id, nullifier_hash=nullifier)
        if not created:
            return contribution  # same idempotency key replayed: nothing new to anchor
        anchor_funding_round(funding_round, ledger)
        try:
            result = ledger.record_participation(funding_round.id, credential.credential_commitment_hash, nullifier,
                                                 proposal.id)
        except ContractRevertError as exc:
            if exc.error_name not in INELIGIBLE_REVERTS:
                raise
            contribution.eligibility_status = EligibilityStatus.INELIGIBLE
            contribution.save(update_fields=["eligibility_status"])
            action = "DUPLICATE_PARTICIPATION" if exc.error_name == "NullifierAlreadyUsed" else "PARTICIPATION_REJECTED"
            _audit(action, "CONTRIBUTION", contribution.id, funding_round.municipality, user, f"On-chain: {exc}")
            return contribution
        _audit("PARTICIPATION_RECORDED", "CONTRIBUTION", contribution.id, funding_round.municipality, user,
               after={"tx_hash": result.tx_hash, "nullifier": nullifier})
    return contribution


def latest_tranche_approval(tranche: Tranche) -> ApprovalRecord:
    """The most recent human APPROVED decision on a tranche (what a settlement must point to)."""
    approval = (ApprovalRecord.objects.filter(target_type=ApprovalTargetType.TRANCHE, target_id=tranche.id,
                                              decision=ApprovalDecision.APPROVED)
                .select_related("approver").order_by("-created_at").first())
    if approval is None:
        raise IntegrationError("This tranche has no human approval yet: approve it first")
    return approval
