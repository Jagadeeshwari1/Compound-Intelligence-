# Known limitations

Compound Intelligence is an interview prototype built on synthetic data. It is an independent
project, not affiliated with or connected to TCM's systems. This page lists what it does not
do, so nobody mistakes it for a production system.

## Data and scope

- **Synthetic data only.** The data, the property model and the specification limits are
  invented. Models and thresholds would have to be rebuilt and validated on real plant data.
- **CSV upload is the only way in.** There are no connectors to an ERP, MES, LIMS or historian,
  and no streaming machine data. The pipeline is written so connectors could feed it.
- **Quarantined records can't be released inside the app.** The correction route is to fix the
  source file and re-import; a review only records the decision.
- **No deliberate correction workflow.** A changed version of a loaded record is always held
  for review; records can't be deleted or replaced on purpose.
- **Slash dates are read as MM/DD/YYYY** (documented and logged when used).
- **No full forward/backward traceability screen.** Batch lookup and material trace exist on
  Data Integration, and alerts list the batches behind a lot or mixer problem.

## Predictions

- **Estimates are not approvals.** The lab result always decides; the app says so on the page.
- **Trained on one synthetic plant.** The quality-risk model mainly learns the planted mixer
  drift; feature importance shows association, not cause.
- **Retraining is manual** (button or script). There is no drift monitoring that retrains
  automatically, by design: a person decides when a model changes.
- **The `temp_shift` input was added after looking at the test period**, which makes the
  reported test score slightly optimistic. It is disclosed in the model card.
- **Typed-in values far outside the training data are refused** rather than extrapolated.

## Alerts and workflow

- **No real sign-in.** Roles and permissions are enforced, but the acting person is picked on
  the page. A production system would use the company's identity provider.
- **Checks run on demand** (button, script or demo rebuild), not on a schedule, and nobody is
  notified by email or chat.
- **Thresholds are illustrative** and kept in `core/alert_rules.py`; they would be agreed with
  each team.

## Platform and deployment

- **SQLite, one site, one shared database.** Every visitor of the hosted demo sees and changes
  the same data. Use **Restore the demo data** to reset it. A multi-user system would move to
  PostgreSQL (the SQLAlchemy layer keeps that change inside `db/`).
- **Temporary storage on Community Cloud.** A reboot or redeploy goes back to the demo
  snapshot; uploads and notes are not kept.
- **Sleeps after 12 hours without visitors** on Community Cloud; the first visit wakes it.
- **Memory:** peak about 0.8 GB, above the host's guaranteed minimum (about 690 MB) but well
  under its maximum (about 2.7 GB). A smaller snapshot (`--scale 10`) is the fallback.
- **First visit to each page is slower** (a few seconds) while results are cached.
- **Schema changes rebuild the demo.** An older database is refused with an instruction;
  data-preserving migrations are not implemented.
- **No Docker image** is included (see [DEPLOYMENT.md](DEPLOYMENT.md)).
- **Reports are Excel and CSV**, not PDF.
- **Browser support** was tested in Chrome at desktop and narrow widths; it is not a mobile app.

## What production would add

Identity and single sign-on, a server database with backups, connectors to plant systems,
scheduled checks with notifications, model monitoring with an approval step for new versions,
data retention rules, and validation of models and thresholds with process and quality
engineers.
