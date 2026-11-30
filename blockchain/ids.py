"""Shared identifier and amount conventions between Django (Person A) and the contract.

* Django UUID -> bytes32: the 16 UUID bytes, left-padded with zeros (uint256(uuid.int)).
* Amounts: TND Decimal with at most 3 decimals -> integer millimes (1 TND = 1000 millimes).
* settlementId = keccak256(utf8(SettlementRecord.idempotency_key)).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from eth_utils import keccak

from blockchain.errors import ConfigurationError

MILLIMES_PER_TND = 1000
ZERO32 = b"\x00" * 32


def uuid_to_bytes32(value: uuid.UUID | str) -> bytes:
    u = value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    return u.int.to_bytes(32, "big")


def bytes32_to_uuid(value: bytes | str) -> uuid.UUID:
    raw = hex_to_bytes32(value) if isinstance(value, str) else bytes(value)
    if raw[:16] != b"\x00" * 16:
        raise ConfigurationError(f"Not a UUID-encoded bytes32: 0x{raw.hex()}")
    return uuid.UUID(bytes=raw[16:])


def hex_to_bytes32(value: str | bytes) -> bytes:
    if isinstance(value, bytes):
        raw = value
    else:
        text = value[2:] if value.startswith("0x") else value
        raw = bytes.fromhex(text)
    if len(raw) != 32:
        raise ConfigurationError(f"Expected 32 bytes, got {len(raw)}")
    return raw


def to_hex32(value: bytes) -> str:
    return "0x" + bytes(value).hex()


def tnd_to_millimes(amount: Decimal | str | int) -> int:
    try:
        d = Decimal(str(amount))
    except InvalidOperation as exc:
        raise ConfigurationError(f"Invalid TND amount: {amount!r}") from exc
    millimes = d * MILLIMES_PER_TND
    if millimes != millimes.to_integral_value():
        raise ConfigurationError(f"TND amounts have at most 3 decimals (millimes), got {amount}")
    if millimes <= 0:
        raise ConfigurationError(f"Amount must be positive, got {amount}")
    return int(millimes)


def millimes_to_tnd(millimes: int) -> Decimal:
    return (Decimal(millimes) / MILLIMES_PER_TND).quantize(Decimal("0.001"))


def settlement_id_from_key(idempotency_key: str) -> bytes:
    if not idempotency_key:
        raise ConfigurationError("idempotency_key is required")
    return keccak(text=idempotency_key)


def to_unix(value: datetime | int) -> int:
    if isinstance(value, int):
        return value
    if value.tzinfo is None:
        raise ConfigurationError("Datetimes must be timezone-aware (Django USE_TZ=True)")
    return int(value.astimezone(timezone.utc).timestamp())
