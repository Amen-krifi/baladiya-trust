# Security review: blockchain layer (Person C)

**Scope:**
* `contracts/src/BaladiyaTrustLedger.sol` (Solidity 0.8.24, OpenZeppelin v5.7.0 `AccessControl` + `Pausable`), sections 1-4;
* the Web3.py service `blockchain/` and the Django integration `apps/chain/`, section 5 (key handling, transaction
  confirmation, backend/chain consistency, privacy of the off-chain derivations, AI-agent authority).

**Out of scope:** Person A's REST/GraphQL authentication, Person B's agent prompts, Person D's dashboard. Only the
points where they call the blockchain layer are covered.

> Passing tests and a clean scanner do **not** prove the contract is secure. They show that the properties listed
> below hold for the cases and random sequences we tested, and that known bug patterns were not detected.

## 1. Methodology

| Technique | Tool | Result |
|---|---|---|
| Unit tests (positive + negative cases) | Foundry `forge test` | 54 tests, all pass |
| Property fuzzing | Foundry fuzz (256 random inputs per test) | 3 fuzz tests pass (budget cap, allocation, credential expiry) |
| Stateful invariant testing | Foundry invariants, 128 runs × 64 random calls = 8,192 calls per invariant, legitimate and malicious actors | 4 invariants hold |
| Coverage | `forge coverage --ir-minimum` | 98.7 % lines, 97.6 % branches, 100 % functions (only uncovered branch: F-05) |
| Linting | `forge lint` | clean; 3 justified suppressions (F-02, F-04) |
| Static analysis | Slither 0.10.0, 93 detectors | 0 high, 0 medium, 7 informational (F-02, F-03, F-04) |
| Gas profile | `forge snapshot` / `--gas-report` | `.gas-snapshot` committed; `releaseTranche` ≈ 207k gas, `approveTranche` ≈ 85k |
| Manual review | checklist A.20 below | see section 4 |

Reproduce from the repository root:

```powershell
forge test -vv
forge coverage --report summary --ir-minimum --no-match-contract LedgerInvariantsTest
forge snapshot --check --no-match-contract LedgerInvariantsTest
# Slither (optional, separate Python env): pip install slither-analyzer "setuptools<80"
slither contracts/src/BaladiyaTrustLedger.sol --solc-remaps "@openzeppelin/contracts/=contracts/lib/openzeppelin-contracts/contracts/" --filter-paths contracts/lib
```

## 2. Threat model

| Actor | Trust | What the contract allows | What stops abuse |
|---|---|---|---|
| Admin (`DEFAULT_ADMIN_ROLE`) | Trusted (multisig in production) | grant/revoke roles, pause | governance/off-chain controls (see F-08) |
| Treasury (`TREASURY_ROLE`) | Trusted for budgets | rounds, projects, tranches, approvals | cannot release payments (separation of duties) |
| Settlement agent (AI/backend key) | **Untrusted for decisions** | release an already-approved tranche once | cannot approve, create budgets or change amounts |
| Credential issuer | Trusted for residency checks | issue/revoke credentials | cannot record votes or touch money |
| Participation relayer (backend) | Partially trusted | record a participation | needs an active credential, open round, unused nullifier; cannot create voters |
| Citizen / attacker / any other address | Untrusted | read-only | every write reverts (`AccessControlUnauthorizedAccount`) |

## 3. Findings

