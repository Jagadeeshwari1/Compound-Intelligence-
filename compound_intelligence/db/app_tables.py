"""App-owned tables: demo users, alerts and their history, ML models and predictions.

These are written by the application itself (never by file uploads). They hold review
decisions and analysis results only; nothing here changes production data. Allowed values
are enforced with CHECK constraints so a bad write fails loudly instead of storing nonsense.
"""
from __future__ import annotations

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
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
PRIORITIES = ("High", "Medium", "Low")
ALERT_CATEGORIES = ("Production", "Laboratory", "Inventory", "Equipment")
ALERT_STATUSES = ("New", "Acknowledged", "Investigating", "Resolved", "Dismissed")
OPEN_STATUSES = ("New", "Acknowledged", "Investigating")
ALERT_SOURCES = ("Rule", "Model")
ENTITY_TYPES = ("batch", "lot", "machine", "order", "material", "compound")
ALERT_ACTIONS = ("Created", "Assigned", "Status changed", "Note", "Evidence updated")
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
        Column("source", String(8), nullable=False),
        Column("model_id", String(32), ForeignKey("model_registry.model_id")),
        Column("category", String(16), nullable=False),
        Column("priority", String(8), nullable=False),
        Column("entity_type", String(16), nullable=False),
        Column("entity_id", String(64), nullable=False),
        Column("batch_id", String(64)),          # context for filtering, when there is one
        Column("machine_id", String(64)),
        Column("title", String(255), nullable=False),
        Column("explanation", Text, nullable=False),
        Column("evidence_json", Text, nullable=False),
        Column("suggested_next_step", Text, nullable=False),
        Column("suggested_team", String(32), nullable=False),
        Column("detected_at", DateTime, nullable=False),
        Column("last_detected_at", DateTime, nullable=False),
        Column("data_as_of", DateTime),           # the latest data the check looked at
        Column("status", String(16), nullable=False, default="New"),
        Column("assigned_team", String(32)),
        Column("assigned_to", String(16), ForeignKey("app_users.user_id")),
        Column("updated_at", DateTime, nullable=False),
        Column("updated_by", String(16), ForeignKey("app_users.user_id")),
        Column("resolution_note", Text),
        Column("dedupe_key", String(200), nullable=False, unique=True),
        _in("source", ALERT_SOURCES, "ck_alerts_source"),
        _in("category", ALERT_CATEGORIES, "ck_alerts_category"),
        _in("priority", PRIORITIES, "ck_alerts_priority"),
        _in("status", ALERT_STATUSES, "ck_alerts_status"),
        _in("entity_type", ENTITY_TYPES, "ck_alerts_entity_type"),
        _in("suggested_team", ROLES, "ck_alerts_suggested_team"),
        CheckConstraint("assigned_team IS NULL OR assigned_team IN ("
                        + ", ".join(f"'{r}'" for r in ROLES) + ")",
                        name="ck_alerts_assigned_team"),
        CheckConstraint("source = 'Rule' OR model_id IS NOT NULL",
                        name="ck_alerts_model_needs_model_id"),
        CheckConstraint("status NOT IN ('Resolved', 'Dismissed') OR "
                        "(resolution_note IS NOT NULL AND length(trim(resolution_note)) > 0)",
                        name="ck_alerts_closing_needs_note"),
        Index("ix_alerts_status", "status"),
        Index("ix_alerts_category", "category"),
        Index("ix_alerts_entity", "entity_type", "entity_id"),
        Index("ix_alerts_rule_entity", "rule_id", "entity_id"),
    )
    alert_events = Table(
        "alert_events", md,
        Column("event_id", Integer, primary_key=True, autoincrement=True),
        Column("alert_id", String(16), ForeignKey("alerts.alert_id"), nullable=False),
        Column("actor_id", String(16), ForeignKey("app_users.user_id")),   # NULL = system
        Column("at", DateTime, nullable=False),
        Column("action", String(24), nullable=False),
        Column("from_status", String(16)),
        Column("to_status", String(16)),
        Column("team", String(32)),
        Column("assignee", String(16), ForeignKey("app_users.user_id")),
        Column("note", Text),
        _in("action", ALERT_ACTIONS, "ck_alert_events_action"),
        CheckConstraint("action != 'Note' OR (note IS NOT NULL AND length(trim(note)) > 0)",
                        name="ck_alert_events_note_text"),
        Index("ix_alert_events_alert", "alert_id"),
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
    return {"app_users": users, "alerts": alerts, "alert_events": alert_events,
            "model_registry": models, "predictions": predictions}
