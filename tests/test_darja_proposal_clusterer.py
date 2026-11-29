"""Unit tests for DarjaProposalClustererSkill and PublicWorksCostEstimator."""
import pytest

from agent.skills.cost_estimator import PublicWorksCostEstimator
from agent.skills.darja_proposal_clusterer import (DarjaProposalClustererSkill, classify, detect_script,
                                                   extract_quantities, normalize, to_proposal_language)

DARJA = "نحبّو يضوّيو الحومة"
FRENCH = "Il faut installer des lampadaires dans notre quartier"
MSA = "نطالبوا بإنارة الطريق الرئيسية"


@pytest.fixture
def skill():
    return DarjaProposalClustererSkill()


# ---------------------------------------------------------------- normalization & language
def test_normalize_removes_shadda_and_unifies_letters():
    assert normalize(DARJA) == "نحبو يضويو الحومه"
    assert normalize("إنارة") == "اناره"
    assert normalize("Éclairage") == "eclairage"
    assert normalize("٢٠ عمود") == "20 عمود"


def test_detect_script():
    assert detect_script(normalize(DARJA)) == "ar"
    assert detect_script(normalize(FRENCH)) == "fr"
    assert detect_script(normalize("nheb dhaw fil 7ouma barcha")) == "ar-latn"
    assert detect_script(normalize("")) == "unknown"


@pytest.mark.parametrize("text,expected", [
    (DARJA, "DARJA"),
    ("nheb dhaw fil 7ouma barcha", "DARJA"),          # Arabizi is Darja too
    (FRENCH, "FRENCH"),
    ("الضو مطفي fil quartier mta3na depuis 3 mois", "MIXED"),
])
def test_language_uses_person_a_values(text, expected):
    norm = normalize(text)
    assert to_proposal_language(norm, detect_script(norm)) == expected


# ---------------------------------------------------------------- categories
@pytest.mark.parametrize("text,expected", [
    (DARJA, "LIGHTING"),
    (FRENCH, "LIGHTING"),
    (MSA, "LIGHTING"),
    ("nheb dhaw fil 7ouma", "LIGHTING"),
    ("Il y a des nids de poule partout sur la chaussée", "ROAD"),
    ("الزبلة مكدسة قدام الديار", "WASTE"),
    ("fuite d'eau devant l'école", "WATER"),
])
def test_categories(text, expected):
    assert classify(normalize(text))[0] == expected


def test_no_false_positive_on_unrelated_text():
    category, confidence, _ = classify(normalize("عضو المجلس البلدي ما جاش"))
    assert category == "OTHER" and confidence < 0.5


# ---------------------------------------------------------------- quantities
def test_extract_quantities():
    assert extract_quantities(normalize("Il faut 30 lampadaires")) == [{"quantity": 30.0, "unit": "lamp"}]
    assert extract_quantities(normalize("نحبو ٢٠ عمود الضو")) == [{"quantity": 20.0, "unit": "lamp"}]
    assert extract_quantities(normalize("réparer 2 km de route")) == [{"quantity": 2000.0, "unit": "meter"}]


# ---------------------------------------------------------------- clustering
def test_three_languages_one_cluster_nothing_deleted(skill):
    data = [{"proposal_id": "p1", "text": DARJA, "municipality": "Sbeitla"},
            {"proposal_id": "p2", "text": FRENCH, "municipality": "Sbeitla"},
            {"proposal_id": "p3", "text": MSA, "municipality": "Sbeitla"},
            {"proposal_id": "p4", "text": "الزبلة مكدسة قدام الديار", "municipality": "Sbeitla"}]
    out = skill.execute(data)
    assert out["n_proposals"] == 4                      # nothing deleted
    assert out["n_clusters"] == 2
    lighting = next(c for c in out["clusters"] if c["category"] == "LIGHTING")
    assert sorted(lighting["proposal_ids"]) == ["p1", "p2", "p3"]
    assert {p["original_text"] for p in out["proposals"]} == {d["text"] for d in data}


def test_different_municipalities_are_not_merged(skill):
    data = [{"proposal_id": "p1", "text": DARJA, "municipality": "Sbeitla"},
            {"proposal_id": "p2", "text": DARJA, "municipality": "Gafsa"}]
    assert skill.execute(data)["n_clusters"] == 2


