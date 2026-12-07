"""My workspace (citizens): submit a proposal, follow my proposals, support proposals in an open round.

Every action calls a backend endpoint; the backend decides. The page only shows what the backend answered.
"""

import uuid

import streamlit as st

from dashboard import data, state
from dashboard.ui import components as ui
from dashboard.views.proposals import CATEGORY_LABELS, LANG

LANG_FORM = {"DARJA": "Darja", "FRENCH": "Français", "MIXED": "Darja + Français"}


def render():
    user = state.user()
    state.show_flash()
    props = state.load("proposals")
    rounds = state.load("rounds")
    contribs = state.load("contributions")
    mine = props[props["submitter_id"] == user.get("id")] if not props.empty and "submitter_id" in props else props.iloc[0:0]

    ui.hero("My workspace", "Your ideas,", "your support.",
            "Submit a proposal for your municipality, follow it through review, and support proposals in an open round.",
            chips=[(f"{len(mine)} of my proposals", None), (f"{len(contribs)} of my contributions", None)])

    tab_mine, tab_new, tab_support = st.tabs(["My proposals", "Submit a proposal", "Support a proposal"])
    with tab_mine:
        _my_proposals(mine, rounds)
    with tab_new:
        _submit_form(rounds)
    with tab_support:
        _support(props, rounds, contribs)


def _round_labels(rounds):
    return {r.id: f"{r.title} · {r.status.title()}" for r in rounds.itertuples()} if not rounds.empty else {}


def _my_proposals(mine, rounds):
    if mine.empty:
        ui.empty("📝", "No proposal yet", "Use the “Submit a proposal” tab. It will appear here with its review status.")
        return
    labels = _round_labels(rounds)
    for p in mine.sort_values("created_at", ascending=False).itertuples():
        note = {"SUBMITTED": "waiting for a municipal reviewer", "APPROVED": "approved by a municipal reviewer",
                "REJECTED": "rejected by a municipal reviewer", "CLUSTERED": "grouped with similar proposals by the AI",
                "SHORTLISTED": "shortlisted"}.get(p.status, "")
        ui.html(f"""<div class="bt-card"><div class="bt-row"><div style="min-width:0"><div class="t">{ui.e(p.title)}</div>
<div class="m">{ui.e(CATEGORY_LABELS.get(p.category, p.category))} · {ui.e(LANG.get(p.language, p.language))} ·
{ui.e(labels.get(p.funding_round, 'no funding round'))} · {data.time_ago(p.created_at)}</div></div>{ui.status_pill(p.status)}</div>
<div class="d">{ui.e(p.description)}</div><div class="m" style="margin-top:6px">{ui.e(note)}</div></div>""")


def _submit_form(rounds):
    open_rounds = rounds[rounds["status"] == "OPEN"] if not rounds.empty else rounds
    labels = {"": "No funding round", **_round_labels(open_rounds)}
    with st.form("new_proposal"):
        title = st.text_input("Title", max_chars=255, placeholder="e.g. Repair the road to the weekly market",
                              key="np_title")
        description = st.text_area("Describe the need", placeholder="Darja or French, as you prefer.", key="np_desc")
        c1, c2 = st.columns(2)
        category = c1.selectbox("Category", list(CATEGORY_LABELS), format_func=CATEGORY_LABELS.get)
        language = c2.selectbox("Language", list(LANG_FORM), format_func=LANG_FORM.get)
        place = st.text_input("Where? (street or landmark, optional)", max_chars=255, key="np_place")
        rid = st.selectbox("Funding round", list(labels), format_func=labels.get,
                           help="Only rounds that are OPEN accept new proposals.")
        go = st.form_submit_button("Submit proposal", type="primary")
    st.caption("Your proposal is tied to your municipality by the backend. A municipal reviewer then approves or "
               "rejects it; you can follow it in “My proposals”.")
    if not go:
        return
    if len(title.strip()) < 3 or len(description.strip()) < 10:
        st.error("Please give a title (3+ characters) and a description (10+ characters).")
        return
    payload = {"title": title.strip(), "description": description.strip(), "category": category,
               "language": language, "worksite_label": place.strip()}
    if rid:
        payload["funding_round"] = rid
    ok, body = state.act("POST", "/api/v1/proposals/", payload)
    if ok:
        state.flash("success", f"Proposal “{body.get('title')}” submitted. Status: {body.get('status')}.")
        for key in ("np_title", "np_desc", "np_place"):  # empty the form only once the backend accepted it
            st.session_state.pop(key, None)
        st.rerun()
    st.error(body)


