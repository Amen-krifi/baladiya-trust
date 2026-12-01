"""Skill 1 — DarjaProposalClustererSkill (Baladiya-Trust, Track 4).

Citizens send proposals in Tunisian Darja (Arabic script), Darja in Latin
letters ("Arabizi": nheb dhaw fil 7ouma) or French. This skill:

  1. normalizes the text (removes diacritics/shadda, unifies alef forms, ...)
  2. detects the script ("ar", "ar-latn" = Arabizi, "fr") and converts it to
     Person A's ProposalLanguage: DARJA, FRENCH or MIXED
  3. finds the TOPIC (LIGHTING, ROAD, WATER, WASTE, SCHOOL, GREEN, HEALTH, OTHER)
     with a multilingual keyword lexicon, and a confidence score, then converts it
     to Person A's ProposalCategory (LIGHTING, ROADS, WATER_SANITATION, GREEN_SPACES,
     PUBLIC_BUILDINGS, WASTE_COLLECTION, OTHER)
  4. extracts quantities ("30 lampadaires", "20 عمود", "500 m")
  5. groups proposals of the SAME municipality and SAME topic into one cluster
  6. flags near-duplicate texts (character TF-IDF + cosine similarity >= 0.85),
     a hint of copy-paste / sybil submissions
  7. estimates the cost of every cluster with PublicWorksCostEstimator

Output fields match Person A's models:
  - every cluster has the ProposalCluster fields (canonical_title, canonical_summary,
    similarity_score, model_version, review_status = PENDING_REVIEW)
  - every proposal has the Proposal fields to update (category, language, status = CLUSTERED,
    estimated_cost_tnd, cost_model_version)

It NEVER deletes a proposal: every original text is kept, and a human confirms each cluster.
Deterministic and offline (no LLM), so it is fast and unit-testable. The LangGraph
agent may ask the LLM for help only when the category is OTHER / low confidence.
"""
import re
import unicodedata
from collections import defaultdict

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .base import BaseAgentSkill
from .cost_estimator import PublicWorksCostEstimator

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
ARABIC_LETTER = re.compile(r"[؀-ۿ]")
LATIN_LETTER = re.compile(r"[a-z]")

# Multilingual lexicon (normalized forms). Arabic keywords match as substrings
# (Darja glues prefixes: بال، و، ف). Latin keywords match at the start of a word.
LEXICON = {
    "LIGHTING": ["الضو", "ضوء", "يضوي", "تضوي", "نضوي", "اضاء", "انار", "تنوير", "عمود", "لمبه", "لمبات",
                 "lampadaire", "eclairage", "lumiere", "ampoule", "poteau",
                 "dhaw", "dhou", "dhawi", "thaw", "lampa"],
    "ROAD": ["حفر", "زفت", "تعبيد", "رصيف", "دودان",
             "nid de poule", "nids de poule", "goudron", "bitume", "asphalte", "chaussee", "trottoir",
             "7fer", "7afra", "zeft", "trotwar"],
    "WATER": ["الماء", "صوناد", "قنوات", "ماء الشرب", "تسرب", "الواد الحار",
              "eau", "canalisation", "fuite", "sonede", "onas", "egout", "assainissement",
              "9anawet"],
    "WASTE": ["زبله", "الزبل", "فضلات", "حاويه", "حاويات", "قمامه",
              "ordure", "dechet", "poubelle", "conteneur",
              "zebla", "zbel", "poubel"],
    "SCHOOL": ["مدرسه", "المكتب", "معهد", "قسم", "اقسام",
               "ecole", "college", "lycee", "salle de classe", "classe",
               "madrsa", "medrsa", "lekol"],
    "GREEN": ["حديقه", "جنينه", "شجر", "مساحه خضراء",
              "jardin", "parc", "espace vert", "arbre",
              "jnina", "jnayna"],
    "HEALTH": ["مستوصف", "سبيطار", "صحه", "طبيب",
               "dispensaire", "centre de sante", "hopital", "medecin",
               "sbitar", "mostawsef"],
}
CATEGORY_ORDER = list(LEXICON)  # tie-break order

MODEL_VERSION = "darja-lexicon-v1"

