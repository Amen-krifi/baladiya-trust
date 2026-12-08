"""DRF ViewSets and workflow endpoints for REST API v1."""

from django.db.models import Q
from rest_framework import exceptions, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.models import UserRole
from apps.accounts.permissions import (
    IsAgentService,
    IsAssignedContractorOrAuditor,
    IsHumanApprover,
    IsNationalAdmin,
    IsRegionalAuditor,
    scope_queryset_to_municipality,
    user_can_access_municipality,
)
from apps.api.filters import (
    AnomalyEventFilter,
    FundingRoundFilter,
    InspectionFilter,
    ProposalFilter,
    WorkProjectFilter,
)
from apps.api.serializers import (
    AgentDecisionSerializer,
    AgentExecutionSerializer,
    AgentRunSerializer,
    AnomalyEventSerializer,
    AnomalyReviewSerializer,
    ApprovalCreateSerializer,
    ApprovalRecordSerializer,
    BudgetEnvelopeSerializer,
    BudgetReserveSerializer,
    ContributionCreateSerializer,
    ContributionSerializer,
    FundingRoundSerializer,
    InspectionCreateSerializer,
    InspectionReviewSerializer,
    InspectionSerializer,
    MilestoneProgressSerializer,
    MilestoneSerializer,
    MilestoneVerifySerializer,
    MunicipalitySerializer,
    ProposalSerializer,
    QFAllocationBatchInputSerializer,
    QFAllocationResultSerializer,
    SettlementRecordSerializer,
    WorkProjectSerializer,
)
from apps.api.services import (
    ingest_inspection_packet,
    record_human_approval,
    record_idempotent_contribution,
)
from apps.budgeting.services import (
    QFProposalAllocationInput,
    record_qf_allocations,
    reserve_budget_for_round,
)
from apps.budgeting.models import (
    BudgetEnvelope,
    Contribution,
    FundingRound,
    Proposal,
    ProposalStatus,
)
from apps.governance.models import ApprovalRecord, AuditEvent, Municipality
from apps.integrations.contracts import (
    AgentStepInput,
    ChainReceiptInput,
    CompleteAgentExecutionInput,
    SettlementRequestInput,
    StartAgentExecutionInput,
)
from apps.integrations.models import AgentExecution, SettlementRecord
from apps.integrations.services import (
    complete_agent_execution,
    get_municipal_context,
    record_agent_step,
    record_verified_chain_receipt,
    request_settlement,
    start_agent_execution,
)
from apps.works.evidence import (
    review_inspection_record,
    validate_and_store_evidence_upload,
    verify_milestone_completion,
)
from apps.works.models import (
    AnomalyEvent,
    ContractorAssignment,
    Inspection,
    InspectionSource,
    Milestone,
    MilestoneStatus,
    WorkProject,
)


class MunicipalityViewSet(viewsets.ModelViewSet):
    """GET/POST/PATCH /api/v1/municipalities/."""

    serializer_class = MunicipalitySerializer

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsNationalAdmin()]
        if self.action in ("list", "retrieve", "metadata", None):
            return [permissions.IsAuthenticated()]
        # Custom @action endpoints keep the permission_classes declared on the action (e.g. reserve,
        # qf-allocations, calculate-qf); returning IsAuthenticated here would silently drop them.
        return super().get_permissions()

    def get_queryset(self):
        user = self.request.user
        qs = Municipality.objects.all()
        if user.role in (UserRole.NATIONAL_ADMIN, UserRole.AGENT_SERVICE):
            return qs
        if user.municipality_id is None:
            return qs.none()
        return qs.filter(id=user.municipality_id)

    @action(
        detail=True,
        methods=["get"],
        url_path="context",
        permission_classes=[permissions.IsAuthenticated],
    )
    def context(self, request, pk=None):
        muni = self.get_object()
        dto = get_municipal_context(muni.id, request.user)
        return Response(dto.model_dump(mode="json"), status=status.HTTP_200_OK)