def _support(props, rounds, contribs):
    ok, cred = state.act("GET", "/api/v1/chain/credentials/mine/")
    if not ok:
        st.warning(f"Could not check your voting credential: {cred}")
        cred = {}
    if cred.get("eligible"):
        ui.html(f'<div class="bt-note">🪪 <b>Residency credential active</b> (checked on-chain). Only a commitment is '
                f'stored on the blockchain, never your identity.</div>')
    else:
        reason = cred.get("reason", "UNKNOWN")
        ui.html(f'<div class="bt-note">🪪 <b>No active residency credential</b> ({ui.e(reason)}). A national admin '
                f'issues it after checking your residency off-chain. Until then you can submit proposals but '
                f'not support them in a round.</div>')

    open_rounds = rounds[rounds["status"] == "OPEN"] if not rounds.empty else rounds
    if open_rounds.empty:
        ui.empty("⚖️", "No open round", "Supporting proposals is only possible while a funding round is OPEN.")
    else:
        labels = _round_labels(open_rounds)
        rid = st.selectbox("Open funding round", list(labels), format_func=labels.get, key="support_round")
        rnd = open_rounds[open_rounds["id"] == rid].iloc[0]
        st.caption(f"Rules: one contribution per citizen per proposal (enforced by the database AND by an on-chain "
                   f"nullifier) · open {rnd['starts_at']:%d %b} → {rnd['ends_at']:%d %b %Y} · "
                   f"matching pool {data.tnd(rnd['matching_pool_tnd'])}. Quadratic funding rewards many supporters.")
        candidates = props[(props["funding_round"] == rid) & (~props["status"].isin(["REJECTED", "ARCHIVED"]))] \
            if not props.empty else props
        if candidates.empty:
            ui.empty("💬", "No proposal in this round yet", "Proposals attached to this round will appear here.")
        else:
            choices = dict(zip(candidates["id"], candidates["title"]))
            with st.form("support"):
                pid = st.selectbox("Proposal", list(choices), format_func=choices.get)
                amount = st.number_input("Contribution (TND)", min_value=1.0, max_value=1000.0, value=10.0, step=1.0)
                go = st.form_submit_button("Support this proposal", type="primary",
                                           disabled=not cred.get("eligible"))
            if go:
                with st.spinner("Recording your support on-chain…"):
                    ok, body = state.act("POST", "/api/v1/chain/participate/", {
                        "funding_round_id": rid, "proposal_id": pid, "amount_tnd": f"{amount:.3f}",
                        "idempotency_key": f"dash-{uuid.uuid4()}"})
                if ok and body.get("eligibility_status") == "ELIGIBLE":
                    state.flash("success", f"Thank you! {data.tnd(amount)} recorded and counted by quadratic funding.")
                    st.rerun()
                elif ok:
                    st.error(f"Recorded but refused on-chain ({body.get('eligibility_status')}): "
                             "you already supported this proposal in this round.")
                else:
                    st.error(body)

    ui.section("My contributions", "what the backend recorded for you")
    if contribs.empty:
        ui.empty("🤝", "No contribution yet", "Your contributions will appear here with their eligibility.")
        return
    titles = dict(zip(props["id"], props["title"])) if not props.empty else {}
    table = contribs.assign(Proposal=contribs["proposal"].map(titles).fillna("Proposal"))
    st.dataframe(table[["Proposal", "amount_tnd", "eligibility_status", "created_at"]], hide_index=True,
                 use_container_width=True, column_config={
                     "amount_tnd": st.column_config.NumberColumn("Amount", format="%.3f TND"),
                     "eligibility_status": st.column_config.TextColumn("Eligibility"),
                     "created_at": st.column_config.DatetimeColumn("When", format="DD MMM YYYY HH:mm")})
