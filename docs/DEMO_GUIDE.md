# Demo guide

ILLUSTRATIVE SYNTHETIC DATA. Say so at the start: every number in the app is invented by a
data generator, with three problems planted on purpose.

## Before the interview (10 minutes)

1. `python scripts/reset_demo.py`: builds the 20,000-batch demo, trains the models and runs
   the alert checks (about 3 minutes). Skip this if it was done already.
2. `python scripts/check_demo.py`: every line should say PASS.
3. `streamlit run app.py`, then click through every page once, so each first visit in front
   of the audience is fast (the first visit after a restart can take up to 10 seconds).
4. Leave the period at **Last 30 days** and the compound filter empty.

## A 10-minute walk-through

| Minute | Page | What to show | What to say |
|---|---|---|---|
| 0–1 | Executive overview | The banner, the headline, "Needs attention first" | Synthetic data; one page for managers; every number is calculated from the database |
| 1–3 | Executive overview | **Details** on Quality, then Inventory → **Open Alerts** | Every number opens the records behind it; it goes straight to the alerts for that area |
| 3–5 | Alerts | The polychloroprene shortage, then the shared-lot alert (LOT-25-01848) | Why it fired, the evidence, the rule; lots used alongside the bad one are not blamed |
| 5–6 | Alerts | Act as Priya Nair (Quality): assign to Maintenance, add a note; act as a production user: no assign button | Roles, history, and closing needs a note; the app never approves or rejects a batch |
| 6–8 | Operations | Mixers tab, MIX-02 | Typical batch 18% slower and maintenance 67 days overdue: the planted drift |
| 8–9 | Predictions | Process anomalies on MIX-02, then Hardness for a recent MIX-02 batch | The model misses on the drifting mixer and the page says so; estimates are never approvals |
| 9–10 | KPI definitions; Executive overview → report | One definition per KPI; download the Excel report | Same definitions everywhere; the report matches the screen |

## The planted problems (so you can find them quickly)

- **A, mixer drift:** MIX-02 missed its maintenance (due 24 Jul 2025). Its dump temperature
  drifts up, hardness goes out of spec and it has breakdowns.
- **B, off-grade lot:** carbon black lot LOT-25-01848. Every batch that used it failed
  tensile.
- **C, shortage:** polychloroprene (RM-CR-W) has about 7 days of stock against its lead time.

## If something goes wrong

| What you see | What to do |
|---|---|
| "This database was made by an older version of the app" | `python scripts/reset_demo.py` |
| "The database file cannot be opened" | `python scripts/reset_demo.py` |
| Predictions say a model file is missing | `python scripts/train_models.py` |
| The Alerts page is empty | Press **Run checks now** |
| A page is slow the first time | Expected after a restart; it is fast from the second visit |
