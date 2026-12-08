"""Blockchain Transparency & Verification.

Statuses come straight from the backend; "Verify on-chain" asks the smart contract itself through
GET /api/v1/chain/settlements/<id>/verify/. The page never claims more than the contract checks.
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import data, state
from dashboard.i18n import t
from dashboard.ui import charts
from dashboard.ui import components as ui
from dashboard.ui import theme


def _receipts(sets):
    approvals = state.load("approvals") if state.is_privileged() else pd.DataFrame()
    runs = state.load("agent") if state.is_privileged() else pd.DataFrame()
    exec_of = dict(zip(approvals["id"], approvals["agent_execution_id"])) if not approvals.empty else {}
    thread_of = dict(zip(runs["id"], runs["thread_id"])) if not runs.empty else {}
    rows = []
    for s in sets.itertuples():
        r = s.receipt or {}
        rows.append({"settlement_id": s.id, "timestamp": r.get("verified_at") or s.created_at,
                     "thread_id": thread_of.get(exec_of.get(s.approval_record), "—"), "network": s.network,
                     "chain_id": s.chain_id, "block": r.get("block_number"), "tx": r.get("transaction_hash") or "",
                     "commitment": s.commitment_hash or "", "settlement_status": s.status,
                     "verification": r.get("confirmation_status", "NO_RECEIPT"), "contract": s.contract_address,
                     "event": r.get("event_name", ""), "event_payload": r.get("event_payload_summary") or {},
                     "tx_status": r.get("transaction_status"), "amount": s.approved_amount_tnd, "project": s.project})
    df = pd.DataFrame(rows)
    if not df.empty:
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce", format="ISO8601")
    return df


def render():
    ui.page_header(t("h_chain"), "Chaque tranche approuvée est réglée par le contrat intelligent ; les reçus ne "
                                 "peuvent plus être modifiés ensuite.", t("nav_trust"))
    sets = state.load("settlements")
    tabs = st.tabs(["Vue d'ensemble", "Reçus", "Vérifier une transaction", "Confidentialité"])
    df = _receipts(sets) if not sets.empty else pd.DataFrame()
    with tabs[0]:
        _overview(sets, df)
    with tabs[1]:
        _table(df)
    with tabs[2]:
        _verify(df)
    with tabs[3]:
        _privacy()


def _overview(sets, df):
    if df.empty:
        ui.empty("⛓", "Aucun règlement", "Les tranches approuvées seront réglées sur la blockchain et listées ici.")
        return
    latest = df.sort_values("block", ascending=False, na_position="last").iloc[0]
    ui.kpi_row([
        ui.kpi("Reçus", int((df["tx"] != "").sum()), f"{len(df)} règlements", "⛓", theme.NAVY),
        ui.kpi("Vérifiés", int((df["verification"] == "CONFIRMED").sum()), "reçu + événement vérifiés", "✓", theme.GOOD),
        ui.kpi("Non vérifiés", int((df["verification"] != "CONFIRMED").sum()), "en attente, échoués ou sans reçu", "!",
               theme.WARNING),
        ui.kpi("Réseau", f"{latest['network']}", f"chain id {latest['chain_id']}", "◈", theme.VIOLET),
        ui.kpi("Dernier bloc", f"#{int(latest['block'])}" if pd.notna(latest["block"]) else "—",
               data.short_hash(latest["tx"]), "▦", theme.TEAL),
    ])
    projects = state.names(state.load("projects"))
    per = df.assign(Chantier=df["project"].map(projects).fillna("Projet"))
    fig = go.Figure()
    for status, name, color in (("SETTLEMENT_CONFIRMED", "✓ Confirmé", theme.TEAL),
                                ("SETTLEMENT_PENDING", "! En attente", theme.GOLD)):
        part = per[per["settlement_status"] == status].groupby("Chantier")["amount"].sum()
        if not part.empty:
            fig.add_bar(y=part.index, x=part.values, name=name, orientation="h", marker_color=color,
                        hovertemplate="%{y}<br>" + name + ": %{x:,.3f} TND<extra></extra>")
    fig.update_layout(barmode="stack")
    charts.fmt_axis_tnd(fig)
    charts.show(fig, max(200, 60 * per["Chantier"].nunique() + 80), key="chain_per")


def _table(df):
    if df.empty:
        ui.empty("⛓", "Aucun reçu", "")
        return
    q = st.text_input("Rechercher par hash de transaction, engagement ou fil d'exécution", key="chain_q").strip().lower()
    view = df
    if q:
        view = df[df["tx"].str.lower().str.contains(q) | df["commitment"].str.lower().str.contains(q)
                  | df["thread_id"].astype(str).str.lower().str.contains(q)]
    st.dataframe(view[["timestamp", "thread_id", "network", "block", "tx", "commitment", "verification"]],
                 hide_index=True, width="stretch", column_config={
                     "timestamp": st.column_config.DatetimeColumn("Horodatage", format="DD/MM/YYYY HH:mm"),
                     "thread_id": "Fil IA", "network": "Réseau", "block": "Bloc", "tx": "Hash de transaction",
                     "commitment": "Hash d'engagement", "verification": "Vérification"})


def _verify(df):
    st.caption("Saisissez le hash d'une transaction de règlement. Le serveur relit le contrat et le reçu de transaction.")
    tx = st.text_input("Hash de transaction (0x…)", key="chain_tx").strip()
    if not st.button("Vérifier", type="primary", key="chain_verify") or not tx:
        return
    match = df[df["tx"].str.lower() == tx.lower()] if not df.empty else df
    if match.empty:
        st.error("Aucun règlement de votre périmètre ne correspond à cette transaction : elle n'est pas un "
                 "règlement de la plateforme (ou appartient à une autre commune).")
        return
    row = match.iloc[0]
    with st.spinner("Lecture du contrat et du reçu…"):
        ok, body = state.get(f"/api/v1/chain/settlements/{row['settlement_id']}/verify/")
    if not ok:
        st.warning(f"Vérification impossible pour le moment : {body}")
        return
    submitted = bool(row["tx"])
    mined = body.get("transaction") == "CONFIRMED" or pd.notna(row["block"])
    receipt_ok = body.get("transaction") == "CONFIRMED"
    commit_ok = bool(body.get("found_on_chain")) and bool(body.get("commitment_matches_evidence"))
    ui.stepper([
        ("Transaction soumise", "hash connu", theme.GOOD if submitted else theme.NEUTRAL, "✓" if submitted else "1"),
        ("Transaction minée", f"bloc #{int(row['block'])}" if pd.notna(row["block"]) else "pas de bloc",
         theme.GOOD if mined else theme.CRITICAL, "✓" if mined else "✕"),
        ("Reçu vérifié", str(body.get("transaction") or "aucun reçu"), theme.GOOD if receipt_ok else theme.CRITICAL,
         "✓" if receipt_ok else "✕"),
        ("Engagement vérifié", "contrat ↔ preuves", theme.GOOD if commit_ok else theme.CRITICAL, "✓" if commit_ok else "✕"),
    ])
    if body.get("consistent"):
        st.success(f"✓ Authentique : le contrat contient ce règlement ({ui.money(body['onchain_amount_tnd'])}), la "
                   "transaction est confirmée et l'engagement correspond aux preuves acceptées.")
    else:
        st.error("✕ Non vérifié : au moins une des vérifications ci-dessus a échoué.")
    st.markdown(f"- **Statut de transaction** : {row['tx_status'] if pd.notna(row['tx_status']) else '—'} · "
                f"**événement** : {row['event'] or '—'}\n- **Engagement** : `{row['commitment'] or '—'}`\n"
                f"- **Contrat** : `{row['contract'] or '—'}` · **réseau** {row['network']} (chain id {row['chain_id']})")
    if row["event_payload"]:
        with st.expander("Entrées publiques de l'événement"):
            st.json(row["event_payload"])
    st.caption("Ce que cette vérification prouve : le contrat a enregistré ce règlement avec cet engagement et ce "
               "montant, dans une transaction réussie. Elle ne prouve pas à elle seule la qualité des travaux : "
               "c'est le rôle des inspections et de la revue humaine.")


def _privacy():
    st.markdown("""
