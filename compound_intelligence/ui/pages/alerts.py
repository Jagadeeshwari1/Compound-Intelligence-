"""Alerts: rule-based recommendations with evidence, assignment, review status and history.

Alerts come from compound_intelligence.alerts (deterministic rules, plus three rules that use
evaluated models). People assign them to teams, move them through review and record what they
found. Nothing on this page approves or rejects a batch, changes a machine or a schedule,
changes a lot's status or orders material.
"""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from compound_intelligence.alerts import context as ctx
from compound_intelligence.alerts import workflow
from compound_intelligence.alerts.data import load_plant_data
from compound_intelligence.alerts.engine import run_checks
from compound_intelligence.core import permissions
from compound_intelligence.core.alert_rules import PRIORITY_ORDER, RULES, RULES_BY_ID
from compound_intelligence.data.synthetic import seed_demo_users
from compound_intelligence.db import alert_store, model_registry, repositories
from compound_intelligence.db.app_tables import ALERT_CATEGORIES, ALERT_STATUSES, ROLES

from .. import components as ui
from ..components import table

PRIORITY_BADGE = {"High": "bad", "Medium": "warn", "Low": "neutral"}
STATUS_BADGE = {"New": "warn", "Acknowledged": "neutral", "Investigating": "neutral",
                "Resolved": "good", "Dismissed": "neutral"}
PRIORITY_ICON = {"High": "■ High", "Medium": "▲ Medium", "Low": "● Low"}
DECISION_NOTE = (
    "Alerts are suggestions to investigate. Resolving one records that the investigation is "
    "finished; it does not approve or reject a batch, change a machine or schedule, change a "
    "lot's status or order material. Those decisions stay with the responsible people.")


def _badge(text: str, cls: str) -> ui.Safe:
    return ui.Safe(f'<span class="ci-badge {cls}">{ui.esc(text)}</span>')


@st.cache_data(show_spinner="Loading batch and machine context…")
def _plant(url: str, version: tuple, models: tuple):  # noqa: ARG001 (cache key)
    return load_plant_data(ui.get_db())


def _flash(msg: str, kind: str = "success") -> None:
    st.session_state["alerts_flash"] = (kind, msg)


def _show_flash() -> None:
    item = st.session_state.pop("alerts_flash", None)
    if item:
        getattr(st, item[0])(item[1])


# --------------------------------------------------------------------------- acting user

def acting_user(db) -> dict | None:
    users = alert_store.users(db)
    if users.empty:
        seed_demo_users(db)
        users = alert_store.users(db)
    if users.empty:
        return None
    labels = {r.user_id: f"{r.display_name} ({r.role})" for r in users.itertuples()}
    ids = list(labels)
    default = ids.index("U-007") if "U-007" in ids else 0
    c1, c2 = st.columns([1.2, 2.4])
    uid = c1.selectbox("Acting as", ids, index=default, format_func=labels.get,
                       key="alerts_user",
                       help="Demo sign-in: choose a fictional user to see what each role may "
                            "do. A live system would use real accounts.")
    user = users[users["user_id"] == uid].iloc[0].to_dict()
    rights = ["read alerts and add notes"]
    if permissions.can_assign(user["role"]):
        rights += ["assign alerts to teams", "dismiss and reopen alerts",
                   "move any alert through review"]
    else:
        rights.append(f"move alerts handled by the {user['role']} team through review")
    c2.markdown(f"<div style='padding-top:1.9rem;color:#5b6876'>As {ui.esc(user['role'])}, "
                f"{ui.esc(user['display_name'])} can: {ui.esc(', '.join(rights))}.</div>",
                unsafe_allow_html=True)
    return user


# ------------------------------------------------------------------------------- list

def _team_label(r) -> str:
    if r.assigned_team:
        who = f" · {r.assignee_name}" if isinstance(r.assignee_name, str) else ""
        return f"{r.assigned_team}{who}"
    return f"{r.suggested_team} (suggested)"


def filter_alerts(alerts: pd.DataFrame) -> pd.DataFrame:
    with st.container(border=True):
        c1, c2, c3, c4, c5 = st.columns([1.5, 1.4, 1.2, 1.2, 1.4])
        if "af_status" not in st.session_state:
            st.session_state["af_status"] = list(permissions.OPEN)
        status = c1.multiselect("Status", list(ALERT_STATUSES), key="af_status")
        cats = c2.multiselect("Category", list(ALERT_CATEGORIES), key="af_cat",
                              placeholder="All categories")
        prios = c3.multiselect("Priority", ["High", "Medium", "Low"], key="af_prio",
                               placeholder="All priorities")
        team = c4.selectbox("Team", ["All teams", "Unassigned"] + list(ROLES), key="af_team")
        text = c5.text_input("Search", key="af_text", placeholder="batch, mixer, lot, title…")
    a = alerts
    if status:
        a = a[a["status"].isin(status)]
    if cats:
        a = a[a["category"].isin(cats)]
    if prios:
        a = a[a["priority"].isin(prios)]
    if team == "Unassigned":
        a = a[a["assigned_team"].isna()]
    elif team != "All teams":
        a = a[(a["assigned_team"] == team) |
              (a["assigned_team"].isna() & (a["suggested_team"] == team))]
    if text.strip():
        t = text.strip().lower()
        hay = (a["title"] + " " + a["entity_id"] + " " + a["alert_id"] + " " +
               a["rule_id"]).str.lower()
        a = a[hay.str.contains(t, regex=False)]
    return a.assign(_p=a["priority"].map(PRIORITY_ORDER)).sort_values(
        ["_p", "detected_at"], ascending=[True, False]).drop(columns="_p")


