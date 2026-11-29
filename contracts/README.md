# Blockchain layer (Person C)

Solidity smart contract for Baladiya-Trust (Track 4), developed and tested with **Foundry**, run on **Anvil**
(local Ethereum node), built on **OpenZeppelin** `AccessControl` + `Pausable`. Later phases add the Web3.py
service and the integration with Person A's `integrations.SettlementRecord` / `OnChainReceipt` models.

## Layout

| Path | Content |
|---|---|
| `src/BaladiyaTrustLedger.sol` | The ledger contract |
| `test/BaladiyaTrustLedger.t.sol` | Foundry tests (Solidity), incl. fuzz tests |
| `script/Deploy.s.sol` | Deployment script (roles from environment variables) |
| `abi/BaladiyaTrustLedger.json` | Contract ABI for Web3.py / the backend (`forge inspect BaladiyaTrustLedger abi --json`) |
| `deployments/31337.json` | Address and roles of the local Anvil deployment (chain id 31337) |
| `lib/` | `forge-std` (tests) and `openzeppelin-contracts` v5.7.0 (git submodules) |
| `../foundry.toml` | Foundry configuration (Solidity 0.8.24, optimizer on) |

## Data model (mirrors Person A's Django models)

```
FundingRound (budget cap, start/end)     ──<  Project (allocation <= remaining round budget)
Project                                    ──<  Tranche (one per Milestone; sum <= project allocation)
Tranche: Registered -> Approved (treasury, amount <= planned) -> Released (settlement agent, exactly once)
```

* **IDs**: Django UUIDs encoded as `bytes32` (the 16 UUID bytes, left-padded with zeros):
  `FundingRound.id`, `WorkProject.id`, `Milestone.id`, `Tranche.id`, `Municipality.id`.
* **settlementId**: `keccak256(SettlementRecord.idempotency_key)`. A settlement request can be used only once.
* **Amounts**: millimes (`TND × 1000`), e.g. `25,000.000 TND = 25000000`.

## Roles (OpenZeppelin AccessControl)

| Role | Holder | Can |
|---|---|---|
| `DEFAULT_ADMIN_ROLE` | Municipal admin (multisig in production) | grant/revoke roles, pause/unpause |
| `TREASURY_ROLE` | Municipal treasury | create/close rounds, register projects & tranches, approve tranches, change project status |
| `SETTLEMENT_AGENT_ROLE` | Backend `AGENT_SERVICE` key | release an **already approved** tranche, once |
| `CREDENTIAL_ISSUER_ROLE` | Residency authority | issue/revoke soulbound credentials |

**Separation of duties:** the treasury approves but cannot release; the agent releases but cannot approve,
create budgets or change amounts. The AI agent therefore can never pay itself or authorize a payment.

## Security properties (enforced and tested)

Budget cap per round, allocation cap per project, approved amount <= planned amount, no double release,
no replay of a settlement id or commitment, suspended projects cannot be paid, closed rounds accept no projects,
emergency pause, custom errors with the offending values. No external calls and no ETH/token custody, so there is
no reentrancy surface. Only public IDs, amounts and commitments go on-chain: never names, emails, addresses,
identity documents or GPS coordinates.

## Commands (run from the repository root)

Foundry is installed with `foundryup` (https://getfoundry.sh). On Windows the binaries live in `%USERPROFILE%\.foundry\bin`.

```powershell
git submodule update --init --recursive   # first time after cloning: fetch forge-std + OpenZeppelin
forge build                               # compile -> contracts/out/
forge test -vv                            # run the tests (expected: all [PASS], 0 failed)
anvil                                     # local blockchain on http://127.0.0.1:8545 (chain id 31337)
```

Deploy to the local Anvil (second terminal). Anvil's default accounts are unlocked, so no private key is needed:

```powershell
$env:LEDGER_ADMIN    = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"   # Anvil account 0
$env:LEDGER_TREASURY = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"   # Anvil account 1
$env:LEDGER_AGENT    = "0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC"   # Anvil account 2
forge script contracts/script/Deploy.s.sol --rpc-url http://127.0.0.1:8545 --broadcast --unlocked --sender $env:LEDGER_ADMIN
```

Expected: `ONCHAIN EXECUTION COMPLETE & SUCCESSFUL.` and `contracts/deployments/31337.json` updated.

## Status

* Phase 1 (done): Foundry project, first contract, smoke tests.
* Phase 2 (done): roles (AccessControl), pause, funding rounds, projects, tranches, single release, 27 tests incl. fuzzing,
  deploy script, ABI export.
* Next: credential expiry + round-specific nullifiers (Phase 3), remaining security tests (Phase 4), Web3.py service
  (Phase 5), Django integration with Person A's models (Phase 6).
