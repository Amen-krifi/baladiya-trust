"""Unit tests for QuadraticFundingMathSkill — every expected value can be checked on paper."""
import pytest

from agent.skills.quadratic_funding_math import QuadraticFundingMathSkill


def c(voter, project, amount):
    return {"voter_id": voter, "project_id": project, "amount_tnd": amount}


def project(out, project_id):
    return next(p for p in out["projects"] if p["project_id"] == project_id)


@pytest.fixture
def skill():
    return QuadraticFundingMathSkill(max_contribution_tnd=1000, max_project_share=1.0)


def test_three_equal_contributors(skill):
    # (sqrt100 + sqrt100 + sqrt100)^2 - 300 = 30^2 - 300 = 600
    out = skill.execute([c("v1", "LIGHT", 100), c("v2", "LIGHT", 100), c("v3", "LIGHT", 100)], 10_000)
    assert project(out, "LIGHT")["final_match_tnd"] == 600
    assert project(out, "LIGHT")["total_funding_tnd"] == 900


def test_many_small_supporters_beat_one_big_supporter(skill):
    # A: 1 person x 100 -> 10^2 - 100 = 0     B: 100 people x 1 -> 100^2 - 100 = 9900
    data = [c("rich", "A", 100)] + [c(f"v{i}", "B", 1) for i in range(100)]
    out = skill.execute(data, 10_000)
    assert project(out, "A")["final_match_tnd"] == 0
    assert project(out, "B")["final_match_tnd"] == 9900
    assert out["projects"][0]["project_id"] == "B"  # ranking: B first


def test_pool_too_small_scales_everything_down(skill):
    # ideal: P1 = 600, P2 = (sqrt100 + sqrt100)^2 - 200 = 200 -> total 800; pool 400 -> factor 0.5
    data = [c("a", "P1", 100), c("b", "P1", 100), c("c", "P1", 100), c("d", "P2", 100), c("e", "P2", 100)]
    out = skill.execute(data, 400)
    assert out["scale_factor"] == 0.5
    assert project(out, "P1")["final_match_tnd"] == 300
    assert project(out, "P2")["final_match_tnd"] == 100
    assert out["total_matched_tnd"] <= 400


def test_project_cap(skill):
    capped = QuadraticFundingMathSkill(max_project_share=0.5)
    data = [c("a", "P1", 100), c("b", "P1", 100), c("c", "P1", 100)]  # ideal 600
    out = capped.execute(data, 1000)  # cap = 500
    assert project(out, "P1")["final_match_tnd"] == 500
    assert project(out, "P1")["capped"] is True
    assert out["unallocated_tnd"] == 500


def test_splitting_a_contribution_does_not_cheat(skill):
    # one voter pays 4 x 25 = 100 to the same project -> merged -> still ONE contributor -> match 0
    out = skill.execute([c("v1", "P1", 25)] * 4, 1000)
    assert project(out, "P1")["n_contributors"] == 1
    assert project(out, "P1")["final_match_tnd"] == 0


def test_invalid_contributions_are_rejected_with_a_reason(skill):
    data = [c("v1", "P1", 0), c("v2", "P1", -5), c("v3", "P1", "abc"), c("v4", "P1", 5000),
            c("", "P1", 10), c("v5", "P1", float("nan")), c("v6", "P1", 10)]
    out = skill.execute(data, 1000)
    assert out["n_accepted"] == 1
    assert len(out["rejected"]) == 6
    assert all(r["reason"] for r in out["rejected"])


def test_only_eligible_residents_count(skill):
    data = [c("resident", "P1", 100), c("outsider", "P1", 100)]
    out = skill.execute(data, 1000, eligible_voters={"resident"})
    assert out["rejected"][0]["reason"] == "voter has no valid residency proof"
    assert project(out, "P1")["n_contributors"] == 1


def test_never_pays_more_than_the_pool(skill):
    data = [c(f"v{i}", f"P{i % 3}", 7.77) for i in range(50)]
    out = skill.execute(data, 123.456)
    assert out["total_matched_tnd"] <= 123.456


def test_empty_input_and_bad_pool(skill):
    out = skill.execute([], 1000)
    assert out["projects"] == [] and out["total_matched_tnd"] == 0
    with pytest.raises(ValueError):
        skill.execute([], -1)