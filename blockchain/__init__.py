"""Baladiya-Trust blockchain layer (Person C): Web3.py service for BaladiyaTrustLedger.sol.

Typical use from Django (Person A) or the agent (Person B):

    from blockchain import LedgerService
    ledger = LedgerService.from_env()
    result = ledger.release_tranche(tranche.id, settlement.idempotency_key, commitment)
    OnChainReceipt.objects.create(settlement=settlement, **result.to_receipt_fields())

Every write returns a `TxResult` that is CONFIRMED only when the receipt status is 1 AND the expected
contract event was decoded. Failures raise subclasses of `LedgerError` (see `blockchain.errors`).
"""
from blockchain.config import LedgerConfig, Role
from blockchain.errors import (
    AbiError,
    ChainUnavailableError,
    ConfigurationError,
    ContractNotFoundError,
    ContractRevertError,
    DuplicateSettlementError,
    EventMissingError,
    LedgerError,
    MissingRoleError,
    TransactionNotFoundError,
    TransactionPendingError,
    TransactionRevertedError,
    WrongChainError,
)

# LedgerService, TxResult and ConfirmationStatus need web3. They are loaded LAZILY (PEP 562), only when first used,
# so code that only computes commitments/nullifiers (e.g. Person B's ZKSoulboundResidencyVoterSkill) does not
# import web3. `from blockchain import LedgerService` keeps working exactly as before.
_LAZY = {
    "LedgerService": ("blockchain.ledger", "LedgerService"),
    "ConfirmationStatus": ("blockchain.transactions", "ConfirmationStatus"),
    "TxResult": ("blockchain.transactions", "TxResult"),
}


def __getattr__(name):
    if name in _LAZY:
        import importlib

        module_name, attribute = _LAZY[name]
        value = getattr(importlib.import_module(module_name), attribute)
        globals()[name] = value  # cache: the import happens only once
        return value
    raise AttributeError(f"module 'blockchain' has no attribute {name!r}")

__all__ = [
    "AbiError",
    "ChainUnavailableError",
    "ConfigurationError",
    "ConfirmationStatus",
    "ContractNotFoundError",
    "ContractRevertError",
    "DuplicateSettlementError",
    "EventMissingError",
    "LedgerConfig",
    "LedgerError",
    "LedgerService",
    "MissingRoleError",
    "Role",
    "TransactionNotFoundError",
    "TransactionPendingError",
    "TransactionRevertedError",
    "TxResult",
    "WrongChainError",
]
