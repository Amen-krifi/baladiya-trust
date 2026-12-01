# Individual defense preparation: Person C (blockchain and privacy)

## 1. Two-minute pitch

> Baladiya-Trust pays contractors in tranches when municipal works are verified. My part makes those payments and the
> citizens' participation **verifiable and tamper-evident** without putting anyone's identity on a blockchain.
>
> I wrote a Solidity contract, `BaladiyaTrustLedger`, that enforces the money rules itself: a funding round has a
> budget cap, projects cannot exceed it, a tranche must be approved by the treasury before the settlement agent can
> release it, and it can be released only once. Roles are separated, so the AI agent's key can never approve or
> create money. Residents get a soulbound, expiring, revocable credential, and each vote uses a nullifier tied to
> the round and the proposal, so nobody can support the same proposal twice in a round.
>
> A Web3.py service connects the contract to Person A's Django models. A payment is marked confirmed only after the
> receipt and the expected event are verified, and Person A's own service books it. Failures (node down, pending,
> refused) are recorded and reconciled, never hidden. It's tested with 55 Solidity tests (fuzzing and invariants) and
> 53 Python tests on a real local chain, and I documented the security review, including the limits: our privacy
> uses commitments, not zero-knowledge proofs.

## 2. What I built (with evidence)

| Deliverable (assignment Part 7) | Where |
|---|---|
| 1. Smart contract | `contracts/src/BaladiyaTrustLedger.sol` |
| 2. Deployment script | `contracts/script/Deploy.s.sol` |
| 3. Automated Solidity tests | `contracts/test/` (4 suites, 55 tests, fuzz + 4 invariants), `.gas-snapshot` |
| 4. Local blockchain configuration | `foundry.toml`, Anvil (chain 31337), `docker-compose.yml` service `anvil-blockchain` |
| 5. Deployment addresses | `contracts/deployments/31337.json` |
| 6. ABI | `contracts/abi/BaladiyaTrustLedger.json` (test fails if stale) |
| 7-8. Web3.py module, submission + verification | `blockchain/` (`LedgerService`, `TxResult`, typed errors) |
| 9. Residency credentials | contract `issueCredential`/`revokeCredential`; `apps/chain/services.py` |
| 10. Duplicate participation prevention | round-scoped nullifiers, `NullifierAlreadyUsed` |
| 11. Privacy / ZK | commitments + nullifiers (honestly **not** ZK; the spec makes ZK optional) |
| 12. Integration documentation | `docs/blockchain-integration.md`, `blockchain/README.md` |
| 13. Security report | `contracts/SECURITY.md` (F-01 to F-16) |
| 14. Architecture diagram | `docs/blockchain-architecture.md` |
| 15. Demonstration | `docs/blockchain-demo.md`, `python manage.py chain_demo` |
| 16. This document | `docs/person-c-defense.md` |

Numbers to remember: **55** Forge tests, **53** Python blockchain tests, **98.7 %** line / **97.6 %** branch coverage,
Slither **0 high / 0 medium**, `releaseTranche` ≈ **207k gas**, `approveTranche` ≈ **85k gas**.

## 3. Design decisions and why

