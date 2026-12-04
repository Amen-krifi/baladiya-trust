"""Unit tests for ZKSoulboundResidencyVoterSkill (skill 3), using Person C's real commitment functions
and a fake ledger that behaves like blockchain.LedgerService (no Anvil node needed)."""
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from agent.skills.quadratic_funding_math import QuadraticFundingMathSkill
from agent.skills.zk_soulbound_residency_voter import ZKSoulboundResidencyVoterSkill
from blockchain.commitments import participation_nullifier, voter_secret
from blockchain.errors import ChainUnavailableError

PEPPER = "test-pepper-not-a-real-secret"
NOW = datetime(2026, 4, 10, 12, 0, tzinfo=timezone.utc)
SBEITLA, MONASTIR = uuid.uuid4(), uuid.uuid4()
ROUND, ROUND_2, PROPOSAL = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


class FakeLedger:
    """Same read API as Person C's LedgerService."""

    def __init__(self, credentials=None, used=None, down=False):
        self.credentials = credentials or {}   # commitment -> (status, municipality)
        self.used = used or set()              # (round, nullifier)
        self.down = down

    def _guard(self):
        if self.down:
            raise ChainUnavailableError("node unreachable")

    def credential_status(self, commitment):
        self._guard()
        return self.credentials.get(commitment, ("NONE", None))[0]

    def is_credential_valid(self, commitment, municipality_id):
        self._guard()
        status, muni = self.credentials.get(commitment, ("NONE", None))
        return status == "ACTIVE" and str(muni) == str(municipality_id)

    def nullifier_used(self, round_id, nullifier):
        self._guard()
        return (str(round_id), nullifier) in self.used


def credential(status="ACTIVE", municipality=SBEITLA, days_left=200, revoked_at=None):
    return {"id": uuid.uuid4(), "municipality_id": municipality, "status": status,
            "credential_commitment_hash": "0x" + uuid.uuid4().hex * 2,
            "expires_at": NOW + timedelta(days=days_left), "revoked_at": revoked_at}


def ledger_for(cred, status="ACTIVE", municipality=SBEITLA, used=None, down=False):
    return FakeLedger({cred["credential_commitment_hash"]: (status, municipality)}, used, down)


def run(skill, cred, participant=None, round_id=ROUND, used=None):
    return skill.execute(participant or uuid.uuid4(), round_id, PROPOSAL, SBEITLA, cred,
                         used_nullifiers=used, now=NOW)


# ---------------------------------------------------------------- happy path
def test_resident_with_valid_credential_is_eligible():
    cred = credential()
    out = run(ZKSoulboundResidencyVoterSkill(ledger_for(cred), PEPPER), cred)
    assert out["eligibility_status"] == "ELIGIBLE" and out["eligible"] and out["chain_verified"]
    assert all(c["passed"] for c in out["checks"])
    assert out["participation_to_record"]["nullifier"] == out["nullifier_hash"]


def test_nullifier_is_person_c_derivation_and_unlinkable_across_rounds():
    citizen, cred = uuid.uuid4(), credential()
    skill = ZKSoulboundResidencyVoterSkill(ledger_for(cred), PEPPER)
    first = run(skill, cred, participant=citizen, round_id=ROUND)
    other_round = run(skill, cred, participant=citizen, round_id=ROUND_2)
    expected = "0x" + participation_nullifier(voter_secret(PEPPER, citizen), ROUND, PROPOSAL).hex()
    assert first["nullifier_hash"] == expected
    assert first["nullifier_hash"] != other_round["nullifier_hash"]   # different rounds -> unrelated values


# ---------------------------------------------------------------- off-chain refusals
def test_no_credential():
    out = run(ZKSoulboundResidencyVoterSkill(FakeLedger(), PEPPER), None)
    assert out["eligibility_status"] == "INELIGIBLE"


def test_revoked_credential():
    cred = credential(status="REVOKED")
    out = run(ZKSoulboundResidencyVoterSkill(ledger_for(cred), PEPPER), cred)
    assert out["eligibility_status"] == "REVOKED"


def test_expired_credential():
    cred = credential(days_left=-1)
    out = run(ZKSoulboundResidencyVoterSkill(ledger_for(cred), PEPPER), cred)
    assert out["eligibility_status"] == "INELIGIBLE"
    assert "expired" in out["reasons"][0]


