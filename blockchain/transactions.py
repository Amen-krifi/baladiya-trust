"""Transaction lifecycle: simulate -> estimate gas -> sign -> send -> wait -> check status -> decode event.

A result is CONFIRMED only when the receipt status is 1, the receipt comes from OUR contract, the required
number of confirmations is reached, and the expected event was emitted. A transaction hash alone proves nothing.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from hexbytes import HexBytes
from web3.exceptions import ContractCustomError, ContractLogicError, TimeExhausted, TransactionNotFound
from web3.logs import DISCARD

from blockchain.config import Role
from blockchain.connection import LedgerConnection
from blockchain.errors import (
    ContractRevertError,
    EventMissingError,
    TransactionNotFoundError,
    TransactionPendingError,
    TransactionRevertedError,
)


class ConfirmationStatus(str, Enum):
    """Same values as Person A's integrations.ChainConfirmationStatus."""

    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    FAILED = "FAILED"
    REVERTED = "REVERTED"
    CHAIN_UNAVAILABLE = "CHAIN_UNAVAILABLE"


def _jsonable(value: Any) -> Any:
    if isinstance(value, (bytes, bytearray, HexBytes)):
        return "0x" + bytes(value).hex()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


@dataclass
class TxResult:
    tx_hash: str
    confirmation_status: ConfirmationStatus
    chain_id: int
    network: str
    contract_address: str
    block_number: int | None = None
    block_hash: str | None = None
    transaction_status: int | None = None
    gas_used: int | None = None
    sender: str | None = None
    event_name: str = ""
    event_args: dict[str, Any] = field(default_factory=dict)
    idempotent_replay: bool = False  # True when an identical request had already been settled

    @property
    def confirmed(self) -> bool:
        return self.confirmation_status is ConfirmationStatus.CONFIRMED

    def to_receipt_fields(self) -> dict[str, Any]:
        """Keyword arguments for Person A's integrations.OnChainReceipt (except the `settlement` FK)."""
        return {
            "network": self.network,
            "chain_id": self.chain_id,
            "contract_address": self.contract_address,
            "transaction_hash": self.tx_hash,
            "block_number": self.block_number,
            "transaction_status": self.transaction_status,
            "event_name": self.event_name,
            "event_payload_summary": self.event_args,
            "confirmation_status": self.confirmation_status.value,
        }

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["confirmation_status"] = self.confirmation_status.value
        return data


