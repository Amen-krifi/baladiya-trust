"""Review desk (regional auditors = municipal reviewers, and national admins).

The human decisions of the platform: proposals, inspections, anomalies, payment tranches, QF calculation and
residency credentials. Each button calls a backend endpoint that re-checks the role, the municipality scope and
the business rules; refusals are shown exactly as the backend explains them.
"""

import pandas as pd
import streamlit as st

from dashboard import data, state
from dashboard.ui import components as ui
from dashboard.views.proposals import CATEGORY_LABELS, LANG

PROPOSAL_QUEUE = ["SUBMITTED", "CLUSTERED", "SHORTLISTED"]
INSPECTION_QUEUE = ["PENDING_REVIEW", "FLAGGED"]
ANOMALY_QUEUE = ["OPEN", "UNDER_REVIEW"]


def render(header=True):
    if header:
        state.show_flash()
    props = state.load("proposals")
    inspections = state.load("inspections")
    anomalies = state.load("anomalies")
    projects = state.load("projects")
    rounds = state.load("rounds")

    q_props = props[props["status"].isin(PROPOSAL_QUEUE)] if not props.empty else props
    q_insp = inspections[inspections["review_status"].isin(INSPECTION_QUEUE)] if not inspections.empty else inspections
    q_anom = anomalies[anomalies["review_status"].isin(ANOMALY_QUEUE)] if not anomalies.empty else anomalies
    tranches = _tranches(projects)
    q_pay = tranches[(tranches["approval_status"] == "PENDING_APPROVAL") |
                     ((tranches["approval_status"] == "APPROVED") &
                      (~tranches["payment_status"].isin(["SETTLED"])))] if not tranches.empty else tranches

    if header:
        ui.hero("Review desk", "The AI suggests.", "People decide.",
                "Every decision here is recorded with your name in the audit log, and checked again by the backend.",
                chips=[(f"{len(q_props)} proposals", None), (f"{len(q_insp)} inspections", None),
                       (f"{len(q_anom)} anomalies", None), (f"{len(q_pay)} payments", None)])
    else:
        ui.section("File de revue", "propositions, inspections, anomalies, paiements, financement")

    tabs = st.tabs([f"Proposals ({len(q_props)})", f"Inspections ({len(q_insp)})", f"Anomalies ({len(q_anom)})",
                    f"Payments ({len(q_pay)})", "Funding & credentials"])
    with tabs[0]:
        _proposals(q_props)
    with tabs[1]:
        _inspections(q_insp, projects)
    with tabs[2]:
        _anomalies(q_anom, projects)
    with tabs[3]:
        _payments(q_pay, projects)
    with tabs[4]:
        _funding(rounds)


def _done(ok, body, success):
    """Show the outcome as a banner at the top of the page (inside a collapsed row it would be missed)."""
    state.flash("success" if ok else "error", success if ok else f"Refused: {body}")
    st.rerun()


def _tranches(projects):
    if projects.empty:
        return pd.DataFrame()
    rows = []
    for p in projects.itertuples():
        for m in p.milestones or []:
            t = m.get("tranche")
            if t:
                rows.append({**t, "project_title": p.title, "milestone_title": m["title"],
                             "milestone_status": m["status"], "sequence": m["sequence_number"]})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- proposals
def _proposals(queue):
    if queue.empty:
        ui.empty("✅", "Nothing to review", "New citizen proposals will wait here for a decision.")
        return
    st.caption("Approve or reject each proposal. You cannot decide on your own proposals.")
    for p in queue.sort_values("created_at").itertuples():
        with st.expander(f"{p.title} · {ui.status_text(p.status)} · {data.time_ago(p.created_at)}"):
            st.write(p.description)
            st.caption(f"{CATEGORY_LABELS.get(p.category, p.category)} · {LANG.get(p.language, p.language)}"
                       + (f" · {p.worksite_label}" if getattr(p, "worksite_label", "") else ""))
            reason = st.text_input("Reason (recorded in the audit log)", key=f"pr_reason_{p.id}")
            c1, c2 = st.columns(2)
            for col, decision, label in ((c1, "APPROVED", "✓ Approve"), (c2, "REJECTED", "✕ Reject")):
                if col.button(label, key=f"pr_{decision}_{p.id}", width="stretch",
                              type="primary" if decision == "APPROVED" else "secondary"):
                    if len(reason.strip()) < 3:
                        st.error("Please write a short reason (3+ characters).")
                    else:
                        ok, body = state.act("POST", "/api/v1/approvals/", {
                            "target_type": "PROPOSAL", "target_id": p.id, "decision": decision,
                            "reason": reason.strip()})
                        _done(ok, body, f"Proposal “{p.title}” {decision.lower()}.")


