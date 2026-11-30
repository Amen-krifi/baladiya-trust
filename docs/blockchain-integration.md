# Blockchain integration guide (Person C → A, B, D)

What each teammate calls, which identifiers and statuses we share, and what each side must **not** do.
Full API reference: `blockchain/README.md`. Diagrams: `docs/blockchain-architecture.md`.

## 1. Shared conventions (everyone)

| Item | Convention |
|---|---|
| Identifiers | Person A's Django UUIDs. On-chain they are `bytes32` (16 UUID bytes, left-padded). Never invent other IDs. |
| Amounts | `Decimal` TND with 3 decimals in Django; millimes (`TND × 1000`) on-chain. The service converts. |
| Settlement identity | `SettlementRecord.idempotency_key` → on-chain `settlementId = keccak256(key)`. One key = one payment, ever. |
| Statuses | `SettlementStatus`, `ChainConfirmationStatus`, `TranchePaymentStatus` from Person A's models; mapping in `docs/blockchain-architecture.md` §4. |
| Network | Local Anvil, chain id **31337**; contract address in `contracts/deployments/31337.json`; ABI in `contracts/abi/BaladiyaTrustLedger.json`. |
| Shared secret | `BALADIYA_VOTER_PEPPER` (≥ 16 chars): **same value** in the backend and in Person B's skill. Shared privately, never committed. |

## 2. Person A: backend and database

`apps/chain` has **no models**: it works on yours and books every chain result through your services.

| When (your flow) | Call | Effect |
|---|---|---|
| A human approves a tranche | `apps.chain.services.create_settlement_request(tranche, approval, actor)` | gates (human approver, not the contractor, tranche `APPROVED`, accepted in-radius evidence) then **your** `request_settlement` |
| Process pending settlements | `execute_settlement(settlement)` or `python manage.py chain_settle --pending` | on-chain release; receipt booked by **your** `record_verified_chain_receipt` |
| Periodic job | `python manage.py chain_reconcile` | re-checks `PENDING` / `CHAIN_UNAVAILABLE` |
| Residency verified by an admin | `issue_residency_credential(user, municipality, issuer, verifier_reference)` / `revoke_residency_credential(...)` | creates / revokes `ResidencyCredentialRef` + on-chain credential |
| Contribution submitted | `record_contribution_participation(contribution)` | sets `nullifier_hash` and `eligibility_status` |

Do **not** mark a settlement `SETTLEMENT_CONFIRMED` or a tranche `SETTLED` yourself: only a verified receipt may do that.
Service account used for these calls: `AGENT_SERVICE` user `chain-service` (`CHAIN_SERVICE_USERNAME`).

## 3. Person B: agent, MCP, skills

| Need | Call | Notes |
|---|---|---|
| Eligibility for `ZKSoulboundResidencyVoterSkill` | `verify_residency(user, municipality)` → `{"eligible", "reason", "credential_id", "commitment"}` | checks the database **and** the on-chain status (revoked / expired) |
| Nullifier formula (if the skill computes it) | `blockchain.commitments.participation_nullifier(voter_secret(BALADIYA_VOTER_PEPPER, user.id), round.id, proposal.id)` | identical to what the backend stores (tested) |
| Prepare a settlement | `create_settlement_request(tranche, approval)` with a **human** `ApprovalRecord` | an `AGENT_SERVICE` approval is refused: "cannot authorize payments" |
| Read-only checks | `get_ledger().get_settlement_status(...)`, `nullifier_used(...)`, `is_credential_valid(...)` | no key needed |

The agent may **request**, never **approve**. Contract refusals come back as `ContractRevertError` with a readable
`error_name` (e.g. `NullifierAlreadyUsed`): report it, do not retry blindly.

## 4. Person D: gRPC and dashboard

Read-only, no private key, no write function.

| Display | Source |
|---|---|
| Network, chain id, contract address, latest block | `get_ledger().network_info()` or `python manage.py chain_status` |
| Settlement history of a project (tx hash, block, amount, backend status) | `apps.chain.services.project_settlement_history(project)` |
| "Verify this receipt" button | `services.verify_settlement_record(settlement)` → `consistent`, `commitment_matches_evidence`, `transaction` |
| Any transaction hash | `get_ledger().verify_transaction(tx_hash, "TrancheReleased")` |
| Stored receipts | Person A's `OnChainReceipt` (already verified, fields: `transaction_hash`, `block_number`, `event_name`, `confirmation_status`...) |

Show `PENDING`, `REVERTED`, `FAILED`, `CHAIN_UNAVAILABLE` as they are: never display a payment as done unless the receipt
is `CONFIRMED`.

## 5. Environment variables (see `.env.example`)

`WEB3_RPC_URL`, `WEB3_CHAIN_ID`, `TREASURY_CONTRACT_ADDRESS` (optional, else the deployment file),
`TREASURY_PRIVATE_KEY` / `AGENT_PRIVATE_KEY` / `ISSUER_PRIVATE_KEY` / `RELAYER_PRIVATE_KEY` (Anvil test keys only) or
`LEDGER_USE_UNLOCKED_ACCOUNTS=True` (Anvil only), `BALADIYA_VOTER_PEPPER`, `TX_TIMEOUT_SECONDS`, `TX_CONFIRMATIONS`.