#### Ce qui est publié sur la blockchain
- Le **règlement** d'une tranche : identifiant, montant approuvé, **engagement** (hash) des preuves acceptées.
- Les **attestations de résidence** sous forme d'**engagement** uniquement, et un **nullifier** par
  (citoyen, proposition, tour) qui empêche de soutenir deux fois.

#### Ce qui reste hors chaîne
- L'identité des citoyens (nom, e-mail, numéro d'identité) : jamais publiée.
- Les **coordonnées GPS** brutes des inspections et les photos : stockées dans la base, accessibles aux auditeurs
  seulement ; la chaîne ne reçoit qu'un hash.
- Les motifs des décisions et le journal d'audit.

#### Pourquoi
Un engagement (hash salé) permet à quiconque de vérifier qu'une donnée n'a pas changé, sans la révéler.
Le nullifier permet de détecter un double vote sans savoir qui a voté.

#### Limites de l'implémentation actuelle
- Les engagements sont des **hashes salés**, pas des preuves à divulgation nulle de connaissance formelles
  (pas de circuit zk-SNARK) : ils garantissent l'intégrité et l'anti-double-vote, pas l'anonymat cryptographique
  complet face à l'opérateur du serveur.
- Pas d'arbre de Merkle on-chain pour les résidents dans cette version : chaque attestation est un engagement individuel.
- Le réseau de démonstration est un nœud **Anvil local** (chain id 31337), pas un réseau public.
""")
