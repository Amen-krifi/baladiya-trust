# Security review: BaladiyaTrustLedger (Person C, Phase 4)

**Scope:** `contracts/src/BaladiyaTrustLedger.sol` (Solidity 0.8.24, OpenZeppelin v5.7.0 `AccessControl` + `Pausable`).
**Out of scope for this phase:** the Web3.py service (Phase 5) and the Django integration (Phase 6), which have their own
risks (key handling, transaction confirmation, backend/chain consistency). They are listed at the end and will be reviewed then.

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
| Private key exposure | ⏳ Phase 5 | keys only from environment variables; Anvil keys are public and must never be used elsewhere |
| Incorrect transaction confirmation | ⏳ Phase 5 | receipt `status == 1` + expected event decoded before "CONFIRMED" |
| Inconsistent backend and chain states | ⏳ Phase 6 | idempotency key = `settlementId`; Django updates only after a verified receipt |