# ---------------------------------------------------------------- inspections
def _inspections(queue, projects):
    if queue.empty:
        ui.empty("📍", "No inspection to review", "Field reports waiting for a human check appear here.")
        return
    titles = state.names(projects)
    st.caption("Accept only reports taken inside the worksite radius with credible progress. "
               "Only accepted, in-radius evidence can later unlock a payment.")
    for i in queue.sort_values("captured_at", ascending=False).head(25).itertuples():
        inside = "inside" if i.within_worksite_radius else "OUTSIDE"
        with st.expander(f"{titles.get(i.project, 'Project')} · {i.progress_percentage:.0f}% · "
                         f"{inside} radius · {ui.status_text(i.review_status)}"):
            st.caption(f"Captured {data.time_ago(i.captured_at)} · {i.distance_to_worksite_m:.0f} m from the worksite"
                       f" · GPS ±{i.gps_accuracy_m or 0:.0f} m · evidence {data.short_hash(i.evidence_hash)}")
            reason = st.text_input("Reason (optional)", key=f"in_reason_{i.id}")
            cols = st.columns(3)
            for col, decision, label in zip(cols, ("ACCEPTED", "FLAGGED", "REJECTED"),
                                            ("✓ Accept", "! Flag", "✕ Reject")):
                if col.button(label, key=f"in_{decision}_{i.id}", width="stretch"):
                    ok, body = state.act("POST", f"/api/v1/inspections/{i.id}/review/",
                                         {"review_status": decision, "reason": reason.strip()})
                    _done(ok, body, f"Inspection marked {decision.lower()}.")


# ---------------------------------------------------------------- anomalies
def _anomalies(queue, projects):
    if queue.empty:
        ui.empty("🛡️", "No anomaly waiting", "Anomalies flagged by Person B's detectors appear here.")
        return
    titles = state.names(projects)
    for a in queue.sort_values("detected_at", ascending=False).itertuples():
        with st.expander(f"{a.severity} · {a.anomaly_type} · {titles.get(a.project, '')} · "
                         f"{ui.status_text(a.review_status)}"):
            st.write(getattr(a, "explanation", "") or getattr(a, "description", "") or "")
            st.caption(f"Score {a.score:.2f} · detected {data.time_ago(a.detected_at)}")
            cols = st.columns(4)
            for col, decision, label in zip(cols, ("UNDER_REVIEW", "CONFIRMED_ANOMALY", "FALSE_POSITIVE", "RESOLVED"),
                                            ("Investigating", "Confirm", "False positive", "Resolved")):
                if col.button(label, key=f"an_{decision}_{a.id}", width="stretch",
                              disabled=decision == a.review_status):
                    ok, body = state.act("POST", f"/api/v1/anomalies/{a.id}/review/", {"review_status": decision})
                    _done(ok, body, f"Anomaly marked {ui.status_text(decision).lower()}.")


