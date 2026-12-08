"""Rich demo data for the dashboard (LOCAL DEVELOPMENT ONLY - never run in production).

Runs INSIDE the backend container (it uses Person A's Django models). Run
grpc_service/seed_demo_data.py first, it creates the Sbeitla worksite used here.

  docker compose cp dashboard/demo_seed.py backend:/tmp/demo_seed.py
  docker compose exec -T backend python manage.py shell -c "exec(open('/tmp/demo_seed.py', encoding='utf-8').read(), {'__name__': '__main__'})"

Runs once: if the demo data already exists it stops without changing anything.
Stand-in numbers (QF results, anomalies, agent runs, receipts) imitate what
Persons B and C will produce, so every dashboard page has something to show.

Demo dashboard logins (local Docker only), all with the password in
DEMO_USER_PASSWORD from your .env (never written in this file):
  demo-admin     NATIONAL_ADMIN   sees every municipality
  demo-auditor   REGIONAL_AUDITOR Sbeitla only
  demo-citizen   COOP_MEMBER      Sbeitla, no exact field coordinates
  demo-contractor COOP_MEMBER + is_contractor, assigned to the Sbeitla lighting project only
"""

import os

DEMO_PASSWORD_ENV = "DEMO_USER_PASSWORD"
SBEITLA_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
SBEITLA_PROJECT_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
SBEITLA_MILESTONE_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
SENTINEL_CODE = "TN-DEMO-KSR"


