"""Skill 2 — QuadraticFundingMathSkill (Baladiya-Trust, Track 4).

Quadratic Funding (QF): citizens contribute small amounts to the municipal
proposals they support; the municipality's matching pool then adds money.

For one proposal with eligible contributions c1, c2, ..., cn (in TND):

    qf_score             = (sqrt(c1) + sqrt(c2) + ... + sqrt(cn))^2
    raw_matching_amount  = qf_score - (c1 + c2 + ... + cn)

Many small supporters  -> big match.   One big supporter -> match = 0.
(Formula "qf_standard_v1", as documented in Person A's FundingRound model.)

Steps of this skill:
  1. Validate every contribution: only ELIGIBLE, MONETARY_TND contributions with a
     positive amount below the maximum count. Others are rejected WITH a reason.
  2. Merge repeated contributions of the same participant to the same proposal
     (otherwise splitting 100 TND into four 25 TND payments would cheat the formula).
  3. Compute qf_score and the raw matching amount of every proposal.
  4. If the raw matches exceed the pool, scale them all down by the same factor.
  5. Apply a per-proposal cap (max share of the pool); the excess stays unallocated.
  6. Round DOWN to the millime (0.001 TND) so we never pay more than the pool.

Input  = rows shaped like Person A's `Contribution` model.
Output = rows shaped like Person A's `QFAllocationResult` model. Money is returned
as strings ("600.000") so it is exact for DecimalField AND JSON-safe for LangGraph.

All money decisions here are deterministic Python: no LLM is involved.
"""
import math
from collections import defaultdict
from decimal import ROUND_DOWN, Decimal

from .base import BaseAgentSkill

FORMULA_VERSION = "qf_standard_v1"
MILLIME = Decimal("0.001")


def _money(x: float) -> str:
    """Round DOWN to the millime and return an exact string, e.g. 600 -> '600.000'."""
    return str(Decimal(repr(x)).quantize(MILLIME, rounding=ROUND_DOWN))