# fine-grained topic -> Person A's ProposalCategory
# WASTE maps to Person A's WASTE_COLLECTION category (added in main).
TOPIC_TO_CATEGORY = {
    "LIGHTING": "LIGHTING",
    "ROAD": "ROADS",
    "WATER": "WATER_SANITATION",
    "GREEN": "GREEN_SPACES",
    "SCHOOL": "PUBLIC_BUILDINGS",
    "HEALTH": "PUBLIC_BUILDINGS",
    "WASTE": "WASTE_COLLECTION",
    "OTHER": "OTHER",
}
TOPIC_LABEL = {"LIGHTING": "Street lighting", "ROAD": "Roads & pavements", "WATER": "Water & sanitation",
               "WASTE": "Waste collection", "SCHOOL": "School building", "GREEN": "Green space",
               "HEALTH": "Health centre", "OTHER": "Other municipal work"}

FRENCH_HINTS = {"le", "la", "les", "des", "du", "de", "il", "faut", "notre", "nous", "pour", "dans", "est",
                "une", "un", "et", "quartier", "rue", "svp", "merci"}
ARABIZI_HINTS = {"nheb", "n7eb", "nhebou", "fil", "fel", "mta3", "barcha", "ya", "khouya", "3andna", "famma",
                 "7ouma", "houma", "behi", "ma3andnech", "lazem", "lazemna"}

# number + unit word ("30 lampadaires", "20 عمود", "500 m")
UNIT_WORDS = {
    "lamp": ["lampadaire", "lampe", "poteau", "ampoule", "عمود", "اعمده", "لمبه", "لمبات", "lampa"],
    "meter": ["metre", "m", "متر", "mitro"],
    "km": ["km", "kilometre", "كلم", "كيلومتر"],
    "container": ["conteneur", "poubelle", "حاويه", "حاويات"],
    "classroom": ["classe", "salle", "قسم", "اقسام"],
    "m2": ["m2", "متر مربع"],
}
QTY_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*([^\s\d]+(?:\s+مربع)?)")