def run():
    import hashlib
    import math
    import random
    import uuid
    from datetime import timedelta
    from decimal import Decimal

    from django.apps import apps
    from django.db import transaction
    from django.utils import timezone

    from apps.accounts.models import User, UserRole

    M = apps.get_model
    Municipality = M("governance", "Municipality")
    ApprovalRecord = M("governance", "ApprovalRecord")
    BudgetEnvelope = M("budgeting", "BudgetEnvelope")
    FundingRound = M("budgeting", "FundingRound")
    Proposal = M("budgeting", "Proposal")
    ProposalCluster = M("budgeting", "ProposalCluster")
    Contribution = M("budgeting", "Contribution")
    QFAllocationResult = M("budgeting", "QFAllocationResult")
    WorkProject = M("works", "WorkProject")
    Milestone = M("works", "Milestone")
    Tranche = M("works", "Tranche")
    Inspection = M("works", "Inspection")
    AnomalyEvent = M("works", "AnomalyEvent")
    AgentExecution = M("integrations", "AgentExecution")
    AgentExecutionStep = M("integrations", "AgentExecutionStep")
    SettlementRecord = M("integrations", "SettlementRecord")
    OnChainReceipt = M("integrations", "OnChainReceipt")

    if Municipality.objects.filter(code=SENTINEL_CODE).exists():
        print("Demo data already present - nothing to do.")
        return
    if not WorkProject.objects.filter(id=SBEITLA_PROJECT_ID).exists():
        raise SystemExit("Run grpc_service/seed_demo_data.py first.")
    DEMO_PASSWORD = os.environ.get(DEMO_PASSWORD_ENV, "")
    if len(DEMO_PASSWORD) < 12:
        raise SystemExit(f"Set {DEMO_PASSWORD_ENV} in .env (12+ characters), then restart the backend.")

    rng = random.Random(2026)
    now = timezone.now()
    D = lambda x: Decimal(str(x))
    q3 = lambda x: D(round(x, 3))
    q6 = lambda x: D(round(x, 6))
    hexid = lambda *parts: hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()

    def haversine_m(lat1, lon1, lat2, lon2):
        p1, p2 = math.radians(lat1), math.radians(lat2)
        a = (math.sin(math.radians(lat2 - lat1) / 2) ** 2
             + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
        return 6_371_000 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    def offset(lat, lon, metres, bearing):
        dlat = metres * math.cos(bearing) / 111_195
        dlon = metres * math.sin(bearing) / (111_195 * math.cos(math.radians(lat)))
        return lat + dlat, lon + dlon

    def user(username, role, muni=None, password=None):
        u, created = User.objects.get_or_create(
            username=username, defaults=dict(role=role, municipality=muni)
        )
        if created:
            if password:
                u.set_password(password)
            else:
                u.set_unusable_password()
            u.save()
        return u

    with transaction.atomic():
        # ---- municipalities & people ------------------------------------
        sbeitla = Municipality.objects.get(id=SBEITLA_ID)
        kasserine = Municipality.objects.create(
            code=SENTINEL_CODE, name="Kasserine", governorate="Kasserine",
            center_latitude=D("35.167600"), center_longitude=D("8.836500"))
        sidi = Municipality.objects.create(
            code="TN-DEMO-SBZ", name="Sidi Bouzid", governorate="Sidi Bouzid",
            center_latitude=D("35.038200"), center_longitude=D("9.484900"))
        munis = [sbeitla, kasserine, sidi]

        user("demo-admin", UserRole.NATIONAL_ADMIN, password=DEMO_PASSWORD)
        auditors = {
            sbeitla.id: user("demo-auditor", UserRole.REGIONAL_AUDITOR, sbeitla, DEMO_PASSWORD),
            kasserine.id: user("auditor-kasserine", UserRole.REGIONAL_AUDITOR, kasserine),
            sidi.id: user("auditor-sidibouzid", UserRole.REGIONAL_AUDITOR, sidi),
        }
        user("demo-citizen", UserRole.COOP_MEMBER, sbeitla, DEMO_PASSWORD)
        citizens = {
            m.id: [user(f"citizen-{m.code[-3:].lower()}-{i:02d}", UserRole.COOP_MEMBER, m)
                   for i in range(1, 19)]
            for m in munis
        }

        # ---- budgets & funding rounds --------------------------------------
        envelopes, rounds = {}, {}
        totals = {sbeitla.id: 500_000, kasserine.id: 820_000, sidi.id: 640_000}
        round_status = {sbeitla.id: "CALCULATED", kasserine.id: "OPEN", sidi.id: "FINALIZED"}
        for m in munis:
            env, _ = BudgetEnvelope.objects.get_or_create(
                municipality=m, fiscal_year=2026,
                defaults=dict(total_amount_tnd=D(totals[m.id])))
            envelopes[m.id] = env
            pool = round(totals[m.id] * 0.06)
            rounds[m.id] = FundingRound.objects.create(
                municipality=m, budget_envelope=env,
                title=f"Budget participatif {m.name} 2026",
                matching_pool_tnd=D(pool), budget_cap_tnd=D(pool * 3),
                status=round_status[m.id],
                starts_at=now - timedelta(days=40), ends_at=now + timedelta(days=12),
            )

        # ---- proposals ------------------------------------------------------
        ideas = {
            sbeitla.id: [
                ("Tariq el souk mkassra, lazem tetsalla7", "DARJA", "ROADS", 82_000),
                ("Route cassée près du marché de Sbeitla", "FRENCH", "ROADS", 79_500),
                ("Dhaw fil 7ouma ta3 el ma7atta", "DARJA", "LIGHTING", 46_000),
                ("Éclairage solaire avenue Habib Bourguiba", "MIXED", "LIGHTING", 51_200),
                ("Jnina lil sghar 9rib el madrsa", "DARJA", "GREEN_SPACES", 38_000),
                ("Collecte des déchets quartier Ennour", "FRENCH", "WASTE_COLLECTION", 22_400),
            ],
            kasserine.id: [
                ("Réseau d'eau potable cité Ezzouhour", "FRENCH", "WATER_SANITATION", 156_000),
                ("El mé ma yjich lil dyar fil sif", "DARJA", "WATER_SANITATION", 148_000),
                ("Rénovation de la maison des jeunes", "FRENCH", "PUBLIC_BUILDINGS", 97_000),
                ("Poubelles de tri sélectif", "MIXED", "WASTE_COLLECTION", 18_700),
                ("Trottoirs avenue de la République", "FRENCH", "ROADS", 64_300),
            ],
            sidi.id: [
                ("Parc urbain route de Gafsa", "FRENCH", "GREEN_SPACES", 120_000),
                ("Chjar w bancs fil sa7a", "DARJA", "GREEN_SPACES", 31_500),
                ("Éclairage LED cité El Khadra", "FRENCH", "LIGHTING", 44_800),
                ("Assainissement cité Ouled Chelbi", "MIXED", "WATER_SANITATION", 133_000),
            ],
        }
        statuses = ["SUBMITTED", "CLUSTERED", "SHORTLISTED", "APPROVED", "SUBMITTED", "REJECTED"]
        proposals = {m.id: [] for m in munis}
        for m in munis:
            for i, (title, lang, cat, cost) in enumerate(ideas[m.id]):
                lat, lon = offset(float(m.center_latitude), float(m.center_longitude),
                                  rng.uniform(200, 1800), rng.uniform(0, 2 * math.pi))
                proposals[m.id].append(Proposal.objects.create(
                    municipality=m, funding_round=rounds[m.id],
                    submitter=rng.choice(citizens[m.id]),
                    title=title, description=f"{title}. Proposition citoyenne.",
                    language=lang, category=cat, estimated_cost_tnd=q3(cost),
                    cost_model_version="cost_est_v0.3-demo",
                    worksite_latitude=q6(lat), worksite_longitude=q6(lon),
                    worksite_label=f"{m.name} - zone {i + 1}",
                    status=statuses[i % len(statuses)],
                ))

        # Person B's clustering: Darja + French versions of the same need.
        sb = proposals[sbeitla.id]
        ks = proposals[kasserine.id]
        for muni, members, title, score, review in (
            (sbeitla, sb[0:2], "Réparer la route du marché", "0.9120", "CONFIRMED"),
            (sbeitla, sb[2:4], "Éclairage public du centre", "0.8640", "PENDING_REVIEW"),
            (kasserine, ks[0:2], "Eau potable cité Ezzouhour", "0.8870", "PENDING_REVIEW"),
        ):
            cluster = ProposalCluster.objects.create(
                municipality=muni, funding_round=rounds[muni.id], canonical_title=title,
                canonical_summary="Regroupement sémantique Darja/Français (originaux conservés).",
                similarity_score=D(score), model_version="labse-cluster-v1-demo",
                review_status=review)
            for p in members:
                p.cluster = cluster
                p.save(update_fields=["cluster"])

        # ---- contributions & QF results ---------------------------------------
        for m in munis:
            rnd = rounds[m.id]
            per_prop = {}
            for p in proposals[m.id]:
                supporters = rng.sample(citizens[m.id], rng.randint(3, 16))
                amounts = []
                for c in supporters:
                    amt = rng.choice([5, 5, 10, 10, 10, 20, 25, 40, 60])
                    if rng.random() < 0.06:
                        amt = 400  # a few big donors make the QF effect visible
                    elig = "ELIGIBLE" if rng.random() > 0.08 else rng.choice(["PENDING", "INELIGIBLE"])
                    Contribution.objects.create(
                        funding_round=rnd, proposal=p, participant=c,
                        nullifier_hash=hexid("null", rnd.id, p.id, c.id)[:64],
                        idempotency_key=f"demo-{p.id}-{c.id}",
                        amount_tnd=D(amt), eligibility_status=elig)
                    if elig == "ELIGIBLE":
                        amounts.append(amt)
                per_prop[p] = amounts
            if rnd.status not in ("CALCULATED", "FINALIZED"):
                continue
            raw = {p: (sum(math.sqrt(a) for a in a_s) ** 2 - sum(a_s), a_s) for p, a_s in per_prop.items()}
            total_raw = sum(r for r, _ in raw.values()) or 1
            for p, (r, a_s) in raw.items():
                QFAllocationResult.objects.create(
                    funding_round=rnd, proposal=p, formula_version="qf_standard_v1",
                    eligible_contributor_count=len(a_s), verified_support_count=len(a_s),
                    total_support_weight=D(len(a_s)),
                    direct_contributions_tnd=q3(sum(a_s)),
                    qf_score=D(round(sum(math.sqrt(a) for a in a_s) ** 2, 6)),
                    raw_matching_amount_tnd=q3(r),
                    allocated_matching_tnd=q3(float(rnd.matching_pool_tnd) * r / total_raw))

        # ---- public works -------------------------------------------------------
        road = WorkProject.objects.get(id=SBEITLA_PROJECT_ID)
        road.status, road.start_date = "ACTIVE", (now - timedelta(days=30)).date()
        road.target_end_date = (now + timedelta(days=60)).date()
        road.save()

        def project(muni, prop, title, contractor, value, radius, status, days_in):
            prop.status = "APPROVED"
            prop.save(update_fields=["status"])
            return WorkProject.objects.create(
                municipality=muni, proposal=prop, budget_envelope=envelopes[muni.id],
                title=title, scope_summary=prop.description, contractor_name=contractor,
                contract_value_tnd=prop.estimated_cost_tnd,
                worksite_latitude=prop.worksite_latitude, worksite_longitude=prop.worksite_longitude,
                worksite_radius_meters=radius, status=status,
                start_date=(now - timedelta(days=days_in)).date(),
                target_end_date=(now + timedelta(days=90 - days_in)).date())

        projects = [
            road,
            project(sbeitla, sb[3], "Éclairage solaire centre-ville", "Sun Tunisie SARL", None, 350, "ACTIVE", 45),
            project(kasserine, ks[0], "Réseau d'eau cité Ezzouhour", "Hydro Sud BTP", None, 600, "ACTIVE", 60),
            project(sidi, proposals[sidi.id][0], "Parc urbain route de Gafsa", "Jardins du Centre", None, 450, "PLANNED", 5),
        ]
        contractor = user("demo-contractor", UserRole.COOP_MEMBER, sbeitla, DEMO_PASSWORD)
        if not contractor.is_contractor:
            contractor.is_contractor = True
            contractor.save(update_fields=["is_contractor"])
        from apps.works.models import ContractorAssignment

        ContractorAssignment.objects.get_or_create(project=projects[1], user=contractor,
                                                   defaults={"assigned_by": User.objects.get(username="demo-admin")})
        plans = {
            road.id: [("Base layer", 100, "VERIFIED"), ("Asphalt surface", 55, "EVIDENCE_SUBMITTED"), ("Road markings", 0, "PENDING")],
            projects[1].id: [("Pole foundations", 100, "VERIFIED"), ("Panel installation", 100, "UNDER_REVIEW"), ("Commissioning", 20, "IN_PROGRESS")],
            projects[2].id: [("Trenching", 100, "VERIFIED"), ("Pipe laying", 70, "IN_PROGRESS"), ("House connections", 0, "PENDING")],
            projects[3].id: [("Site preparation", 10, "IN_PROGRESS"), ("Planting", 0, "PENDING"), ("Furniture", 0, "PENDING")],
        }
        milestones = {}
        for p in projects:
            ms = []
            for seq, (title, pct, st) in enumerate(plans[p.id], start=1):
                if p.id == road.id and seq == 1:
                    m_obj = Milestone.objects.get(id=SBEITLA_MILESTONE_ID)
                    m_obj.completion_percentage, m_obj.status = pct, st
                    m_obj.due_date = (now - timedelta(days=5)).date()
                    m_obj.save()
                else:
                    m_obj = Milestone.objects.create(
                        project=p, sequence_number=seq, title=title, completion_percentage=pct,
                        status=st, due_date=(now + timedelta(days=25 * seq - 20)).date())
                ms.append(m_obj)
            milestones[p.id] = ms

        # Tranches, human approvals and blockchain settlement (Persons A + C).
        chain = dict(network="anvil-local", chain_id=31337,
                     contract_address="0x5FbDB2315678afecb367f032d93F642f64180aa3")
        block = 1_204
        for p in projects:
            share = float(p.contract_value_tnd) / 3
            for i, ms in enumerate(milestones[p.id]):
                amt = q3(share)
                if ms.status == "VERIFIED":
                    t = Tranche.objects.create(
                        project=p, milestone=ms, amount_tnd=amt, approved_amount_tnd=amt,
                        approval_status="APPROVED", approved_by=auditors[p.municipality_id],
                        approved_at=now - timedelta(days=8 - i))
                    approval = ApprovalRecord.objects.create(
                        municipality=p.municipality, target_type="TRANCHE", target_id=t.id,
                        decision="APPROVED", approver=auditors[p.municipality_id],
                        reason="Milestone verified on site; evidence hashes match.")
                    confirmed = p.id != projects[2].id
                    s = SettlementRecord.objects.create(
                        municipality=p.municipality, project=p, milestone=ms, tranche=t,
                        approval_record=approval, approved_amount_tnd=amt,
                        commitment_hash="0x" + hexid("commit", t.id),
                        idempotency_key=f"settle-{t.id}",
                        status="SETTLEMENT_CONFIRMED" if confirmed else "SETTLEMENT_PENDING",
                        **chain)
                    block += rng.randint(3, 40)
                    OnChainReceipt.objects.create(
                        settlement=s, transaction_hash="0x" + hexid("tx", t.id),
                        block_number=block, transaction_status=1 if confirmed else 0,
                        event_name="TrancheReleased",
                        event_payload_summary={"tranche": str(t.id)[:8], "amount_tnd": str(amt)},
                        confirmation_status="CONFIRMED" if confirmed else "PENDING",
                        verified_at=now - timedelta(days=6 - i) if confirmed else None,
                        **chain)
                    if confirmed:
                        t.payment_status, t.settled_amount_tnd = "SETTLED", amt
                    else:
                        t.payment_status = "SETTLEMENT_PENDING"
                    t.save()
                elif ms.status in ("UNDER_REVIEW", "EVIDENCE_SUBMITTED"):
                    Tranche.objects.create(project=p, milestone=ms, amount_tnd=amt,
                                           approval_status="PENDING_APPROVAL")
                else:
                    Tranche.objects.create(project=p, milestone=ms, amount_tnd=amt)
            env = envelopes[p.municipality_id]
            env.allocated_amount_tnd += p.contract_value_tnd
            env.disbursed_amount_tnd = sum(
                (t.settled_amount_tnd for t in Tranche.objects.filter(project__budget_envelope=env)),
                Decimal("0"))
            env.save()
        for m in munis:
            env = envelopes[m.id]
            env.reserved_amount_tnd = rounds[m.id].matching_pool_tnd
            env.save()

        # ---- field inspections (as if sent through the gRPC pathway) -------------
        inspections = {}
        for p in projects:
            site_lat, site_lon = float(p.worksite_latitude), float(p.worksite_longitude)
            n = {road.id: 38, projects[1].id: 30, projects[2].id: 34, projects[3].id: 6}[p.id]
            open_ms = next((m for m in milestones[p.id] if m.status != "VERIFIED"), milestones[p.id][-1])
            made = []
            for k in range(n):
                roll = rng.random()
                if roll < 0.08:
                    dist, acc = rng.uniform(p.worksite_radius_meters + 300, 2_400), rng.uniform(5, 25)
                elif roll < 0.15:
                    dist, acc = rng.uniform(0, p.worksite_radius_meters * 0.6), rng.uniform(110, 260)
                elif roll < 0.22:
                    dist, acc = p.worksite_radius_meters * rng.uniform(0.94, 1.05), rng.uniform(8, 30)
                else:
                    dist, acc = abs(rng.gauss(0, p.worksite_radius_meters * 0.3)), rng.uniform(4, 22)
                lat, lon = offset(site_lat, site_lon, dist, rng.uniform(0, 2 * math.pi))
                lat, lon = round(lat, 6), round(lon, 6)
                real = haversine_m(lat, lon, site_lat, site_lon)
                within = real <= p.worksite_radius_meters
                captured = now - timedelta(days=21 * (1 - k / n), minutes=rng.randint(0, 600))
                made.append(Inspection.objects.create(
                    event_id=uuid.uuid4(), municipality=p.municipality, project=p,
                    milestone=open_ms, inspector_service_id=rng.choice(["inspector-sami", "inspector-amel", "grpc-sim-01"]),
                    source=rng.choice(["GRPC_STREAM", "GRPC_STREAM", "SIMULATOR"]),
                    captured_at=captured, latitude=D(lat), longitude=D(lon),
                    gps_accuracy_m=round(acc, 1), distance_to_worksite_m=real,
                    within_worksite_radius=within,
                    progress_percentage=min(100, round(open_ms.completion_percentage * (k + 1) / n) + rng.randint(0, 4)),
                    evidence_ref=f"evidence/{p.id.hex[:6]}/photo-{k:03d}.jpg",
                    evidence_hash=hexid("ev", p.id, k)[:40],
                    review_status="FLAGGED" if not within else rng.choice(["PENDING_REVIEW", "ACCEPTED", "ACCEPTED"]),
                ))
            inspections[p.id] = made

        # ---- anomalies (Person B's detectors) ----------------------------------
        def far(p):
            return [i for i in inspections[p.id] if not i.within_worksite_radius] or inspections[p.id]

        anomalies = [
            (road, far(road)[0], None, "LOCATION_OUTLIER", "0.912", "HIGH", "UNDER_REVIEW",
             "Inspection reported far outside the worksite radius; GPS accuracy was good. Needs human review."),
            (road, inspections[road.id][-3], None, "PROGRESS_JUMP", "0.774", "MEDIUM", "OPEN",
             "Reported progress rose faster than the milestone history suggests."),
            (projects[1], far(projects[1])[0], None, "LOCATION_OUTLIER", "0.688", "MEDIUM", "FALSE_POSITIVE",
             "Point outside radius explained by a temporary storage yard across the street."),
            (projects[2], inspections[projects[2].id][-1], None, "DUPLICATE_EVIDENCE", "0.951", "CRITICAL", "OPEN",
             "Two inspections reference evidence with an identical hash on different days."),
            (projects[2], None, None, "COST_OUTLIER", "0.603", "LOW", "RESOLVED",
             "Contract value 12% above the cost model estimate; within tolerance after review."),
            (None, None, rounds[kasserine.id], "VOTE_BURST", "0.866", "HIGH", "OPEN",
             "11 new supporters within 4 minutes from newly created accounts."),
            (None, None, rounds[sbeitla.id], "VOTE_BURST", "0.521", "LOW", "FALSE_POSITIVE",
             "Burst matched a public neighbourhood meeting; contributions verified."),
        ]
        anomaly_objs = []
        for k, (p, insp, rnd, typ, score, sev, review, text) in enumerate(anomalies):
            muni = p.municipality if p else rnd.municipality
            anomaly_objs.append(AnomalyEvent.objects.create(
                event_id=uuid.uuid4(), municipality=muni, project=p,
                milestone=insp.milestone if insp else None, inspection=insp, funding_round=rnd,
                detector_name="isolation_forest" if typ != "VOTE_BURST" else "burst_detector",
                detector_version="b-0.4-demo", anomaly_type=typ, score=D(score), severity=sev,
                features_summary={"window": "7d", "z_score": round(rng.uniform(2.1, 4.8), 2)},
                explanation=text, detected_at=now - timedelta(days=k * 2 + 1, hours=rng.randint(0, 20)),
                review_status=review,
                reviewed_by=auditors[muni.id] if review in ("FALSE_POSITIVE", "RESOLVED") else None))

        # ---- AI agent runs (Person B's LangGraph traces) --------------------------
        runs = [
            (sbeitla, "PROPOSAL_BATCH", "FUNDING_ROUND", rounds[sbeitla.id].id, "COMPLETED", "APPROVED",
             [("parse_darja_french", "darja_normalizer", "SUCCEEDED"),
              ("cluster_proposals", "semantic_clusterer", "SUCCEEDED"),
              ("estimate_costs", "cost_estimator", "SUCCEEDED"),
              ("compute_qf", "qf_engine_mcp", "SUCCEEDED"),
              ("draft_recommendation", "llm_recommender", "SUCCEEDED")],
             {"summary": "Fund the market road cluster first; 2 Darja + French duplicates merged.",
              "confidence": 0.82}),
            (sbeitla, "INSPECTION_RECEIVED", "INSPECTION", far(road)[0].id, "WAITING_HUMAN", "PENDING_HUMAN",
             [("load_inspection", "rest_reader", "SUCCEEDED"),
              ("geo_context", "worksite_lookup", "SUCCEEDED"),
              ("anomaly_check", "isolation_forest", "SUCCEEDED"),
              ("draft_review_note", "llm_recommender", "SUCCEEDED")],
             {"summary": "Location outside radius with good GPS accuracy; ask an auditor to review.",
              "confidence": 0.74}),
            (kasserine, "VOTE_BURST", "FUNDING_ROUND", rounds[kasserine.id].id, "WAITING_HUMAN", "PENDING_HUMAN",
             [("collect_contributions", "rest_reader", "SUCCEEDED"),
              ("burst_detection", "burst_detector", "SUCCEEDED"),
              ("credential_check", "zk_residency_verifier", "SKIPPED"),
              ("draft_recommendation", "llm_recommender", "SUCCEEDED")],
             {"summary": "Hold the 11 burst contributions as PENDING until residency is verified.",
              "confidence": 0.69}),
            (sidi, "PROPOSAL_BATCH", "FUNDING_ROUND", rounds[sidi.id].id, "FAILED", "NOT_REQUIRED",
             [("parse_darja_french", "darja_normalizer", "SUCCEEDED"),
              ("estimate_costs", "cost_estimator", "FAILED")],
             {}),
        ]
        for k, (muni, trig, ttype, tid, st, appr, steps, rec) in enumerate(runs):
            ex = AgentExecution.objects.create(
                thread_id=f"lg-thread-{k + 1:03d}", municipality=muni, trigger_type=trig,
                target_type=ttype, target_id=tid, status=st, recommendation=rec,
                requires_human_approval=appr != "NOT_REQUIRED", approval_state=appr,
                error_message="Cost model timed out after 30 s." if st == "FAILED" else "",
                completed_at=now - timedelta(days=k) if st in ("COMPLETED", "FAILED") else None)
            for idx, (node, tool, sst) in enumerate(steps):
                AgentExecutionStep.objects.create(
                    execution=ex, step_index=idx, node_name=node, tool_or_skill_name=tool,
                    input_summary={"items": rng.randint(1, 15)},
                    output_summary={"ok": sst == "SUCCEEDED"}, status=sst,
                    error_message="timeout" if sst == "FAILED" else "")

    print("Demo data created:")
    for model in (Municipality, Proposal, Contribution, WorkProject, Inspection,
                  AnomalyEvent, AgentExecution, SettlementRecord):
        print(f"  {model.__name__:<18} {model.objects.count()}")


if __name__ == "__main__":
    run()
