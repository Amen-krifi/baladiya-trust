"""URL router for REST API v1 (/api/v1/)."""

from rest_framework.routers import DefaultRouter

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

urlpatterns = router.urls
