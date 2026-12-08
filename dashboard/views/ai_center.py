"""AI Municipal Intelligence Center.

* Assistant (everyone human): messages go to Person B's LangGraph agent through POST /api/v1/agent/ask/
  (CITIZEN_PROPOSAL trigger). There is no separate chatbot in the dashboard.
* Staff: run history, step-by-step trace (nodes, MCP tools, skills), urgent audit trigger, and the human
  decision on runs that wait for one. The agent only recommends; the backend enforces the human gate.
"""

import json

import pandas as pd
import streamlit as st

from dashboard import data, nav, state
from dashboard.i18n import t
from dashboard.ui import components as ui
from dashboard.ui import theme

EXAMPLES = ["شنوة صار في مشروع الطريق؟", "Pourquoi ce chantier est-il en retard ?",
            "Check the status of the municipal lighting project.", "Explain the latest critical anomalies.",
            "Show the budget remaining for this project."]
SKILLS = ("DarjaProposalClusterer", "QuadraticFundingMath", "ZKSoulboundResidencyVoter")
STEP_STYLE = {"SUCCEEDED": (theme.GOOD, "✓"), "FAILED": (theme.CRITICAL, "✕"), "SKIPPED": (theme.INK_3, "–")}


def _status_banner():
    ok, s = state.get("/api/v1/agent/status/")
    if not ok:
        st.warning(f"Statut de l'agent inconnu : {s}")
        return {}
    if not s["agent_available"]:
        st.error("L'agent IA n'est pas installé sur ce serveur (bibliothèques LangGraph absentes) : les demandes "
                 "seront refusées avec une erreur 503, rien n'est simulé.")
    elif s["offline_mode"]:
        ui.note("<b>Mode hors ligne</b> : aucun LLM n'est configuré ; l'agent applique ses règles déterministes.")
    else:
        ui.note(f"LLM configuré : <b>{ui.e(s['llm_provider'])}</b>.")
    return s


def render_assistant():
    ui.page_header(t("h_ai") if state.is_privileged() else t("p_assistant"),
                   "Écrivez en darja, arabizi, arabe ou français. Les réponses viennent de l'agent LangGraph de la plateforme.",
                   "LangGraph")
    _status_banner()
    _chat()


def _chat():
    hist = st.session_state.setdefault("chat", [])
    st.caption("Exemples :")
    cols = st.columns(len(EXAMPLES))
    for i, ex in enumerate(EXAMPLES):
        if cols[i].button(ex, key=f"ex_{i}", width="stretch"):
            st.session_state["chat_pending"] = ex
    for m in hist:
        with st.chat_message(m["role"]):
            st.markdown(m["text"])
            if m.get("meta"):
                st.caption(m["meta"])
    st.file_uploader("Note vocale", type=["wav", "mp3", "m4a", "ogg"], disabled=True, key="voice",
                     help="La transcription vocale (Whisper) n'est pas déployée sur ce serveur : aucun service de "
                          "reconnaissance vocale n'est disponible, l'envoi est donc désactivé.")
    text = st.chat_input("Votre message…") or st.session_state.pop("chat_pending", None)
    if not text:
        return
    hist.append({"role": "user", "text": text})
    with st.chat_message("user"):
        st.markdown(text)
    with st.chat_message("assistant"):
        with st.status("L'agent traite votre message…", expanded=False) as status:
            ok, body = state.act("POST", "/api/v1/agent/ask/", {"text": text})
            status.update(label="Terminé" if ok else "Échec", state="complete" if ok else "error")
        if ok:
            answer = body.get("final_message") or (body.get("recommendation") or {}).get("summary") or "(pas de réponse)"
            meta = f"fil {body.get('thread_id')} · statut {body.get('status')} · plan {body.get('plan_source') or '—'}"
        else:
            answer, meta = f"⚠ {body}", ""
        st.markdown(answer)
        if meta:
            st.caption(meta)
    hist.append({"role": "assistant", "text": answer, "meta": meta})


def render_center():
    ui.page_header(t("h_ai"), "Historique des exécutions, traces détaillées, audits urgents et assistant.", "LangGraph")
    state.show_flash()
    _status_banner()
    tab_hist, tab_trace, tab_audit, tab_chat = st.tabs(["Historique", "Inspecteur de trace", "Audit urgent", "Assistant"])
    runs = state.load("agent")
    with tab_hist:
        _history(runs)
    with tab_trace:
        _trace(runs)
    with tab_audit:
        _audit()
    with tab_chat:
        _chat()