| Decision | Why | Alternative rejected |
|---|---|---|
| Ledger contract, **no token, no ETH custody** | Dinars move off-chain by bank transfer; the chain records the authorization and the proof. No custody means no reentrancy and no theft of funds from the contract. | ERC-20 "TND token": would need a regulated stablecoin and custody. |
| OpenZeppelin `AccessControl` with 4 roles | Separation of duties: treasury approves, agent releases, issuer certifies residents, relayer records votes. One stolen key cannot do everything. | `Ownable` (one all-powerful key). |
| `Pausable` | Emergency stop if a key leaks; revocation still works while paused. | No kill switch. |
| `settlementId = keccak256(idempotency_key)` | The same request can never pay twice, even after retries, crashes or a replayed message. | Auto-increment IDs (no link to the backend request). |
| Custom errors | Cheaper than strings, and the service decodes them (`ContractRevertError.error_name`). | `require("...")` strings. |
| Simulate before sending | Detects a refusal without spending gas or leaving a failed transaction; the user sees the reason. | Send and hope. |
| "Confirmed" = status 1 + right contract + confirmations + decoded event | A transaction hash alone proves nothing; a receipt with status 1 might be from another contract. | Trusting the hash. |
| Django books money only through Person A's `record_verified_chain_receipt` | One source of truth: the budget envelope is updated once, in one place. | Updating models from two apps. |
| `keccak256(abi.encode(domain, ...))` | `abi.encode` pads every field, so no collisions; the domain string (`baladiya.vote.v1`) separates hash types. | `abi.encodePacked` (collisions with dynamic types). |
| `voter_secret = HMAC(pepper, user UUID)` | Recomputable by the server, never stored, never on-chain; without the pepper a UUID does not reveal the nullifier. | Storing a random secret per user (one more secret to protect in the DB). |
| Nullifier includes `roundId` | Votes in different rounds cannot be linked to each other. | One global nullifier per user (linkable forever). |
| Soulbound credential with expiry | Cannot be sold or lent; yearly expiry limits linkability and stale residency. | Transferable NFT. |
| Foundry + Anvil | Fast Solidity-native tests, fuzzing, invariants, coverage, deterministic local chain. | Hardhat (JS), public testnet (slow, faucets). |

## 4. Likely questions and answers

**Why use a blockchain at all? A database could do this.**
A database row can be edited silently by whoever runs the server. Here, each payment authorization is an
append-only, signed, timestamped record that an auditor or citizen can check independently
(`verify_settlement_record`, `cast receipt`). The contract also enforces rules (budget cap, one release per tranche)
that even an administrator with database access cannot bypass. The limit: on a single local Anvil node the operator
still controls the chain. Real tamper-resistance needs several independent validators (e.g. a permissioned network
run by the municipality, the regional audit court and the ministry).

**Is this zero-knowledge?**
No, and I say so in the code and the docs. Commitments and nullifiers *hide* data; they do not *prove* statements about
hidden data. The contract cannot check that a nullifier was derived correctly; it trusts the relayer. A real ZK
version would use a Semaphore-style Circom circuit: the citizen proves membership in the set of valid credentials and
publishes a nullifier, without revealing which credential. The spec makes this optional; I prioritized correct
payments, tests and honesty about the limit.

**Can the AI agent steal or authorize money?**
No, on two levels. Off-chain, `create_settlement_request` refuses any approval whose approver is `AGENT_SERVICE`, a
citizen, or the project's contractor (tested). On-chain, the agent key has only `SETTLEMENT_AGENT_ROLE`: it can
release a tranche the treasury already approved, for the approved amount, once. It cannot approve, create budgets or
change amounts (`test_RevertWhen_AttackerCallsEveryPrivilegedFunction`).

**What if a private key is stolen?**
Agent key: the attacker can only release already-approved tranches, which were going to be paid anyway; the admin
pauses the contract and rotates the role. Treasury key: more serious (it can approve); mitigations are pause, role
revocation, and in production a multisig plus a hardware/KMS signer (F-08, F-10). Keys are never in code, logs or Git.

**How do you prevent double voting?**
`nullifierUsed[roundId][nullifier]` can be set only once; a second `recordParticipation` reverts with
`NullifierAlreadyUsed`. The nullifier is derived from the voter secret, the round ID and the proposal ID, so the rule
is one support per citizen per proposal per round. Django also has a uniqueness constraint per (round, proposal,
participant). Shown live in the demo, step 4.

**How do you prevent paying twice?**
On-chain: a tranche goes Registered → Approved → Released once; `settlementId` and the commitment can be used only once.
Off-chain: the idempotency key makes a retry return the original result (`idempotent_replay=True`), so there is one
receipt and one booking (`test_executing_twice_never_pays_twice`, demo step 7).

**What if the blockchain is down, or the transaction never confirms?**
Nothing is marked paid. Node down → `CHAIN_UNAVAILABLE` (nothing sent); sent without receipt → `PENDING` with the hash.
`chain_reconcile` re-checks both later. If the chain confirmed but Django can't book it, the hash is kept as `PENDING`
with a `CHAIN_INCONSISTENCY` audit event, so it is recoverable, not lost.