def alert_table(a: pd.DataFrame) -> None:
    show = pd.DataFrame({
        "Alert": a["alert_id"], "Priority": a["priority"].map(PRIORITY_ICON),
        "Category": a["category"], "What": a["title"],
        "Record": a["entity_type"].str.capitalize() + " " + a["entity_id"],
        "Raised by": a["rule_id"] + a["model_id"].map(lambda m: f" ({m})"
                                                     if isinstance(m, str) else ""),
        "Team": [_team_label(r) for r in a.itertuples()], "Status": a["status"],
        "Detected": a["detected_at"]})
    table(show, {"Detected": st.column_config.DatetimeColumn("Detected",
                                                             format="DD MMM YYYY HH:mm"),
                 "What": st.column_config.TextColumn("What", width="medium")},
          "alerts.csv", "dl_alerts", height=360)


# ----------------------------------------------------------------------------- detail

def _facts_table(facts) -> None:
    """Label / value pairs as a compact two-column list (values are escaped)."""
    if not facts:
        return
    rows = "".join(f"<tr><td>{html.escape(str(k))}</td><td>{html.escape(str(v))}</td></tr>"
                   for k, v in facts)
    st.markdown(f'<table class="ci-facts">{rows}</table>', unsafe_allow_html=True)


def detail(db, alert_id: str, user: dict, plant, latest_check) -> None:
    a = alert_store.get(db, alert_id)
    if a is None:
        st.info("This alert no longer exists.")
        return
    rule = RULES_BY_ID.get(a["rule_id"])
    with st.container(border=True):
        st.markdown(f"#### {a['alert_id']} · {a['title']}")
        badges = [_badge(f"{PRIORITY_ICON[a['priority']]} priority",
                         PRIORITY_BADGE[a["priority"]]),
                  _badge(a["category"], "neutral"),
                  _badge(a["status"], STATUS_BADGE[a["status"]]),
                  _badge(f"{a['entity_type'].capitalize()} {a['entity_id']}", "neutral")]
        st.markdown(" ".join(badges), unsafe_allow_html=True)
        if (a["status"] in permissions.OPEN and latest_check is not None and
                pd.Timestamp(a["last_detected_at"]) < latest_check - pd.Timedelta(seconds=5)):
            st.info("The latest check no longer sees this condition. It stays open until a "
                    "person closes it.")
        left, right = st.columns([1.55, 1])
        with left:
            st.markdown("**Why this alert was raised**")
            st.markdown(a["explanation"])
            st.markdown("**Supporting evidence**")
            ev = a["evidence"]
            _facts_table(ev.get("facts"))
            if ev.get("rows"):
                st.markdown(f"*{ev.get('rows_title') or 'Details'}* ({len(ev['rows'])})")
                st.dataframe(pd.DataFrame(ev["rows"]), hide_index=True, width="stretch",
                             height="auto" if len(ev["rows"]) < 8 else 280)
            st.markdown("**Suggested next step**")
            st.info(a["suggested_next_step"])
            _rule_card(a, rule)
        with right:
            review_panel(db, a, user)
        with st.expander("Batch and machine context", expanded=True):
            _context(plant, a)
        st.markdown("**Review history**")
        _history(db, a["alert_id"])


def _rule_card(a: dict, rule) -> None:
    with st.expander(f"Rule {a['rule_id']}: {rule.name if rule else ''}"):
        if rule is None:
            st.write("This rule is no longer in the rule book.")
            return
        st.markdown(f"**Fires when:** {rule.condition}")
        st.markdown(f"**Priority:** {rule.priority_rule}")
        st.markdown(f"**Suggested team:** {a['suggested_team']}")
        if a["source"] == "Model":
            st.markdown(f"**Model:** {a['model_id']}. This rule only runs while the model is "
                        "Active, meaning it passed its evaluation. See Predictions → Model "
                        "details. A model estimate is not a measurement.")
        else:
            st.markdown("**Type:** deterministic business rule on the clean data.")


