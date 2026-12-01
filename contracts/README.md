# Blockchain layer (Person C)

Solidity smart contract for Baladiya-Trust (Track 4), developed and tested with **Foundry**, run on **Anvil**
(local Ethereum node), built on **OpenZeppelin** `AccessControl` + `Pausable`. Later phases add the Web3.py
service and the integration with Person A's `integrations.SettlementRecord` / `OnChainReceipt` models.

## Layout

| Path | Content |
|---|---|
| `src/BaladiyaTrustLedger.sol` | The ledger contract |
| `test/BaladiyaTrustLedger.t.sol` | Tests: roles, rounds, projects, tranches, release (incl. fuzz tests) |
| `test/ResidencyCredentials.t.sol` | Tests: credentials, expiry, revocation, municipality binding, nullifiers |
| `test/SecurityEdgeCases.t.sol` | Tests: input validation, role escalation, pause, privacy of emitted data |
| `test/LedgerInvariants.t.sol` | Stateful fuzzing: 4 invariants over random legitimate and malicious call sequences |
| `SECURITY.md` | Security review: contract and off-chain layers, threat model, findings, A.20 checklist |
| `../.gas-snapshot` | Gas cost of every test (`forge snapshot --check` detects regressions) |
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
| `PARTICIPATION_RELAYER_ROLE` | Backend key (citizens have no wallets) | record a participation with a valid credential and an unused nullifier |

**Separation of duties:** the treasury approves but cannot release; the agent releases but cannot approve,
create budgets or change amounts. The AI agent therefore can never pay itself or authorize a payment.
The relayer can record participation but cannot issue credentials, so it cannot create voters.

## Residency credentials and anti double-voting (Phase 3)

The process separates five things:

| Step | Where | What proves it |
|---|---|---|
| Authentication (who is logged in) | Django (Person A) | JWT login |
| Residency verification | Off-chain, by the issuer (municipal registry) | documents checked by a human; only their hash is kept in Django |
| Municipality eligibility | On-chain | `issueCredential(commitment, municipalityId, expiresAt)` by `CREDENTIAL_ISSUER_ROLE` |
| Voting eligibility in a round | On-chain | `recordParticipation` checks: credential **Active** (issued, not revoked, not expired), same municipality as the round, round open |
| No duplicate participation | On-chain | round-specific nullifier can be used once: `nullifierUsed[roundId][nullifier]` |

A user account alone never proves residency, and a soulbound (non-transferable) credential does not prove residency
either: it only proves that an **authorized issuer** checked residency and attested it. Non-transferability prevents
selling or lending that attestation.

**Off-chain derivations** (computed by the backend / `ZKSoulboundResidencyVoterSkill`; the contract treats them as opaque `bytes32`):

```
voterSecret = HMAC-SHA256(server pepper, user UUID)                       # never stored, never on-chain
commitment  = keccak256(abi.encode("baladiya.credential.v1", voterSecret, municipalityId, salt))
nullifier   = keccak256(abi.encode("baladiya.vote.v1",       voterSecret, roundId, proposalId))
```

Credential status mirrors Person A's `governance.CredentialStatus`: `Active`, `Expired`, `Revoked` (`None` = never issued).
Renewal means issuing a **new** commitment. A commitment can never be re-issued after revocation or expiry.

**Privacy guarantees and limits (stated honestly):**

* On-chain there is no name, ID number, address or document, only commitments, nullifiers and IDs.
* Nullifiers include the round ID, so nullifiers from different rounds cannot be linked to each other.
* **Limit:** `recordParticipation` receives the credential commitment so the contract can check validity. That
  commitment is a pseudonym, so the participations of one credential are linkable to each other (not to a person).
  Mitigation: credentials expire (e.g. yearly) and are re-issued with a fresh commitment. Removing this link
  completely requires a zero-knowledge membership proof (e.g. Semaphore-style Circom circuit): optional Phase 7.
* **This is not a zero-knowledge proof.** Hashes and commitments hide data; they do not prove statements
  about hidden data. The contract cannot check that a nullifier was derived correctly; it trusts the
  relayer for that, and only enforces validity, municipality, window and one-time use.

## Security properties (enforced and tested)

Budget cap per round, allocation cap per project, approved amount <= planned amount, no double release,
no replay of a settlement id or commitment, suspended projects cannot be paid, closed rounds accept no projects,
credentials expire and can be revoked permanently, credentials cannot be transferred or re-issued, participation
requires an active credential of the same municipality inside the round window, a nullifier is used once per round (one support per citizen per proposal per round),
emergency pause, custom errors with the offending values. No external calls and no ETH/token custody, so there is
no reentrancy surface. Only public IDs, amounts and commitments go on-chain: never names, emails, addresses,
identity documents or GPS coordinates.

**Accepted risk:** time checks use `block.timestamp`, which a block producer can shift by a few seconds. Expiry dates and
voting windows are measured in days, so this cannot change an outcome in practice.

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
$env:LEDGER_AGENT    = "0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC"   # Anvil account 2 (also participation relayer)
forge script contracts/script/Deploy.s.sol --rpc-url http://127.0.0.1:8545 --broadcast --unlocked --sender $env:LEDGER_ADMIN
```

Expected: `ONCHAIN EXECUTION COMPLETE & SUCCESSFUL.` and `contracts/deployments/31337.json` updated.

## Status

* Phase 1 (done): Foundry project, first contract, smoke tests.
* Phase 2 (done): roles (AccessControl), pause, funding rounds, projects, tranches, single release, 27 tests incl. fuzzing,
  deploy script, ABI export.
* Phase 3 (done): credentials with expiry, permanent revocation and municipality binding; participation relayer
  role; round-specific nullifiers; 18 more tests (44 total).
* Phase 4 (done): edge-case and invariant tests (54 tests + 4 invariants), 98.7 % line / 97.6 % branch coverage,
  Slither (0 high/medium), gas snapshot, `SECURITY.md`.
* Phase 5 (done): Web3.py service in `blockchain/` (see `blockchain/README.md`), 31 Python tests against a real Anvil;
  `web3_zk_client.py` now wraps the real service; template `TuniSovereignLedger.sol` replaced.
* Phase 6 (done): Django integration in `apps/chain/` on Person A's models (settlements, receipts, credentials,
  participation, reconciliation, 4 management commands), 17 integration tests.
* Phase 7 (done): security review extended to the off-chain layers (`SECURITY.md` §5), architecture diagrams
  (`docs/blockchain-architecture.md`), integration guide (`docs/blockchain-integration.md`), scripted demo
  (`python manage.py chain_demo`, `docs/blockchain-demo.md`), defense preparation (`docs/person-c-defense.md`).
