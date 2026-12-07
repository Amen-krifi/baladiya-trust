"""URL router for REST API v1 (/api/v1/)."""

from django.urls import path
from rest_framework.routers import DefaultRouter

from apps.api.public_views import PublicProjectListView
from apps.chain.views import (
    CredentialIssueView,
    MyCredentialView,
    ParticipateView,
    SettleTrancheView,
    VerifySettlementView,
)

from apps.api.views import (
    AgentExecutionViewSet,
    AnomalyEventViewSet,
    ApprovalRecordViewSet,
    BudgetEnvelopeViewSet,
    ContributionViewSet,
    FundingRoundViewSet,
    InspectionViewSet,
    MilestoneViewSet,
    MunicipalityViewSet,
    ProposalViewSet,
    SettlementRecordViewSet,
    WorkProjectViewSet,
)

router = DefaultRouter()
router.register("municipalities", MunicipalityViewSet, basename="municipality")
router.register("budgets", BudgetEnvelopeViewSet, basename="budget")
router.register("funding-rounds", FundingRoundViewSet, basename="funding-round")
router.register("contributions", ContributionViewSet, basename="contribution")
router.register("proposals", ProposalViewSet, basename="proposal")
router.register("projects", WorkProjectViewSet, basename="project")
router.register("milestones", MilestoneViewSet, basename="milestone")
router.register("inspections", InspectionViewSet, basename="inspection")
router.register("anomalies", AnomalyEventViewSet, basename="anomaly")
router.register("agent-executions", AgentExecutionViewSet, basename="agent-execution")
router.register("approvals", ApprovalRecordViewSet, basename="approval")
router.register("settlements", SettlementRecordViewSet, basename="settlement")

urlpatterns = [
    path("public/projects/", PublicProjectListView.as_view(), name="public-projects"),
    path("chain/credentials/", CredentialIssueView.as_view(), name="chain-credential-issue"),
    path("chain/credentials/mine/", MyCredentialView.as_view(), name="chain-credential-mine"),
    path("chain/participate/", ParticipateView.as_view(), name="chain-participate"),
    path("chain/settlements/", SettleTrancheView.as_view(), name="chain-settle"),
    path("chain/settlements/<uuid:settlement_id>/verify/", VerifySettlementView.as_view(), name="chain-verify"),
] + router.urls
