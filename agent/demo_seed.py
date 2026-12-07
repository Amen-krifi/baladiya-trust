"""Step H3 - a small, realistic Sbeitla (Kasserine) world in Person A's database, for tests and the defense demo.

    seed_demo()  ->  dict of the created (or already existing) objects. Safe to run twice.

It creates: municipality SBEITLA + budget envelope 2026, one CLOSED funding round with 3 proposals
(Darja lighting, French road, Darja waste) and 44 contributions, two work projects with 4 tranches and
8 weekly inspections each, and two HUMAN approvers (a regional auditor for Sbeitla and a national admin).
Demo data only: no real person, no password (accounts cannot log in).
"""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User, UserRole
from apps.budgeting.models import BudgetEnvelope, Contribution, FundingRound, Proposal
from apps.governance.models import Municipality
from apps.works.models import Inspection, Milestone, Tranche, WorkProject

ROUND_TITLE = "Budget participatif Sbeitla 2026"
HEALTHY_TITLE = "Éclairage LED - Hay Ennour, Sbeitla"
LATE_TITLE = "Réfection de la rue principale, Sbeitla"


def _user(username, role, muni=None) -> User:
    user, created = User.objects.get_or_create(username=username, defaults={"role": role, "municipality": muni})
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    return user


def _existing(muni) -> dict | None:
    rnd = FundingRound.objects.filter(municipality=muni, title=ROUND_TITLE).first()
    if rnd is None:
        return None
    props = {p.category: p for p in Proposal.objects.filter(funding_round=rnd)}
    return {"muni": muni, "round": rnd, "light": props.get("LIGHTING"), "road": props.get("ROADS"),
            "waste": props.get("WASTE_COLLECTION"),
            "healthy": WorkProject.objects.get(municipality=muni, title=HEALTHY_TITLE),
            "late": WorkProject.objects.get(municipality=muni, title=LATE_TITLE),
            "auditor": User.objects.get(username="auditor.sbeitla"),
            "admin": User.objects.get(username="admin.national")}


@transaction.atomic
def seed_demo() -> dict:
    muni, _ = Municipality.objects.get_or_create(
        code="SBEITLA", defaults={"name": "Sbeitla", "governorate": "Kasserine",
                                  "center_latitude": Decimal("35.2333"), "center_longitude": Decimal("9.1333")})
    found = _existing(muni)
    if found:
        return found

    env = BudgetEnvelope.objects.create(municipality=muni, fiscal_year=2026, total_amount_tnd=Decimal("2000000.000"),
                                        allocated_amount_tnd=Decimal("900000.000"))
    now = timezone.now()
    rnd = FundingRound.objects.create(municipality=muni, budget_envelope=env, title=ROUND_TITLE,
                                      matching_pool_tnd=Decimal("40000.000"), budget_cap_tnd=Decimal("300000.000"),
                                      rules_config={"max_project_share": 0.5}, status="CLOSED",
                                      starts_at=now - timedelta(days=60), ends_at=now - timedelta(days=30))
    citizens = [_user(f"demo.citizen{i:02d}", UserRole.COOP_MEMBER, muni) for i in range(40)]
    light = Proposal.objects.create(municipality=muni, funding_round=rnd, submitter=citizens[0],
                                    title="الضو في الحومة", description="نحبّو يضوّيو الحومة، الشارع ظلام",
                                    category="LIGHTING")
    road = Proposal.objects.create(municipality=muni, funding_round=rnd, submitter=citizens[1],
                                   title="Route principale",
                                   description="Il y a des nids de poule partout sur la chaussée", category="ROADS")
    waste = Proposal.objects.create(municipality=muni, funding_round=rnd, submitter=citizens[2],
                                    title="الزبلة", description="الزبلة مكدسة قدام الديار، لازمنا حاويات",
                                    category="WASTE_COLLECTION")
    k = 0

    def contribute(proposal, who, amount, status="ELIGIBLE"):
        nonlocal k
        Contribution.objects.create(funding_round=rnd, proposal=proposal, participant=citizens[who],
                                    idempotency_key=f"demo-{rnd.id}-{k}", amount_tnd=Decimal(amount),
                                    eligibility_status=status)
        k += 1

    for i in range(30):
        contribute(light, i, 10)            # many small supporters
    for i in range(3):
        contribute(road, 30 + i, 200)       # a few big ones
    for i in range(10):
        contribute(waste, i, 20)
    contribute(light, 35, 50, status="PENDING")  # residency not verified: QF ignores it

    def project(title, contract, progress, settled_count, proposal):
        p = WorkProject.objects.create(municipality=muni, proposal=proposal, budget_envelope=env, title=title,
                                       scope_summary="Travaux municipaux (démo)", contractor_name="Société Démo",
                                       contract_value_tnd=Decimal(contract), worksite_latitude=Decimal("35.2333"),
                                       worksite_longitude=Decimal("9.1333"), worksite_radius_meters=300,
                                       status="ACTIVE")
        start = now - timedelta(days=7 * len(progress))
        milestones = []
        for i in range(4):
            m = Milestone.objects.create(project=p, sequence_number=i + 1,
                                         title=f"Milestone {i + 1}: {25 * (i + 1)} % of the works")
            milestones.append(m)
            settled = i < settled_count
            Tranche.objects.create(project=p, milestone=m, amount_tnd=Decimal(contract) / 4,
                                   settled_amount_tnd=Decimal(contract) / 4 if settled else Decimal("0"),
                                   approval_status="APPROVED" if settled else "NOT_REQUESTED",
                                   payment_status="SETTLED" if settled else "UNPAID",
                                   approved_at=start if settled else None)
        for w, pr in enumerate(progress):
            Inspection.objects.create(event_id=uuid.uuid4(), municipality=muni, project=p,
                                      milestone=milestones[min(pr // 25, 3)],
                                      captured_at=start + timedelta(days=7 * w, hours=1),
                                      latitude=Decimal("35.2334"), longitude=Decimal("9.1334"), gps_accuracy_m=6.0,
                                      distance_to_worksite_m=40.0, within_worksite_radius=True,
                                      progress_percentage=pr, evidence_ref=f"demo://evidence/{p.id}/{w}.jpg",
                                      evidence_hash="ab" * 32)
        return p

    # healthy: 50 % paid, 56 % built  |  late: 75 % paid, only 48 % built
    healthy = project(HEALTHY_TITLE, "49500", [0, 8, 17, 26, 33, 41, 50, 56], 2, light)
    late = project(LATE_TITLE, "120000", [0, 10, 20, 30, 40, 46, 48, 48], 3, road)
    return {"muni": muni, "round": rnd, "light": light, "road": road, "waste": waste,
            "healthy": healthy, "late": late,
            "auditor": _user("auditor.sbeitla", UserRole.REGIONAL_AUDITOR, muni),
            "admin": _user("admin.national", UserRole.NATIONAL_ADMIN)}
