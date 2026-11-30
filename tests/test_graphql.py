"""Phase 5 Strawberry GraphQL, DataLoader N+1 prevention, and authorization tests."""

from datetime import timedelta
from decimal import Decimal
import json
import uuid

from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
import pytest
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import UserRole
from apps.budgeting.models import (
    BudgetEnvelope,
    Contribution,
    ContributionType,
    EligibilityStatus,
    FundingRound,
    FundingRoundStatus,
    Proposal,
    ProposalStatus,
    QFAllocationResult,
)
from apps.governance.models import ApprovalDecision, ApprovalRecord, ApprovalTargetType, Municipality
from apps.integrations.models import (
    AgentExecution,
    AgentExecutionStep,
    ChainConfirmationStatus,
    OnChainReceipt,
    SettlementRecord,
    SettlementStatus,
)
from apps.works.models import (
    AnomalyEvent,
    AnomalySeverity,
    Inspection,
    Milestone,
    Tranche,
    TrancheApprovalStatus,
    TranchePaymentStatus,
    WorkProject,
)

User = get_user_model()

NESTED_CHAIN_QUERY = """
query MunicipalAuditChain {
  municipalities {
    id
    code
    name
    governorate
    budgetEnvelopes {
      fiscalYear
      totalAmountTnd
      remainingAmountTnd
    }
    fundingRounds {
      id
      title
      status
      proposals {
        id
        title
        qfAllocations {
          formulaVersion
          qfScore
          allocatedMatchingTnd
        }
        contributions {
          id
          amountTnd
        }
        project {
          id
          title
          milestones {
            sequenceNumber
            title
            inspections {
              eventId
              withinWorksiteRadius
            }
            anomalies {
              anomalyType
              severity
            }
            tranche {
              amountTnd
              approvalStatus
              paymentStatus
              settlements {
                id
                status
                receipt {
                  transactionHash
                  confirmationStatus
                }
              }
            }
          }
          agentExecutions {
            threadId
            status
            steps {
              stepIndex
              nodeName
            }
          }
        }
      }
    }
  }
}
"""


def _auth_header(user) -> str:
    return f"Bearer {RefreshToken.for_user(user).access_token}"


