# Blockchain service (Person C): Web3.py ↔ BaladiyaTrustLedger.sol

Python package used by the Django backend (Person A), the agent/MCP tools (Person B) and the dashboard (Person D)
to talk to the smart contract in `contracts/src/`. It hides `bytes32`, millimes, signing and receipt checks behind
functions that take **Django UUIDs** and **TND `Decimal`s**.

```python
from blockchain import LedgerService, LedgerError

ledger = LedgerService.from_env()          # connects + checks chain id, ABI, contract code
result = ledger.release_tranche(tranche.id, settlement.idempotency_key, commitment)
OnChainReceipt.objects.create(settlement=settlement, **result.to_receipt_fields())
```

## 1. Configuration (environment variables, see `.env.example`)

| Variable | Default | Meaning |
|---|---|---|
| `WEB3_RPC_URL` | `http://127.0.0.1:8545` | Node URL (Anvil locally) |
| `WEB3_CHAIN_ID` | `31337` | Expected chain id: connecting to another chain fails (`WrongChainError`) |
| `TREASURY_CONTRACT_ADDRESS` (or `CONTRACT_ADDRESS`) | from `contracts/deployments/<chainId>.json` | Ledger address |
| `TREASURY_PRIVATE_KEY`, `AGENT_PRIVATE_KEY`, `ISSUER_PRIVATE_KEY`, `RELAYER_PRIVATE_KEY` | none | Signing keys per role. **Anvil test keys only**, never commit real keys |
| `LEDGER_USE_UNLOCKED_ACCOUNTS` | `False` | Local Anvil only: sign with the unlocked accounts listed in the deployment file (refused on any other chain) |
| `TX_TIMEOUT_SECONDS`, `TX_CONFIRMATIONS`, `RPC_RETRIES` | 30, 1, 3 | Receipt wait, confirmation depth, retries on network errors |

Placeholder values (`replace-with-…`, zero address) are treated as "not set". Keys never appear in logs or `repr()`.

## 2. API

IDs are UUIDs (or UUID strings) of Person A's models. Amounts are `Decimal` TND with at most 3 decimals.
Each write is signed by the role the contract requires; a key without that role is refused **before** sending
(`MissingRoleError`).

| Function | Signer role | Returns | Typical caller |
|---|---|---|---|
| `create_funding_round(round_id, municipality_id, budget_cap_tnd, starts_at, ends_at)` | treasury | `TxResult` (`FundingRoundCreated`) | A: when a `FundingRound` is approved |
| `close_funding_round(round_id)` | treasury | `TxResult` | A |
| `register_project(project_id, round_id, allocation_tnd, project_commitment=0x0)` | treasury | `TxResult` (`ProjectRegistered`) | A: when a `WorkProject` is approved |
| `set_project_status(project_id, ProjectStatus.SUSPENDED/ACTIVE/COMPLETED)` | treasury | `TxResult` | A, after an audit |
| `register_tranche(tranche_id, project_id, milestone_id, amount_tnd)` | treasury | `TxResult` (`TrancheRegistered`) | A |
| `approve_tranche(tranche_id, approved_amount_tnd)` | treasury | `TxResult` (`TrancheApproved`) | A: after a human `ApprovalRecord` |
| `release_tranche(tranche_id, idempotency_key, settlement_commitment)` | settlement agent | `TxResult` (`TrancheReleased`) | A/B: processing a `SettlementRecord` |
| `issue_credential(commitment, municipality_id, expires_at)` / `revoke_credential(commitment)` | credential issuer | `TxResult` | A: residency verification |
| `record_participation(round_id, credential_commitment, nullifier, proposal_id)` | relayer | `TxResult` (`ParticipationRecorded`) | A: when a `Contribution` is accepted |
| `is_credential_valid(commitment, municipality_id)` → `bool`, `credential_status(commitment)` → `"ACTIVE"/"EXPIRED"/"REVOKED"/"NONE"` | read | | **B: `ZKSoulboundResidencyVoterSkill`** |
| `nullifier_used(round_id, nullifier)` → `bool` | read | | B, A |
| `get_funding_round`, `get_project`, `get_project_allocation`, `get_tranche`, `get_settlement_status`, `verify_settlement(commitment)` | read | `dict` | A, D |
| `get_project_settlement_history(project_id)` | read (event logs) | `list[dict]` | D: dashboard, auditors |
| `verify_transaction(tx_hash, expected_event=None)`, `get_transaction_status(tx_hash)` | read | `TxResult` / `ConfirmationStatus` | D: receipt verifier; A: reconciliation |
| `network_info()` | read | `dict` (network, chain id, contract address, latest block; no keys) | D |

