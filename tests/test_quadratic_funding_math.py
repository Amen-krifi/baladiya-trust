"""Unit tests for QuadraticFundingMathSkill — every expected value can be checked on paper.

Input rows look like Person A's Contribution model, output rows like QFAllocationResult.
"""
import json
from decimal import Decimal

import pytest

from agent.skills.quadratic_funding_math import QuadraticFundingMathSkill

QF_RESULT_FIELDS = {"proposal_id", "formula_version", "eligible_contributor_count", "direct_contributions_tnd",
                    "qf_score", "raw_matching_amount_tnd", "allocated_matching_tnd"}


def c(participant, proposal, amount, status="ELIGIBLE", ctype="MONETARY_TND"):
    return {"participant_id": participant, "proposal_id": proposal, "amount_tnd": amount,
            "eligibility_status": status, "contribution_type": ctype}


def alloc(out, proposal_id):
    return next(a for a in out["allocations"] if a["proposal_id"] == proposal_id)


def tnd(value):
    return Decimal(value)


@pytest.fixture
def skill():
    return QuadraticFundingMathSkill(max_contribution_tnd=1000, max_project_share=1.0)


def test_three_equal_contributors(skill):
    # qf_score = (sqrt100 + sqrt100 + sqrt100)^2 = 900 ; raw match = 900 - 300 = 600
    out = skill.execute([c("u1", "LIGHT", 100), c("u2", "LIGHT", 100), c("u3", "LIGHT", 100)], 10_000)
    a = alloc(out, "LIGHT")
    assert tnd(a["qf_score"]) == 900
    assert tnd(a["raw_matching_amount_tnd"]) == 600
    assert tnd(a["allocated_matching_tnd"]) == 600
    assert tnd(a["total_funding_tnd"]) == 900


def test_many_small_supporters_beat_one_big_supporter(skill):
    # A: 1 person x 100 -> 10^2 - 100 = 0     B: 100 people x 1 -> 100^2 - 100 = 9900
    data = [c("rich", "A", 100)] + [c(f"u{i}", "B", 1) for i in range(100)]
    out = skill.execute(data, 10_000)
    assert tnd(alloc(out, "A")["allocated_matching_tnd"]) == 0
    assert tnd(alloc(out, "B")["allocated_matching_tnd"]) == 9900
    assert out["allocations"][0]["proposal_id"] == "B"  # ranking: B first


def test_pool_too_small_scales_everything_down(skill):
    # raw: P1 = 600, P2 = (sqrt100 + sqrt100)^2 - 200 = 200 -> total 800; pool 400 -> factor 0.5
    data = [c("a", "P1", 100), c("b", "P1", 100), c("c", "P1", 100), c("d", "P2", 100), c("e", "P2", 100)]
    out = skill.execute(data, "400.000")  # Decimal fields arrive as strings or Decimal
    assert out["calculation_inputs"]["scale_factor"] == 0.5
    assert tnd(alloc(out, "P1")["allocated_matching_tnd"]) == 300
    assert tnd(alloc(out, "P2")["allocated_matching_tnd"]) == 100
    assert tnd(out["total_allocated_tnd"]) <= 400


def test_project_cap_from_rules_config():
    skill = QuadraticFundingMathSkill()  # default cap 50 %
    data = [c("a", "P1", 100), c("b", "P1", 100), c("c", "P1", 100)]  # raw 600
    out = skill.execute(data, Decimal("1000"), rules_config={"max_project_share": 0.4})  # cap = 400
    assert tnd(alloc(out, "P1")["allocated_matching_tnd"]) == 400
    assert alloc(out, "P1")["capped"] is True
    assert tnd(out["unallocated_tnd"]) == 600
    assert out["calculation_inputs"]["rules"]["max_project_share"] == 0.4


def test_splitting_a_contribution_does_not_cheat(skill):
    # one participant pays 4 x 25 = 100 to the same proposal -> merged -> ONE contributor -> match 0
    out = skill.execute([c("u1", "P1", 25)] * 4, 1000)
    assert alloc(out, "P1")["eligible_contributor_count"] == 1
    assert tnd(alloc(out, "P1")["allocated_matching_tnd"]) == 0


def test_invalid_contributions_are_rejected_with_a_reason(skill):
    data = [c("u1", "P1", 0), c("u2", "P1", -5), c("u3", "P1", "abc"), c("u4", "P1", 5000),
            c("", "P1", 10), c("u5", "P1", float("nan")), c("u6", "P1", 10)]
    out = skill.execute(data, 1000)
    assert out["n_accepted"] == 1
    assert len(out["rejected"]) == 6
    assert all(r["reason"] for r in out["rejected"])


def test_only_eligible_contributions_count(skill):
    data = [c("u1", "P1", 100), c("u2", "P1", 100, status="PENDING"), c("u3", "P1", 100, status="REVOKED")]
    out = skill.execute(data, 1000)
    assert alloc(out, "P1")["eligible_contributor_count"] == 1
    assert {r["reason"] for r in out["rejected"]} == {"eligibility_status is PENDING, not ELIGIBLE",
                                                     "eligibility_status is REVOKED, not ELIGIBLE"}


def test_non_monetary_support_not_counted_by_default(skill):
    data = [c("u1", "P1", 100), {**c("u2", "P1", 0, ctype="VERIFIED_SUPPORT_WEIGHT"), "support_weight": "1.0000"}]
    out = skill.execute(data, 1000)
    assert out["n_accepted"] == 1
    assert "non-monetary" in out["rejected"][0]["reason"]


def test_only_residents_with_proof_count(skill):
    data = [c("resident", "P1", 100), c("outsider", "P1", 100)]
    out = skill.execute(data, 1000, eligible_participants={"resident"})
    assert out["rejected"][0]["reason"] == "participant has no valid residency proof"
    assert alloc(out, "P1")["eligible_contributor_count"] == 1


def test_never_pays_more_than_the_pool(skill):
    data = [c(f"u{i}", f"P{i % 3}", 7.77) for i in range(50)]
    out = skill.execute(data, "123.456")
    assert tnd(out["total_allocated_tnd"]) <= tnd("123.456")


def test_output_matches_qfallocationresult_and_is_json_safe(skill):
    out = skill.execute([c("u1", "P1", 10), c("u2", "P1", 40)], 1000)
    assert QF_RESULT_FIELDS <= set(out["allocations"][0])
    assert out["allocations"][0]["formula_version"] == "qf_standard_v1"
    assert len(out["allocations"][0]["allocated_matching_tnd"].split(".")[1]) == 3  # millimes
    json.dumps(out)  # must not raise: LangGraph saves this state in PostgreSQL


def test_empty_input_and_bad_pool(skill):
    out = skill.execute([], 1000)
    assert out["allocations"] == [] and tnd(out["total_allocated_tnd"]) == 0
    with pytest.raises(ValueError):
        skill.execute([], -1)
