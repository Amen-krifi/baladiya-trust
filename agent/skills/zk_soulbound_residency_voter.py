"""Skill 3 — ZKSoulboundResidencyVoterSkill (Baladiya-Trust, Track 4). Shared with Person C.

Question answered: "May this citizen's support for this proposal count in this funding round?"

A vote counts only if ALL of these are true:
  OFF-CHAIN (Person A's ResidencyCredentialRef + Contribution tables)
    1. the citizen has a residency credential
    2. it is not revoked
    3. its status is ACTIVE
    4. it is not expired (now < expires_at)
    5. it belongs to the SAME municipality as the funding round
    6. its nullifier for (round, proposal) was not already used
  ON-CHAIN (Person C's BaladiyaTrustLedger.sol through blockchain.LedgerService, read-only)
    7. isCredentialValid(commitment, municipality) is true (soulbound credential issued, active)
    8. nullifierUsed(round, nullifier) is false

The nullifier comes from Person C's `blockchain.commitments`:
    secret    = HMAC-SHA256(server pepper, user UUID)               never stored, never on-chain
    nullifier = keccak256("baladiya.vote.v1", secret, round, proposal)
It is unique per (citizen, round, proposal) and different in every round, so votes from different
rounds cannot be linked to each other, and it reveals nothing about who the citizen is.

HONEST NAMING: despite the track's skill name, this is NOT a zero-knowledge proof. It uses salted
commitments + nullifiers (the professor accepts "ZK proof OR cryptographic commitment").

Output `eligibility_status` uses Person A's EligibilityStatus values:
    ELIGIBLE | INELIGIBLE | REVOKED | PENDING (blockchain not reachable: fail closed, retry later)
The skill is READ-ONLY: it never records the vote. When ELIGIBLE it returns `participation_to_record`,
which Person A's backend sends with LedgerService.record_participation (relayer role).
"""
import os
import uuid
from datetime import datetime, timezone

from .base import BaseAgentSkill

try:  # Person C's package (merged from the Person-C branch)
    from blockchain.commitments import participation_nullifier, voter_secret
    from blockchain.errors import ChainUnavailableError, LedgerError
except ImportError:  # pragma: no cover - explained in the error raised below
    participation_nullifier = voter_secret = None
    ChainUnavailableError = LedgerError = Exception

PRIVACY_NOTE = ("Salted commitment + per-round nullifier (not a zero-knowledge proof): no name, national ID, "
                "address or GPS position is used or published.")


