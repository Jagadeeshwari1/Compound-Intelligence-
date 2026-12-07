"""Run every alert rule on the data currently in the database.

New conditions become alerts with status New; open alerts get their evidence refreshed;
closed alerts are not raised again unless newer data shows the condition still holds.
Read-only for production data: it only writes alerts and their history. All data is
synthetic and illustrative.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from compound_intelligence.alerts.engine import run_checks  # noqa: E402
from compound_intelligence.db.database import Database  # noqa: E402

if __name__ == "__main__":
    s = run_checks(Database(), actor="run_alert_checks.py")
    print(s.message())
    for rule, n in sorted(s.by_rule.items()):
        print(f"  {rule}: {n}")
    for rule, why in s.model_rules_off.items():
        print(f"  {rule} not run: {why}")