| ID | Finding | Severity | Status |
|---|---|---|---|
| F-01 | Phase 1 contract changed `settlementAgents` (access control) and `forge lint` reported "no event". The event was in fact emitted on the next line (linter false positive). | Info | **Resolved**: roles now use OpenZeppelin `AccessControl`, which emits `RoleGranted`/`RoleRevoked`. |
| F-02 | Time checks use `block.timestamp` (credential expiry, round window). A block producer can shift it by a few seconds. | Low | **Accepted**: windows and expiries are measured in days; documented in code with `forge-lint` suppressions. |
| F-03 | Slither "dangerous strict equality" in `isCredentialValid`. The detector targets balance equality; here we compare an enum and an ID. | Info | **False positive**. |
| F-04 | Slither: pragma `0.8.24` "too recent". `uint64(block.timestamp)` casts flagged as truncating by `forge lint`. | Info | **Accepted**: compiler pinned for reproducibility, OpenZeppelin v5 needs ≥ 0.8.20; uint64 seconds overflow in ~585 billion years. |
| F-05 | `releaseTranche` checks `approvedAmount <= allocation - released`, which can never fail because tranche totals are already capped at registration. | Info | **Kept** as defense in depth; invariant `invariant_ProjectsNeverOverpaid` confirms it is unreachable. |
| F-06 | **Privacy**: `recordParticipation` receives the credential commitment, so all participations of one credential are linkable to each other (not to a person). | Medium (privacy) | **Accepted with mitigation**: yearly expiry + fresh commitment. Full fix needs a zero-knowledge membership proof (optional Phase 7). |
| F-07 | The contract cannot verify that a nullifier was derived correctly from the voter secret, or that the issuer really checked residency. | Medium (trust assumption) | **Accepted, documented**: issuer and relayer are separate roles; every issuance/participation is a public, auditable event. A ZK proof would remove the relayer trust. |
| F-08 | **Centralization**: one admin key can grant any role or pause the contract. | Medium (governance) | **Accepted for the local demo**; production must use a multisig (e.g. Safe) and ideally a timelock on `grantRole`. |
| F-09 | The professor's starter template (`TuniSovereignLedger.sol`) has no access control, and its `web3_zk_client.py` fabricates a "tx hash" without sending a transaction. | Info (reference code) | **Not reused**. Our contract enforces roles; Phase 5 must submit real transactions and verify receipts. |

No high-severity issue was found.

## 4. Checklist (assignment A.20)

| Item | Status | Evidence |
|---|---|---|
| Access-control weaknesses | ✅ | `test_RevertWhen_AttackerCallsEveryPrivilegedFunction`, `invariant_NoUnauthorizedOrDuplicatePayment` |
| Incorrect authorization / privilege escalation | ✅ | agent cannot grant itself roles, treasury cannot release, agent cannot approve |
| Reentrancy | ✅ N/A | no external calls, no ETH/token custody; state is updated after all checks |
| Integer / arithmetic issues | ✅ | Solidity 0.8 checked arithmetic; subtractions only after `<=` checks; uint64 casts justified (F-04) |
| Unchecked external calls | ✅ N/A | none |
| Replay attacks / duplicate settlement | ✅ | one release per tranche, unique `settlementId` and commitment; `test_RevertWhen_SettlementIdOrCommitmentReplayed`, `replayRelease` handler |
| Duplicate voting | ✅ | nullifier once per round; `test_RevertWhen_DuplicateNullifier` |
| Expired / revoked credentials | ✅ | `test_ExpiredCredentialIsRejected`, `test_RevokedCredentialIsRejectedAndCannotBeReissued`, expiry fuzz test |
| Budget limits | ✅ | round cap and allocation cap; 2 fuzz tests + 2 invariants |
| Safe state transitions | ✅ | Registered → Approved → Released only; completed/suspended projects cannot be paid; no double approval |
| Emergency response | ✅ | pause blocks state changes; revocation still possible while paused |
| Sensitive information on-chain | ✅ | only IDs, amounts, hashes, role addresses; `test_EventsCarryNoDynamicPersonalData` (no string/bytes in events) |
| Private key exposure | ✅ (residual risk F-10) | keys only from environment variables, never logged; unlocked accounts refused outside chain 31337 |
| Incorrect transaction confirmation | ✅ | F-11; `tests/blockchain/test_web3_service.py` (reverted, pending, wrong-contract and event-less receipts) |
| Inconsistent backend and chain states | ✅ | F-12; `test_paid_on_chain_but_not_bookable_stays_recoverable`, `test_chain_unavailable_then_reconciled`, `test_pending_transaction_then_reconciled` |
| Unauthorized AI-agent payment | ✅ | F-15; `test_ai_or_citizen_approval_is_refused`, `test_contractor_cannot_approve_its_own_tranche` |

