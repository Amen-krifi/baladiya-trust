# Blockchain layer (Person C)

Solidity smart contract for Baladiya-Trust (Track 4), developed and tested with **Foundry** and run on **Anvil**
(local Ethereum node). Later phases add the Web3.py integration with the Django backend (Person A's
`integrations.SettlementRecord` / `OnChainReceipt` models).

## Layout

| Path | Content |
|---|---|
| `src/BaladiyaTrustLedger.sol` | The ledger contract: project registration, tranche approval/settlement, soulbound residency credentials, vote nullifiers |
| `test/BaladiyaTrustLedger.t.sol` | Foundry tests (written in Solidity) |
| `lib/forge-std` | Foundry standard test library (git submodule) |
| `../foundry.toml` | Foundry configuration (Solidity 0.8.24, optimizer on) |

## Roles enforced by the contract

* **Treasury (owner)**: registers projects, approves tranches, issues/revokes credentials.
* **Settlement agent** (the AI agent's key, authorized by the treasury): can only settle a tranche the treasury
  approved, exactly once, within the project's approved budget.
* **Anyone else** (citizens, unknown backends): read-only. Every write reverts.

Only public identifiers, amounts (in millimes, 1 TND = 1000) and cryptographic commitments are stored on-chain:
never names, emails, addresses, identity documents or GPS coordinates.

## Commands (run from the repository root)

Foundry is installed with `foundryup` (https://getfoundry.sh). On Windows the binaries live in `%USERPROFILE%\.foundry\bin`.

```powershell
git submodule update --init --recursive   # first time after cloning: fetch forge-std
forge build                               # compile -> contracts/out/
forge test -vv                            # run the Solidity tests
anvil                                     # local blockchain on http://127.0.0.1:8545 (chain id 31337)
```

Expected test result: every test `[PASS]`, `0 failed`.

## Status

* Phase 1 (done): Foundry project, contract, smoke tests.
* Next: on-chain funding rounds and milestone registry, credential expiry and issuer role, full test suite,
  Web3.py service, Django integration with Person A's models.