# ---------------------------------------------------------------- payments
def _payments(queue, projects):
    if queue.empty:
        ui.empty("💸", "No payment waiting", "Tranches waiting for approval or settlement appear here.")
        return
    st.caption("Step 1: a human approves the tranche. Step 2: it is settled through Person C's smart contract; "
               "it is marked paid only after the chain confirms. Contractors can never approve their own payment.")
    for t in queue.sort_values(["project_title", "sequence"]).itertuples():
        with st.expander(f"{t.project_title} · milestone {t.sequence}: {t.milestone_title} · "
                         f"{data.tnd(t.amount_tnd)} · {ui.status_text(t.approval_status)} / {ui.status_text(t.payment_status)}"):
            st.caption(f"Milestone status: {ui.status_text(t.milestone_status)}")
            if t.approval_status == "PENDING_APPROVAL":
                amount = st.number_input("Approved amount (TND)", min_value=0.001, max_value=float(t.amount_tnd),
                                         value=float(t.amount_tnd), step=100.0, key=f"tr_amt_{t.id}")
                reason = st.text_input("Reason (recorded in the audit log)", key=f"tr_reason_{t.id}")
                c1, c2 = st.columns(2)
                for col, decision, label in ((c1, "APPROVED", "✓ Approve payment"), (c2, "REJECTED", "✕ Reject")):
                    if col.button(label, key=f"tr_{decision}_{t.id}", width="stretch",
                                  type="primary" if decision == "APPROVED" else "secondary"):
                        if len(reason.strip()) < 3:
                            st.error("Please write a short reason (3+ characters).")
                            continue
                        payload = {"target_type": "TRANCHE", "target_id": t.id, "decision": decision,
                                   "reason": reason.strip()}
                        if decision == "APPROVED":
                            payload["approved_amount_tnd"] = f"{amount:.3f}"
                        ok, body = state.act("POST", "/api/v1/approvals/", payload)
                        _done(ok, body, f"Tranche {decision.lower()}. Next step: settle it on-chain.")
            else:
                st.write(f"Approved amount: **{data.tnd(t.approved_amount_tnd)}**")
                if st.button("⛓ Settle on-chain", key=f"settle_{t.id}", type="primary"):
                    with st.spinner("Sending the settlement to the smart contract…"):
                        ok, body = state.act("POST", "/api/v1/chain/settlements/", {"tranche_id": t.id})
                    r = (body.get("receipt") or {}) if ok else {}
                    _done(ok, body, f"Settlement {ui.status_text(body.get('status')) if ok else ''}: transaction "
                                    f"{data.short_hash(r.get('transaction_hash'))} in block "
                                    f"#{r.get('block_number', '-')} ({r.get('confirmation_status', 'no receipt')}).")


# ---------------------------------------------------------------- funding & credentials
def _funding(rounds):
    ui.section("Quadratic funding", "run Person B's engine on the round's real, eligible contributions")
    calc = rounds[rounds["status"].isin(["OPEN", "CLOSED", "CALCULATED"])] if not rounds.empty else rounds
    if calc.empty:
        ui.empty("⚖️", "No round to calculate", "Rounds that are OPEN, CLOSED or CALCULATED can be (re)calculated.")
    else:
        labels = {r.id: f"{r.title} · {r.status.title()}" for r in calc.itertuples()}
        rid = st.selectbox("Funding round", list(labels), format_func=labels.get, key="qf_round")
        if st.button("Calculate quadratic funding", type="primary", key="qf_go"):
            ok, body = state.act("POST", f"/api/v1/funding-rounds/{rid}/calculate-qf/")
            if ok:
                st.session_state["qf_last"] = body
            _done(ok, body, f"QF calculated from {body['n_accepted']} eligible contributions: "
                            f"{data.tnd(body['total_allocated_tnd'])} of matching allocated. "
                            "See the Budget & QF page." if ok else "")
        last = st.session_state.get("qf_last")
        if last and last.get("rejected"):
            st.caption(f"{len(last['rejected'])} contributions were not counted (the engine gives each reason):")
            st.dataframe(pd.DataFrame(last["rejected"]), hide_index=True, width="stretch")

    if state.role() != "NATIONAL_ADMIN":
        return
    ui.section("Residency credentials", "national admins only · after an off-chain residency check")
    with st.form("issue_credential", clear_on_submit=True):
        username = st.text_input("Citizen username")
        ref = st.text_input("Off-chain check reference", placeholder="e.g. civil registry file 2026-0142")
        go = st.form_submit_button("Issue credential", type="primary")
    st.caption("Only a commitment is written on-chain (no name, no ID number). The citizen can then support "
               "proposals once per proposal per round.")
    if go:
        with st.spinner("Writing the credential commitment on-chain…"):
            ok, body = state.act("POST", "/api/v1/chain/credentials/",
                                 {"username": username.strip(), "verifier_reference": ref.strip()})
        _done(ok, body, f"Credential issued to {body.get('username') if ok else ''} "
                        f"({body.get('municipality') if ok else ''}).")