def _seed_municipality_chain(
    *,
    code: str,
    name: str,
    citizen,
    other_citizen,
    auditor,
    count: int = 1,
):
    muni = Municipality.objects.create(code=code, name=name, governorate=name)
    envelope = BudgetEnvelope.objects.create(
        municipality=muni,
        fiscal_year=2026,
        total_amount_tnd=Decimal("500000.000"),
        allocated_amount_tnd=Decimal("50000.000"),
    )
    now = timezone.now()
    round_obj = FundingRound.objects.create(
        municipality=muni,
        budget_envelope=envelope,
        title=f"{name} Round 2026",
        matching_pool_tnd=Decimal("20000.000"),
        budget_cap_tnd=Decimal("30000.000"),
        status=FundingRoundStatus.OPEN,
        starts_at=now - timedelta(days=1),
        ends_at=now + timedelta(days=7),
    )

    for idx in range(count):
        proposal = Proposal.objects.create(
            municipality=muni,
            funding_round=round_obj,
            submitter=citizen,
            title=f"{name} Proposal {idx}",
            description="Public works",
            status=ProposalStatus.APPROVED,
        )
        Contribution.objects.create(
            funding_round=round_obj,
            proposal=proposal,
            participant=citizen,
            idempotency_key=f"gql-{code}-{idx}-c1",
            contribution_type=ContributionType.MONETARY_TND,
            amount_tnd=Decimal("20.000"),
            eligibility_status=EligibilityStatus.ELIGIBLE,
        )
        Contribution.objects.create(
            funding_round=round_obj,
            proposal=proposal,
            participant=other_citizen,
            idempotency_key=f"gql-{code}-{idx}-c2",
            contribution_type=ContributionType.MONETARY_TND,
            amount_tnd=Decimal("30.000"),
            eligibility_status=EligibilityStatus.ELIGIBLE,
        )
        QFAllocationResult.objects.create(
            funding_round=round_obj,
            proposal=proposal,
            formula_version="qf_standard_v1",
            eligible_contributor_count=2,
            direct_contributions_tnd=Decimal("50.000"),
            qf_score=Decimal("98.990000"),
            raw_matching_amount_tnd=Decimal("48.990"),
            allocated_matching_tnd=Decimal("45.000"),
        )
        project = WorkProject.objects.create(
            municipality=muni,
            proposal=proposal,
            budget_envelope=envelope,
            title=f"{name} Project {idx}",
            scope_summary="Scope",
            contractor_name="Contractor SARL",
            contract_value_tnd=Decimal("10000.000"),
            worksite_latitude=Decimal("36.800000"),
            worksite_longitude=Decimal("10.180000"),
        )
        milestone = Milestone.objects.create(
            project=project, sequence_number=1, title="Milestone 1", completion_percentage=100
        )
        tranche = Tranche.objects.create(
            project=project,
            milestone=milestone,
            amount_tnd=Decimal("5000.000"),
            approved_amount_tnd=Decimal("5000.000"),
            settled_amount_tnd=Decimal("5000.000"),
            approval_status=TrancheApprovalStatus.APPROVED,
            payment_status=TranchePaymentStatus.SETTLED,
        )
        insp = Inspection.objects.create(
            event_id=uuid.uuid4(),
            municipality=muni,
            project=project,
            milestone=milestone,
            inspector=auditor,
            captured_at=now,
            latitude=Decimal("36.800100"),
            longitude=Decimal("10.180100"),
            within_worksite_radius=True,
            progress_percentage=100,
            evidence_ref="s3://evidence/ok.jpg",
            evidence_hash="abc",
        )
        AnomalyEvent.objects.create(
            event_id=uuid.uuid4(),
            municipality=muni,
            project=project,
            milestone=milestone,
            inspection=insp,
            detector_name="IsolationForest",
            detector_version="v1",
            anomaly_type="PROGRESS_SPIKE",
            score=Decimal("0.750000"),
            severity=AnomalySeverity.MEDIUM,
            explanation="Rapid progress jump.",
            detected_at=now,
        )
        exec_obj = AgentExecution.objects.create(
            thread_id=f"thread-{code}-{idx}",
            municipality=muni,
            trigger_type="INSPECTION",
            target_type="WORK_PROJECT",
            target_id=project.id,
        )
        AgentExecutionStep.objects.create(
            execution=exec_obj,
            step_index=1,
            node_name="triage",
            tool_or_skill_name="BaladiyaTreasuryMCP",
        )
        approval = ApprovalRecord.objects.create(
            municipality=muni,
            target_type=ApprovalTargetType.TRANCHE,
            target_id=tranche.id,
            decision=ApprovalDecision.APPROVED,
            approver=auditor,
            reason="Verified.",
        )
        settlement = SettlementRecord.objects.create(
            municipality=muni,
            project=project,
            milestone=milestone,
            tranche=tranche,
            approval_record=approval,
            approved_amount_tnd=Decimal("5000.000"),
            idempotency_key=f"gql-settle-{code}-{idx}",
            status=SettlementStatus.SETTLEMENT_CONFIRMED,
        )
        OnChainReceipt.objects.create(
            settlement=settlement,
            network="anvil",
            chain_id=31337,
            contract_address="0x1111111111111111111111111111111111111111",
            transaction_hash=f"0x{uuid.uuid4().hex}",
            block_number=100 + idx,
            transaction_status=1,
            event_name="TrancheSettled",
            confirmation_status=ChainConfirmationStatus.CONFIRMED,
            verified_at=now,
        )

    return muni


