"""Public-works cost estimator (Baladiya-Trust, Track 4).

Gives a cost RANGE (low / estimate / high) in TND, a confidence level and the
assumptions used. It never pretends to know an exact price.

Output is ready for Person A's `Proposal` model:
    estimated_cost_tnd  -> "49500.000"  (string, exact to the millime, for a DecimalField)
    cost_model_version  -> "illustrative_v1"
The full range and the assumptions go into AgentExecution.recommendation.

IMPORTANT: the unit prices below are ILLUSTRATIVE assumptions for the demo,
not official Tunisian market prices. In a real deployment they would come from
the municipality's bill of quantities (bordereau des prix).
"""
import unicodedata
from decimal import ROUND_HALF_UP, Decimal

from .base import BaseAgentSkill

COST_MODEL_VERSION = "illustrative_v1"

# topic -> unit, illustrative unit cost (TND), default quantity if the citizen gave none
UNIT_COSTS = {
    "LIGHTING": {"unit": "lamp", "unit_cost": 1500.0, "default_qty": 20, "label": "LED street lamp, pole + installation"},
    "ROAD": {"unit": "meter", "unit_cost": 120.0, "default_qty": 200, "label": "meter of road resurfacing"},
    "WATER": {"unit": "meter", "unit_cost": 90.0, "default_qty": 300, "label": "meter of water/sewer pipe"},
    "WASTE": {"unit": "container", "unit_cost": 900.0, "default_qty": 15, "label": "waste container"},
    "SCHOOL": {"unit": "classroom", "unit_cost": 25000.0, "default_qty": 2, "label": "classroom renovation"},
    "GREEN": {"unit": "m2", "unit_cost": 60.0, "default_qty": 500, "label": "m2 of green space"},
    "HEALTH": {"unit": "lot", "unit_cost": 40000.0, "default_qty": 1, "label": "health-centre equipment lot"},
    "OTHER": {"unit": "lot", "unit_cost": 20000.0, "default_qty": 1, "label": "unspecified public work"},
}

# Person A's ProposalCategory values are also accepted
CATEGORY_TO_TOPIC = {"ROADS": "ROAD", "WATER_SANITATION": "WATER", "GREEN_SPACES": "GREEN",
                     "PUBLIC_BUILDINGS": "SCHOOL", "LIGHTING": "LIGHTING", "WASTE_COLLECTION": "WASTE",
                     "OTHER": "OTHER"}

# Interior governorates: transport/logistics surcharge (assumption)
INTERIOR_GOVERNORATES = {"kasserine", "sidi bouzid", "gafsa", "kairouan", "tozeur", "kebili", "tataouine",
                         "siliana", "le kef", "kef", "jendouba", "beja", "zaghouan"}
INTERIOR_COEF = 1.10

# confidence -> +/- margin of the range
MARGINS = {"HIGH": 0.20, "MEDIUM": 0.35, "LOW": 0.60}


def _plain(text: str) -> str:
    """'Béja' -> 'beja', 'Sidi_Bouzid' -> 'sidi bouzid' (so accents/underscores do not break the match)."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return text.strip().lower().replace("_", " ").replace("-", " ")


def _money(x: float) -> str:
    return str(Decimal(str(x)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


class PublicWorksCostEstimator(BaseAgentSkill):
    skill_name = "PublicWorksCostEstimator"

    def execute(self, category: str, quantity: float | None = None, governorate: str | None = None) -> dict:
        """category: a topic (LIGHTING, ROAD, WATER, WASTE, SCHOOL, GREEN, HEALTH, OTHER)
        or one of Person A's ProposalCategory values (ROADS, WATER_SANITATION, ...)."""
        topic = (category or "OTHER").upper()
        topic = CATEGORY_TO_TOPIC.get(topic, topic)
        spec = UNIT_COSTS.get(topic, UNIT_COSTS["OTHER"])
        if topic not in UNIT_COSTS:
            topic = "OTHER"
        assumptions = []

        if quantity is not None and quantity > 0:
            qty = float(quantity)
            confidence = "HIGH" if topic != "OTHER" else "LOW"
            assumptions.append(f"{qty:g} {spec['unit']} as stated by citizens")
        else:
            qty = float(spec["default_qty"])
            confidence = "MEDIUM" if topic != "OTHER" else "LOW"
            assumptions.append(f"no quantity given: default of {qty:g} {spec['unit']} assumed")

        assumptions.append(f"illustrative unit cost {spec['unit_cost']:g} TND per {spec['label']}")

        coef = 1.0
        if governorate and _plain(governorate) in INTERIOR_GOVERNORATES:
            coef = INTERIOR_COEF
            assumptions.append(f"interior governorate: +{round((coef - 1) * 100)}% logistics surcharge")

        estimate = qty * spec["unit_cost"] * coef
        margin = MARGINS[confidence]
        return {
            "skill": self.skill_name,
            "topic": topic,
            "quantity": qty,
            "unit": spec["unit"],
            "low_tnd": round(estimate * (1 - margin), 3),
            "estimate_tnd": round(estimate, 3),
            "high_tnd": round(estimate * (1 + margin), 3),
            "confidence": confidence,
            "assumptions": assumptions,
            # ready for Proposal.estimated_cost_tnd / Proposal.cost_model_version
            "estimated_cost_tnd": _money(estimate),
            "cost_model_version": COST_MODEL_VERSION,
            "note": "Illustrative prices, to be replaced by the municipal bill of quantities.",
        }
