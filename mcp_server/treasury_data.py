"""Data access for BaladiyaTreasuryMCP (Person B).

The MCP server never talks to the database directly: it asks a "repository".
  - DemoTreasuryRepository   : realistic in-memory data for Sbeitla (Kasserine), used for
                               tests and for the MCP Inspector, works without PostgreSQL.
  - DjangoTreasuryRepository : reads Person A's models with the Django ORM (mcp_server/django_repository.py).

Choose with the environment variable BALADIYA_MCP_DATA = "demo" (default) or "django".
Every method returns plain dicts whose keys follow Person A's model field names.
Money is returned as strings ("2000000.000"), exactly like a Django DecimalField.
"""
import os
from datetime import datetime, timedelta, timezone


class TreasuryRepository:
    """Interface: what the MCP server needs to read."""

    def list_catalog(self) -> dict: ...
    def get_municipality(self, code: str) -> dict | None: ...
    def get_budget_envelope(self, municipality_code: str, fiscal_year: int | None = None) -> dict | None: ...
    def get_funding_round(self, round_id: str) -> dict | None: ...
    def list_contributions(self, round_id: str) -> list[dict]: ...
    def list_proposals(self, round_id: str) -> list[dict]: ...
    def get_project(self, project_id: str) -> dict | None: ...
    def list_inspections(self, project_id: str) -> list[dict]: ...


# --------------------------------------------------------------------------- demo data
T0 = datetime(2026, 9, 7, 9, 0, tzinfo=timezone.utc)


def _demo_contributions() -> list[dict]:
    rows, n = [], 0

    def add(participant, proposal, amount, status="ELIGIBLE", ctype="MONETARY_TND", weight="1.0000"):
        nonlocal n
        rows.append({"id": f"CONTRIB-{n:04d}", "funding_round_id": "ROUND-SBEITLA-2026-1",
                     "proposal_id": proposal, "participant_id": participant, "amount_tnd": f"{amount:.3f}",
                     "support_weight": weight, "contribution_type": ctype, "eligibility_status": status})
        n += 1

    for i in range(60):                       # lighting: many small supporters
        add(f"citizen-{i:03d}", "P-LIGHT-1", 10)
    for i in range(5):                        # road: a few big supporters
        add(f"citizen-{100 + i:03d}", "P-ROAD-1", 200)
    for i in range(25):                       # waste: medium support
        add(f"citizen-{200 + i:03d}", "P-WASTE-1", 20)
    for i in range(3):                        # residency not verified yet
        add(f"citizen-{300 + i:03d}", "P-LIGHT-2", 50, status="PENDING")
    add("citizen-400", "P-ROAD-1", 0, ctype="VERIFIED_SUPPORT_WEIGHT")  # non-monetary support
    return rows


def _inspections(project_id, radius, progress, paid, distance=None):
    distance = distance or [60.0] * len(progress)
    return [{
        "project_id": project_id, "inspection_id": f"INS-{project_id}-{w:02d}", "milestone_id": None,
        "captured_at": (T0 + timedelta(days=7 * w)).isoformat(),
        "progress_pct": float(pr), "paid_pct": float(pa), "distance_to_worksite_m": float(d),
        "worksite_radius_m": radius, "gps_accuracy_m": 6.0,
    } for w, (pr, pa, d) in enumerate(zip(progress, paid, distance))]


def _tranches(project_id, contract, settled_count, pending_index=None):
    amount = contract / 4
    out = []
    for i in range(4):
        settled = i < settled_count
        out.append({
            "id": f"TR-{project_id}-{i + 1}", "milestone_sequence": i + 1,
            "milestone_title": f"Milestone {i + 1}: {25 * (i + 1)} % of the works",
            "amount_tnd": f"{amount:.3f}",
            "settled_amount_tnd": f"{amount if settled else 0:.3f}",
            "approval_status": "APPROVED" if settled else ("PENDING_APPROVAL" if i == pending_index else "NOT_REQUESTED"),
            "payment_status": "SETTLED" if settled else "UNPAID",
        })
    return out