def test_near_duplicates_are_flagged(skill):
    data = [{"proposal_id": "p1", "text": DARJA, "municipality": "Sbeitla"},
            {"proposal_id": "p2", "text": "نحبو يضويو الحومة!!", "municipality": "Sbeitla"},
            {"proposal_id": "p3", "text": FRENCH, "municipality": "Sbeitla"}]
    pairs = skill.execute(data)["clusters"][0]["near_duplicates"]
    assert [(p["a"], p["b"]) for p in pairs] == [("p1", "p2")]


def test_cluster_uses_max_quantity_not_sum(skill):
    data = [{"proposal_id": "p1", "text": "Il faut 30 lampadaires", "municipality": "Sbeitla"},
            {"proposal_id": "p2", "text": "On veut 10 lampadaires", "municipality": "Sbeitla"}]
    cost = skill.execute(data)["clusters"][0]["cost_estimate"]
    assert cost["quantity"] == 30


@pytest.mark.parametrize("text,category", [
    (DARJA, "LIGHTING"),
    ("Il y a des nids de poule partout sur la chaussée", "ROADS"),
    ("fuite d'eau devant la maison", "WATER_SANITATION"),
    ("lazem jnina lel sghar", "GREEN_SPACES"),
    ("المدرسة تحب ترميم", "PUBLIC_BUILDINGS"),
    ("الزبلة مكدسة قدام الديار", "OTHER"),            # no waste category in Person A's model yet
])
def test_category_uses_person_a_values(skill, text, category):
    assert skill.parse_one(text)["category"] == category


def test_cluster_has_proposalcluster_fields(skill):
    data = [{"proposal_id": "p1", "text": DARJA, "municipality": "Sbeitla"},
            {"proposal_id": "p2", "text": FRENCH, "municipality": "Sbeitla"}]
    cluster = skill.execute(data, governorate="Kasserine")["clusters"][0]
    assert cluster["canonical_title"] == "Street lighting - Sbeitla"
    assert cluster["review_status"] == "PENDING_REVIEW"
    assert cluster["model_version"] == "darja-lexicon-v1"
    assert 0 <= float(cluster["similarity_score"]) <= 1 and len(cluster["similarity_score"].split(".")[1]) == 4
    assert cluster["languages"] == ["DARJA", "FRENCH"]


def test_proposals_get_the_fields_to_update(skill):
    data = [{"proposal_id": "p1", "text": "Il faut 30 lampadaires", "municipality": "Sbeitla"}]
    p = skill.execute(data, governorate="Kasserine")["proposals"][0]
    assert p["status"] == "CLUSTERED" and p["cluster_id"] == "C001"
    assert p["estimated_cost_tnd"] == "49500.000"      # 30 x 1500 x 1.10, string for a DecimalField
    assert p["cost_model_version"] == "illustrative_v1"


# ---------------------------------------------------------------- cost estimator
def test_cost_with_stated_quantity_is_high_confidence():
    out = PublicWorksCostEstimator().execute("LIGHTING", 30, "Sousse")
    assert out["estimate_tnd"] == 45000            # 30 x 1500
    assert (out["low_tnd"], out["high_tnd"]) == (36000, 54000)  # +/- 20 %
    assert out["confidence"] == "HIGH"


def test_cost_interior_surcharge_and_default_quantity():
    out = PublicWorksCostEstimator().execute("LIGHTING", None, "Kasserine")
    assert out["confidence"] == "MEDIUM"
    assert out["estimate_tnd"] == pytest.approx(20 * 1500 * 1.10)
    assert any("default" in a for a in out["assumptions"])


def test_cost_unknown_category_is_low_confidence():
    out = PublicWorksCostEstimator().execute("OTHER")
    assert out["confidence"] == "LOW"
    assert out["low_tnd"] < out["estimate_tnd"] < out["high_tnd"]


def test_cost_accepts_person_a_categories_and_accents():
    out = PublicWorksCostEstimator().execute("ROADS", 100, "Béja")   # accent must not break the surcharge
    assert out["topic"] == "ROAD"
    assert out["estimated_cost_tnd"] == "13200.000"                # 100 m x 120 x 1.10
