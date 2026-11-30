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
from blockchain.ledger import LedgerService
from blockchain.transactions import ConfirmationStatus, TxResult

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
