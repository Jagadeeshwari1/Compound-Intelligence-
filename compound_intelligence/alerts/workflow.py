"""What people do with alerts: assign to a team, move the review along, add notes.

Every action checks the acting user's role (core.permissions), validates its input and is
stored with a history row. These actions only record a review; none of them touches a batch,
a machine, a lot, a schedule or a purchase.
"""
from __future__ import annotations

from compound_intelligence.core import permissions
from compound_intelligence.db import alert_store
from compound_intelligence.db.app_tables import ROLES
from compound_intelligence.db.database import Database

MAX_NOTE = 2000


class AlertActionError(ValueError):
    """The action is not allowed or its input is incomplete (message is user-facing)."""


def _user(db: Database, user_id: str) -> dict:
    users = alert_store.users(db)
    hit = users[users["user_id"] == user_id]
    if hit.empty:
        raise AlertActionError("Choose who is acting first (unknown or inactive user).")
    return hit.iloc[0].to_dict()


def _alert(db: Database, alert_id: str) -> dict:
    a = alert_store.get(db, alert_id)
    if a is None:
        raise AlertActionError(f"Alert {alert_id} does not exist.")
    return a


def _clean_note(note: str | None, required: bool, what: str) -> str | None:
    text = (note or "").strip()
    if required and not text:
        raise AlertActionError(f"Please write {what}.")
    if len(text) > MAX_NOTE:
        raise AlertActionError(f"Please keep notes under {MAX_NOTE} characters.")
    return text or None


def assign(db: Database, alert_id: str, actor_id: str, team: str,
           assignee_id: str | None = None, note: str | None = None) -> None:
    user, alert = _user(db, actor_id), _alert(db, alert_id)
    if not permissions.can_assign(user["role"]):
        raise AlertActionError(
            f"{user['display_name']} ({user['role']}) cannot assign alerts. Assigning is "
            f"done by {', '.join(sorted(permissions.ASSIGNERS))}.")
    if team not in ROLES:
        raise AlertActionError(f"Unknown team '{team}'.")
    if alert["status"] in permissions.CLOSED:
        raise AlertActionError("Reopen the alert before reassigning it.")
    if assignee_id:
        person = _user(db, assignee_id)
        if person["role"] != team:
            raise AlertActionError(f"{person['display_name']} is not in the {team} team.")
    text = _clean_note(note, False, "a note")
    alert_store.change(db, alert_id,
                       {"assigned_team": team, "assigned_to": assignee_id or None,
                        "updated_by": actor_id},
                       {"actor_id": actor_id, "action": "Assigned", "team": team,
                        "assignee": assignee_id or None, "note": text})


def change_status(db: Database, alert_id: str, actor_id: str, new_status: str,
                  note: str | None = None) -> None:
    user, alert = _user(db, actor_id), _alert(db, alert_id)
    allowed = permissions.allowed_statuses(user["role"], alert)
    if new_status not in allowed:
        if new_status in permissions.TRANSITIONS.get(alert["status"], set()):
            raise AlertActionError(
                f"{user['display_name']} ({user['role']}) cannot move this alert to "
                f"{new_status}. It is handled by the "
                f"{permissions.responsible_team(alert)} team; dismissing and reopening are "
                f"for {', '.join(sorted(permissions.ASSIGNERS))}.")
        raise AlertActionError(f"An alert that is {alert['status']} cannot move to "
                               f"{new_status}.")
    reopening = alert["status"] in permissions.CLOSED
    need = new_status in permissions.NOTE_REQUIRED or reopening
    what = ("what was found and done" if new_status == "Resolved" else
            "why the alert is dismissed" if new_status == "Dismissed" else
            "why the alert is reopened")
    text = _clean_note(note, need, what)
    values = {"status": new_status, "updated_by": actor_id}
    if new_status in permissions.NOTE_REQUIRED:
        values["resolution_note"] = text
    elif reopening:
        values["resolution_note"] = None
    alert_store.change(db, alert_id, values,
                       {"actor_id": actor_id, "action": "Status changed",
                        "from_status": alert["status"], "to_status": new_status,
                        "note": text})


def add_note(db: Database, alert_id: str, actor_id: str, note: str) -> None:
    _user(db, actor_id)
    _alert(db, alert_id)
    text = _clean_note(note, True, "the note")
    alert_store.change(db, alert_id, {"updated_by": actor_id},
                       {"actor_id": actor_id, "action": "Note", "note": text})