class BudgetEnvelopeViewSet(viewsets.ModelViewSet):
    """GET/POST /api/v1/budgets/ (writes restricted to NATIONAL_ADMIN)."""

    serializer_class = BudgetEnvelopeSerializer

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsNationalAdmin()]
        if self.action in ("list", "retrieve", "metadata", None):
            return [permissions.IsAuthenticated()]
        # Custom @action endpoints keep the permission_classes declared on the action (e.g. reserve,
        # qf-allocations, calculate-qf); returning IsAuthenticated here would silently drop them.
        return super().get_permissions()

    def get_queryset(self):
        return scope_queryset_to_municipality(
            BudgetEnvelope.objects.select_related("municipality"),
            self.request.user,
        )

    @action(
        detail=True,
        methods=["post"],
        url_path="reserve",
        permission_classes=[IsNationalAdmin],
    )
    def reserve(self, request, pk=None):
        envelope = self.get_object()
        serializer = BudgetReserveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = reserve_budget_for_round(
            envelope_id=envelope.id,
            amount_tnd=serializer.validated_data["amount_tnd"],
            actor=request.user,
            reason=serializer.validated_data["reason"],
        )
        return Response(BudgetEnvelopeSerializer(updated).data, status=status.HTTP_200_OK)


class FundingRoundViewSet(viewsets.ModelViewSet):
    """GET/POST /api/v1/funding-rounds/ and POST /api/v1/funding-rounds/{id}/contributions/."""

    serializer_class = FundingRoundSerializer
    filterset_class = FundingRoundFilter
    search_fields = ("title",)

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsNationalAdmin()]
        if self.action in ("list", "retrieve", "metadata", None):
            return [permissions.IsAuthenticated()]
        # Custom @action endpoints keep the permission_classes declared on the action (e.g. reserve,
        # qf-allocations, calculate-qf); returning IsAuthenticated here would silently drop them.
        return super().get_permissions()

    def get_queryset(self):
        user = self.request.user
        qs = FundingRound.objects.select_related("municipality", "budget_envelope").prefetch_related(
            "qf_allocations"
        )
        if user.role in (UserRole.NATIONAL_ADMIN, UserRole.AGENT_SERVICE):
            return qs
        return scope_queryset_to_municipality(qs, user)

    @action(
        detail=True,
        methods=["post"],
        url_path="contributions",
        permission_classes=[permissions.IsAuthenticated],
    )
    def contributions(self, request, pk=None):
        funding_round = self.get_object()
        serializer = ContributionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        contribution, created = record_idempotent_contribution(
            funding_round_id=funding_round.id,
            proposal_id=data["proposal_id"],
            actor=request.user,
            idempotency_key=data["idempotency_key"],
            contribution_type=data["contribution_type"],
            amount_tnd=data["amount_tnd"],
            support_weight=data["support_weight"],
            credential_ref_id=data.get("credential_ref_id"),
            nullifier_hash=data.get("nullifier_hash", ""),
        )
        return Response(
            ContributionSerializer(contribution).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @action(
        detail=True,
        methods=["post"],
        url_path="qf-allocations",
        permission_classes=[(IsRegionalAuditor | IsAgentService)],
    )
    def qf_allocations(self, request, pk=None):
        funding_round = self.get_object()
        serializer = QFAllocationBatchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        items = [
            QFProposalAllocationInput(
                proposal_id=item["proposal_id"],
                qf_score=item["qf_score"],
                raw_matching_amount_tnd=item["raw_matching_amount_tnd"],
                allocated_matching_tnd=item["allocated_matching_tnd"],
            )
            for item in data["allocations"]
        ]
        results = record_qf_allocations(
            funding_round_id=funding_round.id,
            formula_version=data["formula_version"],
            allocations=items,
            actor=request.user,
            agent_execution_id=data.get("agent_execution_id"),
        )
        return Response(
            QFAllocationResultSerializer(results, many=True).data,
            status=status.HTTP_200_OK,
        )


    @action(
        detail=True,
        methods=["get"],
        url_path="summary",
        permission_classes=[permissions.IsAuthenticated],
    )
    def summary(self, request, pk=None):
        """Per-proposal totals of a round for its municipality (citizens included): contributors, eligible
        contributions, the stored QF result and a live ESTIMATE from Person B's engine (nothing is saved).
        No participant identity is returned; risk flags and rejected rows are for staff only."""
        from django.db.models import Count, Sum

        from agent.skills.quadratic_funding_math import QuadraticFundingMathSkill
        from apps.budgeting.models import QFAllocationResult
        from apps.works.models import AnomalyEvent

        funding_round = self.get_object()
        staff = request.user.role in (UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN)
        contributions = Contribution.objects.filter(funding_round=funding_round)
        eligible = contributions.filter(eligibility_status="ELIGIBLE")
        agg = {r["proposal_id"]: r for r in eligible.values("proposal_id").annotate(
            n=Count("participant_id", distinct=True), total=Sum("amount_tnd"))}
        stored = {}
        for r in QFAllocationResult.objects.filter(funding_round=funding_round).order_by("calculated_at"):
            stored[r.proposal_id] = r  # latest wins
        rows = [{"participant_id": str(c.participant_id), "proposal_id": str(c.proposal_id),
                 "amount_tnd": str(c.amount_tnd), "support_weight": str(c.support_weight),
                 "contribution_type": c.contribution_type, "eligibility_status": c.eligibility_status}
                for c in contributions.order_by("created_at", "id")]
        estimate = QuadraticFundingMathSkill().execute(
            rows, float(funding_round.matching_pool_tnd), rules_config=funding_round.rules_config or {},
        ) if rows else {"allocations": [], "rejected": []}
        est = {a["proposal_id"]: a for a in estimate["allocations"]}
        proposals = Proposal.objects.filter(funding_round=funding_round).exclude(status__in=("REJECTED", "ARCHIVED"))
        out = []
        for p in proposals.order_by("created_at"):
            a, s_ = agg.get(p.id, {}), stored.get(p.id)
            out.append({
                "proposal_id": str(p.id), "title": p.title, "category": p.category, "status": p.status,
                "contributors": a.get("n", 0), "contributions_tnd": str(a.get("total") or 0),
                "estimated_matching_tnd": (est.get(str(p.id)) or {}).get("allocated_matching_tnd", "0"),
                "allocated_matching_tnd": str(s_.allocated_matching_tnd) if s_ else None,
            })
        body = {"round_id": str(funding_round.id), "status": funding_round.status,
                "matching_pool_tnd": str(funding_round.matching_pool_tnd), "proposals": out,
                "contributors": eligible.values("participant_id").distinct().count(),
                "calculated": bool(stored)}
        if staff:
            flags = AnomalyEvent.objects.filter(funding_round=funding_round)
            body["risk_flags"] = [{"anomaly_type": f.anomaly_type, "severity": f.severity, "score": str(f.score),
                                   "review_status": f.review_status, "explanation": f.explanation,
                                   "detected_at": f.detected_at} for f in flags]
            body["rejected"] = [{k: v for k, v in r.items() if k != "participant_id"}
                                for r in estimate.get("rejected", [])]
        return Response(body)

    @action(
        detail=True,
        methods=["post"],
        url_path="calculate-qf",
        permission_classes=[IsHumanApprover],
    )
    def calculate_qf(self, request, pk=None):
        """Run Person B's QuadraticFundingMathSkill on the round's real contributions and store the result.

        The numbers are then re-checked by record_qf_allocations (deterministic Decimal arithmetic, pool and
        budget caps), so the stored result is exactly what the formula gives on the database contributions.
        """
        from decimal import Decimal

        from agent.skills.quadratic_funding_math import QuadraticFundingMathSkill

        funding_round = self.get_object()
        rows = [
            {
                "participant_id": str(c.participant_id),
                "proposal_id": str(c.proposal_id),
                "amount_tnd": str(c.amount_tnd),
                "support_weight": str(c.support_weight),
                "contribution_type": c.contribution_type,
                "eligibility_status": c.eligibility_status,
            }
            for c in Contribution.objects.filter(funding_round=funding_round).order_by("created_at", "id")
        ]
        result = QuadraticFundingMathSkill().execute(
            rows, float(funding_round.matching_pool_tnd), rules_config=funding_round.rules_config or {}
        )
        if not result["allocations"]:
            raise exceptions.ValidationError(
                {"detail": "No eligible monetary contribution yet: there is nothing to calculate."}
            )
        items = [
            QFProposalAllocationInput(
                proposal_id=a["proposal_id"],
                qf_score=Decimal(a["qf_score"]),
                raw_matching_amount_tnd=Decimal(a["raw_matching_amount_tnd"]),
                allocated_matching_tnd=Decimal(a["allocated_matching_tnd"]),
            )
            for a in result["allocations"]
        ]
        results = record_qf_allocations(
            funding_round_id=funding_round.id,
            formula_version=result["formula_version"],
            allocations=items,
            actor=request.user,
        )
        return Response(
            {
                "allocations": QFAllocationResultSerializer(results, many=True).data,
                "n_accepted": result["n_accepted"],
                "rejected": result["rejected"],
                "total_allocated_tnd": result["total_allocated_tnd"],
                "unallocated_tnd": result["unallocated_tnd"],
            },
            status=status.HTTP_200_OK,
        )


class ContributionViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /api/v1/contributions/ (scoped to municipality; citizens see own unless auditor/admin)."""

    serializer_class = ContributionSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        qs = scope_queryset_to_municipality(
            Contribution.objects.select_related("funding_round", "proposal"),
            user,
            municipality_field="funding_round__municipality_id",
        )
        if user.role == UserRole.COOP_MEMBER:
            return qs.filter(participant=user)
        return qs


class ProposalViewSet(viewsets.ModelViewSet):
    """GET/POST/PATCH/DELETE /api/v1/proposals/ with owner, status, and municipality guards."""

    serializer_class = ProposalSerializer
    filterset_class = ProposalFilter
    search_fields = ("title", "description", "worksite_label")
    ordering_fields = ("created_at", "estimated_cost_tnd", "status")
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return scope_queryset_to_municipality(
            Proposal.objects.select_related("municipality", "funding_round", "cluster", "submitter"),
            self.request.user,
        )

    def perform_create(self, serializer):
        user = self.request.user
        if user.role == UserRole.NATIONAL_ADMIN:
            raw_muni = self.request.data.get("municipality")
            if not raw_muni:
                raise exceptions.ValidationError(
                    {"municipality": "NATIONAL_ADMIN must specify municipality."}
                )
            municipality = Municipality.objects.filter(id=raw_muni, is_active=True).first()
            if municipality is None:
                raise exceptions.ValidationError({"municipality": "Active municipality not found."})
        else:
            if user.municipality is None:
                raise exceptions.PermissionDenied("User is not assigned to any municipality.")
            # Never trust client-supplied municipality_id for scoped users.
            municipality = user.municipality

        funding_round = serializer.validated_data.get("funding_round")
        if funding_round and funding_round.municipality_id != municipality.id:
            raise exceptions.ValidationError(
                {"funding_round": "Funding round belongs to a different municipality."}
            )

        serializer.save(
            municipality=municipality,
            submitter=user,
            status=ProposalStatus.SUBMITTED,
        )

    def _check_owner_and_editable_status(self, instance: Proposal) -> None:
        user = self.request.user
        if user.role == UserRole.NATIONAL_ADMIN:
            return
        if instance.submitter_id != user.id:
            raise exceptions.PermissionDenied("Only the proposal submitter may modify it.")
        if instance.status not in (ProposalStatus.DRAFT, ProposalStatus.SUBMITTED):
            raise exceptions.PermissionDenied(
                f"Proposals in status {instance.status} can no longer be edited or deleted."
            )

    def perform_update(self, serializer):
        self._check_owner_and_editable_status(self.get_object())
        serializer.save()

    @action(detail=True, methods=["post"], url_path="attachment")
    def attachment(self, request, pk=None):
        """POST /api/v1/proposals/{id}/attachment/ (multipart 'file'): the submitter adds one photo/PDF.

        Same validation as inspection evidence (size, extension, MIME, SHA-256, UUID file name); only the
        stored reference and digest are kept in evidence_refs. At most 3 attachments per proposal."""
        from apps.works.evidence import validate_and_store_evidence_upload

        proposal = self.get_object()
        self._check_owner_and_editable_status(proposal)
        if len(proposal.evidence_refs or []) >= 3:
            raise exceptions.ValidationError({"file": "A proposal can have at most 3 attachments."})
        stored = validate_and_store_evidence_upload(request.FILES.get("file"), actor=request.user)
        ref = {"evidence_ref": stored["evidence_ref"], "evidence_hash": stored["evidence_hash"],
               "content_type": stored["content_type"], "size_bytes": stored["size_bytes"]}
        proposal.evidence_refs = list(proposal.evidence_refs or []) + [ref]
        proposal.save(update_fields=["evidence_refs", "updated_at"])
        return Response(ref, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        self._check_owner_and_editable_status(instance)
        instance.delete()


class WorkProjectViewSet(viewsets.ModelViewSet):
    """GET /api/v1/projects/ (scoped read; creation/updates limited to NATIONAL_ADMIN)."""

    serializer_class = WorkProjectSerializer
    filterset_class = WorkProjectFilter
    search_fields = ("title", "contractor_name")

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsNationalAdmin()]
        if self.action in ("list", "retrieve", "metadata", None):
            return [permissions.IsAuthenticated()]
        # Custom @action endpoints keep the permission_classes declared on the action (e.g. reserve,
        # qf-allocations, calculate-qf); returning IsAuthenticated here would silently drop them.
        return super().get_permissions()

    def get_queryset(self):
        return scope_queryset_to_municipality(
            WorkProject.objects.select_related("municipality", "proposal", "budget_envelope")
            .prefetch_related("milestones__tranche"),
            self.request.user,
        )

    @action(detail=False, methods=["get"], url_path="assigned", permission_classes=[permissions.IsAuthenticated])
    def assigned(self, request):
        """GET /api/v1/projects/assigned/ — projects the signed-in contractor is explicitly assigned to
        (contractor_user or an active ContractorAssignment). Empty for everyone else."""
        from apps.works.models import ContractorAssignment

        user = request.user
        if not user.is_contractor:
            return Response([])
        assigned_ids = ContractorAssignment.objects.filter(user=user, is_active=True).values_list("project_id", flat=True)
        projects = (WorkProject.objects.select_related("municipality", "proposal", "budget_envelope")
                    .prefetch_related("milestones__tranche")
                    .filter(Q(contractor_user=user) | Q(id__in=assigned_ids)).distinct().order_by("title"))
        return Response(WorkProjectSerializer(projects, many=True, context={"request": request}).data)


class MilestoneViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /api/v1/milestones/ and POST /api/v1/milestones/{id}/submit-progress/."""

    serializer_class = MilestoneSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return scope_queryset_to_municipality(
            Milestone.objects.select_related("project", "project__municipality", "tranche"),
            self.request.user,
            municipality_field="project__municipality_id",
        )

    @action(
        detail=True,
        methods=["post"],
        url_path="submit-progress",
        permission_classes=[IsAssignedContractorOrAuditor],
    )
    def submit_progress(self, request, pk=None):
        milestone = self.get_object()
        self.check_object_permissions(request, milestone)
        if milestone.status == MilestoneStatus.VERIFIED:
            # A human already verified it (and it may back a payment): progress can no longer be rewritten.
            return Response({"detail": "This milestone is already verified; its progress can no longer change."},
                            status=status.HTTP_400_BAD_REQUEST)
        serializer = MilestoneProgressSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pct = serializer.validated_data["completion_percentage"]

        milestone.completion_percentage = pct
        milestone.status = MilestoneStatus.EVIDENCE_SUBMITTED
        milestone.save(update_fields=["completion_percentage", "status", "updated_at"])
        return Response(MilestoneSerializer(milestone).data, status=status.HTTP_200_OK)

    @action(
        detail=True,
        methods=["post"],
        url_path="verify",
        permission_classes=[IsHumanApprover],
    )
    def verify(self, request, pk=None):
        milestone = self.get_object()
        self.check_object_permissions(request, milestone)
        serializer = MilestoneVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = verify_milestone_completion(
            milestone_id=milestone.id,
            decision_status=serializer.validated_data["status"],
            actor=request.user,
            reason=serializer.validated_data["reason"],
        )
        return Response(MilestoneSerializer(updated).data, status=status.HTTP_200_OK)


class InspectionViewSet(viewsets.ModelViewSet):
    """GET/POST /api/v1/inspections/ using the same validation/persistence service as gRPC."""

    http_method_names = ["get", "post", "head", "options"]
    filterset_class = InspectionFilter

    def get_serializer_class(self):
        if self.action == "create":
            return InspectionCreateSerializer
        return InspectionSerializer

    def get_queryset(self):
        return scope_queryset_to_municipality(
            Inspection.objects.select_related("municipality", "project", "milestone"),
            self.request.user,
        )

    def create(self, request, *args, **kwargs):
        user = request.user
        serializer = InspectionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        project_id = data["project_id"]
        allowed = user.role in (
            UserRole.REGIONAL_AUDITOR,
            UserRole.NATIONAL_ADMIN,
            UserRole.AGENT_SERVICE,
        )
        if not allowed and user.is_contractor:
            allowed = ContractorAssignment.objects.filter(
                project_id=project_id,
                user=user,
                can_submit_inspections=True,
                is_active=True,
            ).exists()
        if not allowed:
            raise exceptions.PermissionDenied(
                "Only authorized inspectors, auditors, or service accounts may submit inspections."
            )

        inspection, created = ingest_inspection_packet(
            event_id=data["event_id"],
            project_id=project_id,
            milestone_id=data["milestone_id"],
            captured_at=data["captured_at"],
            latitude=data["latitude"],
            longitude=data["longitude"],
            gps_accuracy_m=data.get("gps_accuracy_m"),
            progress_percentage=data["progress_percentage"],
            evidence_ref=data["evidence_ref"],
            evidence_hash=data["evidence_hash"],
            source=data.get("source", InspectionSource.REST),
            actor=user,
        )
        return Response(
            InspectionSerializer(inspection).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @action(
        detail=False,
        methods=["post"],
        url_path="upload-evidence",
        permission_classes=[permissions.IsAuthenticated],
    )
    def upload_evidence(self, request):
        user = request.user
        if user.role == UserRole.COOP_MEMBER and not user.is_contractor:
            raise exceptions.PermissionDenied(
                "Only contractors, auditors, admins, or service accounts may upload inspection evidence."
            )
        result = validate_and_store_evidence_upload(request.FILES.get("file"), actor=user)
        return Response(result, status=status.HTTP_201_CREATED)

    @action(
        detail=True,
        methods=["post"],
        url_path="review",
        permission_classes=[IsRegionalAuditor],
    )
    def review(self, request, pk=None):
        inspection = self.get_object()
        self.check_object_permissions(request, inspection)
        serializer = InspectionReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = review_inspection_record(
            inspection_id=inspection.id,
            review_status=serializer.validated_data["review_status"],
            actor=request.user,
            reason=serializer.validated_data["reason"],
        )
        return Response(InspectionSerializer(updated).data, status=status.HTTP_200_OK)


class AnomalyEventViewSet(viewsets.ModelViewSet):
    """GET/POST /api/v1/anomalies/ and POST /api/v1/anomalies/{id}/review/."""

    http_method_names = ["get", "post", "head", "options"]
    serializer_class = AnomalyEventSerializer
    filterset_class = AnomalyEventFilter

    def get_permissions(self):
        if self.action == "review":
            return [IsRegionalAuditor()]
        if self.action == "create":
            return [(IsRegionalAuditor | IsAgentService)()]
        return [(IsRegionalAuditor | IsAgentService)()]

    def get_queryset(self):
        user = self.request.user
        qs = AnomalyEvent.objects.select_related("municipality", "project", "milestone")
        if user.role in (UserRole.NATIONAL_ADMIN, UserRole.AGENT_SERVICE):
            return qs
        return scope_queryset_to_municipality(qs, user)

    def perform_create(self, serializer):
        project = serializer.validated_data.get("project")
        funding_round = serializer.validated_data.get("funding_round")
        municipality = project.municipality if project is not None else funding_round.municipality

        user = self.request.user
        if user.role != UserRole.AGENT_SERVICE and not user_can_access_municipality(
            user, municipality.id
        ):
            raise exceptions.PermissionDenied("Cross-municipality anomaly write forbidden.")
        serializer.save(municipality=municipality)

    @action(
        detail=True,
        methods=["post"],
        url_path="review",
        permission_classes=[IsRegionalAuditor],
    )
    def review(self, request, pk=None):
        anomaly = self.get_object()
        self.check_object_permissions(request, anomaly)
        serializer = AnomalyReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        before = {"review_status": anomaly.review_status}
        anomaly.review_status = serializer.validated_data["review_status"]
        anomaly.reviewed_by = request.user
        anomaly.save(update_fields=["review_status", "reviewed_by", "updated_at"])

        AuditEvent.objects.create(
            municipality=anomaly.municipality,
            actor=request.user,
            actor_role=request.user.role,
            action="ANOMALY_REVIEWED",
            target_type="ANOMALY",
            target_id=str(anomaly.id),
            before_state=before,
            after_state={"review_status": anomaly.review_status},
        )
        return Response(AnomalyEventSerializer(anomaly).data, status=status.HTTP_200_OK)


class AgentExecutionViewSet(viewsets.ReadOnlyModelViewSet):
    """GET/POST /api/v1/agent-executions/, step/completion service actions, and run/decide (Person B)."""

    serializer_class = AgentExecutionSerializer
    permission_classes = [(IsRegionalAuditor | IsAgentService)]

    def get_queryset(self):
        user = self.request.user
        qs = AgentExecution.objects.select_related("municipality").prefetch_related("steps")
        if user.role in (UserRole.NATIONAL_ADMIN, UserRole.AGENT_SERVICE):
            return qs
        return scope_queryset_to_municipality(qs, user)

    def create(self, request, *args, **kwargs):
        dto = start_agent_execution(StartAgentExecutionInput(**request.data), request.user)
        return Response(dto.model_dump(mode="json"), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="steps")
    def steps(self, request, pk=None):
        execution = self.get_object()
        payload = {**request.data, "agent_execution_id": execution.id}
        dto = record_agent_step(AgentStepInput(**payload), request.user)
        return Response(dto.model_dump(mode="json"), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="complete")
    def complete(self, request, pk=None):
        execution = self.get_object()
        payload = {**request.data, "agent_execution_id": execution.id}
        dto = complete_agent_execution(CompleteAgentExecutionInput(**payload), request.user)
        return Response(dto.model_dump(mode="json"), status=status.HTTP_200_OK)

    # ---- Person B: drive the LangGraph agent from the API (human-in-the-loop) ----------------------
    @action(detail=False, methods=["post"], url_path="run", permission_classes=[IsRegionalAuditor])
    def run(self, request):
        """POST /api/v1/agent-executions/run/ — start the agent; it recommends and pauses for a human.

        Allowed: REGIONAL_AUDITOR (own municipality) or NATIONAL_ADMIN. The run itself acts as
        AGENT_SERVICE and can never approve anything.
        """
        serializer = AgentRunSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        from agent.service import run_agent, target_municipality_code  # heavy imports: load on first use

        try:
            code = data.get("municipality_code") or target_municipality_code(
                data["trigger_type"], data.get("target_id"))
        except ValueError as exc:
            raise exceptions.NotFound(str(exc))
        user = request.user
        if user.role != UserRole.NATIONAL_ADMIN:
            own = getattr(user.municipality, "code", None)
            if not own or own.upper() != str(code).upper():
                raise exceptions.PermissionDenied("You can only run the agent for your own municipality.")
        try:
            out = run_agent(data["trigger_type"], data.get("target_id"), code, data.get("citizen_text"))
        except ValueError as exc:
            raise exceptions.ValidationError({"detail": str(exc)})
        return Response(out, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="decide", permission_classes=[IsRegionalAuditor])
    def decide(self, request, pk=None):
        """POST /api/v1/agent-executions/{id}/decide/ — a HUMAN approves or rejects a paused run.

        For a tranche, APPROVED creates Person A's ApprovalRecord and a SETTLEMENT_PENDING record.
        """
        execution = self.get_object()  # municipality scoping (404 outside the auditor's municipality)
        serializer = AgentDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        from agent.service import decide as agent_decide

        try:
            out = agent_decide(execution.thread_id, request.user, data["decision"], data["reason"],
                               data.get("approved_amount_tnd"))
        except PermissionError as exc:
            raise exceptions.PermissionDenied(str(exc))
        except ValueError as exc:
            if "not waiting" in str(exc):
                return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
            raise exceptions.ValidationError({"detail": str(exc)})
        return Response(out, status=status.HTTP_200_OK)


class ApprovalRecordViewSet(viewsets.ModelViewSet):
    """GET/POST /api/v1/approvals/ — Explicit human approval gate."""

    http_method_names = ["get", "post", "head", "options"]

    def get_permissions(self):
        if self.action == "create":
            return [IsHumanApprover()]
        return [IsRegionalAuditor()]

    def get_serializer_class(self):
        if self.action == "create":
            return ApprovalCreateSerializer
        return ApprovalRecordSerializer

    def get_queryset(self):
        return scope_queryset_to_municipality(
            ApprovalRecord.objects.select_related("municipality", "approver"),
            self.request.user,
        )

    def create(self, request, *args, **kwargs):
        serializer = ApprovalCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        approval = record_human_approval(
            actor=request.user,
            target_type=data["target_type"],
            target_id=data["target_id"],
            decision=data["decision"],
            reason=data["reason"],
            approved_amount_tnd=data.get("approved_amount_tnd"),
            agent_execution_id=data.get("agent_execution_id"),
        )
        return Response(ApprovalRecordSerializer(approval).data, status=status.HTTP_201_CREATED)


class SettlementRecordViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /api/v1/settlements/, POST /request/, and POST /{id}/receipt/."""

    serializer_class = SettlementRecordSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        qs = SettlementRecord.objects.select_related(
            "municipality", "project", "milestone", "tranche", "receipt"
        )
        if user.role in (UserRole.NATIONAL_ADMIN, UserRole.AGENT_SERVICE):
            return qs
        return scope_queryset_to_municipality(qs, user)

    @action(
        detail=False,
        methods=["post"],
        url_path="request",
        permission_classes=[(IsRegionalAuditor | IsAgentService)],
    )
    def request_settlement_action(self, request):
        dto = request_settlement(SettlementRequestInput(**request.data), request.user)
        return Response(dto.model_dump(mode="json"), status=status.HTTP_201_CREATED)

    @action(
        detail=True,
        methods=["post"],
        url_path="receipt",
        permission_classes=[(IsRegionalAuditor | IsAgentService)],
    )
    def record_receipt(self, request, pk=None):
        settlement = self.get_object()
        payload = {**request.data, "settlement_id": settlement.id}
        dto = record_verified_chain_receipt(ChainReceiptInput(**payload), request.user)
        return Response(dto.model_dump(mode="json"), status=status.HTTP_200_OK)
