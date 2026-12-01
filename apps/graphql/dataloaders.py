"""Request-scoped batching DataLoaders preventing N+1 SQL queries across nested graphs."""

from collections import defaultdict
from typing import Callable, Generic, TypeVar
import uuid

from apps.budgeting.models import (
    BudgetEnvelope,
    Contribution,
    FundingRound,
    Proposal,
    QFAllocationResult,
)
from apps.integrations.models import AgentExecution, SettlementRecord
from apps.works.models import AnomalyEvent, Inspection, Milestone, Tranche, WorkProject

K = TypeVar("K")
V = TypeVar("V")


class BatchDataLoader(Generic[K, V]):
    """
    Request-scoped synchronous batching DataLoader.

    Sibling parent resolvers enqueue all returned IDs onto child loaders; on first
    child field access, all queued keys are fetched in one SQL `IN (...)` query and
    cached for the remainder of the GraphQL request, guaranteeing O(1) queries per
    relation depth without spawning extra asyncio event loops under WSGI/tests.
    """

    def __init__(self, load_fn: Callable[[list[K]], list[V]]) -> None:
        self._load_fn = load_fn
        self._pending: list[K] = []
        self._pending_set: set[K] = set()
        self._cache: dict[K, V] = {}

    def enqueue_many(self, keys: list[K]) -> None:
        for key in keys:
            if key not in self._cache and key not in self._pending_set:
                self._pending.append(key)
                self._pending_set.add(key)

    def load(self, key: K) -> V:
        if key in self._cache:
            return self._cache[key]

        if key not in self._pending_set:
            self._pending.append(key)
            self._pending_set.add(key)

        batch_keys = self._pending
        self._pending = []
        self._pending_set = set()

        values = self._load_fn(batch_keys)
        for k, v in zip(batch_keys, values, strict=True):
            self._cache[k] = v
        return self._cache[key]

    def cached_values(self) -> list[V]:
        return list(self._cache.values())


def _group_by_fk(queryset, fk_attr: str, keys: list[uuid.UUID]) -> list[list]:
    grouped: dict[uuid.UUID, list] = defaultdict(list)
    for obj in queryset:
        grouped[getattr(obj, fk_attr)].append(obj)
    return [grouped.get(k, []) for k in keys]


def _map_by_fk(queryset, fk_attr: str, keys: list[uuid.UUID]) -> list:
    mapping = {getattr(obj, fk_attr): obj for obj in queryset}
    return [mapping.get(k) for k in keys]


def _load_budgets_by_municipality(keys: list[uuid.UUID]):
    qs = BudgetEnvelope.objects.filter(municipality_id__in=keys).order_by("-fiscal_year")
    return _group_by_fk(qs, "municipality_id", keys)


def _load_rounds_by_municipality(keys: list[uuid.UUID]):
    qs = FundingRound.objects.filter(municipality_id__in=keys).order_by("-starts_at")
    return _group_by_fk(qs, "municipality_id", keys)


def _load_proposals_by_round(keys: list[uuid.UUID]):
    qs = Proposal.objects.filter(funding_round_id__in=keys).order_by("-created_at")
    return _group_by_fk(qs, "funding_round_id", keys)


def _load_proposals_by_municipality(keys: list[uuid.UUID]):
    qs = Proposal.objects.filter(municipality_id__in=keys).order_by("-created_at")
    return _group_by_fk(qs, "municipality_id", keys)


def _load_contributions_by_proposal(keys: list[uuid.UUID]):
    qs = Contribution.objects.filter(proposal_id__in=keys).order_by("-created_at")
    return _group_by_fk(qs, "proposal_id", keys)


def _load_qf_by_proposal(keys: list[uuid.UUID]):
    qs = QFAllocationResult.objects.filter(proposal_id__in=keys).order_by("-calculated_at")
    return _group_by_fk(qs, "proposal_id", keys)


def _load_project_by_proposal(keys: list[uuid.UUID]):
    qs = WorkProject.objects.filter(proposal_id__in=keys)
    return _map_by_fk(qs, "proposal_id", keys)


def _load_milestones_by_project(keys: list[uuid.UUID]):
    qs = Milestone.objects.filter(project_id__in=keys).order_by("sequence_number")
    return _group_by_fk(qs, "project_id", keys)


def _load_tranche_by_milestone(keys: list[uuid.UUID]):
    qs = Tranche.objects.filter(milestone_id__in=keys)
    return _map_by_fk(qs, "milestone_id", keys)


