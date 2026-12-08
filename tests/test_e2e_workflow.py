"""Phase 9 end-to-end HTTP + GraphQL + financial + chain workflow integration test."""

from datetime import timedelta
from decimal import Decimal
import json
import uuid

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import UserRole
from apps.budgeting.models import (
    BudgetEnvelope,
    ContributionType,
    FundingRound,
    FundingRoundStatus,
    Proposal,
    ProposalStatus,
)
from apps.budgeting.services import allocate_budget_to_project, compute_qf_standard_v1
from apps.governance.models import (
    ApprovalDecision,
    ApprovalTargetType,
    CredentialStatus,
    Municipality,
    ResidencyCredentialRef,
)
from apps.integrations.models import AgentExecutionStatus, ChainConfirmationStatus, SettlementStatus
from apps.works.models import (
    AnomalySeverity,
    ContractorAssignment,
    InspectionReviewStatus,
    Milestone,
    MilestoneStatus,
    Tranche,
    TrancheApprovalStatus,
    TranchePaymentStatus,
)

User = get_user_model()


@pytest.mark.django_db
def test_full_end_to_end_http_and_graphql_demo_sequence(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    client = APIClient()

    muni = Municipality.objects.create(
        code="TN-E2E-01",
        name="Kairouan",
        governorate="Kairouan",
        center_latitude=Decimal("35.678100"),
        center_longitude=Decimal("10.096300"),
        worksite_radius_meters=500,
    )
    admin = User.objects.create_user(
        username="e2e_admin", password="pw", role=UserRole.NATIONAL_ADMIN
    )
    auditor = User.objects.create_user(
        username="e2e_auditor", password="pw", role=UserRole.REGIONAL_AUDITOR, municipality=muni
    )
    contractor = User.objects.create_user(
        username="e2e_contractor",
        password="pw",
        role=UserRole.COOP_MEMBER,
        municipality=muni,
        is_contractor=True,
    )
    agent = User.objects.create_user(
        username="e2e_agent", password="pw", role=UserRole.AGENT_SERVICE
    )
    envelope = BudgetEnvelope.objects.create(
        municipality=muni,
        fiscal_year=2026,
        total_amount_tnd=Decimal("100000.000"),
    )
    now = timezone.now()
    round_obj = FundingRound.objects.create(
        municipality=muni,
        budget_envelope=envelope,
        title="Kairouan 2026 Participatory Works",
        matching_pool_tnd=Decimal("20000.000"),
        budget_cap_tnd=Decimal("50000.000"),
        status=FundingRoundStatus.OPEN,
        starts_at=now - timedelta(days=1),
        ends_at=now + timedelta(days=5),
    )

    # 1. Citizen registers, logs in, and submits a Darja/French proposal.
    reg = client.post(
        "/api/auth/register/",
        {
            "username": "e2e_citizen",
            "password": "StrongPassword!2026",
            "municipality_id": str(muni.id),
            "preferred_dialect": "ar-TN",
            "accept_terms": True,
        },
        format="json",
    )
    assert reg.status_code == 201
    citizen = User.objects.get(username="e2e_citizen")

    login = client.post(
        "/api/auth/login/",
        {"username": "e2e_citizen", "password": "StrongPassword!2026"},
        format="json",
    )
    assert login.status_code == 200
    citizen_token = login.data["access"]

    client.credentials(HTTP_AUTHORIZATION=f"Bearer {citizen_token}")
    prop_resp = client.post(
        "/api/v1/proposals/",
        {
            "funding_round": str(round_obj.id),
            "title": "Eclairage solaire avenue Okba",
            "description": "Daw solar fi charea Okba",
            "language": "MIXED",
            "category": "LIGHTING",
        },
        format="json",
    )
    assert prop_resp.status_code == 201
    proposal_id = prop_resp.data["id"]

    # 2. Citizen makes an eligible MONETARY_TND contribution using verified ResidencyCredentialRef.
    cred = ResidencyCredentialRef.objects.create(
        user=citizen,
        municipality=muni,
        credential_commitment_hash="0xe2ecommit",
        nullifier_hash="0xe2enull",
        status=CredentialStatus.ACTIVE,
        issued_at=now - timedelta(days=1),
        expires_at=now + timedelta(days=30),
    )
    contrib = client.post(
        f"/api/v1/funding-rounds/{round_obj.id}/contributions/",
        {
            "proposal_id": proposal_id,
            "idempotency_key": "e2e-contrib-1",
            "contribution_type": ContributionType.MONETARY_TND,
            "amount_tnd": "100.000",
            "credential_ref_id": str(cred.id),
        },
        format="json",
    )
    assert contrib.status_code == 201

    # 3. Admin reserves budget via HTTP; Agent persists QF allocation + LangGraph steps via HTTP.
    client.force_authenticate(user=admin)
    resv = client.post(
        f"/api/v1/budgets/{envelope.id}/reserve/",
        {"amount_tnd": "20000.000", "reason": "Reserve Kairouan round pool"},
        format="json",
    )
    assert resv.status_code == 200

    qf_score, raw_match = compute_qf_standard_v1([Decimal("100.000")])
    client.force_authenticate(user=agent)
    qf_resp = client.post(
        f"/api/v1/funding-rounds/{round_obj.id}/qf-allocations/",
        {
            "formula_version": "qf_standard_v1",
            "allocations": [
                {
                    "proposal_id": proposal_id,
                    "qf_score": str(qf_score),
                    "raw_matching_amount_tnd": str(raw_match),
                    "allocated_matching_tnd": "0.000",
                }
            ],
        },
        format="json",
    )
    assert qf_resp.status_code == 200

    # 4. Auditor approves proposal; Admin allocates budget into WorkProject + Milestone + Tranche.
    client.force_authenticate(user=auditor)
    prop_appr = client.post(
        "/api/v1/approvals/",
        {
            "target_type": ApprovalTargetType.PROPOSAL,
            "target_id": proposal_id,
            "decision": ApprovalDecision.APPROVED,
            "reason": "Selected in Kairouan 2026 round.",
        },
        format="json",
    )
    assert prop_appr.status_code == 201

    project = allocate_budget_to_project(
        envelope_id=envelope.id,
        proposal_id=uuid.UUID(proposal_id),
        title="Okba Solar Lighting",
        scope_summary="25 solar poles",
        contractor_name="Kairouan Solar SARL",
        contractor_user=contractor,
        contract_value_tnd=Decimal("20000.000"),
        from_reserved_tnd=Decimal("20000.000"),
        worksite_latitude=Decimal("35.678100"),
        worksite_longitude=Decimal("10.096300"),
        actor=admin,
    )
    ContractorAssignment.objects.create(
        project=project, user=contractor, assigned_by=auditor
    )
    milestone = Milestone.objects.create(project=project, sequence_number=1, title="25 poles mounted")
    tranche = Tranche.objects.create(
        project=project, milestone=milestone, amount_tnd=Decimal("10000.000")
    )

    # 5. Contractor uploads evidence; Agent relays gRPC inspection + anomaly + agent trace via HTTP.
    client.force_authenticate(user=contractor)
    up = client.post(
        "/api/v1/inspections/upload-evidence/",
        {"file": SimpleUploadedFile("site.jpg", b"jpegdata", content_type="image/jpeg")},
    )
    assert up.status_code == 201

    client.force_authenticate(user=agent)
    insp_resp = client.post(
        "/api/v1/inspections/",
        {
            "event_id": str(uuid.uuid4()),
            "project_id": str(project.id),
            "milestone_id": str(milestone.id),
            "captured_at": timezone.now().isoformat(),
            "latitude": "35.678200",
            "longitude": "10.096400",
            "gps_accuracy_m": 6.0,
            "progress_percentage": 100,
            "evidence_ref": up.data["evidence_ref"],
            "evidence_hash": up.data["evidence_hash"],
            "source": "GRPC_STREAM",
        },
        format="json",
    )
    assert insp_resp.status_code == 201
    insp_id = insp_resp.data["id"]

    exec_resp = client.post(
        "/api/v1/agent-executions/",
        {
            "thread_id": "e2e-thread-kairouan",
            "municipality_id": str(muni.id),
            "trigger_type": "INSPECTION_AUDIT",
            "target_type": "WORK_PROJECT",
            "target_id": str(project.id),
        },
        format="json",
    )
    assert exec_resp.status_code == 201
    exec_id = exec_resp.data["agent_execution_id"]

    step_resp = client.post(
        f"/api/v1/agent-executions/{exec_id}/steps/",
        {
            "step_index": 1,
            "node_name": "verify_geo_and_anomalies",
            "tool_or_skill_name": "BaladiyaTreasuryMCP",
        },
        format="json",
    )
    assert step_resp.status_code == 201

    comp_resp = client.post(
        f"/api/v1/agent-executions/{exec_id}/complete/",
        {
            "status": AgentExecutionStatus.WAITING_HUMAN,
            "recommendation": {"ready_for_human_review": True},
        },
        format="json",
    )
    assert comp_resp.status_code == 200

    anom_resp = client.post(
        "/api/v1/anomalies/",
        {
            "event_id": str(uuid.uuid4()),
            "project": str(project.id),
            "milestone": str(milestone.id),
            "detector_name": "IsolationForest",
            "detector_version": "v1",
            "anomaly_type": "PROGRESS_JUMP",
            "score": "0.620000",
            "severity": AnomalySeverity.LOW,
            "explanation": "Single-day 0->100% completion jump flagged for auditor check.",
            "detected_at": timezone.now().isoformat(),
        },
        format="json",
    )
    assert anom_resp.status_code == 201

    # 6. Auditor reviews inspection, verifies milestone, and approves tranche via HTTP.
    client.force_authenticate(user=auditor)
    assert (
        client.post(
            f"/api/v1/inspections/{insp_id}/review/",
            {"review_status": InspectionReviewStatus.ACCEPTED, "reason": "On-site check OK."},
            format="json",
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/milestones/{milestone.id}/verify/",
            {"status": MilestoneStatus.VERIFIED, "reason": "25 poles installed."},
            format="json",
        ).status_code
        == 200
    )
    tranche_appr = client.post(
        "/api/v1/approvals/",
        {
            "target_type": ApprovalTargetType.TRANCHE,
            "target_id": str(tranche.id),
            "decision": ApprovalDecision.APPROVED,
            "reason": "Tranche 1 cleared for settlement.",
            "agent_execution_id": exec_id,
        },
        format="json",
    )
    assert tranche_appr.status_code == 201

    # 7. Request settlement and record verified Web3 receipt via HTTP.
    client.force_authenticate(user=agent)
    req_settle = client.post(
        "/api/v1/settlements/request/",
        {
            "tranche_id": str(tranche.id),
            "approval_record_id": tranche_appr.data["id"],
            "idempotency_key": "e2e-settle-1",
            "contract_address": "0x5FbDB2315678afecb367f032d93F642f64180aa3",
        },
        format="json",
    )
    assert req_settle.status_code == 201
    settlement_id = req_settle.data["settlement_id"]
    assert req_settle.data["status"] == SettlementStatus.SETTLEMENT_PENDING

    rec_receipt = client.post(
        f"/api/v1/settlements/{settlement_id}/receipt/",
        {
            "network": "anvil",
            "chain_id": 31337,
            "contract_address": "0x5FbDB2315678afecb367f032d93F642f64180aa3",
            "transaction_hash": "0xe2everifiedhash0001",
            "block_number": 77,
            "transaction_status": 1,
            "event_name": "SettlementAnchored",
            "confirmation_status": ChainConfirmationStatus.CONFIRMED,
        },
        format="json",
    )
    assert rec_receipt.status_code == 200
    assert rec_receipt.data["settlement_status"] == SettlementStatus.SETTLEMENT_CONFIRMED

    # 8. Verify final state via GraphQL as Auditor + check BudgetEnvelope balances.
    aud_login = client.post(
        "/api/auth/login/",
        {"username": "e2e_auditor", "password": "pw"},
        format="json",
    )
    # Note: auditor password was set directly in create_user.
    assert aud_login.status_code == 200
    aud_token = aud_login.data["access"]

    gql = client.post(
        "/graphql/",
        data=json.dumps(
            {
                "query": """
                query {
                  municipalities {
                    code
                    budgetEnvelopes { totalAmountTnd reservedAmountTnd allocatedAmountTnd disbursedAmountTnd remainingAmountTnd }
                    fundingRounds {
                      proposals {
                        project {
                          milestones {
                            status
                            tranche {
                              approvalStatus
                              paymentStatus
                              settlements { status receipt { transactionHash confirmationStatus } }
                            }
                          }
                        }
                      }
                    }
                  }
                }
                """
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {aud_token}",
    )
    assert gql.status_code == 200
    body = gql.json()
    assert "errors" not in body
    muni_data = body["data"]["municipalities"][0]
    assert muni_data["budgetEnvelopes"][0]["disbursedAmountTnd"] == "10000.000"
    assert muni_data["budgetEnvelopes"][0]["remainingAmountTnd"] == "80000.000"
    ms_data = muni_data["fundingRounds"][0]["proposals"][0]["project"]["milestones"][0]
    assert ms_data["status"] == MilestoneStatus.VERIFIED
    assert ms_data["tranche"]["approvalStatus"] == TrancheApprovalStatus.APPROVED
    assert ms_data["tranche"]["paymentStatus"] == TranchePaymentStatus.SETTLED
    assert ms_data["tranche"]["settlements"][0]["receipt"]["confirmationStatus"] == "CONFIRMED"
