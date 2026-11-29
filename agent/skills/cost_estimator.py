"""Public-works cost estimator (Baladiya-Trust, Track 4).

Gives a cost RANGE (low / estimate / high) in TND, a confidence level and the
assumptions used. It never pretends to know an exact price.

IMPORTANT: the unit prices below are ILLUSTRATIVE assumptions for the demo,
not official Tunisian market prices. In a real deployment they would come from
the municipality's bill of quantities (bordereau des prix).
"""
from .base import BaseAgentSkill

# category -> unit, illustrative unit cost (TND), default quantity if the citizen gave none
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

# Interior governorates: transport/logistics surcharge (assumption)
INTERIOR_GOVERNORATES = {"kasserine", "sidi bouzid", "gafsa", "kairouan", "tozeur", "kebili", "tataouine",
                         "siliana", "le kef", "kef", "jendouba", "beja", "zaghouan"}
INTERIOR_COEF = 1.10

# confidence -> +/- margin of the range
MARGINS = {"HIGH": 0.20, "MEDIUM": 0.35, "LOW": 0.60}


class PublicWorksCostEstimator(BaseAgentSkill):
    skill_name = "PublicWorksCostEstimator"

    def execute(self, category: str, quantity: float | None = None, governorate: str | None = None) -> dict:
        category = (category or "OTHER").upper()
        spec = UNIT_COSTS.get(category, UNIT_COSTS["OTHER"])
        assumptions = []

        if quantity is not None and quantity > 0:
            qty = float(quantity)
            confidence = "HIGH" if category != "OTHER" else "LOW"
            assumptions.append(f"{qty:g} {spec['unit']} as stated by citizens")
        else:
            qty = float(spec["default_qty"])
            confidence = "MEDIUM" if category != "OTHER" else "LOW"
            assumptions.append(f"no quantity given: default of {qty:g} {spec['unit']} assumed")

        assumptions.append(f"illustrative unit cost {spec['unit_cost']:g} TND per {spec['label']}")

        coef = 1.0
        if governorate and governorate.strip().lower().replace("_", " ") in INTERIOR_GOVERNORATES:
            coef = INTERIOR_COEF
            assumptions.append(f"interior governorate: +{round((coef - 1) * 100)}% logistics surcharge")

        estimate = qty * spec["unit_cost"] * coef
        margin = MARGINS[confidence]
        return {
            "skill": self.skill_name,
            "category": category,
            "quantity": qty,
            "unit": spec["unit"],
            "low_tnd": round(estimate * (1 - margin), 3),
            "estimate_tnd": round(estimate, 3),
            "high_tnd": round(estimate * (1 + margin), 3),
            "confidence": confidence,
            "assumptions": assumptions,
            "note": "Illustrative prices, to be replaced by the municipal bill of quantities.",
        }
