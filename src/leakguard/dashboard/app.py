"""LeakGuard dashboard. Run: streamlit run src/leakguard/dashboard/app.py  (API must be running; see README)."""
import pandas as pd
import streamlit as st

from leakguard.dashboard.client import ApiClient, ApiError

PAGES = ["Overview", "Findings", "Evidence and ticket", "Evaluation"]
LEAK_TYPES = ["unbilled_usage", "misrating", "prepaid_mismatch", "interconnect_bypass", "float_mismatch", "commission_abuse"]
NOTICE = "SYNTHETIC data. Mano Telecom is a fictional operator. No real customers, money or systems."

st.set_page_config(page_title="LeakGuard", page_icon=None, layout="wide")
st.html("""<style>
.block-container {padding-top: 4rem; max-width: 1250px;}
.banner {background:#1c2430; color:#fff; padding:.55rem 1rem; border-radius:6px; font-size:.9rem; margin-bottom:1rem;}
.banner b {color:#f0c36b;}
h1, h2, h3 {letter-spacing:-.01em;}
[data-testid="stMetricValue"] {font-size:1.7rem;}
</style>""")

api = ApiClient()


def usd(x):
    return "$" + f"{x:,.2f}"


def pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def banner():
    st.html(f'<div class="banner"><b>LeakGuard</b> &middot; revenue-leakage detection and recovery &nbsp;|&nbsp; <b>{NOTICE}</b></div>')


@st.cache_data(ttl=5)
def get_metrics():
    return api.metrics()


def page_overview():
    m = get_metrics()
    st.header("Money at risk")
    c = st.columns(4)
    c[0].metric("Estimated money at risk", usd(m["money_at_risk_usd"]))
    c[1].metric("Findings", f"{m['findings_total']:,}")
    c[2].metric("Recovered to date (approved/sent)", usd(m["recovered_to_date_usd"]))
    c[3].metric("Pending recovery (draft tickets)", usd(m["pending_recovery_usd"]))
    left, right = st.columns([3, 2])
    with left:
        st.subheader("Money at risk by leak type (USD)")
        st.bar_chart(pd.Series(m["money_at_risk_by_leak_type"], name="USD at risk"), horizontal=True, color="#1f4e79")
    with right:
        st.subheader("Findings by priority")
        st.bar_chart(pd.Series(m["findings_by_priority"], name="findings"), color="#b5651d")
        st.subheader("Tickets by status")
        st.dataframe(pd.DataFrame({"status": list(m["tickets_by_status"]), "tickets": list(m["tickets_by_status"].values())}),
                     hide_index=True, width="stretch")
    st.caption("Priority bands by estimated loss: P1 >= 100 USD, P2 >= 25, P3 >= 5, else P4. Recovery = estimated recoverable share of the loss.")


def page_findings():
    st.header("Top findings")
    f = st.columns(5)
    leak = f[0].selectbox("Leak type", ["all"] + LEAK_TYPES)
    prio = f[1].selectbox("Priority", ["all", "P1", "P2", "P3", "P4"])
    status = f[2].selectbox("Status", ["all", "draft", "approved", "rejected", "sent", "no_ticket"])
    sort = f[3].selectbox("Sort", ["loss_desc", "loss_asc", "confidence_desc"])
    size = f[4].selectbox("Rows", [25, 50, 100], index=0)
    page = st.number_input("Page", min_value=1, value=1, step=1)
    res = api.findings(leak_type=None if leak == "all" else leak, priority=None if prio == "all" else prio,
                       status=None if status == "all" else status, sort=sort, limit=size, offset=(page - 1) * size)
    st.write(f"{res['total']:,} findings match. Select a row, then open the Evidence and ticket page.")
    df = pd.DataFrame(res["items"])
    if df.empty:
        st.info("No findings match these filters.")
        return
    df = df[["id", "leak_type", "priority", "status", "estimated_loss_usd", "confidence", "n_affected", "title"]]
    sel = st.dataframe(df, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                       column_config={"estimated_loss_usd": st.column_config.NumberColumn("loss (USD)", format="%.2f"),
                                      "confidence": st.column_config.NumberColumn(format="%.2f")})
    if sel.selection.rows:
        st.session_state["finding"] = df.iloc[sel.selection.rows[0]]["id"]
        st.success(f"Selected {st.session_state['finding']}. Open the Evidence and ticket page.")