Commitments and nullifiers are computed off-chain with `blockchain.commitments`
(`voter_secret`, `credential_commitment`, `participation_nullifier`, `settlement_commitment`, `new_salt`).
They are byte-identical to the Solidity encoding (tested with `cast`). They are **commitments, not ZK proofs**.

## 3. Results: `TxResult`

| Field | Meaning |
|---|---|
| `confirmation_status` | `CONFIRMED` only if receipt status = 1, sent to the ledger contract, enough confirmations, **and** the expected event was decoded |
| `tx_hash`, `block_number`, `block_hash`, `transaction_status`, `gas_used`, `sender` | from the receipt |
| `event_name`, `event_args` | decoded event (bytes32 as `0x…` hex, amounts in millimes) |
| `idempotent_replay` | `True` if this request had already been settled and the original result is returned |

`result.to_receipt_fields()` returns exactly the fields of Person A's `integrations.OnChainReceipt`
(`network, chain_id, contract_address, transaction_hash, block_number, transaction_status, event_name,
event_payload_summary, confirmation_status`), so it can be passed with `**` (tested against the real model).

Status mapping for Person A's models:

| Service outcome | `OnChainReceipt.confirmation_status` | `SettlementRecord.status` | `Tranche.payment_status` |
|---|---|---|---|
| `TxResult` CONFIRMED | `CONFIRMED` | `SETTLEMENT_CONFIRMED` | `SETTLED` |
| `TransactionPendingError` | `PENDING` | `SETTLEMENT_PENDING` | `SETTLEMENT_PENDING` |
| `ContractRevertError` / `TransactionRevertedError` | `REVERTED` | `SETTLEMENT_REVERTED` | `REVERTED` |
| `ChainUnavailableError` | `CHAIN_UNAVAILABLE` | `CHAIN_UNAVAILABLE` | unchanged |
| `EventMissingError` / other `LedgerError` | `FAILED` | `SETTLEMENT_FAILED` | `FAILED` |

## 4. Errors (all subclass `LedgerError`)

| Exception | When | What to do |
|---|---|---|
| `ConfigurationError` | bad amount (> 3 decimals, ≤ 0), naive datetime, missing key | fix the input/config |
| `ChainUnavailableError` | node unreachable after retries | retry later; nothing was sent |
| `WrongChainError`, `ContractNotFoundError`, `AbiError` | wrong network, no contract at address (chain reset?), stale/invalid ABI | redeploy or fix config |
| `MissingRoleError` | signing key lacks the on-chain role | fix the key or grant the role (admin) |
| `ContractRevertError` (`.error_name`, `.args_dict`) | the contract refused, e.g. `BudgetCapExceeded`, `NullifierAlreadyUsed`, `AccessControlUnauthorizedAccount`. Detected by simulation, **nothing is sent** | show the reason; do not retry blindly |
| `TransactionPendingError` (`.tx_hash`) | sent, no receipt before timeout | store PENDING, re-check with `verify_transaction` |
| `TransactionRevertedError` | mined with status 0 | mark REVERTED |
| `EventMissingError` | status 1 but expected event absent | mark FAILED, investigate |
| `DuplicateSettlementError` | tranche already released by a *different* settlement | stop: possible double-payment attempt |

Calling `release_tranche` twice with the **same** idempotency key is safe: the second call returns the original
confirmed result (`idempotent_replay=True`) instead of paying twice.

## 5. Tests

```powershell
.venv\Scripts\python -m pytest tests/blockchain -v
```

31 tests start a real Anvil node (Foundry must be installed) and deploy a fresh contract per test:
connection checks (wrong chain, missing contract, bad/missing/stale ABI, unreachable node), recovery from temporary
network failures, full settlement with event decoding, decoded reverts (nothing sent), unauthorized calls,
key without role, signing with a private key, idempotent duplicate requests, pending → confirmed, reverted and
invalid receipts, mapping to `OnChainReceipt`, settlement history, credentials (issue, revoke, expiry,
duplicate nullifier), and commitments identical to Solidity.
