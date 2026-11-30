"""Exception types of the blockchain service, and decoding of the contract's custom errors."""
from __future__ import annotations

from typing import Any

from eth_abi import decode
from eth_utils import function_signature_to_4byte_selector


class LedgerError(Exception):
    """Base class for every error raised by the blockchain layer."""


class ConfigurationError(LedgerError):
    """Invalid configuration or input (wrong amount format, missing key...)."""


class ChainUnavailableError(LedgerError):
    """The RPC node cannot be reached (after retries)."""


class WrongChainError(LedgerError):
    def __init__(self, expected: int, actual: int):
        super().__init__(f"Connected to chain id {actual}, expected {expected}")
        self.expected, self.actual = expected, actual


class ContractNotFoundError(LedgerError):
    """No contract code at the configured address (wrong address, or the chain was reset)."""


class AbiError(LedgerError):
    """The ABI file is missing, malformed, or does not match BaladiyaTrustLedger."""


class MissingRoleError(LedgerError):
    """The signing account does not hold the on-chain role required for this operation."""


class ContractRevertError(LedgerError):
    """The contract refused the call. `error_name` / `args` are the decoded custom error."""

    def __init__(self, error_name: str, args: dict[str, Any], raw: str = ""):
        details = ", ".join(f"{k}={v}" for k, v in args.items())
        super().__init__(f"{error_name}({details})")
        self.error_name, self.args_dict, self.raw = error_name, args, raw


class TransactionPendingError(LedgerError):
    """Sent, but no receipt before the timeout. Check later with get_transaction_status(tx_hash)."""

    def __init__(self, tx_hash: str):
        super().__init__(f"Transaction {tx_hash} still pending")
        self.tx_hash = tx_hash


class TransactionRevertedError(LedgerError):
    """Mined with receipt status 0."""

    def __init__(self, tx_hash: str, block_number: int | None):
        super().__init__(f"Transaction {tx_hash} reverted in block {block_number}")
        self.tx_hash, self.block_number = tx_hash, block_number


class TransactionNotFoundError(LedgerError):
    """Unknown transaction hash on this chain."""


class EventMissingError(LedgerError):
    """Receipt status is 1 but the expected event was not emitted by our contract (invalid receipt)."""


class DuplicateSettlementError(LedgerError):
    """The tranche was already released by a different settlement request."""


# ---------------------------------------------------------------------------------- custom error decoding
def _type_str(inp: dict) -> str:
    if inp["type"].startswith("tuple"):
        return "(" + ",".join(_type_str(c) for c in inp["components"]) + ")" + inp["type"][5:]
    return inp["type"]


class ErrorDecoder:
    """Maps the 4-byte selectors of the ABI's `error` entries to readable names and arguments."""

    def __init__(self, abi: list[dict]):
        self._errors: dict[bytes, dict] = {}
        for entry in abi:
            if entry.get("type") == "error":
                types = [_type_str(i) for i in entry.get("inputs", [])]
                selector = function_signature_to_4byte_selector(f"{entry['name']}({','.join(types)})")
                self._errors[selector] = {"name": entry["name"], "types": types,
                                          "names": [i["name"] or f"arg{n}" for n, i in enumerate(entry["inputs"])]}

    @staticmethod
    def _to_bytes(data: str | bytes | None) -> bytes:
        if data is None:
            return b""
        if isinstance(data, (bytes, bytearray)):
            return bytes(data)
        text = data[2:] if data.startswith("0x") else data
        return bytes.fromhex(text)

    def decode(self, data: str | bytes | None) -> ContractRevertError:
        raw = self._to_bytes(data)
        if len(raw) < 4:
            return ContractRevertError("UnknownRevert", {}, "0x" + raw.hex())
        selector, payload = bytes(raw[:4]), bytes(raw[4:])
        if selector == bytes.fromhex("08c379a0"):  # Error(string)
            return ContractRevertError("Error", {"message": decode(["string"], payload)[0]}, "0x" + raw.hex())
        if selector == bytes.fromhex("4e487b71"):  # Panic(uint256)
            return ContractRevertError("Panic", {"code": decode(["uint256"], payload)[0]}, "0x" + raw.hex())
        spec = self._errors.get(selector)
        if spec is None:
            return ContractRevertError("UnknownCustomError", {"selector": "0x" + selector.hex()}, "0x" + raw.hex())
        values = decode(spec["types"], payload)
        args = {n: ("0x" + v.hex() if isinstance(v, (bytes, bytearray)) else v) for n, v in zip(spec["names"], values)}
        return ContractRevertError(spec["name"], args, "0x" + raw.hex())
