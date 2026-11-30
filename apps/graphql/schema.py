"""Strawberry GraphQL root Query schema enforcing REST-equivalent RBAC & scoping."""

from typing import Optional
import uuid

import strawberry
from strawberry.types import Info

from apps.accounts.permissions import scope_queryset_to_municipality
from apps.budgeting.models import FundingRound, Proposal
from apps.governance.models import Municipality
from apps.graphql.types import (
    FundingRoundType,
    MunicipalityType,
    ProposalType,
    WorkProjectType,
)
from apps.works.models import WorkProject


def _require_authenticated_user(info: Info):
    user = info.context.get("user")
    if not user or not user.is_authenticated:
        raise PermissionError("Authentication required for GraphQL queries.")
    return user


@strawberry.type
class Query:
    @strawberry.field
    def municipalities(
        self,
        info: Info,
        municipality_id: Optional[uuid.UUID] = None,
        governorate: Optional[str] = None,
    ) -> list[MunicipalityType]:
        user = _require_authenticated_user(info)
        qs = scope_queryset_to_municipality(
            Municipality.objects.all(), user, municipality_field="id"
        )
        if municipality_id is not None:
            qs = qs.filter(id=municipality_id)
        if governorate:
            qs = qs.filter(governorate__iexact=governorate)
        rows = list(qs)
        info.context["loaders"].prime_municipalities([m.id for m in rows])
        return [MunicipalityType.from_model(m) for m in rows]

    @strawberry.field
    def funding_rounds(
        self,
        info: Info,
        municipality_id: Optional[uuid.UUID] = None,
        status: Optional[str] = None,
    ) -> list[FundingRoundType]:
        user = _require_authenticated_user(info)
        qs = scope_queryset_to_municipality(FundingRound.objects.all(), user)
        if municipality_id is not None:
            qs = qs.filter(municipality_id=municipality_id)
        if status:
            qs = qs.filter(status=status)
        rows = list(qs)
        info.context["loaders"].prime_rounds([r.id for r in rows])
        return [FundingRoundType.from_model(r) for r in rows]

    @strawberry.field
    def proposals(
        self,
        info: Info,
        municipality_id: Optional[uuid.UUID] = None,
        status: Optional[str] = None,
    ) -> list[ProposalType]:
        user = _require_authenticated_user(info)
        qs = scope_queryset_to_municipality(Proposal.objects.all(), user)
        if municipality_id is not None:
            qs = qs.filter(municipality_id=municipality_id)
        if status:
            qs = qs.filter(status=status)
        rows = list(qs)
        info.context["loaders"].prime_proposals([p.id for p in rows])
        return [ProposalType.from_model(p) for p in rows]

    @strawberry.field
    def projects(
        self,
        info: Info,
        municipality_id: Optional[uuid.UUID] = None,
    ) -> list[WorkProjectType]:
        user = _require_authenticated_user(info)
        qs = scope_queryset_to_municipality(WorkProject.objects.all(), user)
        if municipality_id is not None:
            qs = qs.filter(municipality_id=municipality_id)
        rows = list(qs)
        info.context["loaders"].prime_projects([p.id for p in rows])
        return [WorkProjectType.from_model(p) for p in rows]


schema = strawberry.Schema(query=Query)