def _as_datetime(value) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _hex(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        return "0x" + bytes(value).hex()
    text = str(value)
    return text if text.startswith("0x") else "0x" + text


class ZKSoulboundResidencyVoterSkill(BaseAgentSkill):
    skill_name = "ZKSoulboundResidencyVoterSkill"

    def __init__(self, ledger=None, pepper: str | bytes | None = None, require_chain: bool = True):
        """
        ledger        : Person C's blockchain.LedgerService (or any object with is_credential_valid,
                        credential_status and nullifier_used). None = blockchain not configured.
        pepper        : server secret used to derive voter secrets; default env BALADIYA_VOTER_PEPPER.
        require_chain : True (default) -> without a blockchain answer the result is PENDING, never ELIGIBLE.
        """
        if participation_nullifier is None:
            raise ImportError("Person C's `blockchain` package is missing: merge the Person-C branch and run "
                              "pip install -r requirements.txt")
        self.ledger = ledger
        self.pepper = pepper if pepper is not None else os.getenv("BALADIYA_VOTER_PEPPER", "")
        self.require_chain = require_chain

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _check(checks, name, passed, detail):
        checks.append({"check": name, "passed": bool(passed), "detail": detail})
        return bool(passed)

    def _result(self, status, checks, reasons, credential, nullifier, chain_verified, participation=None):
        return {
            "skill": self.skill_name,
            "eligibility_status": status,          # -> Contribution.eligibility_status
            "eligible": status == "ELIGIBLE",
            "reasons": reasons,
            "checks": checks,
            "chain_verified": chain_verified,
            "credential_ref_id": str(credential.get("id")) if credential and credential.get("id") else None,
            "nullifier_hash": nullifier,           # -> Contribution.nullifier_hash (per round + proposal)
            "participation_to_record": participation,
            "privacy": PRIVACY_NOTE,
        }

    # ------------------------------------------------------------------ main
    def execute(self, participant_id, round_id, proposal_id, round_municipality_id,
                credential: dict | None, used_nullifiers: set[str] | None = None,
                now: datetime | None = None) -> dict:
        """
        participant_id        : User UUID (only used to derive the secret; never returned)
        round_id, proposal_id : FundingRound / Proposal UUIDs
        round_municipality_id : FundingRound.municipality_id
        credential            : the citizen's ResidencyCredentialRef as a dict: id, municipality_id,
                                credential_commitment_hash, status, expires_at, revoked_at (or None)
        used_nullifiers       : nullifier_hash values already stored in Contribution for this round
        """
        now = now or datetime.now(timezone.utc)
        checks, reasons = [], []
        used = {_hex(n).lower() for n in (used_nullifiers or set())}

        # 1-5. credential checks (off-chain, Person A's table)
        if not self._check(checks, "credential_exists", credential is not None,
                           "residency credential found" if credential else "no residency credential"):
            return self._result("INELIGIBLE", checks, ["The citizen has no residency credential."], None, None, False)

        revoked = credential.get("status") == "REVOKED" or credential.get("revoked_at") is not None
        if not self._check(checks, "credential_not_revoked", not revoked, "revoked" if revoked else "not revoked"):
            return self._result("REVOKED", checks, ["The residency credential was revoked."], credential, None, False)

        expires_at = _as_datetime(credential.get("expires_at"))
        ok_status = self._check(checks, "credential_active", credential.get("status") == "ACTIVE",
                                f"status {credential.get('status')}")
        ok_expiry = self._check(checks, "credential_not_expired", expires_at is not None and now < expires_at,
                                f"expires_at {expires_at.isoformat() if expires_at else None}")
        ok_muni = self._check(checks, "same_municipality",
                              str(credential.get("municipality_id")) == str(round_municipality_id),
                              "credential and funding round in the same municipality")
        if not ok_status:
            reasons.append(f"The credential status is {credential.get('status')}, not ACTIVE.")
        if not ok_expiry:
            reasons.append("The residency credential has expired.")
        if not ok_muni:
            reasons.append("The credential belongs to another municipality than the funding round.")

        # 6. nullifier (Person C's derivation)
        try:
            secret = voter_secret(self.pepper, participant_id)
            nullifier = _hex(participation_nullifier(secret, round_id, proposal_id))
        except ValueError as exc:  # bad UUID or missing/short pepper
            self._check(checks, "nullifier_computed", False, str(exc))
            return self._result("INELIGIBLE", checks, reasons + [f"Cannot compute the nullifier: {exc}"],
                                credential, None, False)
        if not self._check(checks, "nullifier_unused_offchain", nullifier.lower() not in used,
                           "first support for this proposal in this round"):
            reasons.append("This citizen already supported this proposal in this round (same nullifier).")

        if reasons:
            return self._result("INELIGIBLE", checks, reasons, credential, nullifier, False)

        # 7-8. on-chain checks (Person C's contract, read-only)
        commitment = _hex(credential["credential_commitment_hash"])
        if self.ledger is None:
            self._check(checks, "blockchain_checked", False, "no ledger configured")
            if self.require_chain:
                return self._result("PENDING", checks, ["Blockchain verification not performed yet."],
                                    credential, nullifier, False)
            return self._result("ELIGIBLE", checks, [], credential, nullifier, False,
                                self._participation(round_id, commitment, nullifier, proposal_id))
        try:
            valid = self.ledger.is_credential_valid(commitment, round_municipality_id)
            chain_status = self.ledger.credential_status(commitment)
            nullifier_used = self.ledger.nullifier_used(round_id, nullifier)
        except (ChainUnavailableError, LedgerError) as exc:
            self._check(checks, "blockchain_checked", False, type(exc).__name__)
            return self._result("PENDING", checks, ["Blockchain unreachable: retry later (fail closed)."],
                                credential, nullifier, False)

        self._check(checks, "credential_valid_on_chain", valid, f"on-chain status {chain_status}")
        self._check(checks, "nullifier_unused_on_chain", not nullifier_used,
                    "not yet recorded on-chain" if not nullifier_used else "already recorded on-chain")
        if not valid:
            status = "REVOKED" if chain_status == "REVOKED" else "INELIGIBLE"
            return self._result(status, checks, [f"The on-chain credential is not valid ({chain_status})."],
                                credential, nullifier, True)
        if nullifier_used:
            return self._result("INELIGIBLE", checks, ["This participation is already recorded on-chain."],
                                credential, nullifier, True)
        return self._result("ELIGIBLE", checks, [], credential, nullifier, True,
                            self._participation(round_id, commitment, nullifier, proposal_id))

    @staticmethod
    def _participation(round_id, commitment, nullifier, proposal_id) -> dict:
        """Arguments for Person C's LedgerService.record_participation (sent by Person A's backend)."""
        return {"round_id": str(round_id), "credential_commitment": commitment,
                "nullifier": nullifier, "proposal_id": str(proposal_id)}

    def eligible_participants(self, requests: list[dict]) -> tuple[set[str], list[dict]]:
        """Check many contributions at once. Returns (eligible participant ids, one result per request),
        ready for QuadraticFundingMathSkill(..., eligible_participants=...)."""
        eligible, results = set(), []
        for r in requests:
            out = self.execute(**r)
            results.append(out)
            if out["eligible"]:
                eligible.add(str(r["participant_id"]))
        return eligible, results