class QuadraticFundingMathSkill(BaseAgentSkill):
    skill_name = "QuadraticFundingMathSkill"

    def __init__(self, max_contribution_tnd: float = 1000.0, max_project_share: float = 0.5,
                 count_support_weight: bool = False):
        # Default parameters; FundingRound.rules_config can override them per round.
        self.max_contribution_tnd = max_contribution_tnd  # biggest single contribution accepted
        self.max_project_share = max_project_share        # 0.5 = one proposal gets at most 50 % of the pool
        self.count_support_weight = count_support_weight  # team decision pending: non-monetary support in QF?

    # ------------------------------------------------------------------ step 1
    def _validate(self, contributions, eligible_participants, rules):
        accepted, rejected = [], []
        for i, c in enumerate(contributions):
            participant = str(c.get("participant_id", "")).strip()
            proposal = str(c.get("proposal_id", "")).strip()
            status = c.get("eligibility_status", "ELIGIBLE")
            ctype = c.get("contribution_type", "MONETARY_TND")
            raw = c.get("support_weight") if ctype == "VERIFIED_SUPPORT_WEIGHT" else c.get("amount_tnd")
            try:
                amount = float(raw)
            except (TypeError, ValueError):
                amount = float("nan")

            if not participant or not proposal:
                reason = "missing participant_id or proposal_id"
            elif status != "ELIGIBLE":
                reason = f"eligibility_status is {status}, not ELIGIBLE"
            elif ctype == "VERIFIED_SUPPORT_WEIGHT" and not rules["count_support_weight"]:
                reason = "non-monetary support is not counted in QF (rules_config.count_support_weight = false)"
            elif ctype not in ("MONETARY_TND", "VERIFIED_SUPPORT_WEIGHT"):
                reason = f"unknown contribution_type {ctype}"
            elif not math.isfinite(amount):
                reason = "amount is not a number"
            elif amount <= 0:
                reason = "amount must be > 0"
            elif amount > rules["max_contribution_tnd"]:
                reason = f"amount above maximum ({rules['max_contribution_tnd']} TND)"
            elif eligible_participants is not None and participant not in eligible_participants:
                reason = "participant has no valid residency proof"
            else:
                accepted.append({"participant_id": participant, "proposal_id": proposal, "amount": amount})
                continue
            rejected.append({"index": i, "participant_id": participant, "proposal_id": proposal, "reason": reason})
        return accepted, rejected

    # ------------------------------------------------------------------ main
    def execute(self, contributions: list[dict], matching_pool_tnd, rules_config: dict | None = None,
                eligible_participants: set[str] | None = None) -> dict:
        """
        contributions         : rows like Person A's Contribution model, e.g.
                                {"participant_id": "u1", "proposal_id": "p1", "amount_tnd": "10.000",
                                 "eligibility_status": "ELIGIBLE", "contribution_type": "MONETARY_TND"}
        matching_pool_tnd     : FundingRound.matching_pool_tnd (Decimal, str or number)
        rules_config          : FundingRound.rules_config, may override
                                max_contribution_tnd, max_project_share, count_support_weight
        eligible_participants : ids with a valid residency proof (None = do not check here)
        """
        pool = float(matching_pool_tnd)
        if not math.isfinite(pool) or pool < 0:
            raise ValueError("matching_pool_tnd must be a finite number >= 0")
        rules = {
            "max_contribution_tnd": float(self.max_contribution_tnd),
            "max_project_share": float(self.max_project_share),
            "count_support_weight": bool(self.count_support_weight),
        }
        rules.update({k: v for k, v in (rules_config or {}).items() if k in rules})

        accepted, rejected = self._validate(contributions, eligible_participants, rules)

        # step 2: one amount per (proposal, participant)
        per_proposal = defaultdict(lambda: defaultdict(float))
        for c in accepted:
            per_proposal[c["proposal_id"]][c["participant_id"]] += c["amount"]

        # step 3: qf score and raw match per proposal
        rows = []
        for proposal_id, participants in per_proposal.items():
            amounts = list(participants.values())
            total = sum(amounts)
            qf_score = sum(math.sqrt(a) for a in amounts) ** 2
            rows.append({"proposal_id": proposal_id, "n": len(amounts), "total": total,
                         "qf_score": qf_score, "raw": max(0.0, qf_score - total)})

        # step 4: scale down if the pool is too small
        total_raw = sum(r["raw"] for r in rows)
        scale = 1.0 if total_raw <= pool or total_raw == 0 else pool / total_raw

        # steps 5 + 6: cap, round down
        cap = rules["max_project_share"] * pool
        allocations = []
        for r in rows:
            scaled = r["raw"] * scale
            allocated = min(scaled, cap)
            allocations.append({
                # ---- QFAllocationResult fields ----
                "proposal_id": r["proposal_id"],
                "formula_version": FORMULA_VERSION,
                "eligible_contributor_count": r["n"],
                "direct_contributions_tnd": _money(r["total"]),
                "qf_score": str(Decimal(repr(r["qf_score"])).quantize(Decimal("0.000001"), rounding=ROUND_DOWN)),
                "raw_matching_amount_tnd": _money(r["raw"]),
                "allocated_matching_tnd": _money(allocated),
                # ---- extra explanation ----
                "capped": scaled > cap,
                "total_funding_tnd": _money(r["total"] + float(_money(allocated))),
                "share_of_pool": round(float(_money(allocated)) / pool, 4) if pool else 0.0,
            })

        allocations.sort(key=lambda a: Decimal(a["allocated_matching_tnd"]), reverse=True)
        total_allocated = sum((Decimal(a["allocated_matching_tnd"]) for a in allocations), Decimal("0.000"))
        pool_dec = Decimal(repr(pool)).quantize(MILLIME, rounding=ROUND_DOWN)

        return {
            "skill": self.skill_name,
            "formula_version": FORMULA_VERSION,
            "formula": "qf_score = (sum of sqrt(c_i))^2 ; raw match = qf_score - sum of c_i ; scaled to the pool, capped",
            "allocations": allocations,  # one QFAllocationResult per proposal, best first
            "total_allocated_tnd": str(total_allocated),
            "unallocated_tnd": str(pool_dec - total_allocated),
            "n_accepted": len(accepted),
            "rejected": rejected,
            # stored in QFAllocationResult.calculation_inputs for auditability
            "calculation_inputs": {
                "matching_pool_tnd": str(pool_dec),
                "scale_factor": round(scale, 6),
                "project_cap_tnd": _money(cap),
                "rules": rules,
                "n_contributions_received": len(contributions),
                "n_accepted": len(accepted),
                "n_rejected": len(rejected),
            },
        }
