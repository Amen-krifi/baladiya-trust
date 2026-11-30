"""Starter-template entry point `contracts/web3_zk_client.py`, adapted to Track 4 (Baladiya-Trust).

The template version computed a salted SHA-256 and returned a *fabricated* transaction hash (no transaction was
ever sent, with an "offline simulated" fallback). This file keeps the template's name so the mapping is easy to
follow, but delegates to the real Web3.py service in `blockchain/`, which:

  * sends real transactions to BaladiyaTrustLedger.sol (contracts/src/),
  * reports CONFIRMED only after checking receipt status 1 AND the expected contract event,
  * never fakes a result when the chain is unavailable (it raises ChainUnavailableError instead).

Template name                      ->  Baladiya-Trust equivalent
TuniSovereignLedger.sol            ->  contracts/src/BaladiyaTrustLedger.sol
anchorZKSettlement(...)            ->  releaseTranche(trancheId, settlementId, settlementCommitment)
SettlementAnchored event           ->  TrancheReleased event
build_zk_salted_commitment(...)    ->  blockchain.commitments.settlement_commitment(...) (a commitment, NOT a ZK proof)
anchor_commitment_on_anvil(...)    ->  anchor_settlement_commitment(...) below

Run `python contracts/web3_zk_client.py` to print the live network information of the configured deployment.
"""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from blockchain import LedgerService, TxResult  # noqa: E402
from blockchain.commitments import new_salt, settlement_commitment  # noqa: E402
from blockchain.ids import settlement_id_from_key, to_hex32  # noqa: E402


def get_ledger() -> LedgerService:
    """Connect using environment variables (WEB3_RPC_URL, WEB3_CHAIN_ID, TREASURY_CONTRACT_ADDRESS, keys...)."""
    return LedgerService.from_env()


def anchor_settlement_commitment(tranche_id: uuid.UUID | str, idempotency_key: str, evidence_sha256: list[str],
                                 ledger: LedgerService | None = None) -> tuple[TxResult, str]:
    """Commit to the verified evidence set and release an APPROVED tranche on-chain.

    Returns (verified TxResult, salt_hex). The salt is private: store it in the backend (never on-chain) so an
    auditor can later recompute the commitment from the evidence and check it against the TrancheReleased event.
    """
    ledger = ledger or get_ledger()
    salt = new_salt()
    commitment = settlement_commitment(tranche_id, settlement_id_from_key(idempotency_key), evidence_sha256, salt)
    result = ledger.release_tranche(tranche_id, idempotency_key, commitment)
    return result, to_hex32(salt)


if __name__ == "__main__":
    print(json.dumps(get_ledger().network_info(), indent=2))
