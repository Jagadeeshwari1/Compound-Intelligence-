"""App-owned tables: demo users, alerts, issues and their history, ML models and predictions.

These are written by the application itself (never by file uploads). They hold review
decisions and analysis results only; nothing here changes production data. Allowed values
are enforced with CHECK constraints so a bad write fails loudly instead of storing nonsense.
"""
from __future__ import annotations

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    text,
)

ROLES = ("Management", "Operations", "Production", "Inventory", "Laboratory", "Quality",
         "Maintenance", "R&D", "Data Analyst")
SEVERITIES = ("High", "Medium", "Low")
ALERT_STATUSES = ("New", "Acknowledged", "Converted", "Dismissed")
ENTITY_TYPES = ("batch", "lot", "machine", "order", "material", "compound")
ISSUE_STATUSES = ("Open", "In Progress", "Resolved", "Closed")
ISSUE_CATEGORIES = ("Quality", "Equipment", "Inventory", "Production", "Data")
PRIORITIES = ("High", "Medium", "Low")
MODEL_STATUSES = ("Candidate", "Active", "Retired")


def _in(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    quoted = ", ".join("'" + v.replace("'", "''") + "'" for v in values)
    return CheckConstraint(f"{column} IN ({quoted})", name=name)


def build_app_tables(md: MetaData) -> dict[str, Table]:
    users = Table(
        "app_users", md,
        Column("user_id", String(16), primary_key=True),
        Column("display_name", String(100), nullable=False),
        Column("role", String(32), nullable=False),
        Column("is_active", Boolean, nullable=False, default=True),
        _in("role", ROLES, "ck_app_users_role"),
    )
    alerts = Table(
        "alerts", md,
        Column("alert_id", String(16), primary_key=True),
        Column("rule_id", String(40), nullable=False),
        Column("severity", String(8), nullable=False),
        Column("entity_type", String(16), nullable=False),
        Column("entity_id", String(64), nullable=False),
        Column("title", String(255), nullable=False),
        Column("evidence_json", Text, nullable=False),
        Column("suggested_check", Text),
        Column("detected_at", DateTime, nullable=False),
        Column("status", String(16), nullable=False, default="New"),
        Column("reviewed_by", String(16), ForeignKey("app_users.user_id")),
        Column("reviewed_at", DateTime),
        Column("review_note", Text),
        Column("dedupe_key", String(200), nullable=False, unique=True),
        _in("severity", SEVERITIES, "ck_alerts_severity"),
        _in("status", ALERT_STATUSES, "ck_alerts_status"),
        _in("entity_type", ENTITY_TYPES, "ck_alerts_entity_type"),
        CheckConstraint("status NOT IN ('Dismissed') OR review_note IS NOT NULL",
                        name="ck_alerts_dismiss_needs_reason"),
        Index("ix_alerts_status", "status"),
        Index("ix_alerts_entity", "entity_type", "entity_id"),
    )
    issues = Table(
        "issues", md,
        Column("issue_id", String(16), primary_key=True),
        Column("alert_id", String(16), ForeignKey("alerts.alert_id")),
        Column("title", String(255), nullable=False),
        Column("description", Text),
        Column("category", String(16), nullable=False),
        Column("priority", String(8), nullable=False),
        Column("assigned_to", String(16), ForeignKey("app_users.user_id"), nullable=False),
        Column("created_by", String(16), ForeignKey("app_users.user_id"), nullable=False),
        Column("status", String(16), nullable=False, default="Open"),
        Column("due_date", Date),
        Column("resolution_note", Text),
        Column("created_at", DateTime, nullable=False),
        Column("updated_at", DateTime, nullable=False),
        _in("status", ISSUE_STATUSES, "ck_issues_status"),
        _in("category", ISSUE_CATEGORIES, "ck_issues_category"),
        _in("priority", PRIORITIES, "ck_issues_priority"),
        CheckConstraint("status NOT IN ('Resolved', 'Closed') OR resolution_note IS NOT NULL",
                        name="ck_issues_resolution_note"),
        Index("ix_issues_status", "status"),
        Index("ix_issues_assigned", "assigned_to"),
        # one issue per alert at most
        Index("uq_issues_alert", "alert_id", unique=True,
              sqlite_where=text("alert_id IS NOT NULL")),
    )
    issue_events = Table(
        "issue_events", md,
        Column("issue_event_id", Integer, primary_key=True, autoincrement=True),
        Column("issue_id", String(16), ForeignKey("issues.issue_id"), nullable=False),
        Column("actor_id", String(16), ForeignKey("app_users.user_id"), nullable=False),
        Column("at", DateTime, nullable=False),
        Column("action", String(40), nullable=False),
        Column("from_status", String(16)),
        Column("to_status", String(16)),
        Column("note", Text),
        Index("ix_issue_events_issue", "issue_id"),
    )
    models = Table(
        "model_registry", md,
        Column("model_id", String(32), primary_key=True),
        Column("target", String(64), nullable=False),
        Column("algorithm", String(32), nullable=False),
        Column("trained_at", DateTime, nullable=False),
        Column("training_rows", Integer, nullable=False),
        Column("data_snapshot_hash", String(64), nullable=False),
        Column("feature_list_json", Text, nullable=False),
        Column("feature_ranges_json", Text, nullable=False),
        Column("metrics_json", Text, nullable=False),
        Column("artifact_path", String(500), nullable=False),
        Column("status", String(16), nullable=False, default="Candidate"),
        _in("status", MODEL_STATUSES, "ck_model_registry_status"),
        # at most one Active model per target
        Index("uq_model_active_target", "target", unique=True,
              sqlite_where=text("status = 'Active'")),
    )
    predictions = Table(
        "predictions", md,
        Column("prediction_id", Integer, primary_key=True, autoincrement=True),
        Column("model_id", String(32), ForeignKey("model_registry.model_id"), nullable=False),
        Column("batch_id", String(64), ForeignKey("clean_production_batches.batch_id")),
        Column("inputs_json", Text, nullable=False),
        Column("predicted_value", Float, nullable=False),
        Column("range_low", Float, nullable=False),
        Column("range_high", Float, nullable=False),
        Column("out_of_range_flag", Boolean, nullable=False, default=False),
        Column("created_by", String(16), ForeignKey("app_users.user_id")),
        Column("created_at", DateTime, nullable=False),
        CheckConstraint("range_low <= predicted_value AND predicted_value <= range_high",
                        name="ck_predictions_range"),
        Index("ix_predictions_model", "model_id"),
    )
    return {"app_users": users, "alerts": alerts, "issues": issues,
            "issue_events": issue_events, "model_registry": models, "predictions": predictions}
