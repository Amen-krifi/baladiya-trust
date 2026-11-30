"""Domain API of the blockchain layer, expressed with Django identifiers (UUIDs) and TND amounts.

Writes return a verified `TxResult`. Reads return plain dicts (JSON-serializable) for the backend and dashboard.
Which account signs each write is fixed by the contract's roles (see contracts/README.md):

    treasury   -> create/close rounds, register projects/tranches, approve tranches, project status
    agent      -> release an APPROVED tranche (exactly once)
    issuer     -> issue/revoke residency credentials
    relayer    -> record a participation (credential + nullifier)
"""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import IntEnum

from blockchain.config import LedgerConfig, Role
from blockchain.connection import LedgerConnection
from blockchain.errors import ContractRevertError, DuplicateSettlementError
from blockchain.ids import (
    ZERO32,
    hex_to_bytes32,
    millimes_to_tnd,
    settlement_id_from_key,
    tnd_to_millimes,
    to_hex32,
    to_unix,
    uuid_to_bytes32,
)
from blockchain.transactions import ConfirmationStatus, TransactionService, TxResult


class ProjectStatus(IntEnum):
    NONE = 0
    ACTIVE = 1
    SUSPENDED = 2
    COMPLETED = 3


class TrancheStatus(IntEnum):
    NONE = 0
    REGISTERED = 1
    APPROVED = 2
    RELEASED = 3


CREDENTIAL_STATUS = {0: "NONE", 1: "ACTIVE", 2: "EXPIRED", 3: "REVOKED"}  # = governance.CredentialStatus (+ NONE)

UUIDLike = uuid.UUID | str
Bytes32Like = bytes | str


def _b32(value: Bytes32Like) -> bytes:
    return hex_to_bytes32(value)


