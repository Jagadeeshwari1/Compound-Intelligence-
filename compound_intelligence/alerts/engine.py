"""Run every alert rule and store the results without duplicating alerts.

* A condition that is already an open alert updates that alert's evidence (and raises its
  priority if it got worse); it does not create a second alert.
* A one-off fact (for example one batch's out-of-spec result) is raised once. After someone
  closes it, it is not raised again.
* A condition that can last (a drifting mixer, a material running short) is raised again
  after it was closed only if newer data shows it still holds, so closing an alert and
  re-running the check does not bring it straight back.
* Alerts are never closed automatically. If the latest check no longer sees a condition, the
  page says so and a person decides.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import pandas as pd

from compound_intelligence.alerts.data import PlantData, load_plant_data
from compound_intelligence.alerts.rules import RULE_FUNCTIONS, Finding, prod_03
from compound_intelligence.core.alert_rules import RULES, RULES_BY_ID
from compound_intelligence.db import alert_store
from compound_intelligence.db.database import Database
from compound_intelligence.services import operations as ops


@dataclass
class CheckSummary:
    as_of: pd.Timestamp | None
    findings: int = 0
    new: int = 0
    refreshed: int = 0
    skipped_closed: int = 0
    by_rule: dict = field(default_factory=dict)
    model_rules_off: dict = field(default_factory=dict)     # rule id -> reason
    seconds: float = 0.0

    def message(self) -> str:
        if self.as_of is None:
            return "There is no production data to check."
        return (f"Checked data up to {self.as_of:%d %b %Y %H:%M}: {self.findings} conditions "
                f"found, {self.new} new alerts, {self.refreshed} open alerts updated, "
                f"{self.skipped_closed} already closed by a reviewer.")


def evaluate(p: PlantData, ops_data=None) -> tuple[list[Finding], dict]:
    """Every finding from every rule, plus the model rules that could not run and why."""
    findings: list[Finding] = []
    for fn in RULE_FUNCTIONS.values():
        findings += fn(p)
    findings += prod_03(p, ops_data)
    off = {}
    for r in RULES:
        if r.source == "Model" and r.model_target not in p.models:
            off[r.rule_id] = p.model_notes.get(r.model_target, "Model not available.")
    if "quality_risk" in p.models:
        off["ML-HARD"] = "Not needed: the quality-risk model is active (ML-RISK)."
    return findings, off


def _row(f: Finding, as_of) -> dict:
    rule = f.rule
    return {"rule_id": f.rule_id, "source": rule.source, "model_id": f.model_id,
            "category": rule.category, "priority": f.priority, "entity_type": f.entity_type,
            "entity_id": f.entity_id, "batch_id": f.batch_id, "machine_id": f.machine_id,
            "title": f.title[:255], "explanation": f.explanation,
            "evidence": {"facts": f.facts, "rows": f.rows, "rows_title": f.rows_title},
            "suggested_next_step": rule.next_step, "suggested_team": f.team or rule.team,
            "data_as_of": as_of.to_pydatetime()}


def store(db: Database, findings: list[Finding], as_of: pd.Timestamp,
          summary: CheckSummary) -> None:
    new_rows = []
    with db.begin() as conn:
        for f in findings:
            row = _row(f, as_of)
            subject = f.dedupe_subject
            summary.by_rule[f.rule_id] = summary.by_rule.get(f.rule_id, 0) + 1
            current = alert_store.find_open(conn, db, subject)
            if current:
                alert_store.refresh(conn, db, current, row)
                summary.refreshed += 1
                continue
            previous = alert_store.find_any(conn, db, subject)
            if RULES_BY_ID[f.rule_id].persistent:
                key = f"{subject}#{as_of:%Y%m%d%H%M}"
                if any(a["data_as_of"] is not None and pd.Timestamp(a["data_as_of"]) >= as_of
                       for a in previous) or any(a["dedupe_key"] == key for a in previous):
                    summary.skipped_closed += 1
                    continue
            else:
                key = subject
                if previous:
                    summary.skipped_closed += 1
                    continue
            new_rows.append(dict(row, dedupe_key=key[:200]))
        alert_store.insert(conn, db, new_rows)
    summary.new = len(new_rows)


def run_checks(db: Database, actor: str | None = None) -> CheckSummary:
    started = time.perf_counter()
    p = load_plant_data(db)
    if pd.isna(p.as_of):
        return CheckSummary(as_of=None)
    ops_data = ops.load_operations_data(db)
    findings, off = evaluate(p, ops_data)
    summary = CheckSummary(as_of=p.as_of, findings=len(findings), model_rules_off=off)
    store(db, findings, p.as_of, summary)
    summary.seconds = time.perf_counter() - started
    db.audit("ALERT_CHECKS", summary.message(), actor=actor)
    return summary
