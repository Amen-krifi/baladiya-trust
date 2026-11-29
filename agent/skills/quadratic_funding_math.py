"""Skill 2 — QuadraticFundingMathSkill (Baladiya-Trust, Track 4).

Quadratic Funding (QF): citizens contribute small amounts to the municipal
projects they support; the municipality's matching pool then adds money.

For one project with eligible contributions c1, c2, ..., cn (in TND):

    ideal_match = (sqrt(c1) + sqrt(c2) + ... + sqrt(cn))^2 - (c1 + c2 + ... + cn)

Many small supporters  -> big match.   One big supporter -> match = 0.

Steps of this skill:
  1. Validate every contribution (positive, finite, not above the maximum,
     voter eligible). Invalid ones are rejected WITH a reason, never silently dropped.
  2. Merge repeated contributions of the same voter to the same project
     (otherwise splitting 100 TND into four 25 TND payments would cheat the formula).
  3. Compute the ideal match of every project.
  4. If the ideal matches exceed the pool, scale them all down by the same factor.
  5. Apply a per-project cap (max share of the pool); the excess stays unallocated.
  6. Round DOWN to the millime (0.001 TND) so we never pay more than the pool.

All money decisions here are deterministic Python: no LLM is involved.
"""
import math
from collections import defaultdict

from .base import BaseAgentSkill


def _floor_millime(x: float) -> float:
    """Round down to 3 decimals (1 millime = 0.001 TND)."""
    return math.floor(x * 1000 + 1e-9) / 1000


class QuadraticFundingMathSkill(BaseAgentSkill):
    skill_name = "QuadraticFundingMathSkill"

    def __init__(self, max_contribution_tnd: float = 1000.0, max_project_share: float = 0.5):
        # Parameters you can change live during the defense.
        self.max_contribution_tnd = max_contribution_tnd  # biggest single contribution accepted
        self.max_project_share = max_project_share        # 0.5 = one project gets at most 50% of the pool

    # ------------------------------------------------------------------ step 1
    def _validate(self, contributions, eligible_voters):
        accepted, rejected = [], []
        for i, c in enumerate(contributions):
            voter = str(c.get("voter_id", "")).strip()
            project = str(c.get("project_id", "")).strip()
            try:
                amount = float(c.get("amount_tnd"))
            except (TypeError, ValueError):
                amount = float("nan")

            if not voter or not project:
                reason = "missing voter_id or project_id"
            elif not math.isfinite(amount):
                reason = "amount is not a number"
            elif amount <= 0:
                reason = "amount must be > 0"
            elif amount > self.max_contribution_tnd:
                reason = f"amount above maximum ({self.max_contribution_tnd} TND)"
            elif eligible_voters is not None and voter not in eligible_voters:
                reason = "voter has no valid residency proof"
            else:
                accepted.append({"voter_id": voter, "project_id": project, "amount_tnd": amount})
                continue
            rejected.append({"index": i, "voter_id": voter, "project_id": project, "reason": reason})
        return accepted, rejected

    # ------------------------------------------------------------------ main
    def execute(self, contributions: list[dict], matching_pool_tnd: float,
                eligible_voters: set[str] | None = None) -> dict:
        """
        contributions     : [{"voter_id": "v1", "project_id": "LIGHT-01", "amount_tnd": 10.0}, ...]
        matching_pool_tnd : money the municipality adds on top (from the budget envelope)
        eligible_voters   : voter ids with a valid residency proof (None = do not check)
        """
        if not math.isfinite(matching_pool_tnd) or matching_pool_tnd < 0:
            raise ValueError("matching_pool_tnd must be a finite number >= 0")

        accepted, rejected = self._validate(contributions, eligible_voters)

        # step 2: one amount per (project, voter)
        per_project = defaultdict(lambda: defaultdict(float))
        for c in accepted:
            per_project[c["project_id"]][c["voter_id"]] += c["amount_tnd"]

        # step 3: ideal match per project
        projects = {}
        for project_id, voters in per_project.items():
            amounts = list(voters.values())
            sum_sqrt = sum(math.sqrt(a) for a in amounts)
            total = sum(amounts)
            projects[project_id] = {
                "project_id": project_id,
                "n_contributors": len(amounts),
                "total_contributions_tnd": round(total, 3),
                "sum_sqrt": round(sum_sqrt, 6),
                "ideal_match_tnd": round(max(0.0, sum_sqrt ** 2 - total), 3),
            }

        # step 4: scale down if the pool is too small
        total_ideal = sum(p["ideal_match_tnd"] for p in projects.values())
        scale = 1.0 if total_ideal <= matching_pool_tnd or total_ideal == 0 else matching_pool_tnd / total_ideal

        # steps 5 + 6: cap, round down, totals
        cap = self.max_project_share * matching_pool_tnd
        for p in projects.values():
            scaled = p["ideal_match_tnd"] * scale
            p["capped"] = scaled > cap
            p["final_match_tnd"] = _floor_millime(min(scaled, cap))
            p["total_funding_tnd"] = round(p["total_contributions_tnd"] + p["final_match_tnd"], 3)
            p["share_of_pool"] = round(p["final_match_tnd"] / matching_pool_tnd, 4) if matching_pool_tnd else 0.0

        total_matched = round(sum(p["final_match_tnd"] for p in projects.values()), 3)
        ranking = sorted(projects.values(), key=lambda p: p["final_match_tnd"], reverse=True)

        return {
            "skill": self.skill_name,
            "formula": "match = (sum of sqrt(c_i))^2 - sum of c_i, scaled to the pool, capped per project",
            "matching_pool_tnd": matching_pool_tnd,
            "scale_factor": round(scale, 6),
            "project_cap_tnd": round(cap, 3),
            "total_matched_tnd": total_matched,
            "unallocated_tnd": round(matching_pool_tnd - total_matched, 3),
            "projects": ranking,
            "n_accepted": len(accepted),
            "rejected": rejected,
        }