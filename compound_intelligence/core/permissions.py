"""Who may do what with an alert (illustrative policy for the demo roles).

* Everyone can read alerts and add investigation notes.
* Assigning or reassigning an alert to a team: Management, Operations and Quality.
* Moving an alert along (acknowledge, investigate, resolve): the assigned team (or the
  suggested team while it is unassigned), and the assigners above.
* Dismissing an alert or reopening a closed one: the assigners only, always with a reason.

Closing an alert records that the investigation is finished. It never approves or rejects a
batch, changes a machine or orders material: those decisions are made in the plant's own
systems by the people responsible.

The demo has no real sign-in: the person acting is chosen on the page. Checks are enforced in
compound_intelligence.alerts.workflow, not only hidden in the interface.
"""
from __future__ import annotations

ASSIGNERS = frozenset({"Management", "Operations", "Quality"})
OPEN = ("New", "Acknowledged", "Investigating")
CLOSED = ("Resolved", "Dismissed")

# allowed status moves: from -> {to}
TRANSITIONS = {
    "New": {"Acknowledged", "Investigating", "Resolved", "Dismissed"},
    "Acknowledged": {"Investigating", "Resolved", "Dismissed"},
    "Investigating": {"Resolved", "Dismissed"},
    "Resolved": {"Investigating"},
    "Dismissed": {"Investigating"},
}
NOTE_REQUIRED = {"Resolved", "Dismissed"}


def responsible_team(alert: dict) -> str:
    return alert.get("assigned_team") or alert["suggested_team"]


def can_assign(role: str) -> bool:
    return role in ASSIGNERS


def allowed_statuses(role: str, alert: dict) -> list[str]:
    """Status moves this role may make on this alert, in a sensible order."""
    current = alert["status"]
    moves = TRANSITIONS.get(current, set())
    out = []
    for to in ("Acknowledged", "Investigating", "Resolved", "Dismissed"):
        if to not in moves:
            continue
        if current in CLOSED or to == "Dismissed":      # reopen or dismiss
            ok = role in ASSIGNERS
        else:
            ok = role in ASSIGNERS or role == responsible_team(alert)
        if ok:
            out.append(to)
    return out
