"""Contractor page (citizen accounts flagged is_contractor by an administrator).

Only projects the backend lists in /api/v1/projects/assigned/ appear here: the contractor named on the contract
or given an active ContractorAssignment. Reporting progress calls /api/v1/milestones/{id}/submit-progress/, which
checks the assignment again and refuses verified milestones. A contractor never verifies work or approves a
payment: an auditor does, in person.
"""

import streamlit as st

from dashboard import state
from dashboard.i18n import t
from dashboard.ui import components as ui

MS_LABEL = {"PENDING": "À démarrer", "IN_PROGRESS": "En cours", "EVIDENCE_SUBMITTED": "Avancement déclaré",
            "UNDER_REVIEW": "En vérification", "VERIFIED": "Vérifiée par un auditeur", "REJECTED": "Refusée"}
MS_KIND = {"VERIFIED": "good", "REJECTED": "critical", "EVIDENCE_SUBMITTED": "warn", "UNDER_REVIEW": "warn"}


def render():
    ui.page_header("Mes chantiers", "Projets qui vous sont explicitement attribués. Déclarez l'avancement des "
                   "étapes ; un auditeur le vérifie sur place avant tout paiement.", t("nav_participation"))
    state.show_flash()
    ok, projects = state.get("/api/v1/projects/assigned/")
    if not ok:
        st.error(projects)
        return
    if not projects:
        ui.empty("🏗️", "Aucun chantier attribué",
                 "Un administrateur doit vous attribuer un projet avant que vous puissiez déclarer un avancement.")
        return
    labels = {p["id"]: p["title"] for p in projects}
    pid = st.selectbox("Projet", list(labels), format_func=labels.get, key="ct_project")
    project = next(p for p in projects if p["id"] == pid)
    milestones = sorted(project.get("milestones") or [], key=lambda m: m.get("sequence_number", 0))
    done = sum(1 for m in milestones if m.get("status") == "VERIFIED")
    ui.kpi_row([
        ui.kpi("Étapes vérifiées", f"{done}/{len(milestones)}" if milestones else t("data_unavailable")),
        ui.kpi("Valeur du contrat", ui.money(project.get("contract_value_tnd"))),
        ui.kpi(t("status"), str(project.get("status") or "—").replace("_", " ").title()),
    ])
    if not milestones:
        ui.empty("📋", "Aucune étape définie", "Les étapes du contrat n'ont pas encore été saisies.")
        return
    for m in milestones:
        status = m.get("status", "PENDING")
        right = ui.pill(MS_LABEL.get(status, status), MS_KIND.get(status, "neutral"))
        ui.html(ui.card(f"{m.get('sequence_number')}. {m.get('title', '')}",
                        f"Échéance : {m.get('due_date') or '—'} · avancement déclaré "
                        f"{int(m.get('completion_percentage') or 0)} %", "", right))
        if status == "VERIFIED":
            continue
        with st.form(f"ct_ms_{m['id']}", clear_on_submit=False):
            pct = st.slider("Avancement (%)", 0, 100, int(m.get("completion_percentage") or 0), step=5)
            go = st.form_submit_button("Déclarer l'avancement")
        if go:
            ok, body = state.act("POST", f"/api/v1/milestones/{m['id']}/submit-progress/",
                                 {"completion_percentage": pct})
            if ok:
                state.flash("success", "Avancement enregistré : en attente de vérification par un auditeur.")
                st.rerun()
            else:
                st.error(body)
