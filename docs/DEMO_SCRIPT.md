# Five-minute interview demo script

## Before the interview (10–15 minutes ahead)

1. Open the live URL (it may need waking up: click "Yes, get this app back up!").
2. If anyone has used it: **Audit Trail & Admin → Administration → Restore the demo data**
   (type RESTORE).
3. Click through Executive overview, Operations, Predictions and Alerts once so every page is
   cached and fast.
4. Go back to the **Executive overview**. Leave the period at **Last 30 days** and compounds
   empty. Zoom the browser to 90% if the screen is small.

Backup: the same app running locally (`streamlit run app.py`), and the screenshots in
`docs/images/`.

## The script

| Time | Screen and click | Say |
|---|---|---|
| **0:00–0:30** | Executive overview: point at the blue banner | "This is Compound Intelligence, an independent prototype I built for a fictional rubber compounding plant. Everything here is synthetic data; it is not connected to TCM or any real system. The problem: production, lab, inventory and maintenance data live in separate places, so nobody gets one picture." |
| **0:30–1:15** | Headline and **Needs attention first** | "This page is for a manager with 30 seconds. One headline, what to look at first, and a status per area. Every figure is calculated from the database through one KPI registry, so it means the same thing on every page." |
| **1:15–2:00** | **Details** on the Inventory tile → **Open Alerts →** | "Every number opens the records behind it. Polychloroprene has about 7 days of stock against a 40-day lead time, and one click takes me to the alert for it." |
| **2:00–3:00** | Alerts: open the **LOT-25-01848** alert (shared lot); show *Why this alert was raised*, evidence and rule; **Assign** to a team, add a short note | "Alerts are transparent rules, not a black box. 51 batches failed tensile and they share one carbon black lot; lots used alongside it are explained away rather than blamed. I can assign it to Quality and record notes. Resolving needs a note, and the history is kept. The app never approves or rejects a batch; people do." |
| **3:00–4:00** | Predictions → **Hardness**: the newest MIX-02 batch (estimate, range, actual, spec); then **Process anomalies** (MIX-02 drift message) | "For R&D and quality: an estimated hardness with a 90% range next to the actual lab result and the spec. Here the actual is above the range, and the page warns that the inputs are outside the training data, because MIX-02 is drifting: its dump temperature is about 13 °C above its usual level and maintenance is 67 days overdue. The models were validated on time-ordered data against simple baselines." |
| **4:00–4:40** | Operations → **Mixers** tab (MIX-02 highlighted); optionally Executive overview → **Prepare the executive report** → Download (Excel) | "Production sees the same story from throughput: MIX-02 is the slow mixer. Everything can be filtered and downloaded, and the Excel report matches the screen." |
| **4:40–5:00** | Back to the overview | "Under the hood: Python, Streamlit, pandas, SQLite through SQLAlchemy, scikit-learn; layered code, over 330 tests and a browser smoke test against the deployed app. Next steps would be real connectors, sign-in and a server database. Happy to go deeper anywhere." |

## If they ask

| Question | Short answer | Where to show it |
|---|---|---|
| How do you prevent data leakage? | Time-based split; only inputs known before the lab test; outcomes and after-the-fact fields excluded and listed | Predictions → Model details → "Inputs deliberately not used" |
| Is the model better than a simple rule? | Each model is compared with a baseline on validation and test; quality risk is shown only if it clears an evidence gate | Model details |
| How do bad files get handled? | File checks, validation with error/warning/info, cleaning log, quarantine, one transaction per file | Data Upload → Data Validation → Data Cleaning |
| Where do the planted problems come from? | Three scenarios built into the generator; the app is not told where they are | [SYNTHETIC_DATA.md](SYNTHETIC_DATA.md) |
| What would production need? | Connectors, SSO, PostgreSQL, scheduled checks and notifications, model monitoring | [LIMITATIONS.md](LIMITATIONS.md) |

## If something goes wrong

| What you see | Do |
|---|---|
| App asleep | Click the wake-up button; wait about a minute |
| Data looks changed by earlier visitors | Restore the demo data (Audit Trail & Admin) |
| "Data has been loaded since these models were trained" | Restore the demo data |
| A page is slow | It is the first visit after a restart; continue talking, it caches |
| Anything else | Switch to the local copy or the screenshots |