## 5. Off-chain review: Web3.py service and Django integration (Phases 5-6)

**Method:** 53 Python tests against a real Anvil node (`tests/blockchain/`), including failure injection (node down,
transaction left pending, reverted and event-less receipts, wrong chain, missing contract, stale ABI), plus a manual
review of every place where Django state changes because of the chain.

| ID | Finding | Severity | Status |
|---|---|---|---|
| F-10 | **Private keys** are hot keys held by the backend (environment variables). Anyone with shell access to the server can sign as treasury/agent. | Medium | **Mitigated**: keys only from the environment (never in code, logs or `repr()`), placeholders treated as "not set", `.env` git-ignored, each key only holds one role, `LEDGER_USE_UNLOCKED_ACCOUNTS` refused outside chain 31337. Production needs a KMS/HSM signer and a multisig admin (F-08). |
| F-11 | **False confirmation**: a transaction hash alone, or a receipt with `status=1`, does not prove the payment happened (wrong contract, event missing, reorg). | High (if unhandled) | **Fixed**: `CONFIRMED` only if receipt status = 1, `to` = ledger address, enough confirmations **and** the expected event is decoded. Calls are simulated first, so contract refusals are detected without sending anything. |
| F-12 | **Backend/chain divergence**: the chain can confirm a payment that Django cannot book (e.g. envelope allocation too small), or Django can lose the result (node down, timeout). | High (if unhandled) | **Fixed**: idempotency key → `settlementId`, a retried release returns the original result; paid-but-unbookable is kept as a PENDING receipt with a `CHAIN_INCONSISTENCY` audit event; `chain_reconcile` re-checks PENDING / `CHAIN_UNAVAILABLE` records; `verify_settlement_record` recomputes the commitment from the stored evidence. |
| F-13 | **Pepper mismatch with Person B** (found during integration): `apps/chain` read `LEDGER_COMMITMENT_PEPPER`, Person B's skill reads `BALADIYA_VOTER_PEPPER`. The two would derive different nullifiers for the same vote, so a duplicate vote could pass one check and not the other. | Medium | **Fixed**: both read `BALADIYA_VOTER_PEPPER`; a test proves the stored nullifier equals Person B's formula; outside `DEBUG` a missing, placeholder or short pepper stops the app (fail closed). |
| F-14 | **The pepper is a de-anonymization key**: whoever holds the pepper *and* the user table can recompute every user's voter secret and link nullifiers to accounts. | Medium (privacy) | **Accepted, documented**: the pepper never leaves the server, is never stored in the database or on-chain; it belongs in a secret manager. Only a real ZK membership proof (F-06) removes this trust in the operator. |
| F-15 | **AI-agent authority**: Person B's agent can request settlements. | High (if unhandled) | **Fixed**: a settlement needs an `ApprovalRecord` from a `REGIONAL_AUDITOR` or `NATIONAL_ADMIN` who is not the contractor, an `APPROVED` tranche and accepted in-radius evidence; on-chain, the agent key can only release a tranche the treasury already approved. |
| F-16 | `chain_demo` creates users and data. | Low | **Guarded**: refuses unless `DEBUG=True` and chain id 31337; demo accounts have unusable passwords. |

**Residual risks (not fixed):** operator trust in the relayer and the pepper (F-07, F-14), the single admin key (F-08),
participations of one credential being linkable to each other (F-06), and hot keys on the server (F-10). These are
documented limits of the design, not hidden bugs; the defense document explains them.