class DemoTreasuryRepository(TreasuryRepository):
    MUNICIPALITIES = {
        "SBEITLA": {"code": "SBEITLA", "name": "Sbeitla", "governorate": "Kasserine"},
        "MONASTIR": {"code": "MONASTIR", "name": "Monastir", "governorate": "Monastir"},
    }
    ENVELOPES = {
        "SBEITLA": {"municipality_code": "SBEITLA", "fiscal_year": 2026, "total_amount_tnd": "2000000.000",
                    "reserved_amount_tnd": "150000.000", "allocated_amount_tnd": "900000.000",
                    "disbursed_amount_tnd": "400000.000"},
        "MONASTIR": {"municipality_code": "MONASTIR", "fiscal_year": 2026, "total_amount_tnd": "3500000.000",
                     "reserved_amount_tnd": "0.000", "allocated_amount_tnd": "1200000.000",
                     "disbursed_amount_tnd": "1100000.000"},
    }
    ROUNDS = {
        "ROUND-SBEITLA-2026-1": {
            "id": "ROUND-SBEITLA-2026-1", "municipality_code": "SBEITLA",
            "title": "Budget participatif Sbeitla 2026", "matching_pool_tnd": "40000.000",
            "budget_cap_tnd": "300000.000", "formula_version": "qf_standard_v1",
            "rules_config": {"max_project_share": 0.5, "max_contribution_tnd": 500},
            "status": "CLOSED", "starts_at": "2026-04-01T08:00:00+00:00", "ends_at": "2026-04-30T20:00:00+00:00",
        },
    }
    PROPOSALS = [
        {"id": "P-LIGHT-1", "title": "الضو في الحومة", "description": "نحبّو يضوّيو الحومة"},
        {"id": "P-LIGHT-2", "title": "Éclairage du quartier",
         "description": "Il faut installer 30 lampadaires dans notre quartier"},
        {"id": "P-LIGHT-3", "title": "إنارة الطريق", "description": "نطالبوا بإنارة الطريق الرئيسية"},
        {"id": "P-ROAD-1", "title": "Route principale",
         "description": "Il y a des nids de poule partout sur la chaussée de la rue principale"},
        {"id": "P-WASTE-1", "title": "الزبلة", "description": "الزبلة مكدسة قدام الديار، لازمنا حاويات"},
    ]
    PROJECTS = {
        # healthy project: 50 % paid, 56 % built
        "PRJ-LIGHT-01": {
            "id": "PRJ-LIGHT-01", "municipality_code": "SBEITLA", "proposal_id": "P-LIGHT-1",
            "title": "Éclairage LED - Hay Ennour, Sbeitla", "contractor_name": "Société Nour Travaux",
            "contract_value_tnd": "49500.000", "worksite_radius_meters": 300, "status": "ACTIVE",
            "target_end_date": (T0 + timedelta(days=105)).date().isoformat(),
            "tranches": _tranches("PRJ-LIGHT-01", 49500, settled_count=2, pending_index=2),
            "inspections": _inspections("PRJ-LIGHT-01", 300,
                                        [0, 8, 17, 26, 33, 41, 50, 56],
                                        [0, 0, 0, 0, 25, 25, 25, 50]),
        },
        # suspicious project: 75 % paid, only 48 % built (lag 27 points > 20)
        "PRJ-ROAD-01": {
            "id": "PRJ-ROAD-01", "municipality_code": "SBEITLA", "proposal_id": "P-ROAD-1",
            "title": "Réfection de la rue principale, Sbeitla", "contractor_name": "Entreprise Kasserine Routes",
            "contract_value_tnd": "120000.000", "worksite_radius_meters": 500, "status": "ACTIVE",
            "target_end_date": (T0 + timedelta(days=84)).date().isoformat(),
            "tranches": _tranches("PRJ-ROAD-01", 120000, settled_count=3, pending_index=3),
            "inspections": _inspections("PRJ-ROAD-01", 500,
                                        [0, 10, 20, 30, 40, 46, 48, 48],
                                        [0, 0, 0, 25, 25, 50, 75, 75]),
        },
    }

    def __init__(self):
        self.contributions = _demo_contributions()

    def list_catalog(self) -> dict:
        return {
            "municipalities": list(self.MUNICIPALITIES.values()),
            "funding_rounds": [{"id": r["id"], "municipality_code": r["municipality_code"], "title": r["title"]}
                               for r in self.ROUNDS.values()],
            "projects": [{"id": p["id"], "title": p["title"], "municipality_code": p["municipality_code"]}
                         for p in self.PROJECTS.values()],
            "data_source": "demo",
        }

    def get_municipality(self, code):
        return self.MUNICIPALITIES.get((code or "").upper())

    def get_budget_envelope(self, municipality_code, fiscal_year=None):
        env = self.ENVELOPES.get((municipality_code or "").upper())
        if env and fiscal_year and env["fiscal_year"] != fiscal_year:
            return None
        return dict(env) if env else None

    def get_funding_round(self, round_id):
        r = self.ROUNDS.get(round_id)
        return dict(r) if r else None

    def list_contributions(self, round_id):
        return [c for c in self.contributions if c["funding_round_id"] == round_id]

    def list_proposals(self, round_id):
        if round_id not in self.ROUNDS:
            return []
        name = self.MUNICIPALITIES[self.ROUNDS[round_id]["municipality_code"]]["name"]
        return [{**p, "municipality": name} for p in self.PROPOSALS]

    def get_project(self, project_id):
        p = self.PROJECTS.get(project_id)
        return {k: v for k, v in p.items() if k != "inspections"} if p else None

    def list_inspections(self, project_id):
        p = self.PROJECTS.get(project_id)
        return list(p["inspections"]) if p else []


def get_repository() -> TreasuryRepository:
    source = os.getenv("BALADIYA_MCP_DATA", "demo").lower()
    if source == "demo":
        return DemoTreasuryRepository()
    if source == "django":
        from mcp_server.django_repository import DjangoTreasuryRepository  # imported only when needed
        return DjangoTreasuryRepository()
    raise ValueError(f"Unknown BALADIYA_MCP_DATA value: {source!r} (use 'demo' or 'django')")