def page_evidence():
    st.header("Evidence and ticket")
    top = api.findings(limit=1)["items"]
    fid = st.text_input("Finding id", value=st.session_state.get("finding") or (top[0]["id"] if top else ""))
    if not fid:
        return
    try:
        d = api.finding(fid)
    except ApiError as e:
        st.error(str(e))
        return
    fd, ev, t = d["finding"], d["evidence"], d["ticket"]
    c = st.columns(4)
    c[0].metric("Estimated loss", usd(fd["estimated_loss_usd"]))
    c[1].metric("Priority", fd["priority"])
    c[2].metric("Confidence", f"{fd['confidence']:.2f}")
    c[3].metric("Ticket status", fd["status"])
    st.caption(f"{fd['leak_type']} | {fd['n_affected']:,} affected records | sample ids: {', '.join(d['affected_ids_sample'][:5])}")
    left, right = st.columns(2)
    with left:
        st.subheader("Detector evidence")
        st.json(ev["summary"], expanded=True)
        st.markdown("**Detector SQL**")
        for q in ev["queries"]:
            st.code(q, language="sql")
    with right:
        st.subheader("Source rows (whitelisted columns)")
        st.caption(f"table: {ev['source_table']}")
        st.dataframe(pd.DataFrame(ev["source_rows"]), hide_index=True, width="stretch")
        if ev["bank_rows"]:
            st.markdown("**Matching bank ledger rows**")
            st.dataframe(pd.DataFrame(ev["bank_rows"]), hide_index=True, width="stretch")
    if not t:
        st.info("No ticket drafted for this finding yet.")
        return
    st.subheader(t["title"])
    st.markdown(f"**Owner:** {t['owner_team']}  \n**Root cause:** {t['root_cause']}")
    st.markdown("**Recommended steps**\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(t["steps"], 1)))
    st.caption(f"Estimated recovery {usd(t['estimated_recovery_usd'])} ({t['recovery_basis']}). Drafted by {t['provider']}/{t['model']}.")
    if t["status"] != "draft":
        st.success(f"{t['status'].upper()} by {t['decided_by']} at {t['decided_ts']}. Note: {t['decision_note'] or '-'}")
        return
    st.markdown("**Human decision** (recorded in the append-only audit log)")
    if not api.can_write:
        st.warning("LEAKGUARD_API_KEY is not set for the dashboard, so approving is disabled (view only).")
    with st.form("decide"):
        who = st.text_input("Approver name (a real person, not 'agent')")
        note = st.text_input("Note")
        a, r = st.columns(2)
        do_ok = a.form_submit_button("Approve", type="primary", disabled=not api.can_write)
        do_no = r.form_submit_button("Reject", disabled=not api.can_write)
    if do_ok or do_no:
        try:
            out = api.decide(t["ticket_id"], who, "approve" if do_ok else "reject", note)
            st.success(f"Ticket {out['ticket']['status']}. Audit entries: {out['audit_entries']}, chain verified: {out['audit_chain_ok']}.")
            get_metrics.clear()
        except ApiError as e:
            st.error(str(e))


def page_eval():
    st.header("Evaluation against ground truth")
    m = get_metrics()["eval_summary"]
    if not m:
        st.info("No evals/results.json found. Run: make eval")
        return
    names = {"default": "default", "hard_dev": "hard (dev set)", "holdout": "holdout (scored once, after detector freeze)"}
    ds = st.radio("Dataset", list(m), index=list(m).index("holdout") if "holdout" in m else 0, format_func=lambda k: names.get(k, k), horizontal=True)
    r = m[ds]
    c = st.columns(3)
    c[0].metric("True loss in this dataset", usd(r["total_true_loss_usd"]))
    c[1].metric("Caught: naive baseline", pct(r["baseline"]["caught_loss_pct"]))
    c[2].metric("Caught: LeakGuard", pct(r["leakguard"]["caught_loss_pct"]))
    rows = []
    for lt in LEAK_TYPES:
        for system, label in (("baseline", "naive baseline"), ("leakguard", "LeakGuard")):
            x = r[system]["by_leak_type"][lt]
            rows.append({"leak type": lt, "system": label, "precision": pct(x["precision"]), "recall": pct(x["recall"]),
                         "false-positive rate": f"{100 * x['fpr']:.3f}%", "caught loss": pct(x["caught_loss_pct"])})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=455)
    st.subheader("Recall by leak type")
    st.bar_chart(pd.DataFrame({"baseline": {lt: r["baseline"]["by_leak_type"][lt]["recall"] or 0 for lt in LEAK_TYPES},
                               "LeakGuard": {lt: r["leakguard"]["by_leak_type"][lt]["recall"] or 0 for lt in LEAK_TYPES}}),
                 color=["#b0b7c3", "#1f4e79"], stack=False)
    st.caption("Record-level metrics; definitions and method (dev/holdout split) in evals/README.md. Agent scores are in evals/results.md.")


def main():
    banner()
    start = st.query_params.get("page", PAGES[0])
    if st.query_params.get("finding"):
        st.session_state["finding"] = st.query_params["finding"]
    page = st.sidebar.radio("LeakGuard", PAGES, index=PAGES.index(start) if start in PAGES else 0)
    st.sidebar.caption(NOTICE)
    try:
        {"Overview": page_overview, "Findings": page_findings, "Evidence and ticket": page_evidence, "Evaluation": page_eval}[page]()
    except ApiError as e:
        st.error(f"API problem: {e}. Start it with: make api")


main()
