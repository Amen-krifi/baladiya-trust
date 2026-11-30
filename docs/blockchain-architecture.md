# Blockchain layer architecture (Person C)

The diagrams render on GitHub (Mermaid). Details: `contracts/README.md` (contract), `blockchain/README.md`
(Web3.py service, Django integration), `contracts/SECURITY.md` (security review), `docs/blockchain-integration.md`
(what each teammate uses).

## 1. Components and trust boundaries

```mermaid
flowchart LR
    subgraph Users
        CIT[Citizen<br/>COOP_MEMBER]
        AUD[Auditor / admin<br/>REGIONAL_AUDITOR, NATIONAL_ADMIN]
    end

    subgraph B["Person B: agent / MCP"]
        AG[LangGraph agent]
        SK[ZKSoulboundResidencyVoterSkill]
    end

    subgraph A["Person A: Django backend + PostgreSQL"]
        API[REST / GraphQL]
        SVC["apps.integrations.services<br/>request_settlement<br/>record_verified_chain_receipt"]
        DB[("SettlementRecord, OnChainReceipt,<br/>Tranche, BudgetEnvelope,<br/>ResidencyCredentialRef, Contribution,<br/>AuditEvent")]
    end

    subgraph C["Person C: blockchain layer"]
        CH["apps/chain/services.py<br/>human-approval + evidence gates,<br/>commitments, reconciliation"]
        LS["blockchain/ (Web3.py)<br/>LedgerService: simulate, sign,<br/>send, verify receipt + event"]
        KEYS{{"Role keys (env only)<br/>treasury, agent, issuer, relayer"}}
        SC["BaladiyaTrustLedger.sol<br/>AccessControl + Pausable"]
    end

    subgraph D["Person D: gRPC + dashboard"]
        DASH[Streamlit dashboard /<br/>receipt verifier]
    end

    CIT --> API
    AUD --> API
    AG -- "request settlement<br/>(never approve)" --> CH
    SK -- verify_residency --> CH
    API --> CH
    CH --> SVC --> DB
    CH --> LS
    KEYS -. signs .-> LS
    LS -- "JSON-RPC (Anvil 31337)" --> SC
    DASH -- "read-only: network_info,<br/>history, verify_transaction" --> LS
    DASH --> DB
```

**Trust boundaries:**
* The **AI agent** is untrusted for decisions: it can ask for a settlement, but `apps/chain` refuses any approval that is
  not from a human `REGIONAL_AUDITOR`/`NATIONAL_ADMIN`, and on-chain the agent key can only release a tranche the
  treasury key already approved.
* **Keys** never leave the backend environment. Person D only reads (no key, no write function).
* **On-chain data** is limited to UUIDs as `bytes32`, amounts in millimes, hashes, commitments and nullifiers:
  no names, emails, documents or GPS coordinates (tested by `test_no_personal_data_reaches_the_chain`).

## 2. Tranche settlement (happy path)

```mermaid
sequenceDiagram
    autonumber
    actor Auditor as Auditor (human)
    participant A as Person A services
    participant C as apps/chain
    participant L as LedgerService
    participant S as BaladiyaTrustLedger

    Auditor->>A: ApprovalRecord APPROVED (tranche)
    A->>C: create_settlement_request(tranche, approval)
    C->>C: approver is human, not contractor; tranche APPROVED;<br/>evidence ACCEPTED and within radius
    C->>A: request_settlement() -> SettlementRecord PENDING
    C->>L: execute_settlement
    L->>S: anchor round / project / tranche (treasury, if missing)
    L->>S: approveTranche (treasury key)
    L->>S: simulate releaseTranche (agent key)
    alt the contract would refuse
        S-->>L: custom error (e.g. InvalidTrancheStatus)
        L-->>C: ContractRevertError, nothing sent
        C->>A: SETTLEMENT_REVERTED + audit event
    else accepted
        L->>S: send releaseTranche(trancheId, keccak(idempotency key), commitment)
        S-->>L: receipt status 1 + TrancheReleased event
        L->>L: check status, contract address, confirmations, decode event
        L-->>C: TxResult CONFIRMED
        C->>A: record_verified_chain_receipt() -> OnChainReceipt CONFIRMED,<br/>Tranche SETTLED, BudgetEnvelope disbursed, AuditEvent
    end
```

**Failure paths** (all tested): node unreachable → `CHAIN_UNAVAILABLE`, retried by `chain_reconcile`;
no receipt before timeout → `PENDING` with the transaction hash, re-checked by `chain_reconcile`;
paid on-chain but Person A refuses the booking → `PENDING` + `CHAIN_INCONSISTENCY`, booked later;
same request executed twice → original result returned, nothing paid twice.

## 3. Residency and anonymous participation

```mermaid
sequenceDiagram
    autonumber
    actor Admin as Admin (NATIONAL_ADMIN)
    participant C as apps/chain
    participant S as BaladiyaTrustLedger
    participant B as Person B skill

    Note over Admin: residency checked OFF-chain<br/>(municipal registry, documents)
    Admin->>C: issue_residency_credential(user, municipality, reference)
    C->>C: secret = HMAC(BALADIYA_VOTER_PEPPER, user UUID)<br/>commitment = keccak("baladiya.credential.v1", secret, municipality, salt)
    C->>S: issueCredential(commitment, municipalityId, expiresAt) [issuer key]
    B->>C: verify_residency(user, municipality)
    C->>S: credentialStatus / isCredentialValid
    S-->>B: eligible / revoked / expired
    Note over C: Contribution submitted
    C->>C: nullifier = keccak("baladiya.vote.v1", secret, roundId, proposalId)
    C->>S: recordParticipation(round, commitment, nullifier, proposal) [relayer key]
    S-->>C: ParticipationRecorded, or NullifierAlreadyUsed (double vote)
```

**Honest limit:** these are hash **commitments**, not zero-knowledge proofs. They hide identities, but the contract
trusts the backend (relayer + pepper) to derive nullifiers correctly, and participations of one credential are
linkable to each other (not to a person). See `contracts/SECURITY.md` F-06, F-07, F-14.

## 4. Settlement status mapping (shared by A, B, C and D)

| Chain outcome | `OnChainReceipt.confirmation_status` | `SettlementRecord.status` | `Tranche.payment_status` |
|---|---|---|---|
| Confirmed (status 1 + event) | `CONFIRMED` | `SETTLEMENT_CONFIRMED` | `SETTLED` |
| Sent, no receipt yet | `PENDING` | `SETTLEMENT_PENDING` | `SETTLEMENT_PENDING` |
| Refused by the contract / mined with status 0 | `REVERTED` | `SETTLEMENT_REVERTED` | `REVERTED` |
| Node unreachable (nothing sent) | `CHAIN_UNAVAILABLE` | `CHAIN_UNAVAILABLE` | unchanged |
| Receipt without the expected event | `FAILED` | `SETTLEMENT_FAILED` | `FAILED` |
