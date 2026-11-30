"""Fixtures for the blockchain service tests: a real Anvil node and a fresh contract per test."""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from web3 import Web3

from blockchain.config import LedgerConfig
from blockchain.deploy import deploy
from blockchain.ledger import LedgerService


def _anvil_binary() -> str | None:
    for c in (os.environ.get("ANVIL_BIN"), shutil.which("anvil"),
              str(Path.home() / ".foundry" / "bin" / ("anvil.exe" if os.name == "nt" else "anvil"))):
        if c and Path(c).exists():
            return c
    return None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def anvil_url():
    binary = _anvil_binary()
    if binary is None:
        pytest.skip("Foundry anvil not installed")
    port = _free_port()
    proc = subprocess.Popen([binary, "--port", str(port), "--silent"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    w3 = Web3(Web3.HTTPProvider(url))
    for _ in range(100):
        if w3.is_connected():
            break
        time.sleep(0.1)
    else:
        proc.kill()
        pytest.fail("anvil did not start")
    yield url
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture
def w3(anvil_url):
    return Web3(Web3.HTTPProvider(anvil_url))


@pytest.fixture
def deployment(w3, tmp_path):
    admin, treasury, agent, relayer = w3.eth.accounts[:4]
    return deploy(w3, admin, treasury, agent, relayer, deployments_dir=tmp_path)


@pytest.fixture
def config(anvil_url, deployment, tmp_path) -> LedgerConfig:
    return LedgerConfig(rpc_url=anvil_url, contract_address=deployment["address"], deployments_dir=tmp_path,
                        use_unlocked_accounts=True, tx_timeout_seconds=5, retry_backoff_seconds=0.01)


@pytest.fixture
def ledger(config) -> LedgerService:
    return LedgerService.from_config(config)


@pytest.fixture
def ids():
    """A consistent set of Django-like UUIDs for one scenario."""
    return {name: uuid.uuid4() for name in ("municipality", "round", "project", "milestone1", "milestone2",
                                            "tranche1", "tranche2", "proposal")}


@pytest.fixture
def funded_project(ledger, ids):
    """Round (100,000 TND) -> project (25,000 TND) -> tranche1 (10,000 TND) registered."""
    now = datetime.now(timezone.utc)
    ledger.create_funding_round(ids["round"], ids["municipality"], Decimal("100000"), now - timedelta(hours=1),
                                now + timedelta(days=30))
    ledger.register_project(ids["project"], ids["round"], Decimal("25000"))
    ledger.register_tranche(ids["tranche1"], ids["project"], ids["milestone1"], Decimal("10000"))
    return ids
