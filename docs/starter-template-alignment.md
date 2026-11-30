# Alignment with Official DS2 Starter Template (`tunisovereign-ds2-starter-template-main`)

The professor's starter repository (`TuniSovereign-AI`) provides the **Track 01 (Water/Agri)** reference skeleton. Our team is implementing **Track 04 (`Baladiya-Trust`: Participatory Municipal Budgeting, Quadratic Funding & Geo-Verified Public Works Engine)**.

## Ownership & Adaptation Map

| Starter Template Component | Owner | Track 4 (`Baladiya-Trust`) Status & Location |
|---|---|---|
| `backend/tunisovereign_core/models.py` | **Person A** | Replaced & normalized for Track 4 in `config/` + `apps/{accounts,governance,budgeting,works,integrations}` with real migrations, DB constraints, and `DecimalField`. Professor starter aliases (`StakeholderUser = User`, `AgentLoopExecution = AgentExecution`, `OnChainZKReceipt = OnChainReceipt`) and `StakeholderUser` fields (`role`, `governorate`, `wallet_address`, `preferred_dialect`) are preserved. |
| `backend/tunisovereign_core/api_rest.py` | **Person A** | Implemented cleanly in Phase 3–4 (preserving `SovereignTokenObtainPairSerializer` JWT claims while fixing raw starter gaps such as `AllowAny` on webhooks). |
| `backend/tunisovereign_core/schema_graphql.py` | **Person A** | Implemented cleanly in Phase 5 with real Django ORM queries, `DataLoader` batching, and role/municipality authorization (replacing the starter template's hardcoded sample data). |
| `backend/tunisovereign_core/ml_anomaly.py` | **Person B** | Owned by Person B (IsolationForest + Rolling Z-Score + Precision/Recall/F1); Person A persists `AnomalyEvent` via Phase 6 shared service contracts. |
| `agent/` & `mcp_server/` | **Person B** | Preserved from starter template for Person B to adapt to `BaladiyaTreasuryMCP`, `DarjaProposalClustererSkill`, `QuadraticFundingMathSkill`, and `ZKSoulboundResidencyVoterSkill`. |
| `contracts/` | **Person C** | Adapted for Track 4. `TuniSovereignLedger.sol` is replaced by `contracts/src/BaladiyaTrustLedger.sol` (Foundry project: roles, funding rounds, tranches, soulbound residency credentials, round nullifiers; 54 tests + 4 invariants; `contracts/SECURITY.md`). `web3_zk_client.py` keeps its name but now wraps the real Web3.py service in `blockchain/` (real transactions, receipt + event verification) instead of the template's fabricated tx hash. Mapping: `anchorZKSettlement` → `releaseTranche`, `SettlementAnchored` → `TrancheReleased`. See `contracts/README.md` and `blockchain/README.md`. |
| `protos/`, `grpc_service/`, `simulator/`, `dashboard/`, `workflows/` | **Person D** | Preserved from starter template for Person D to adapt to Track 4 inspection telemetry streaming, Channels/SSE, Streamlit/Plotly/Folium cockpit, and n8n workflows. |
| `docker-compose.yml` & `.env.example` | **Shared (A owns backend)** | Merged `db`, `redis`, `backend` (new, with healthchecks & non-racing migrations), `anvil-blockchain`, `dashboard` (`--profile ui`), and `n8n-boundary`; `.env.example` keeps dummy placeholders only. |