def _context(plant, a: dict) -> None:
    sections = ctx.context_for(plant, a) if plant is not None else []
    if a["entity_type"] != "batch" and a.get("batch_id"):
        sections = ctx.batch_context(plant, a["batch_id"]) + sections
    if a["entity_type"] == "batch" and a.get("machine_id"):
        sections += ctx.machine_context(plant, a["machine_id"])[:2]
    if not sections:
        st.write("No further context for this record.")
        return
    for heading, kind, payload in sections:
        st.markdown(f"*{heading}*")
        if kind == "facts":
            _facts_table(payload)
        else:
            st.dataframe(payload, hide_index=True, width="stretch",
                         height="auto" if len(payload) < 8 else 280)


def _history(db, alert_id: str) -> None:
    h = alert_store.history(db, alert_id)
    if h.empty:
        st.write("No history yet.")
        return

    def what(r) -> str:
        if r.action == "Status changed":
            return f"{r.from_status} → {r.to_status}"
        if r.action == "Assigned":
            return f"to {r.team}" + (f" ({r.assignee})" if isinstance(r.assignee, str) else "")
        if r.action == "Created":
            return f"status New, suggested team {r.team}"
        return ""

    show = pd.DataFrame({
        "When": h["at"], "Who": [f"{r.actor} ({r.actor_role})" if isinstance(r.actor, str)
                                 else "System" for r in h.itertuples()],
        "Action": h["action"], "Change": [what(r) for r in h.itertuples()],
        "Note": h["note"].fillna("")})
    st.dataframe(show, hide_index=True, width="stretch",
                 column_config={"When": st.column_config.DatetimeColumn(
                     format="DD MMM YYYY HH:mm"),
                     "Note": st.column_config.TextColumn(width="large")})


def review_panel(db, a: dict, user: dict) -> None:
    st.markdown("**Review**")
    team = a["assigned_team"] or f"not assigned (suggested: {a['suggested_team']})"
    who = "—"
    if a["assigned_to"]:
        u = alert_store.users(db)
        hit = u[u["user_id"] == a["assigned_to"]]
        who = hit.iloc[0]["display_name"] if len(hit) else a["assigned_to"]
    _facts_table([("Status", a["status"]), ("Team", team), ("Person", who),
                  ("Detected", f"{pd.Timestamp(a['detected_at']):%d %b %Y %H:%M}"),
                  ("Last change", f"{pd.Timestamp(a['updated_at']):%d %b %Y %H:%M}")]
                 + ([("Outcome note", a["resolution_note"])] if a["resolution_note"] else []))
    aid = a["alert_id"]

    if permissions.can_assign(user["role"]) and a["status"] in permissions.OPEN:
        with st.form(f"assign_{aid}", clear_on_submit=True):
            st.markdown("Assign to a team")
            teams = list(ROLES)
            t = st.selectbox("Team", teams,
                             index=teams.index(a["assigned_team"] or a["suggested_team"]),
                             key=f"as_team_{aid}")
            users = alert_store.users(db)
            people = {"": "Anyone in the team"}
            people.update({r.user_id: f"{r.display_name} ({r.role})"
                           for r in users.itertuples()})
            person = st.selectbox("Person (optional, must be in that team)", list(people),
                                  format_func=people.get, key=f"as_person_{aid}")
            note = st.text_input("Note (optional)", key=f"as_note_{aid}")
            if st.form_submit_button("Assign"):
                _do(lambda: workflow.assign(db, aid, user["user_id"], t, person or None, note),
                    f"{aid} assigned to {t}.")

    moves = permissions.allowed_statuses(user["role"], a)
    if moves:
        with st.form(f"status_{aid}", clear_on_submit=True):
            st.markdown("Update review status")
            to = st.radio("Move to", moves, horizontal=True, key=f"st_to_{aid}")
            note = st.text_area("Note (required to resolve, dismiss or reopen)",
                                key=f"st_note_{aid}", height=80,
                                placeholder="What was checked, what was found, what was done")
            label = "Reopen" if a["status"] in permissions.CLOSED else "Update status"
            if st.form_submit_button(label):
                _do(lambda: workflow.change_status(db, aid, user["user_id"], to, note),
                    f"{aid} is now {to}.")
    else:
        st.caption(f"{user['display_name']} cannot change this alert's status. It is "
                   f"handled by the {permissions.responsible_team(a)} team.")

    with st.form(f"note_{aid}", clear_on_submit=True):
        st.markdown("Add an investigation note")
        note = st.text_area("Note", key=f"nt_{aid}", height=80, label_visibility="collapsed",
                            placeholder="Observation, measurement, contact made…")
        if st.form_submit_button("Add note"):
            _do(lambda: workflow.add_note(db, aid, user["user_id"], note), "Note added.")


