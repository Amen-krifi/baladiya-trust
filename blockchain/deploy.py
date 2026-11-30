"""Python deployment helper (local development and automated tests).

The official deployment path is the Foundry script (contracts/script/Deploy.s.sol). This helper deploys the
same compiled artifact from Python, so tests can start from a fresh Anvil without shelling out to forge script.

    python -m blockchain.deploy --rpc-url http://127.0.0.1:8545     # uses Anvil accounts 0..3 (unlocked)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path

from web3 import Web3

from blockchain.config import DEFAULT_ABI_PATH, DEFAULT_DEPLOYMENTS_DIR, REPO_ROOT

ARTIFACT = REPO_ROOT / "contracts" / "out" / "BaladiyaTrustLedger.sol" / "BaladiyaTrustLedger.json"


def forge_binary() -> str:
    candidates = [os.environ.get("FORGE_BIN"), shutil.which("forge"),
                  str(Path.home() / ".foundry" / "bin" / ("forge.exe" if os.name == "nt" else "forge"))]
    for c in candidates:
        if c and Path(c).exists():
            return c
    raise FileNotFoundError("forge not found: install Foundry (foundryup) or set FORGE_BIN")


def load_artifact(build_if_missing: bool = True) -> tuple[list, str]:
    if not ARTIFACT.exists() and build_if_missing:
        subprocess.run([forge_binary(), "build"], cwd=REPO_ROOT, check=True, capture_output=True)
    data = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    return data["abi"], data["bytecode"]["object"]


def deploy(w3: Web3, admin: str, treasury: str, agent: str, relayer: str | None = None,
           deployments_dir: Path | None = DEFAULT_DEPLOYMENTS_DIR) -> dict:
    """Deploy with unlocked accounts (Anvil). Returns the deployment record (same format as Deploy.s.sol)."""
    abi, bytecode = load_artifact()
    relayer = relayer or agent
    factory = w3.eth.contract(abi=abi, bytecode=bytecode)
    receipt = w3.eth.wait_for_transaction_receipt(factory.constructor(admin, treasury).transact({"from": admin}))
    ledger = w3.eth.contract(address=receipt["contractAddress"], abi=abi)
    for role_fn, account in (("SETTLEMENT_AGENT_ROLE", agent), ("PARTICIPATION_RELAYER_ROLE", relayer)):
        role = getattr(ledger.functions, role_fn)().call()
        w3.eth.wait_for_transaction_receipt(ledger.functions.grantRole(role, account).transact({"from": admin}))
    record = {"contract": "BaladiyaTrustLedger", "address": receipt["contractAddress"], "chainId": w3.eth.chain_id,
              "blockNumber": receipt["blockNumber"], "admin": admin, "treasury": treasury, "settlementAgent": agent,
              "participationRelayer": relayer}
    if deployments_dir is not None:
        deployments_dir.mkdir(parents=True, exist_ok=True)
        (deployments_dir / f"{record['chainId']}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description="Deploy BaladiyaTrustLedger to a local Anvil node")
    parser.add_argument("--rpc-url", default=os.environ.get("WEB3_RPC_URL", "http://127.0.0.1:8545"))
    args = parser.parse_args()
    w3 = Web3(Web3.HTTPProvider(args.rpc_url))
    admin, treasury, agent, relayer = w3.eth.accounts[:4]
    record = deploy(w3, admin, treasury, agent, relayer)
    if not DEFAULT_ABI_PATH.exists():
        DEFAULT_ABI_PATH.write_text(json.dumps(load_artifact()[0], indent=2), encoding="utf-8")
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    main()
