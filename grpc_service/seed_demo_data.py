"""Create the demo worksite the telemetry simulator talks about (local development only).

Runs INSIDE the backend container, because it uses Person A's Django models:

  docker compose cp grpc_service/seed_demo_data.py backend:/tmp/seed_demo_data.py
  docker compose exec -T backend python manage.py shell -c "exec(open('/tmp/seed_demo_data.py', encoding='utf-8').read(), {'__name__': '__main__'})"

Safe to run many times: every object is looked up by a fixed ID or unique key
and only created when missing.

The IDs and coordinates below are the same as SAMPLE_* in grpc_service/backends.py,
so the client and the simulator work unchanged against the real backend.
"""

MUNICIPALITY_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
PROJECT_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
MILESTONE_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
SITE_LAT = "35.233000"
SITE_LON = "9.125000"
RADIUS_M = 500

SERVICE_USERNAME = "grpc-telemetry"
DEMO_CITIZEN_USERNAME = "demo-citizen-sbeitla"


def run():
    from decimal import Decimal

    from django.db import transaction

    from apps.accounts.models import User, UserRole
    from apps.budgeting.models import BudgetEnvelope, Proposal, ProposalCategory, ProposalStatus
    from apps.governance.models import Municipality
    from apps.works.models import Milestone, WorkProject

    with transaction.atomic():
        muni, _ = Municipality.objects.get_or_create(
            id=MUNICIPALITY_ID,
            defaults=dict(
                code="TN-DEMO-SBT",
                name="Sbeitla (demo)",
                governorate="Kasserine",
                center_latitude=Decimal(SITE_LAT),
                center_longitude=Decimal(SITE_LON),
            ),
        )

        # A proposal needs a submitter. This citizen account cannot log in.
        citizen, created = User.objects.get_or_create(
            username=DEMO_CITIZEN_USERNAME,
            defaults=dict(role=UserRole.COOP_MEMBER, municipality=muni),
        )
        if created:
            citizen.set_unusable_password()
            citizen.save()

        envelope, _ = BudgetEnvelope.objects.get_or_create(
            municipality=muni,
            fiscal_year=2026,
            defaults=dict(
                total_amount_tnd=Decimal("500000.000"),
                allocated_amount_tnd=Decimal("100000.000"),
            ),
        )

        proposal = Proposal.objects.filter(work_project__id=PROJECT_ID).first()
        if proposal is None:
            proposal = Proposal.objects.create(
                municipality=muni,
                submitter=citizen,
                title="Repair the market road",
                description="The road near the Sbeitla market is broken.",
                category=ProposalCategory.ROADS,
                status=ProposalStatus.APPROVED,
                worksite_latitude=Decimal(SITE_LAT),
                worksite_longitude=Decimal(SITE_LON),
            )

        project, _ = WorkProject.objects.get_or_create(
            id=PROJECT_ID,
            defaults=dict(
                municipality=muni,
                proposal=proposal,
                budget_envelope=envelope,
                title="Sbeitla market road repair",
                scope_summary="Resurface 800 m of road near the market.",
                contractor_name="Demo BTP SARL",
                contract_value_tnd=Decimal("100000.000"),
                worksite_latitude=Decimal(SITE_LAT),
                worksite_longitude=Decimal(SITE_LON),
                worksite_radius_meters=RADIUS_M,
            ),
        )

        Milestone.objects.get_or_create(
            id=MILESTONE_ID,
            defaults=dict(project=project, sequence_number=1, title="Base layer"),
        )

        # The projects endpoint only shows a user the projects of their own
        # municipality, so the service account must belong to this one.
        # (Open question for Person A: exempt AGENT_SERVICE like other viewsets do.)
        service = User.objects.filter(username=SERVICE_USERNAME).first()
        if service is None:
            print(f"WARNING: account {SERVICE_USERNAME} not found; create it first (Step 8c).")
        else:
            service.role = UserRole.AGENT_SERVICE
            service.municipality = muni
            service.save(update_fields=["role", "municipality"])

    print("municipality:", muni.id, muni.name)
    print("project     :", project.id, project.title)
    print("milestones  :", list(project.milestones.values_list("id", flat=True)))
    if service is not None:
        print("service acct:", service.username, service.role, "->", muni.name)


if __name__ == "__main__":
    run()