def test_resident_of_another_municipality_cannot_vote_here():
    cred = credential(municipality=MONASTIR)
    out = run(ZKSoulboundResidencyVoterSkill(ledger_for(cred, municipality=MONASTIR), PEPPER), cred)
    assert out["eligibility_status"] == "INELIGIBLE"
    assert "another municipality" in out["reasons"][0]


def test_second_support_for_same_proposal_same_round_is_refused():
    citizen, cred = uuid.uuid4(), credential()
    skill = ZKSoulboundResidencyVoterSkill(ledger_for(cred), PEPPER)
    first = run(skill, cred, participant=citizen)
    again = run(skill, cred, participant=citizen, used={first["nullifier_hash"]})
    assert again["eligibility_status"] == "INELIGIBLE"


# ---------------------------------------------------------------- on-chain answers
def test_credential_revoked_on_chain_wins():
    cred = credential()
    out = run(ZKSoulboundResidencyVoterSkill(ledger_for(cred, status="REVOKED"), PEPPER), cred)
    assert out["eligibility_status"] == "REVOKED" and out["chain_verified"]


def test_credential_never_issued_on_chain():
    cred = credential()
    out = run(ZKSoulboundResidencyVoterSkill(FakeLedger(), PEPPER), cred)
    assert out["eligibility_status"] == "INELIGIBLE"


def test_participation_already_recorded_on_chain():
    citizen, cred = uuid.uuid4(), credential()
    nullifier = "0x" + participation_nullifier(voter_secret(PEPPER, citizen), ROUND, PROPOSAL).hex()
    skill = ZKSoulboundResidencyVoterSkill(ledger_for(cred, used={(str(ROUND), nullifier)}), PEPPER)
    assert run(skill, cred, participant=citizen)["eligibility_status"] == "INELIGIBLE"


def test_blockchain_down_fails_closed():
    cred = credential()
    out = run(ZKSoulboundResidencyVoterSkill(ledger_for(cred, down=True), PEPPER), cred)
    assert out["eligibility_status"] == "PENDING" and not out["eligible"]


def test_without_ledger_result_is_pending_unless_explicitly_allowed():
    cred = credential()
    assert run(ZKSoulboundResidencyVoterSkill(None, PEPPER), cred)["eligibility_status"] == "PENDING"
    relaxed = run(ZKSoulboundResidencyVoterSkill(None, PEPPER, require_chain=False), cred)
    assert relaxed["eligibility_status"] == "ELIGIBLE" and relaxed["chain_verified"] is False


def test_missing_pepper_is_refused():
    cred = credential()
    out = run(ZKSoulboundResidencyVoterSkill(ledger_for(cred), pepper=""), cred)
    assert out["eligibility_status"] == "INELIGIBLE" and "pepper" in out["reasons"][-1]


# ---------------------------------------------------------------- privacy and integration
def test_output_contains_no_personal_data_or_secret():
    citizen, cred = uuid.uuid4(), credential()
    out = run(ZKSoulboundResidencyVoterSkill(ledger_for(cred), PEPPER), cred, participant=citizen)
    text = json.dumps(out, default=str)
    assert str(citizen) not in text and PEPPER not in text
    assert voter_secret(PEPPER, citizen).hex() not in text


def test_feeds_the_quadratic_funding_skill():
    good, outsider = credential(), credential(municipality=MONASTIR)
    ledger = FakeLedger({good["credential_commitment_hash"]: ("ACTIVE", SBEITLA),
                         outsider["credential_commitment_hash"]: ("ACTIVE", MONASTIR)})
    citizen_a, citizen_b = uuid.uuid4(), uuid.uuid4()
    eligible, _ = ZKSoulboundResidencyVoterSkill(ledger, PEPPER).eligible_participants([
        {"participant_id": citizen_a, "round_id": ROUND, "proposal_id": PROPOSAL,
         "round_municipality_id": SBEITLA, "credential": good, "now": NOW},
        {"participant_id": citizen_b, "round_id": ROUND, "proposal_id": PROPOSAL,
         "round_municipality_id": SBEITLA, "credential": outsider, "now": NOW},
    ])
    assert eligible == {str(citizen_a)}
    contributions = [{"participant_id": str(c), "proposal_id": str(PROPOSAL), "amount_tnd": "100.000"}
                     for c in (citizen_a, citizen_b)]
    qf = QuadraticFundingMathSkill().execute(contributions, 1000, eligible_participants=eligible)
    assert qf["allocations"][0]["eligible_contributor_count"] == 1
    assert qf["rejected"][0]["reason"] == "participant has no valid residency proof"