def _do(action, ok: str) -> None:
    try:
        action()
    except workflow.AlertActionError as exc:
        _flash(str(exc), "warning")
    else:
        _flash(ok)
    st.rerun()


# ------------------------------------------------------------------------------ rules

def rules_tab(alerts: pd.DataFrame, off: dict) -> None:
    st.markdown("Every alert comes from one of these rules. Thresholds are illustrative and "
                "kept in `core/alert_rules.py`. Model rules only run while their model is "
                "Active (it passed its evaluation).")
    open_ = alerts[alerts["status"].isin(permissions.OPEN)]["rule_id"].value_counts()
    rows = [{"Rule": r.rule_id, "Name": r.name, "Category": r.category,
             "Type": "Model" if r.source == "Model" else "Business rule",
             "Suggested team": r.team, "Open alerts": int(open_.get(r.rule_id, 0)),
             "Running": "no" if r.rule_id in off else "yes"} for r in RULES]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    for cat in ALERT_CATEGORIES:
        st.markdown(f"**{cat}**")
        for r in (r for r in RULES if r.category == cat):
            with st.expander(f"{r.rule_id} · {r.name}"):
                _facts_table([("Fires when", r.condition), ("Priority", r.priority_rule),
                              ("Suggested team", r.team), ("Suggested next step", r.next_step),
                              ("Type", f"Model ({r.model_target})" if r.source == "Model"
                               else "Deterministic business rule"),
                              ("Running now", "No: " + off[r.rule_id] if r.rule_id in off
                               else "Yes")])


def _model_rules_off(db) -> dict:
    off = {}
    for r in RULES:
        if r.source != "Model":
            continue
        row = model_registry.active_model(db, r.model_target)
        if row is None:
            off[r.rule_id] = "model not trained"
        elif row["status"] != "Active":
            off[r.rule_id] = "model did not pass its evaluation"
    if "ML-HARD" not in off and (model_registry.active_model(db, "quality_risk") or {}).get(
            "status") == "Active":
        off["ML-HARD"] = "not needed while the quality-risk model is active"
    return off


# ------------------------------------------------------------------------------- page

def render() -> None:
    ui.page_header("Alerts", "Conditions worth a look, why each was raised, what to check "
                   "next, and who is on it.")
    st.info(DECISION_NOTE)
    db = ui.get_db()
    if db.clean_count("production_batches") == 0:
        st.info("There is no production data yet. Load the illustrative sample data from the "
                "**Home** page, then run the checks here.")
        return
    user = acting_user(db)
    if user is None:
        st.warning("No users are available.")
        return
    _show_flash()
    alerts = alert_store.list_alerts(db)
    c1, c2 = st.columns([1, 3])
    if c1.button("Run checks now", key="run_checks", type="primary" if alerts.empty else
                 "secondary", help="Runs every rule on the current data. Open alerts are "
                                   "updated, not duplicated."):
        with st.spinner("Running the checks…"):
            s = run_checks(db, actor=user["display_name"])
        _flash(s.message())
        st.rerun()
    latest = pd.to_datetime(alerts["last_detected_at"]).max() if len(alerts) else None
    c2.caption("Checks run after every demo rebuild and when you press the button. "
               + (f"Latest check: {latest:%d %b %Y %H:%M}." if latest is not None else
                  "No checks have run yet."))
    if alerts.empty:
        st.info("No alerts yet. Press **Run checks now**.")
        return
    is_open = alerts["status"].isin(permissions.OPEN)
    ui.card_row([
        ("Open alerts", f"{int(is_open.sum()):,}", "new, acknowledged or investigating"),
        ("High priority open", f"{int((is_open & (alerts['priority'] == 'High')).sum()):,}",
         "look at these first"),
        ("Not assigned", f"{int((is_open & alerts['assigned_team'].isna()).sum()):,}",
         "open alerts with no team yet"),
        ("Closed", f"{int((~is_open).sum()):,}", "resolved or dismissed")])
    st.write("")
    tab_list, tab_rules = st.tabs(["Alerts", "Rules"])
    with tab_list:
        shown = filter_alerts(alerts)
        st.caption(f"{len(shown):,} of {len(alerts):,} alerts match. Highest priority first.")
        if shown.empty:
            st.info("No alerts match these filters.")
        else:
            alert_table(shown)
            labels = {r.alert_id: f"{r.alert_id} · {r.priority} · {r.title}"
                      for r in shown.itertuples()}
            aid = st.selectbox("Open an alert", list(labels), format_func=labels.get,
                               key="alerts_open")
            version = repositories.data_version(db)
            models = tuple(model_registry.list_models(db)[["model_id", "status"]]
                           .itertuples(index=False, name=None))
            detail(db, aid, user, _plant(db.url, version, models), latest)
    with tab_rules:
        rules_tab(alerts, _model_rules_off(db))
