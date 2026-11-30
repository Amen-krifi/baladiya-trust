"""Connection to the chain and the deployed BaladiyaTrustLedger, with startup checks and retries.

Checks performed by `LedgerConnection.connect()`:
  1. the RPC node answers (retried with backoff),
  2. the chain id is the expected one (prevents sending to the wrong network),
  3. the ABI file exists, parses, and contains the functions/events we rely on,
  4. there is contract code at the configured address,
  5. each signing account really holds its on-chain role (checked lazily, per operation).
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Callable, TypeVar

import requests
from eth_account import Account
from web3 import Web3
from web3.exceptions import ProviderConnectionError

from blockchain.config import ANVIL_CHAIN_ID, LedgerConfig, Role
from blockchain.errors import (
    AbiError,
    ChainUnavailableError,
    ConfigurationError,
    ContractNotFoundError,
    ErrorDecoder,
    MissingRoleError,
    WrongChainError,
)

logger = logging.getLogger(__name__)
T = TypeVar("T")

REQUIRED_ABI_ENTRIES = {
    "function": {"createFundingRound", "registerProject", "registerTranche", "approveTranche", "releaseTranche",
                 "getSettlementStatus", "issueCredential", "recordParticipation", "hasRole"},
    "event": {"TrancheReleased", "TrancheApproved", "FundingRoundCreated", "CredentialIssued", "ParticipationRecorded"},
}
TRANSIENT_ERRORS = (requests.exceptions.ConnectionError, requests.exceptions.Timeout, ProviderConnectionError,
                    ConnectionError, TimeoutError)


def load_abi(path: Path) -> list[dict]:
    if not Path(path).exists():
        raise AbiError(f"ABI file not found: {path} (run `forge inspect BaladiyaTrustLedger abi --json`)")
    try:
        abi = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AbiError(f"ABI file is not valid JSON: {path}") from exc
    if not isinstance(abi, list):
        raise AbiError("ABI must be a JSON list")
    present = {(e.get("type"), e.get("name")) for e in abi if isinstance(e, dict)}
    missing = [f"{kind} {name}" for kind, names in REQUIRED_ABI_ENTRIES.items() for name in names
               if (kind, name) not in present]
    if missing:
        raise AbiError(f"ABI does not match BaladiyaTrustLedger, missing: {', '.join(sorted(missing))}")
    return abi


class LedgerConnection:
    def __init__(self, config: LedgerConfig, provider=None):
        self.config = config
        self.w3 = Web3(provider or Web3.HTTPProvider(config.rpc_url, request_kwargs={"timeout": 10}))
        self.abi: list[dict] = []
        self.contract = None
        self.errors: ErrorDecoder | None = None
        self.deployment: dict = {}
        self.chain_id: int | None = None
        self._role_ok: set[tuple[Role, str]] = set()

    # ------------------------------------------------------------------ retries
    def retry(self, fn: Callable[[], T], what: str = "RPC call") -> T:
        """Retry transient network failures with exponential backoff. Only for idempotent operations."""
        attempts = self.config.rpc_retries + 1
        for attempt in range(1, attempts + 1):
            try:
                return fn()
            except TRANSIENT_ERRORS as exc:
                if attempt == attempts:
                    raise ChainUnavailableError(f"{what} failed after {attempts} attempts: {exc}") from exc
                delay = self.config.retry_backoff_seconds * 2 ** (attempt - 1)
                logger.warning("%s failed (%s), retry %d/%d in %.1fs", what, exc.__class__.__name__, attempt,
                               attempts - 1, delay)
                time.sleep(delay)
        raise AssertionError("unreachable")

    # ------------------------------------------------------------------ startup checks
    def connect(self) -> "LedgerConnection":
        self.chain_id = self.retry(lambda: self.w3.eth.chain_id, "eth_chainId")
        if self.chain_id != self.config.expected_chain_id:
            raise WrongChainError(self.config.expected_chain_id, self.chain_id)
        self.abi = load_abi(self.config.abi_path)
        self.errors = ErrorDecoder(self.abi)
        self.deployment = self._load_deployment()
        address = self.config.contract_address or self.deployment.get("address")
        if not address:
            raise ConfigurationError("No CONTRACT_ADDRESS and no deployment file for this chain")
        address = Web3.to_checksum_address(address)
        code = self.retry(lambda: self.w3.eth.get_code(address), "eth_getCode")
        if not code or code == b"\x00" or len(code) == 0:
            raise ContractNotFoundError(f"No contract code at {address} on chain {self.chain_id} (was the chain reset?)")
        self.contract = self.w3.eth.contract(address=address, abi=self.abi)
        return self

    def _load_deployment(self) -> dict:
        path = self.config.deployments_dir / f"{self.chain_id}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        return {}

    # ------------------------------------------------------------------ accounts and roles
    def sender_for(self, role: Role) -> tuple[str, str | None]:
        """Return (address, private_key or None). None means an unlocked Anvil account (dev only)."""
        key = self.config.private_keys.get(role)
        if key:
            address = Account.from_key(key).address
        elif self.config.use_unlocked_accounts and self.chain_id == ANVIL_CHAIN_ID:
            address = self.deployment.get(role.deployment_key)
            if not address:
                raise ConfigurationError(f"Deployment file has no address for role {role.name}")
            address = Web3.to_checksum_address(address)
        else:
            raise ConfigurationError(f"No private key configured for role {role.name} (set its *_PRIVATE_KEY variable)")
        self.require_role(role, address)
        return address, key

    def role_id(self, role: Role) -> bytes:
        if role.onchain_name is None:
            return b"\x00" * 32
        return self.retry(lambda: getattr(self.contract.functions, role.onchain_name)().call(), "role id")

    def require_role(self, role: Role, address: str) -> None:
        if (role, address) in self._role_ok:
            return
        has = self.retry(lambda: self.contract.functions.hasRole(self.role_id(role), address).call(), "hasRole")
        if not has:
            raise MissingRoleError(f"{address} does not hold {role.onchain_name or 'DEFAULT_ADMIN_ROLE'} on-chain")
        self._role_ok.add((role, address))
