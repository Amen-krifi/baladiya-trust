"""Off-chain commitments must be byte-identical to Solidity's keccak256(abi.encode(...)) (checked with Foundry's cast)."""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from blockchain.commitments import (
    credential_commitment,
    evidence_root,
    participation_nullifier,
    settlement_commitment,
    voter_secret,
)
from blockchain.ids import bytes32_to_uuid, to_hex32, tnd_to_millimes, uuid_to_bytes32

PEPPER = "test-pepper-not-a-real-secret"


def _cast() -> str | None:
    for c in (shutil.which("cast"), str(Path.home() / ".foundry" / "bin" / ("cast.exe" if os.name == "nt" else "cast"))):
        if c and Path(c).exists():
            return c
    return None


def _solidity_keccak_abi_encode(signature: str, *args: str) -> str:
    cast = _cast()
    if cast is None:
        pytest.skip("Foundry cast not installed")
    encoded = subprocess.run([cast, "abi-encode", signature, *args], capture_output=True, text=True, check=True).stdout.strip()
    return subprocess.run([cast, "keccak", encoded], capture_output=True, text=True, check=True).stdout.strip()


def test_uuid_bytes32_roundtrip():
    u = uuid.uuid4()
    b = uuid_to_bytes32(u)
    assert len(b) == 32 and b[:16] == b"\x00" * 16
    assert bytes32_to_uuid(b) == u


def test_tnd_millimes():
    assert tnd_to_millimes("25000") == 25_000_000
    assert tnd_to_millimes("0.001") == 1


def test_voter_secret_is_deterministic_and_user_specific():
    a, b = uuid.uuid4(), uuid.uuid4()
    assert voter_secret(PEPPER, a) == voter_secret(PEPPER, a)
    assert voter_secret(PEPPER, a) != voter_secret(PEPPER, b)
    with pytest.raises(ValueError):
        voter_secret("short", a)


def test_credential_commitment_matches_solidity():
    secret, salt, muni = voter_secret(PEPPER, uuid.uuid4()), os.urandom(32), uuid.uuid4()
    expected = _solidity_keccak_abi_encode("f(string,bytes32,bytes32,bytes32)", "baladiya.credential.v1",
                                           to_hex32(secret), to_hex32(uuid_to_bytes32(muni)), to_hex32(salt))
    assert to_hex32(credential_commitment(secret, muni, salt)) == expected


def test_nullifier_matches_solidity_and_is_round_specific():
    secret, rnd, rnd2, proposal = voter_secret(PEPPER, uuid.uuid4()), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    expected = _solidity_keccak_abi_encode("f(string,bytes32,bytes32,bytes32)", "baladiya.vote.v1", to_hex32(secret),
                                           to_hex32(uuid_to_bytes32(rnd)), to_hex32(uuid_to_bytes32(proposal)))
    assert to_hex32(participation_nullifier(secret, rnd, proposal)) == expected
    assert participation_nullifier(secret, rnd, proposal) != participation_nullifier(secret, rnd2, proposal)


def test_settlement_commitment_binds_the_evidence_set():
    tranche, sid, salt = uuid.uuid4(), os.urandom(32), os.urandom(32)
    evidence = ["aa" * 32, "bb" * 32]
    c = settlement_commitment(tranche, sid, evidence, salt)
    assert c == settlement_commitment(tranche, sid, list(reversed(evidence)), salt)  # order-independent
    assert c != settlement_commitment(tranche, sid, ["aa" * 32, "cc" * 32], salt)  # different evidence
    assert c != settlement_commitment(tranche, sid, evidence, os.urandom(32))  # salt hides the content
    assert len(evidence_root(evidence)) == 32