**What personal data is on-chain?**
None: UUIDs, amounts in millimes, hashes, commitments, nullifiers, role addresses. Tested by scanning every log for
the citizen's UUID, username, email, verifier reference and the contractor name
(`test_no_personal_data_reaches_the_chain`), with a positive control that the search works. This matters for
Tunisia's data protection law (Organic Law 2004-63) and the GDPR "right to erasure": you cannot delete from a chain,
so personal data must never go there.

**Reentrancy?**
Not applicable: the contract makes no external calls and holds no ETH or tokens. State changes happen after all checks.

**`block.timestamp` can be manipulated, no?**
By a few seconds. Credential expiry and voting windows are measured in days, so it cannot change an outcome (F-02).

**What happens when Anvil restarts?**
Anvil is in-memory: the contract disappears. The service detects it at connection (`ContractNotFoundError`) instead of
sending to an empty address; we redeploy. (Anvil can also save its state with `--state`.) In production the chain is persistent.

**Why does the backend relay votes instead of citizens signing?**
Citizens have no wallets, and requiring one would exclude people. The relayer pays gas and can record a vote only with
an active credential, the right municipality, an open round and an unused nullifier. The trade-off is trust in the
relayer (F-07), which a ZK proof would remove.

**What is the pepper, and what if it leaks?**
A server secret (`BALADIYA_VOTER_PEPPER`) shared with Person B's skill. With the pepper **and** the user table someone
could recompute who cast which nullifier (F-14). It is never stored in the database or on-chain and belongs in a
secret manager. During integration I found the backend and Person B's skill were reading two different variables,
which would have produced different nullifiers; I fixed it and added a test that proves both use the same formula
(F-13).

**How did you test security, and is it secure?**
Unit tests for every rule and every refusal, fuzzing (random amounts and dates), stateful invariants (8,192 random
calls by legitimate and malicious actors per invariant: money never exceeds the budget, no duplicate payment), Slither,
coverage, and failure injection in Python. Passing tests do **not** prove it is secure; they show the stated
properties hold for what we tested. The residual risks are listed in `SECURITY.md` §5.

**Gas cost on a public chain?**
About 207k gas per release. At 10 gwei and $3,000/ETH that is about $6 on Ethereum mainnet: too expensive per
tranche, so production would use a permissioned chain or an L2 rollup, where it costs cents.

**What did you do that integrates with the team?**
I reused Person A's UUIDs and status enums, call A's `request_settlement` and `record_verified_chain_receipt` instead
of writing to A's tables, give Person B `verify_residency` and the shared nullifier formula, and give Person D read-only
functions (network info, settlement history, receipt verification) that need no key.

## 5. Honest limitations (say them before you are asked)

1. **Not zero-knowledge:** commitments and nullifiers, with trust in the relayer and pepper.
2. **Participations of one credential are linkable to each other** (same commitment), not to a person; yearly
   re-issuance limits it.
3. **Centralized local chain:** one Anvil node and one admin key; production needs several validators and a multisig.
4. **Hot keys on the server**; production needs a KMS/HSM.
5. **The chain proves authorization, not the bank transfer itself:** the actual dinar transfer is off-chain.

## 6. If I had more time

A Semaphore-style Circom circuit for anonymous membership proofs; multisig admin with a timelock on `grantRole`;
KMS-backed signing; a permissioned multi-validator network; an event indexer for the dashboard instead of reading
logs on demand.

## 7. Before the defense: checklist

- [ ] Run `docs/blockchain-demo.md` once end to end on the presentation laptop (stop any other Anvil on port 8545).
- [ ] `forge test` and `pytest tests/blockchain -q` green on that laptop.
- [ ] Open `BaladiyaTrustLedger.sol` at `releaseTranche` and `recordParticipation` and be ready to explain each check.
- [ ] Be able to draw the settlement sequence (`docs/blockchain-architecture.md` §2) from memory.
- [ ] No `.env`, private key or pepper visible in slides, screenshots or the video.