@pytest.mark.django_db
def test_graphql_requires_authentication_and_enforces_rbac_and_municipality_scope(client):
    unauth = client.post(
        "/graphql/",
        data=json.dumps({"query": NESTED_CHAIN_QUERY}),
        content_type="application/json",
    )
    assert unauth.status_code == 200
    assert unauth.json()["errors"]

    cit1 = User.objects.create_user(username="gql_c1", password="pw", role=UserRole.COOP_MEMBER)
    cit2 = User.objects.create_user(username="gql_c2", password="pw", role=UserRole.COOP_MEMBER)
    aud_tunis = User.objects.create_user(
        username="gql_aud_t", password="pw", role=UserRole.REGIONAL_AUDITOR
    )
    aud_sfax = User.objects.create_user(
        username="gql_aud_s", password="pw", role=UserRole.REGIONAL_AUDITOR
    )

    tunis = _seed_municipality_chain(
        code="TN-TUN-G1", name="Tunis", citizen=cit1, other_citizen=cit2, auditor=aud_tunis
    )
    _seed_municipality_chain(
        code="TN-SFX-G1", name="Sfax", citizen=cit1, other_citizen=cit2, auditor=aud_sfax
    )

    cit1.municipality = tunis
    cit1.save(update_fields=["municipality"])
    aud_tunis.municipality = tunis
    aud_tunis.save(update_fields=["municipality"])

    # Citizen sees ONLY Tunis, ONLY own contribution, and NO internal inspections/anomalies/agentExecutions.
    cit_resp = client.post(
        "/graphql/",
        data=json.dumps({"query": NESTED_CHAIN_QUERY}),
        content_type="application/json",
        HTTP_AUTHORIZATION=_auth_header(cit1),
    ).json()
    assert "errors" not in cit_resp
    munis = cit_resp["data"]["municipalities"]
    assert len(munis) == 1
    assert munis[0]["code"] == "TN-TUN-G1"
    prop = munis[0]["fundingRounds"][0]["proposals"][0]
    assert len(prop["contributions"]) == 1
    assert prop["project"]["agentExecutions"] == []
    ms = prop["project"]["milestones"][0]
    assert ms["inspections"] == []
    assert ms["anomalies"] == []
    assert ms["tranche"]["settlements"][0]["receipt"]["confirmationStatus"] == "CONFIRMED"

    # Regional Auditor sees ONLY Tunis, plus full inspections, anomalies, and agentExecutions.
    aud_resp = client.post(
        "/graphql/",
        data=json.dumps({"query": NESTED_CHAIN_QUERY}),
        content_type="application/json",
        HTTP_AUTHORIZATION=_auth_header(aud_tunis),
    ).json()
    assert "errors" not in aud_resp
    aud_munis = aud_resp["data"]["municipalities"]
    assert len(aud_munis) == 1
    aud_prop = aud_munis[0]["fundingRounds"][0]["proposals"][0]
    assert len(aud_prop["contributions"]) == 2
    assert len(aud_prop["project"]["agentExecutions"]) == 1
    assert aud_prop["project"]["agentExecutions"][0]["steps"][0]["nodeName"] == "triage"
    aud_ms = aud_prop["project"]["milestones"][0]
    assert len(aud_ms["inspections"]) == 1
    assert len(aud_ms["anomalies"]) == 1


@pytest.mark.django_db
def test_graphql_dataloader_prevents_n_plus_1_queries(client):
    cit1 = User.objects.create_user(username="dl_c1", password="pw", role=UserRole.COOP_MEMBER)
    cit2 = User.objects.create_user(username="dl_c2", password="pw", role=UserRole.COOP_MEMBER)
    admin = User.objects.create_user(
        username="dl_admin", password="pw", role=UserRole.NATIONAL_ADMIN
    )

    muni1 = _seed_municipality_chain(
        code="TN-DL-1", name="Ariana", citizen=cit1, other_citizen=cit2, auditor=admin, count=1
    )

    query_muni = """
    query SingleMuni($id: UUID!) {
      municipalities(municipalityId: $id) {
        id
        fundingRounds {
          proposals {
            qfAllocations { id }
            contributions { id }
            project {
              milestones {
                inspections { id }
                anomalies { id }
                tranche {
                  settlements {
                    id
                    receipt { transactionHash }
                  }
                }
              }
              agentExecutions {
                id
                steps { id }
              }
            }
          }
        }
      }
    }
    """

    with CaptureQueriesContext(connection) as ctx_n1:
        r1 = client.post(
            "/graphql/",
            data=json.dumps({"query": query_muni, "variables": {"id": str(muni1.id)}}),
            content_type="application/json",
            HTTP_AUTHORIZATION=_auth_header(admin),
        )
    assert r1.status_code == 200
    assert "errors" not in r1.json()

    muni5 = _seed_municipality_chain(
        code="TN-DL-5", name="BenArous", citizen=cit1, other_citizen=cit2, auditor=admin, count=5
    )

    with CaptureQueriesContext(connection) as ctx_n5:
        r5 = client.post(
            "/graphql/",
            data=json.dumps({"query": query_muni, "variables": {"id": str(muni5.id)}}),
            content_type="application/json",
            HTTP_AUTHORIZATION=_auth_header(admin),
        )
    assert r5.status_code == 200
    data5 = r5.json()
    assert "errors" not in data5
    assert len(data5["data"]["municipalities"][0]["fundingRounds"][0]["proposals"]) == 5

    # DataLoader batching guarantees query count stays constant for N=1 vs N=5 items.
    assert len(ctx_n5) == len(ctx_n1)
