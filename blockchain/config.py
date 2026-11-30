"""Configuration from environment variables. Private keys are never logged or included in repr()."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from blockchain.errors import ConfigurationError

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ABI_PATH = REPO_ROOT / "contracts" / "abi" / "BaladiyaTrustLedger.json"
DEFAULT_DEPLOYMENTS_DIR = REPO_ROOT / "contracts" / "deployments"
ANVIL_CHAIN_ID = 31337


class Role(str, Enum):
    """On-chain roles. Values must be distinct (equal values would silently become aliases)."""

    ADMIN = "ADMIN"
    TREASURY = "TREASURY"
    SETTLEMENT_AGENT = "SETTLEMENT_AGENT"
    CREDENTIAL_ISSUER = "CREDENTIAL_ISSUER"
    PARTICIPATION_RELAYER = "PARTICIPATION_RELAYER"

    @property
    def onchain_name(self) -> str | None:
        """Name of the role constant in the contract (None = DEFAULT_ADMIN_ROLE, which is 0x00)."""
        return None if self is Role.ADMIN else f"{self.value}_ROLE"

    @property
    def deployment_key(self) -> str:
        """Key holding this role's address in contracts/deployments/<chainId>.json."""
        return {
            Role.ADMIN: "admin",
            Role.TREASURY: "treasury",
            Role.SETTLEMENT_AGENT: "settlementAgent",
            Role.CREDENTIAL_ISSUER: "treasury",  # the deploy script gives the treasury CREDENTIAL_ISSUER_ROLE
            Role.PARTICIPATION_RELAYER: "participationRelayer",
        }[self]


# Environment variable holding each role's private key (AGENT_PRIVATE_KEY matches the starter template).
KEY_ENV = {
    Role.ADMIN: "ADMIN_PRIVATE_KEY",
    Role.TREASURY: "TREASURY_PRIVATE_KEY",
    Role.SETTLEMENT_AGENT: "AGENT_PRIVATE_KEY",
    Role.CREDENTIAL_ISSUER: "ISSUER_PRIVATE_KEY",
    Role.PARTICIPATION_RELAYER: "RELAYER_PRIVATE_KEY",
}


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class LedgerConfig:
    rpc_url: str = "http://127.0.0.1:8545"
    expected_chain_id: int = ANVIL_CHAIN_ID
    contract_address: str | None = None  # if None: read contracts/deployments/<chainId>.json
    abi_path: Path = DEFAULT_ABI_PATH
    deployments_dir: Path = DEFAULT_DEPLOYMENTS_DIR
    network_name: str = "anvil"
    # Local development only: sign with Anvil's unlocked accounts listed in the deployment file.
    use_unlocked_accounts: bool = False
    tx_timeout_seconds: float = 30.0
    poll_latency_seconds: float = 0.2
    confirmations: int = 1
    rpc_retries: int = 3
    retry_backoff_seconds: float = 0.5
    gas_multiplier: float = 1.2
    private_keys: dict[Role, str] = field(default_factory=dict, repr=False)

    def __post_init__(self):
        if self.use_unlocked_accounts and self.expected_chain_id != ANVIL_CHAIN_ID:
            raise ConfigurationError("Unlocked accounts are only allowed on a local Anvil chain (chain id 31337).")
        if self.confirmations < 1:
            raise ConfigurationError("confirmations must be >= 1")

    @classmethod
    def from_env(cls, **overrides) -> "LedgerConfig":
        """Reads the team's .env names (WEB3_CHAIN_ID, TREASURY_CONTRACT_ADDRESS) and the starter-template
        names (CONTRACT_ADDRESS) as a fallback. A placeholder zero address counts as "not set"."""
        env = os.environ
        keys = {role: env[var] for role, var in KEY_ENV.items()
                if env.get(var) and not env[var].startswith("replace-with")}
        address = env.get("TREASURY_CONTRACT_ADDRESS") or env.get("CONTRACT_ADDRESS") or None
        if address and int(address, 16) == 0:
            address = None
        values = dict(
            rpc_url=env.get("WEB3_RPC_URL", "http://127.0.0.1:8545"),
            expected_chain_id=int(env.get("WEB3_CHAIN_ID") or env.get("EXPECTED_CHAIN_ID") or ANVIL_CHAIN_ID),
            contract_address=address,
            abi_path=Path(env["LEDGER_ABI_PATH"]) if env.get("LEDGER_ABI_PATH") else DEFAULT_ABI_PATH,
            network_name=env.get("BLOCKCHAIN_NETWORK", "anvil"),
            use_unlocked_accounts=_bool(env.get("LEDGER_USE_UNLOCKED_ACCOUNTS")),
            tx_timeout_seconds=float(env.get("TX_TIMEOUT_SECONDS", 30)),
            confirmations=int(env.get("TX_CONFIRMATIONS", 1)),
            rpc_retries=int(env.get("RPC_RETRIES", 3)),
            private_keys=keys,
        )
        values.update(overrides)
        return cls(**values)

    def __repr__(self) -> str:  # never print keys
        roles = sorted(r.name for r in self.private_keys)
        return (f"LedgerConfig(rpc_url={self.rpc_url!r}, chain={self.expected_chain_id}, "
                f"contract={self.contract_address!r}, unlocked={self.use_unlocked_accounts}, keys_for={roles})")