def normalize(text: str) -> str:
    """Lowercase, remove accents/diacritics/shadda, unify Arabic letter variants, keep digits."""
    text = (text or "").translate(ARABIC_DIGITS).lower()
    text = unicodedata.normalize("NFKD", text)
    # drop combining marks: French accents, Arabic tashkeel + shadda, hamza on alef (أ إ آ -> ا)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    text = text.replace("ى", "ي").replace("ة", "ه").replace("ـ", "")
    text = re.sub(r"[^\w\s']", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def detect_script(norm: str) -> str:
    """"ar" (Arabic letters), "ar-latn" (Arabizi), "fr" (French) or "unknown"."""
    arabic = len(ARABIC_LETTER.findall(norm))
    latin = len(LATIN_LETTER.findall(norm))
    if arabic == 0 and latin == 0:
        return "unknown"
    if arabic >= latin:
        return "ar"
    words = set(norm.split())
    arabizi_score = len(words & ARABIZI_HINTS) + len(re.findall(r"[a-z][379][a-z]|^[379]|\s[379][a-z]", norm))
    french_score = len(words & FRENCH_HINTS)
    return "ar-latn" if arabizi_score > french_score else "fr"


def to_proposal_language(norm: str, script: str) -> str:
    """Person A's ProposalLanguage: DARJA, FRENCH or MIXED."""
    arabic = len(ARABIC_LETTER.findall(norm))
    latin = len(LATIN_LETTER.findall(norm))
    total = arabic + latin
    if total and min(arabic, latin) / total >= 0.2:
        return "MIXED"  # real mix of Arabic script and Latin letters in the same text
    if script in ("ar", "ar-latn"):
        return "DARJA"
    if script == "fr":
        return "FRENCH"
    return "MIXED"  # unknown: Person A's default value


def _keyword_hits(norm: str, keyword: str) -> bool:
    if ARABIC_LETTER.search(keyword):
        return keyword in norm
    return re.search(r"\b" + re.escape(keyword), norm) is not None


def classify(norm: str) -> tuple[str, float, list[str]]:
    hits = {cat: [k for k in kws if _keyword_hits(norm, k)] for cat, kws in LEXICON.items()}
    counts = {cat: len(set(h)) for cat, h in hits.items()}
    total = sum(counts.values())
    if total == 0:
        return "OTHER", 0.2, []
    best = max(CATEGORY_ORDER, key=lambda c: (counts[c], -CATEGORY_ORDER.index(c)))
    confidence = round(counts[best] / total * min(1.0, 0.6 + 0.2 * counts[best]), 2)
    return best, confidence, sorted(set(hits[best]))


def extract_quantities(norm: str) -> list[dict]:
    found = []
    for number, word in QTY_PATTERN.findall(norm):
        for unit, words in UNIT_WORDS.items():
            if any(word == w or word.startswith(w) and len(w) > 2 for w in words):
                qty = float(number.replace(",", "."))
                if unit == "km":
                    unit, qty = "meter", qty * 1000
                found.append({"quantity": qty, "unit": unit})
                break
    return found


class DarjaProposalClustererSkill(BaseAgentSkill):
    skill_name = "DarjaProposalClustererSkill"

    def __init__(self, duplicate_threshold: float = 0.85):
        self.duplicate_threshold = duplicate_threshold  # parameter you can change live
        self.estimator = PublicWorksCostEstimator()

    def parse_one(self, text: str, proposal_id: str = "p0", municipality: str = "") -> dict:
        norm = normalize(text)
        topic, confidence, keywords = classify(norm)
        script = detect_script(norm)
        return {
            "proposal_id": str(proposal_id),
            "municipality": municipality,
            "original_text": text,  # kept unchanged for human review
            "normalized_text": norm,
            "script": script,                                  # ar / ar-latn / fr / unknown
            "language": to_proposal_language(norm, script),    # Proposal.language
            "topic": topic,                                    # fine-grained (used for clustering and cost)
            "category": TOPIC_TO_CATEGORY[topic],              # Proposal.category
            "category_confidence": confidence,
            "matched_keywords": keywords,
            "quantities": extract_quantities(norm),
        }

    def _near_duplicates(self, members: list[dict]) -> list[dict]:
        if len(members) < 2:
            return []
        texts = [m["normalized_text"] or "-" for m in members]
        sim = cosine_similarity(TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4)).fit_transform(texts))
        pairs = []
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                if sim[i, j] >= self.duplicate_threshold:
                    pairs.append({"a": members[i]["proposal_id"], "b": members[j]["proposal_id"],
                                  "similarity": round(float(sim[i, j]), 3)})
        return pairs

    def execute(self, proposals: list[dict], governorate: str | None = None) -> dict:
        """proposals: [{"proposal_id": "p1", "text": "...", "municipality": "Sbeitla"}, ...]"""
        parsed = [self.parse_one(p.get("text", ""), p.get("proposal_id", f"p{i}"), p.get("municipality", ""))
                  for i, p in enumerate(proposals)]

        groups = defaultdict(list)
        for p in parsed:
            groups[(p["municipality"], p["topic"])].append(p)

        clusters = []
        for n, ((municipality, topic), members) in enumerate(sorted(groups.items()), start=1):
            unit = self.estimator.execute(topic)["unit"]
            stated = [q["quantity"] for m in members for q in m["quantities"] if q["unit"] == unit]
            # MAX, not SUM: several citizens usually describe the SAME need
            quantity = max(stated) if stated else None
            cost = self.estimator.execute(topic, quantity, governorate)
            representative = max(members, key=lambda m: (m["category_confidence"], len(m["matched_keywords"])))
            languages = sorted({m["language"] for m in members})
            cohesion = sum(m["category_confidence"] for m in members) / len(members)
            clusters.append({
                "cluster_id": f"C{n:03d}",
                "municipality": municipality,
                "topic": topic,
                "category": TOPIC_TO_CATEGORY[topic],
                "size": len(members),
                "proposal_ids": [m["proposal_id"] for m in members],
                "languages": languages,
                # ---- ProposalCluster fields ----
                "canonical_title": f"{TOPIC_LABEL[topic]} - {municipality or 'unknown municipality'}",
                "canonical_summary": (f"{len(members)} citizen proposal(s) ({', '.join(languages)}). "
                                      f"Example: {representative['original_text'][:200]}"),
                "similarity_score": f"{cohesion:.4f}",  # mean category confidence, 0..1 (DecimalField 5,4)
                "model_version": MODEL_VERSION,
                "review_status": "PENDING_REVIEW",       # a human confirms every cluster
                # --------------------------------
                "representative_text": representative["original_text"],
                "near_duplicates": self._near_duplicates(members),
                "needs_human_review": topic == "OTHER" or min(m["category_confidence"] for m in members) < 0.5,
                "cost_estimate": cost,
            })
            for m in members:  # Proposal fields to update after clustering
                m.update({"cluster_id": f"C{n:03d}", "status": "CLUSTERED",
                          "estimated_cost_tnd": cost["estimated_cost_tnd"],
                          "cost_model_version": cost["cost_model_version"]})

        clusters.sort(key=lambda c: c["size"], reverse=True)
        return {
            "skill": self.skill_name,
            "n_proposals": len(parsed),
            "n_clusters": len(clusters),
            "proposals": parsed,
            "clusters": clusters,
        }