class TransactionService:
    def __init__(self, conn: LedgerConnection):
        self.conn = conn

    @property
    def contract(self):
        return self.conn.contract

    # ------------------------------------------------------------------ write path
    def send(self, role: Role, function: str, args: list, expected_event: str) -> TxResult:
        sender, key = self.conn.sender_for(role)
        fn = getattr(self.contract.functions, function)(*args)

        # 1. Simulate: if the contract would revert, raise the decoded reason and send nothing.
        self._simulate(fn, sender)
        # 2. Gas estimate (+ safety margin).
        gas = int(self.conn.retry(lambda: fn.estimate_gas({"from": sender}), "estimate_gas") * self.conn.config.gas_multiplier)
        # 3-4. Sign and send.
        tx_hash = self._sign_and_send(fn, sender, key, gas)
        # 5-9. Wait, check status, confirmations and event.
        return self._await_and_verify(tx_hash, expected_event, sender)

    def _simulate(self, fn, sender: str) -> None:
        try:
            self.conn.retry(lambda: fn.call({"from": sender}), "eth_call simulation")
        except (ContractCustomError, ContractLogicError) as exc:
            raise self.conn.errors.decode(getattr(exc, "data", None)) from exc

    def _sign_and_send(self, fn, sender: str, key: str | None, gas: int) -> str:
        w3 = self.conn.w3
        if key is None:  # unlocked Anvil account (development only)
            return fn.transact({"from": sender, "gas": gas}).to_0x_hex()
        tx = fn.build_transaction({
            "from": sender,
            "gas": gas,
            "chainId": self.conn.chain_id,
            "nonce": self.conn.retry(lambda: w3.eth.get_transaction_count(sender, "pending"), "nonce"),
        })
        signed = w3.eth.account.sign_transaction(tx, key)
        tx_hash = signed.hash.to_0x_hex()  # known BEFORE sending: safe to re-check after a network error
        try:
            w3.eth.send_raw_transaction(signed.raw_transaction)
        except Exception as exc:  # the node may have received it anyway: look it up before giving up
            try:
                w3.eth.get_transaction(tx_hash)
            except Exception:
                raise exc
        return tx_hash

    def _await_and_verify(self, tx_hash: str, expected_event: str, sender: str | None) -> TxResult:
        cfg = self.conn.config
        try:
            receipt = self.conn.w3.eth.wait_for_transaction_receipt(tx_hash, timeout=cfg.tx_timeout_seconds,
                                                                     poll_latency=cfg.poll_latency_seconds)
        except TimeExhausted as exc:
            raise TransactionPendingError(tx_hash) from exc
        self._wait_confirmations(receipt["blockNumber"])
        return self._result_from_receipt(receipt, expected_event, sender, strict=True)

    def _wait_confirmations(self, block_number: int) -> None:
        cfg = self.conn.config
        deadline = time.monotonic() + cfg.tx_timeout_seconds
        while self.conn.w3.eth.block_number - block_number + 1 < cfg.confirmations:
            if time.monotonic() > deadline:
                return  # caller sees confirmation count in later verify_transaction calls
            time.sleep(cfg.poll_latency_seconds)

    # ------------------------------------------------------------------ verification
    def _result_from_receipt(self, receipt, expected_event: str | None, sender: str | None, strict: bool) -> TxResult:
        conn = self.conn
        tx_hash = HexBytes(receipt["transactionHash"]).to_0x_hex()
        base = dict(tx_hash=tx_hash, chain_id=conn.chain_id, network=conn.config.network_name,
                    contract_address=self.contract.address, block_number=receipt["blockNumber"],
                    block_hash=HexBytes(receipt["blockHash"]).to_0x_hex(), transaction_status=receipt["status"],
                    gas_used=receipt["gasUsed"], sender=sender or receipt.get("from"))
        if receipt["status"] != 1:
            if strict:
                raise TransactionRevertedError(tx_hash, receipt["blockNumber"])
            return TxResult(confirmation_status=ConfirmationStatus.REVERTED, **base)
        if (receipt.get("to") or "").lower() != self.contract.address.lower():
            if strict:
                raise EventMissingError(f"Transaction {tx_hash} was not sent to the ledger contract")
            return TxResult(confirmation_status=ConfirmationStatus.FAILED, **base)
        depth = conn.w3.eth.block_number - receipt["blockNumber"] + 1
        if depth < conn.config.confirmations:
            return TxResult(confirmation_status=ConfirmationStatus.PENDING, **base)
        events = self._decode_events(receipt)
        if expected_event:
            match = [e for e in events if e[0] == expected_event]
            if not match:
                if strict:
                    raise EventMissingError(f"Transaction {tx_hash} did not emit {expected_event}")
                return TxResult(confirmation_status=ConfirmationStatus.FAILED, **base)
            name, args = match[0]
        else:
            name, args = events[0] if events else ("", {})
        return TxResult(confirmation_status=ConfirmationStatus.CONFIRMED, event_name=name, event_args=args, **base)

    def _decode_events(self, receipt) -> list[tuple[str, dict]]:
        decoded = []
        for entry in self.contract.abi:
            if entry.get("type") != "event":
                continue
            for log in getattr(self.contract.events, entry["name"])().process_receipt(receipt, errors=DISCARD):
                if log["address"].lower() == self.contract.address.lower():
                    decoded.append((log["event"], _jsonable(dict(log["args"]))))
        return decoded

    def verify_transaction(self, tx_hash: str, expected_event: str | None = None) -> TxResult:
        """Independent re-verification of any transaction hash (dashboard verifier, reconciliation jobs)."""
        w3 = self.conn.w3
        try:
            receipt = self.conn.retry(lambda: w3.eth.get_transaction_receipt(tx_hash), "get_transaction_receipt")
        except TransactionNotFound:
            try:
                self.conn.retry(lambda: w3.eth.get_transaction(tx_hash), "get_transaction")
            except TransactionNotFound as exc:
                raise TransactionNotFoundError(f"Unknown transaction {tx_hash} on chain {self.conn.chain_id}") from exc
            return TxResult(tx_hash=tx_hash, confirmation_status=ConfirmationStatus.PENDING, chain_id=self.conn.chain_id,
                            network=self.conn.config.network_name, contract_address=self.contract.address)
        return self._result_from_receipt(receipt, expected_event, None, strict=False)

    get_transaction_status = verify_transaction


__all__ = ["ConfirmationStatus", "TransactionService", "TxResult", "ContractRevertError"]
