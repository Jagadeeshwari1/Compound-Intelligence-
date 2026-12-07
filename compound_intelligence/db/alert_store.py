"""Storage for alerts and their history (``alerts`` and ``alert_events``).

Every change to an alert is written together with a history row in one transaction, so the
history is complete by construction.

Dedupe keys look like ``<subject>#<period>``: the subject is the rule, the record and an
optional detail (for example ``LAB-02|MIX-02|Hardness``), and the period is empty for one-off
facts or the data date for conditions that can last.
"""
from __future__ import annotations

import json
from datetime import datetime

import pandas as pd
from sqlalchemy import func, or_, select, update

from compound_intelligence.db.database import Database

OPEN = ("New", "Acknowledged", "Investigating")
CLOSED = ("Resolved", "Dismissed")


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


def _next_ids(conn, table, n: int) -> list[str]:
    last = conn.execute(select(func.max(table.c.alert_id))).scalar()
    start = int(last.split("-")[1]) + 1 if last else 1
    return [f"AL-{i:06d}" for i in range(start, start + n)]


def _subject_filter(t, subject: str):
    return or_(t.c.dedupe_key == subject, t.c.dedupe_key.like(f"{subject}#%"))


def find_open(conn, db: Database, subject: str) -> dict | None:
    t = db.app["alerts"]
    row = conn.execute(select(t).where(_subject_filter(t, subject), t.c.status.in_(OPEN))
                       .order_by(t.c.detected_at.desc())).mappings().first()
    return dict(row) if row else None


def find_any(conn, db: Database, subject: str) -> list[dict]:
    t = db.app["alerts"]
    rows = conn.execute(select(t).where(_subject_filter(t, subject))
                        .order_by(t.c.detected_at.desc())).mappings().all()
    return [dict(r) for r in rows]


def insert(conn, db: Database, rows: list[dict]) -> list[str]:
    """Insert new alerts (system-created) with a 'Created' history row each."""
    if not rows:
        return []
    t, ev = db.app["alerts"], db.app["alert_events"]
    ids = _next_ids(conn, t, len(rows))
    stamp = now()
    for aid, r in zip(ids, rows, strict=True):
        r = dict(r, alert_id=aid, status="New", detected_at=stamp, last_detected_at=stamp,
                 updated_at=stamp)
        r["evidence_json"] = json.dumps(r.pop("evidence"), default=str)
        conn.execute(t.insert().values(**r))
        conn.execute(ev.insert().values(alert_id=aid, actor_id=None, at=stamp,
                                        action="Created", to_status="New",
                                        team=r["suggested_team"],
                                        note=f"Raised by {r['rule_id']}"))
    return ids


def refresh(conn, db: Database, alert: dict, finding: dict) -> bool:
    """Update an open alert with the latest evidence. A higher priority is recorded in the
    history. Returns True if the priority went up."""
    t, ev = db.app["alerts"], db.app["alert_events"]
    stamp = now()
    raised = (finding["priority"] != alert["priority"] and
              ["High", "Medium", "Low"].index(finding["priority"]) <
              ["High", "Medium", "Low"].index(alert["priority"]))
    values = {"last_detected_at": stamp, "data_as_of": finding["data_as_of"],
              "evidence_json": json.dumps(finding["evidence"], default=str),
              "explanation": finding["explanation"], "title": finding["title"]}
    if raised:
        values["priority"] = finding["priority"]
    conn.execute(update(t).where(t.c.alert_id == alert["alert_id"]).values(**values))
    if raised:
        conn.execute(ev.insert().values(
            alert_id=alert["alert_id"], actor_id=None, at=stamp, action="Evidence updated",
            note=f"Priority raised from {alert['priority']} to {finding['priority']} by the "
                 "latest check."))
    return raised


def change(db: Database, alert_id: str, values: dict, event: dict) -> None:
    """Apply a person's change to an alert and record it in the history, atomically."""
    t, ev = db.app["alerts"], db.app["alert_events"]
    stamp = now()
    with db.begin() as conn:
        if values:
            conn.execute(update(t).where(t.c.alert_id == alert_id)
                         .values(**values, updated_at=stamp))
        conn.execute(ev.insert().values(alert_id=alert_id, at=stamp, **event))


def get(db: Database, alert_id: str) -> dict | None:
    t = db.app["alerts"]
    with db.connect() as conn:
        row = conn.execute(select(t).where(t.c.alert_id == alert_id)).mappings().first()
    if row is None:
        return None
    out = dict(row)
    out["evidence"] = json.loads(out["evidence_json"])
    return out


def list_alerts(db: Database) -> pd.DataFrame:
    t, u = db.app["alerts"], db.app["app_users"]
    stmt = (select(t.c.alert_id, t.c.rule_id, t.c.source, t.c.model_id, t.c.category,
                   t.c.priority, t.c.entity_type, t.c.entity_id, t.c.batch_id, t.c.machine_id,
                   t.c.title, t.c.suggested_team, t.c.assigned_team, t.c.assigned_to,
                   u.c.display_name.label("assignee_name"), t.c.status, t.c.detected_at,
                   t.c.last_detected_at, t.c.updated_at)
            .select_from(t.outerjoin(u, t.c.assigned_to == u.c.user_id))
            .order_by(t.c.detected_at.desc(), t.c.alert_id.desc()))
    with db.connect() as conn:
        return pd.read_sql(stmt, conn)


def history(db: Database, alert_id: str) -> pd.DataFrame:
    ev, u = db.app["alert_events"], db.app["app_users"]
    a = u.alias("assignee")
    stmt = (select(ev.c.event_id, ev.c.at, ev.c.action, ev.c.from_status, ev.c.to_status,
                   ev.c.team, ev.c.note, u.c.display_name.label("actor"),
                   u.c.role.label("actor_role"), a.c.display_name.label("assignee"))
            .select_from(ev.outerjoin(u, ev.c.actor_id == u.c.user_id)
                         .outerjoin(a, ev.c.assignee == a.c.user_id))
            .where(ev.c.alert_id == alert_id).order_by(ev.c.at, ev.c.event_id))
    with db.connect() as conn:
        return pd.read_sql(stmt, conn)


def users(db: Database) -> pd.DataFrame:
    t = db.app["app_users"]
    with db.connect() as conn:
        return pd.read_sql(select(t).where(t.c.is_active.is_(True)).order_by(t.c.user_id),
                           conn)
