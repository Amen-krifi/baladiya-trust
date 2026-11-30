# Blockchain demonstration (Person C)

About 6 minutes. Everything runs locally on Windows (PowerShell, from the repository root). No real money, no real
keys: Anvil's public test accounts only.

## 0. Prerequisites (once)

```powershell
git submodule update --init --recursive          # forge-std + OpenZeppelin
$env:Path = "$env:USERPROFILE\.foundry\bin;$env:Path"   # if forge/anvil are "not recognized"
forge --version                                  # expected: forge Version: 1.x
.venv\Scripts\python -m pip install -r requirements.txt
```

## 1. Start the local blockchain (terminal 1, leave it open)

```powershell
anvil
```

Expected: `Listening on 127.0.0.1:8545`. If you see `Address already in use`, another Anvil (for example a Docker
container) owns port 8545: stop it (`docker ps`, then `docker stop <name>`) and start `anvil` again, so the demo starts
from a fresh chain.

## 2. Deploy the contract (terminal 2)

```powershell
$env:Path = "$env:USERPROFILE\.foundry\bin;$env:Path"
$env:LEDGER_ADMIN    = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
$env:LEDGER_TREASURY = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"
$env:LEDGER_AGENT    = "0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC"
forge script contracts/script/Deploy.s.sol --rpc-url http://127.0.0.1:8545 --broadcast --unlocked --sender $env:LEDGER_ADMIN
```

Expected: `ONCHAIN EXECUTION COMPLETE & SUCCESSFUL.` On a fresh Anvil the address is always
`0x5FbDB2315678afecb367f032d93F642f64180aa3` (`contracts/deployments/31337.json` is unchanged).

## 3. Run the scripted demo (terminal 2)

```powershell
$env:DJANGO_DEBUG = "True"
$env:USE_SQLITE_FOR_TESTS = "True"          # local SQLite file instead of PostgreSQL
$env:LEDGER_USE_UNLOCKED_ACCOUNTS = "True"  # Anvil only: sign with its unlocked test accounts
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py chain_demo
```

`chain_demo` refuses to run unless `DEBUG=True` and the chain id is 31337. It creates a new demo municipality with
Person A's models each time. Real output (hashes differ on every run):

```text
[1] Network
    chain 31337 | contract 0x5FbDB2315678afecb367f032d93F642f64180aa3 | block 3
    OK Demo municipality DEMO-562af5: round, proposal, project, milestone, approved tranche of 10000.000 TND, accepted in-radius inspection
[2] Residency credential (issuer = NATIONAL_ADMIN, after an off-chain registry check)
    OK Only a commitment goes on-chain: 0x586b98e9...
    OK verify_residency (Person B's skill) -> OK
[3] Anonymous participation (round-specific nullifier)
    OK ELIGIBLE, nullifier 0xaf809341...
[4] Double vote: replay the same nullifier directly on the contract
    OK Refused by the contract during simulation, nothing sent: NullifierAlreadyUsed
[5] AI agent tries to authorize the payment on its own
    OK Refused before any transaction: Approver role AGENT_SERVICE cannot authorize payments (human auditor/admin required)
[6] Human auditor approval -> settlement -> real transaction
    OK SettlementRecord 68f78636-... SETTLEMENT_PENDING, commitment 0x0fa1f656...
    OK SETTLEMENT_CONFIRMED: tx 0xf584b310... block 37 event TrancheReleased (CONFIRMED)
    OK Budget envelope disbursed (booked by Person A's service): 10000.000 TND
[7] Same settlement executed again (retry / replay)
    OK Receipts: 1, on-chain releases: 1, disbursed still 10000.000 TND
[8] Independent verification (auditor / Person D's verifier)
    OK consistent=True commitment_matches_evidence=True transaction=CONFIRMED on-chain amount=10000.000 TND
[9] Revocation
    OK on-chain status REVOKED, verify_residency -> NO_ACTIVE_CREDENTIAL
Demo complete.
```

A warning `BALADIYA_VOTER_PEPPER not set` is expected in this local demo. Set `$env:BALADIYA_VOTER_PEPPER` to a long
random value to silence it.

## 4. Prove it is a real transaction, not a Django flag (terminal 2)

Copy the `tx 0x...` hash from step 6:

```powershell
cast receipt 0x<tx-hash> --rpc-url http://127.0.0.1:8545
.venv\Scripts\python manage.py chain_status
.venv\Scripts\python manage.py chain_reconcile --verify-confirmed
```

Expected: `status 1 (success)`, a log from the contract address; `chain_status` shows chain 31337 and the confirmed
settlement count; `chain_reconcile` prints `consistent=True`.

## 5. Show the tests (optional, if asked)

```powershell
forge test                                              # 55 Solidity tests incl. fuzzing and invariants
.venv\Scripts\python -m pytest tests/blockchain -q      # 53 Python tests on a real Anvil (starts its own node)
```

## What to say at each step

| Step | Point to make |
|---|---|
| 2 | Residency is checked off-chain by a human; the chain only holds a commitment, never a name or ID number. |
| 3-4 | The nullifier is tied to the round and the proposal: the same citizen cannot support the same proposal twice in a round, and votes in different rounds cannot be linked. The contract itself refuses the replay. |
| 5 | The AI agent can prepare a payment but never authorize one: human approval and contract roles stay in control. |
| 6 | "Confirmed" means: receipt status 1, right contract, expected event decoded. Only then does Person A's service book the money. |
| 7 | Idempotency: a retry returns the original result; nothing is paid twice. |
| 8 | Anyone can recompute the commitment from the stored evidence and compare it with the chain. |
| 9 | Revocation is immediate and permanent on-chain. |
| Limit | These are commitments, not zero-knowledge proofs (see `docs/person-c-defense.md`). |

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `forge`/`anvil`/`cast` not recognized | Foundry not on PATH | `$env:Path = "$env:USERPROFILE\.foundry\bin;$env:Path"` |
| `ChainUnavailableError` | Anvil not running | start `anvil` (step 1) |
| `ContractNotFoundError` | Anvil was restarted, the contract is gone | redeploy (step 2) |
| `WrongChainError` | `WEB3_RPC_URL` points to another network | use `http://127.0.0.1:8545`, `WEB3_CHAIN_ID=31337` |
| `MissingRoleError` / no signer | `LEDGER_USE_UNLOCKED_ACCOUNTS` not set | step 3 environment variables |
| `CommandError: ... DJANGO_DEBUG=True` | demo guard | `$env:DJANGO_DEBUG = "True"` |
| `connection to server ... failed` (PostgreSQL) | SQLite fallback not set | `$env:USE_SQLITE_FOR_TESTS = "True"` |
