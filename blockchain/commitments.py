"""Off-chain cryptographic values (see contracts/README.md, "Residency credentials and anti double-voting").

These are salted hash COMMITMENTS and NULLIFIERS, not zero-knowledge proofs: they hide the underlying data,
but proving a statement about hidden data would require a ZK circuit.

The encodings match Solidity's `keccak256(abi.encode(...))`, so values computed here are identical to the
ones used in the Foundry tests (verified in tests/blockchain/test_commitments.py with `cast`).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import uuid

from eth_abi import encode
from eth_utils import keccak

from blockchain.errors import ConfigurationError
from blockchain.ids import hex_to_bytes32, uuid_to_bytes32

CREDENTIAL_DOMAIN = "baladiya.credential.v1"
VOTE_DOMAIN = "baladiya.vote.v1"
SETTLEMENT_DOMAIN = "baladiya.settlement.v1"


def new_salt() -> bytes:
    """256 random bits. Store it privately in Django; never put it on-chain."""
    return os.urandom(32)


def voter_secret(pepper: str | bytes, user_id: uuid.UUID | str) -> bytes:
    """HMAC-SHA256(server pepper, user UUID). Recomputable by the backend, never stored, never on-chain."""
    key = pepper.encode() if isinstance(pepper, str) else pepper
    if len(key) < 16:
        raise ValueError("The pepper must be a long random secret (>= 16 bytes)")
    return hmac.new(key, str(uuid.UUID(str(user_id))).encode(), hashlib.sha256).digest()


def credential_commitment(secret: bytes, municipality_id: uuid.UUID | str, salt: bytes) -> bytes:
    return keccak(encode(["string", "bytes32", "bytes32", "bytes32"],
                         [CREDENTIAL_DOMAIN, secret, uuid_to_bytes32(municipality_id), salt]))


def participation_nullifier(secret: bytes, round_id: uuid.UUID | str, proposal_id: uuid.UUID | str) -> bytes:
    """Unique per (voter, round, proposal); different rounds give unrelated values (unlinkable across rounds)."""
    return keccak(encode(["string", "bytes32", "bytes32", "bytes32"],
                         [VOTE_DOMAIN, secret, uuid_to_bytes32(round_id), uuid_to_bytes32(proposal_id)]))


def evidence_root(evidence_hashes: list[str]) -> bytes:
    """Order-independent digest of the verified evidence set (Inspection.evidence_hash values).

    Each entry is normalised to a 32-byte leaf: a 64-hex-character hash is used as is, any other string
    (e.g. a shorter or differently formatted hash) is keccak-hashed, so every evidence format is accepted.
    """
    leaves = []
    for h in evidence_hashes:
        text = h.strip().lower()
        text = text[2:] if text.startswith("0x") else text
        try:
            leaves.append(hex_to_bytes32(text))
        except (ValueError, ConfigurationError):  # not a 32-byte hex hash
            leaves.append(keccak(text=text))
    return keccak(b"".join(sorted(leaves)))


def project_commitment(project_id: uuid.UUID | str, contractor_name: str, scope_summary: str) -> bytes:
    """Public-data commitment for registerProject: binds the on-chain project to its contract terms."""
    return keccak(encode(["string", "bytes32", "bytes32", "bytes32"],
                         ["baladiya.project.v1", uuid_to_bytes32(project_id), keccak(text=contractor_name.strip()),
                          keccak(text=scope_summary.strip())]))


def settlement_commitment(tranche_id: uuid.UUID | str, settlement_id: bytes, evidence_hashes: list[str],
                          salt: bytes) -> bytes:
    """Binds a tranche payment to the exact evidence set without publishing the evidence."""
    return keccak(encode(["string", "bytes32", "bytes32", "bytes32", "bytes32"],
                         [SETTLEMENT_DOMAIN, uuid_to_bytes32(tranche_id), settlement_id,
                          evidence_root(evidence_hashes), salt]))