def _load_inspections_by_milestone(keys: list[uuid.UUID]):
    qs = Inspection.objects.filter(milestone_id__in=keys).order_by("-captured_at")
    return _group_by_fk(qs, "milestone_id", keys)


def _load_anomalies_by_milestone(keys: list[uuid.UUID]):
    qs = AnomalyEvent.objects.filter(milestone_id__in=keys).order_by("-detected_at")
    return _group_by_fk(qs, "milestone_id", keys)


def _load_anomalies_by_project(keys: list[uuid.UUID]):
    qs = AnomalyEvent.objects.filter(project_id__in=keys).order_by("-detected_at")
    return _group_by_fk(qs, "project_id", keys)


def _load_anomalies_by_round(keys: list[uuid.UUID]):
    qs = AnomalyEvent.objects.filter(funding_round_id__in=keys).order_by("-detected_at")
    return _group_by_fk(qs, "funding_round_id", keys)


def _load_agent_executions_by_target(keys: list[uuid.UUID]):
    qs = (
        AgentExecution.objects.filter(target_id__in=keys)
        .prefetch_related("steps")
        .order_by("-started_at")
    )
    return _group_by_fk(qs, "target_id", keys)


def _load_settlements_by_tranche(keys: list[uuid.UUID]):
    qs = (
        SettlementRecord.objects.filter(tranche_id__in=keys)
        .select_related("receipt")
        .order_by("-created_at")
    )
    return _group_by_fk(qs, "tranche_id", keys)


class BaladiyaDataLoaders:
    """Request-scoped registry of batching DataLoaders for the nested GraphQL hierarchy."""

    def __init__(self) -> None:
        self.budgets_by_municipality = BatchDataLoader(_load_budgets_by_municipality)
        self.rounds_by_municipality = BatchDataLoader(_load_rounds_by_municipality)
        self.proposals_by_round = BatchDataLoader(_load_proposals_by_round)
        self.proposals_by_municipality = BatchDataLoader(_load_proposals_by_municipality)
        self.contributions_by_proposal = BatchDataLoader(_load_contributions_by_proposal)
        self.qf_by_proposal = BatchDataLoader(_load_qf_by_proposal)
        self.project_by_proposal = BatchDataLoader(_load_project_by_proposal)
        self.milestones_by_project = BatchDataLoader(_load_milestones_by_project)
        self.tranche_by_milestone = BatchDataLoader(_load_tranche_by_milestone)
        self.inspections_by_milestone = BatchDataLoader(_load_inspections_by_milestone)
        self.anomalies_by_milestone = BatchDataLoader(_load_anomalies_by_milestone)
        self.anomalies_by_project = BatchDataLoader(_load_anomalies_by_project)
        self.anomalies_by_round = BatchDataLoader(_load_anomalies_by_round)
        self.agent_executions_by_target = BatchDataLoader(_load_agent_executions_by_target)
        self.settlements_by_tranche = BatchDataLoader(_load_settlements_by_tranche)

    def prime_municipalities(self, municipality_ids: list[uuid.UUID]) -> None:
        self.budgets_by_municipality.enqueue_many(municipality_ids)
        self.rounds_by_municipality.enqueue_many(municipality_ids)
        self.proposals_by_municipality.enqueue_many(municipality_ids)

    def prime_rounds(self, round_ids: list[uuid.UUID]) -> None:
        self.proposals_by_round.enqueue_many(round_ids)
        self.anomalies_by_round.enqueue_many(round_ids)

    def prime_proposals(self, proposal_ids: list[uuid.UUID]) -> None:
        self.contributions_by_proposal.enqueue_many(proposal_ids)
        self.qf_by_proposal.enqueue_many(proposal_ids)
        self.project_by_proposal.enqueue_many(proposal_ids)
        self.agent_executions_by_target.enqueue_many(proposal_ids)

    def prime_projects(self, project_ids: list[uuid.UUID]) -> None:
        self.milestones_by_project.enqueue_many(project_ids)
        self.anomalies_by_project.enqueue_many(project_ids)
        self.agent_executions_by_target.enqueue_many(project_ids)

    def prime_milestones(self, milestone_ids: list[uuid.UUID]) -> None:
        self.tranche_by_milestone.enqueue_many(milestone_ids)
        self.inspections_by_milestone.enqueue_many(milestone_ids)
        self.anomalies_by_milestone.enqueue_many(milestone_ids)

    def prime_tranches(self, tranche_ids: list[uuid.UUID]) -> None:
        self.settlements_by_tranche.enqueue_many(tranche_ids)