class LedgerService:
    def __init__(self, conn: LedgerConnection):
        self.conn = conn
        self.tx = TransactionService(conn)

    @classmethod
    def from_env(cls, **overrides) -> "LedgerService":
        return cls(LedgerConnection(LedgerConfig.from_env(**overrides)).connect())

    @classmethod
    def from_config(cls, config: LedgerConfig, provider=None) -> "LedgerService":
        return cls(LedgerConnection(config, provider=provider).connect())

    @property
    def contract(self):
        return self.conn.contract

    def _call(self, fn_name: str, *args):
        fn = getattr(self.contract.functions, fn_name)(*args)
        return self.conn.retry(lambda: fn.call(), fn_name)

    # ================================================================== funding rounds
    def create_funding_round(self, round_id: UUIDLike, municipality_id: UUIDLike, budget_cap_tnd: Decimal,
                             starts_at: datetime | int, ends_at: datetime | int) -> TxResult:
        return self.tx.send(Role.TREASURY, "createFundingRound",
                            [uuid_to_bytes32(round_id), uuid_to_bytes32(municipality_id), tnd_to_millimes(budget_cap_tnd),
                             to_unix(starts_at), to_unix(ends_at)], "FundingRoundCreated")

    def close_funding_round(self, round_id: UUIDLike) -> TxResult:
        return self.tx.send(Role.TREASURY, "closeFundingRound", [uuid_to_bytes32(round_id)], "FundingRoundClosed")

    def get_funding_round(self, round_id: UUIDLike) -> dict:
        r = self._call("getFundingRound", uuid_to_bytes32(round_id))
        return {"exists": r[5], "municipality_id": to_hex32(r[0]), "budget_cap_tnd": millimes_to_tnd(r[1]),
                "allocated_tnd": millimes_to_tnd(r[2]), "starts_at": r[3], "ends_at": r[4], "closed": r[6]}

    # ================================================================== projects
    def register_project(self, project_id: UUIDLike, round_id: UUIDLike, allocation_tnd: Decimal,
                         project_commitment: Bytes32Like = ZERO32) -> TxResult:
        return self.tx.send(Role.TREASURY, "registerProject",
                            [uuid_to_bytes32(project_id), uuid_to_bytes32(round_id), tnd_to_millimes(allocation_tnd),
                             _b32(project_commitment)], "ProjectRegistered")

    def set_project_status(self, project_id: UUIDLike, status: ProjectStatus) -> TxResult:
        return self.tx.send(Role.TREASURY, "setProjectStatus", [uuid_to_bytes32(project_id), int(status)],
                            "ProjectStatusChanged")

    def get_project(self, project_id: UUIDLike) -> dict:
        p = self._call("getProject", uuid_to_bytes32(project_id))
        return {"round_id": to_hex32(p[0]), "municipality_id": to_hex32(p[1]), "allocation_tnd": millimes_to_tnd(p[2]),
                "tranche_total_tnd": millimes_to_tnd(p[3]), "released_tnd": millimes_to_tnd(p[4]),
                "commitment": to_hex32(p[5]), "status": ProjectStatus(p[6]).name}

    def get_project_allocation(self, project_id: UUIDLike) -> dict:
        allocation, planned, released, remaining = self._call("getProjectAllocation", uuid_to_bytes32(project_id))
        return {"allocation_tnd": millimes_to_tnd(allocation), "tranche_total_tnd": millimes_to_tnd(planned),
                "released_tnd": millimes_to_tnd(released), "remaining_tnd": millimes_to_tnd(remaining)}

    # ================================================================== tranches
    def register_tranche(self, tranche_id: UUIDLike, project_id: UUIDLike, milestone_id: UUIDLike,
                         amount_tnd: Decimal) -> TxResult:
        return self.tx.send(Role.TREASURY, "registerTranche",
                            [uuid_to_bytes32(tranche_id), uuid_to_bytes32(project_id), uuid_to_bytes32(milestone_id),
                             tnd_to_millimes(amount_tnd)], "TrancheRegistered")

    def approve_tranche(self, tranche_id: UUIDLike, approved_amount_tnd: Decimal) -> TxResult:
        """Treasury key only: the on-chain human approval gate."""
        return self.tx.send(Role.TREASURY, "approveTranche",
                            [uuid_to_bytes32(tranche_id), tnd_to_millimes(approved_amount_tnd)], "TrancheApproved")

    def release_tranche(self, tranche_id: UUIDLike, idempotency_key: str, settlement_commitment: Bytes32Like) -> TxResult:
        """Settlement agent key only. Safe to call twice with the same idempotency key: the second call returns
        the original confirmed result (idempotent_replay=True) instead of paying twice."""
        tranche = uuid_to_bytes32(tranche_id)
        settlement_id = settlement_id_from_key(idempotency_key)
        status = self.get_settlement_status(tranche_id)
        if status["status"] == TrancheStatus.RELEASED.name:
            if status["settlement_id"] == to_hex32(settlement_id):
                previous = self._release_event_for(tranche)
                result = self.tx.verify_transaction(previous, "TrancheReleased")
                result.idempotent_replay = True
                return result
            raise DuplicateSettlementError(
                f"Tranche {tranche_id} was already released by another settlement ({status['settlement_id']})")
        return self.tx.send(Role.SETTLEMENT_AGENT, "releaseTranche",
                            [tranche, settlement_id, _b32(settlement_commitment)], "TrancheReleased")

    def get_tranche(self, tranche_id: UUIDLike) -> dict:
        t = self._call("getTranche", uuid_to_bytes32(tranche_id))
        return {"project_id": to_hex32(t[0]), "milestone_id": to_hex32(t[1]), "amount_tnd": millimes_to_tnd(t[2]),
                "approved_amount_tnd": millimes_to_tnd(t[3]), "status": TrancheStatus(t[4]).name,
                "settlement_id": to_hex32(t[5]), "settlement_commitment": to_hex32(t[6]), "approved_at": t[7],
                "released_at": t[8], "released_by": t[9]}

    def get_settlement_status(self, tranche_id: UUIDLike) -> dict:
        status, approved, settlement_id, commitment, released_at = self._call(
            "getSettlementStatus", uuid_to_bytes32(tranche_id))
        return {"status": TrancheStatus(status).name, "approved_amount_tnd": millimes_to_tnd(approved),
                "settlement_id": to_hex32(settlement_id), "settlement_commitment": to_hex32(commitment),
                "released_at": released_at}

    def verify_settlement(self, settlement_commitment: Bytes32Like) -> dict:
        exists, tranche, project, amount, released_at = self._call("verifySettlement", _b32(settlement_commitment))
        return {"exists": exists, "tranche_id": to_hex32(tranche), "project_id": to_hex32(project),
                "amount_tnd": millimes_to_tnd(amount), "released_at": released_at}

    def _release_event_for(self, tranche: bytes) -> str:
        logs = self.conn.retry(lambda: self.contract.events.TrancheReleased().get_logs(
            from_block=self.conn.deployment.get("blockNumber", 0), argument_filters={"trancheId": tranche}),
            "get_logs TrancheReleased")
        if not logs:
            raise ContractRevertError("ReleaseEventNotFound", {"trancheId": to_hex32(tranche)})
        return logs[-1]["transactionHash"].to_0x_hex()

    def get_project_settlement_history(self, project_id: UUIDLike) -> list[dict]:
        """All on-chain tranche releases of a project, oldest first (for auditors and the dashboard)."""
        logs = self.conn.retry(lambda: self.contract.events.TrancheReleased().get_logs(
            from_block=self.conn.deployment.get("blockNumber", 0),
            argument_filters={"projectId": uuid_to_bytes32(project_id)}), "get_logs TrancheReleased")
        return [{"tx_hash": log["transactionHash"].to_0x_hex(), "block_number": log["blockNumber"],
                 "tranche_id": to_hex32(log["args"]["trancheId"]), "milestone_id": to_hex32(log["args"]["milestoneId"]),
                 "amount_tnd": millimes_to_tnd(log["args"]["amount"]),
                 "settlement_id": to_hex32(log["args"]["settlementId"]),
                 "settlement_commitment": to_hex32(log["args"]["settlementCommitment"]),
                 "released_by": log["args"]["releasedBy"]} for log in logs]

    # ================================================================== residency credentials & participation
    def issue_credential(self, commitment: Bytes32Like, municipality_id: UUIDLike, expires_at: datetime | int) -> TxResult:
        return self.tx.send(Role.CREDENTIAL_ISSUER, "issueCredential",
                            [_b32(commitment), uuid_to_bytes32(municipality_id), to_unix(expires_at)], "CredentialIssued")

    def revoke_credential(self, commitment: Bytes32Like) -> TxResult:
        return self.tx.send(Role.CREDENTIAL_ISSUER, "revokeCredential", [_b32(commitment)], "CredentialRevoked")

    def credential_status(self, commitment: Bytes32Like) -> str:
        return CREDENTIAL_STATUS[self._call("credentialStatus", _b32(commitment))]

    def is_credential_valid(self, commitment: Bytes32Like, municipality_id: UUIDLike) -> bool:
        """Verification interface for Person B's ZKSoulboundResidencyVoterSkill."""
        return bool(self._call("isCredentialValid", _b32(commitment), uuid_to_bytes32(municipality_id)))

    def record_participation(self, round_id: UUIDLike, credential_commitment: Bytes32Like, nullifier: Bytes32Like,
                             proposal_id: UUIDLike) -> TxResult:
        return self.tx.send(Role.PARTICIPATION_RELAYER, "recordParticipation",
                            [uuid_to_bytes32(round_id), _b32(credential_commitment), _b32(nullifier),
                             uuid_to_bytes32(proposal_id)], "ParticipationRecorded")

    def nullifier_used(self, round_id: UUIDLike, nullifier: Bytes32Like) -> bool:
        return bool(self._call("nullifierUsed", uuid_to_bytes32(round_id), _b32(nullifier)))

    # ================================================================== verification / status
    def verify_transaction(self, tx_hash: str, expected_event: str | None = None) -> TxResult:
        return self.tx.verify_transaction(tx_hash, expected_event)

    def get_transaction_status(self, tx_hash: str) -> ConfirmationStatus:
        return self.tx.verify_transaction(tx_hash).confirmation_status

    def network_info(self) -> dict:
        """Public deployment information for the dashboard (no keys)."""
        return {"network": self.conn.config.network_name, "chain_id": self.conn.chain_id,
                "contract_address": self.contract.address, "rpc_url": self.conn.config.rpc_url,
                "latest_block": self.conn.retry(lambda: self.conn.w3.eth.block_number, "block_number")}