def _history(runs):
    if runs.empty:
        ui.empty("◎", "Aucune exécution", "Les exécutions de l'agent apparaîtront ici.")
        return
    rec = runs["recommendation"].apply(lambda r: r if isinstance(r, dict) else {})
    table = pd.DataFrame({
        "Fil": runs["thread_id"], "Déclencheur": runs["trigger_type"], "Statut": runs["status"],
        "Décision humaine": runs["approval_state"],
        "Fournisseur LLM": rec.apply(lambda r: r.get("plan_source") or r.get("llm_provider") or "non enregistré"),
        "Confiance": rec.apply(lambda r: float(r.get("confidence") or 0)),
        "Créée": runs["started_at"], "Recommandation": rec.apply(lambda r: r.get("summary", "")),
    }).sort_values("Créée", ascending=False)
    st.dataframe(table, hide_index=True, width="stretch", column_config={
        "Confiance": st.column_config.ProgressColumn(format="%.2f", min_value=0, max_value=1),
        "Créée": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm")})


def _trace(runs):
    if runs.empty:
        ui.empty("◎", "Aucune exécution", "")
        return
    runs = runs.sort_values("started_at", ascending=False)
    labels = {r.thread_id: f"{r.trigger_type} · {r.status} · {data.time_ago(r.started_at)}" for r in runs.itertuples()}
    pre = nav.selected("thread_id")
    keys = list(labels)
    tid = st.selectbox("Exécution", keys, index=keys.index(pre) if pre in keys else 0, format_func=labels.get,
                       key="trace_pick")
    run = runs[runs["thread_id"] == tid].iloc[0]
    rec = run["recommendation"] or {}
    ui.html(f"<div>{ui.status_pill(run['status'])} {ui.status_pill(run['approval_state'])} {ui.tag(run['target_type'])}"
            f" <span class='bt-mono'>{ui.e(tid)}</span></div>")
    if run["error_message"]:
        st.error(f"Erreur : {run['error_message']}")
    steps = sorted(run["steps"] or [], key=lambda s: s["step_index"])
    if not steps:
        ui.empty("◎", "Aucune étape enregistrée", "")
    else:
        times = [pd.to_datetime(s["created_at"], utc=True, format="ISO8601") for s in steps]
        rows = []
        for i, s in enumerate(steps):
            dur = (times[i] - (times[i - 1] if i else pd.to_datetime(run["started_at"], utc=True))).total_seconds()
            tool = s.get("tool_or_skill_name") or ""
            rows.append({"#": s["step_index"], "Nœud": s["node_name"], "Outil MCP / compétence": tool,
                         "Type": "compétence" if tool in SKILLS else ("outil MCP" if tool else "nœud"),
                         "Horodatage": times[i], "Durée (s)": round(max(dur, 0), 2), "Résultat": s["status"],
                         "Erreur": s.get("error_message") or ""})
        tdf = pd.DataFrame(rows)
        st.dataframe(tdf, hide_index=True, width="stretch", column_config={
            "Horodatage": st.column_config.DatetimeColumn(format="HH:mm:ss.SSS")})
        skills = tdf[tdf["Type"] == "compétence"]
        ui.section("Compétences exécutées", ", ".join(SKILLS))
        if skills.empty:
            st.caption("Aucune des trois compétences n'a été appelée dans cette exécution.")
        for s in steps:
            if s.get("tool_or_skill_name") in SKILLS:
                color, icon = STEP_STYLE.get(s["status"], (theme.INK_3, "•"))
                out = s.get("output_summary") or {}
                ui.timeline([(s["tool_or_skill_name"], f"{s['status']} · {json.dumps(out, ensure_ascii=False)[:220]}"
                              + (f" · {s['error_message']}" if s.get("error_message") else ""), color, icon)])
        with st.expander("Entrées / sorties de chaque étape (JSON)"):
            for s in steps:
                st.markdown(f"**{s['step_index']}. {s['node_name']}** {s.get('tool_or_skill_name') or ''}")
                st.code(json.dumps({"input": s.get("input_summary"), "output": s.get("output_summary")},
                                   indent=2, ensure_ascii=False), language="json")
    if rec:
        ui.section("Recommandation", "consultative : ne change rien sans décision humaine")
        st.markdown(rec.get("summary", ""))
        with st.expander("Recommandation complète (JSON)"):
            st.code(json.dumps(rec, indent=2, ensure_ascii=False), language="json")
    if run["status"] == "WAITING_HUMAN":
        nav.button("approvals", "Décider sur la page Approbations →", "trace_to_appr")


def _audit():
    projects = state.load("projects")
    rounds = state.load("rounds")
    kind = st.radio("Cible", ["Chantier (libération de tranche)", "Tour de financement (calcul QF)"], horizontal=True,
                    key="audit_kind")
    if kind.startswith("Chantier"):
        opts = state.names(projects)
        trig = "TRANCHE_RELEASE_REQUEST"
    else:
        opts = {r.id: f"{r.title} · {r.status}" for r in rounds.itertuples()} if not rounds.empty else {}
        trig = "FUNDING_ROUND_CLOSED"
    if not opts:
        ui.empty("◎", "Aucune cible", "Rien à auditer dans votre périmètre.")
        return
    target = st.selectbox("Cible", list(opts), format_func=opts.get, key="audit_target")
    st.caption("L'agent analyse les données réelles (inspections, paiements, contributions) et produit une "
               "recommandation qui attendra une décision humaine. Aucun paiement n'est déclenché par l'agent.")
    confirm = st.checkbox("Je confirme le lancement de cet audit.", key="audit_ok")
    if st.button("⚡ Lancer l'audit", type="primary", disabled=not confirm, key="audit_go"):
        with st.spinner("L'agent travaille…"):
            ok, body = state.act("POST", "/api/v1/agent/run/", {"trigger_type": trig, "target_id": target})
        state.flash("success" if ok else "error",
                    f"Audit terminé : {body.get('status')} · fil {body.get('thread_id')}" if ok else f"Refusé : {body}")
        st.rerun()


def render_approvals():
    """Human approval center: agent runs waiting for a human + the review desk queues."""
    from dashboard.views import review

    ui.page_header(t("p_approvals"), "Toutes les opérations qui exigent une décision humaine. Chaque décision est "
                                     "vérifiée par le serveur et inscrite au journal d'audit à votre nom.",
                   t("nav_decisions"))
    state.show_flash()
    runs = state.load("agent")
    waiting = runs[runs["status"] == "WAITING_HUMAN"] if not runs.empty else runs
    titles = state.names(state.load("projects"))
    munis = state.names(state.load("municipalities"), value="name")
    ui.section("Recommandations IA en attente", f"{len(waiting)} opération(s)")
    if waiting.empty:
        st.caption("Aucune recommandation de l'agent n'attend de décision.")
    for r in waiting.itertuples():
        rec = r.recommendation or {}
        amount = rec.get("amount_tnd")
        with st.expander(f"{r.trigger_type} · {titles.get(r.target_id, munis.get(r.municipality, ''))} · "
                         f"{ui.money(amount) if amount else ''} · {data.time_ago(r.started_at)}"):
            st.markdown(f"**Opération** `{r.thread_id}` · commune {munis.get(r.municipality, '—')}  \n"
                        f"**Recommandation IA** : {rec.get('summary', '—')}  \n"
                        f"**Verdict** : {rec.get('verdict', '—')} · confiance {float(rec.get('confidence') or 0) * 100:.0f}%  \n"
                        f"**Rôle requis** : {rec.get('required_role', 'REGIONAL_AUDITOR ou NATIONAL_ADMIN')} · "
                        f"seuil : {rec.get('threshold_tnd', rec.get('policy', '—'))}")
            if rec.get("evidence") or rec.get("reasons"):
                st.json(rec.get("evidence") or rec.get("reasons"), expanded=False)
            reason = st.text_area("Motif (obligatoire, enregistré au journal d'audit)", key=f"dec_reason_{r.id}")
            amt = None
            if amount:
                amt = st.number_input("Montant approuvé (TND)", min_value=0.001, max_value=float(amount),
                                      value=float(amount), key=f"dec_amt_{r.id}")
            c1, c2, c3 = st.columns(3)
            confirm = c3.checkbox("Je confirme", key=f"dec_ok_{r.id}")
            for col, decision, label in ((c1, "APPROVED", "✓ Approuver"), (c2, "REJECTED", "✕ Rejeter")):
                if col.button(label, key=f"dec_{decision}_{r.id}", disabled=not confirm, width="stretch",
                              type="primary" if decision == "APPROVED" else "secondary"):
                    if len(reason.strip()) < 3:
                        st.error("Écrivez un motif (3 caractères min.).")
                        continue
                    payload = {"thread_id": r.thread_id, "decision": decision, "reason": reason.strip()}
                    if amt and decision == "APPROVED":
                        payload["approved_amount_tnd"] = f"{amt:.3f}"
                    with st.spinner("Envoi de la décision ; l'agent reprend…"):
                        ok, body = state.act("POST", "/api/v1/agent/decide/", payload)
                    state.flash("success" if ok else "error",
                                f"Décision enregistrée ({decision}). Issue : {body.get('outcome') or body.get('status')}."
                                if ok else f"Refusé : {body}")
                    st.rerun()
    st.divider()
    review.render(header=False)
