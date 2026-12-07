# Setup and deployment

The app needs only Python and the packages in `requirements.txt`. It uses no credentials, API
keys or external services. The synthetic demo data ships with the repository as a snapshot
and is unpacked automatically on first start.

## 1. Run locally

```bash
git clone https://github.com/Jagadeeshwari1/Compound-Intelligence-.git
cd Compound-Intelligence-
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py                   # opens http://localhost:8501
```

- Python 3.12 or 3.13 recommended (3.11+ supported).
- First start: "Preparing the synthetic demo data…" for a few seconds, then the Executive
  overview with about 20,000 batches, 3 trained models and 61 alerts.
- Data is written to `storage/` in the project folder (ignored by git).

Optional, for development:

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium   # only for the browser smoke test
python -m pytest                        # about 5 minutes
ruff check .
```

## 2. Deploy to Streamlit Community Cloud (recommended)

Free, deploys straight from GitHub, gives a public `*.streamlit.app` URL.

1. **Push the code.** The branch you deploy must contain `app.py`, `requirements.txt`,
   `.streamlit/config.toml` and `demo/compound_intelligence_demo.tar.gz` (21 MB, under
   GitHub's 100 MB file limit; no Git LFS needed). Merge the stacked PRs into `main`, or deploy
   the `deploy` branch directly.
2. Sign in at [share.streamlit.io](https://share.streamlit.io) with GitHub and click
   **Create app → Deploy a public app from GitHub**.
3. Fill in:
   - **Repository:** `Jagadeeshwari1/Compound-Intelligence-`
   - **Branch:** `main` (or `deploy`)
   - **Main file path:** `app.py`
   - **App URL:** e.g. `compound-intelligence-demo`
4. Open **Advanced settings** and choose **Python 3.12** (the version verified below; the
   Python version cannot be changed after deployment without redeploying). Leave **Secrets**
   empty: the app needs none.
5. Click **Deploy**. The first build installs the packages (a few minutes). The first page view
   unpacks the demo snapshot (about 10 seconds), then the app is ready.
6. Put the URL in the README's "Live demo" line.
7. **Verify** from your own machine:
   ```bash
   pip install -r requirements-dev.txt && python -m playwright install chromium
   python scripts/smoke_test.py https://<your-app>.streamlit.app --restore
   ```
   All 10 steps should pass. `--restore` puts the demo data back afterwards.

### Behaviour on Community Cloud

| Topic | What to expect | What to do |
|---|---|---|
| Sleeping | Apps with no traffic for 12 hours go to sleep; a visitor wakes them with one click | Open the app 10–15 minutes before an interview and click through the main pages once |
| Storage | The container's disk is temporary. A reboot or redeploy starts from the snapshot again | Nothing: changes made during a demo (alert notes, uploads) are meant to be throwaway |
| Memory | Limits are about 690 MB guaranteed, up to 2.7 GB. Measured peak for this app: about 0.8 GB after every page and workflow | If you ever see "This app has gone over its resource limits", reboot from **Manage app**; for a lighter demo rebuild the snapshot with `--scale 10` |
| Shared state | All visitors share one database | Use **Audit Trail & Admin → Restore the demo data** to reset after visitors |
| Updates | Pushing to the deployed branch redeploys automatically | |

## 3. Configuration

All settings have safe defaults; none are required.

| Environment variable | Default | Purpose |
|---|---|---|
| `CI_STORAGE_DIR` | `<project>/storage` | Where the database, models and preserved files live |
| `CI_DATABASE_URL` | `sqlite:///<storage>/compound_intelligence.db` | SQLAlchemy URL. The demo snapshot installs only for SQLite; another database starts empty |
| `CI_AUTO_DEMO` | on | Set to `0` to start with an empty database instead of the demo snapshot |

On Community Cloud, environment variables can be set in **Advanced settings → Secrets** as
TOML (`CI_AUTO_DEMO = "0"`). Never put real credentials or company data in this public
prototype.

`.streamlit/config.toml` (committed) sets the theme, a 50 MB upload limit, XSRF protection,
no usage statistics and a minimal toolbar. There is no `secrets.toml`, and `.gitignore`
excludes it.

## 4. Demo data

| Task | How |
|---|---|
| Reset the demo after visitors | App: **Audit Trail & Admin → Administration → Restore the demo data** (type RESTORE) |
| Rebuild the demo from scratch | `python scripts/reset_demo.py` (about 3 minutes: generates, loads, trains, runs alert checks) |
| Rebuild the committed snapshot | `python scripts/build_demo_snapshot.py` (options `--seed`, `--scale`); commit the new `demo/*.tar.gz` |
| Check the demo is healthy | `python scripts/check_demo.py` (PASS / FAIL per check) |
| Start empty | `CI_AUTO_DEMO=0 streamlit run app.py`, then upload CSVs or use **Home → Load illustrative sample data** |

The snapshot is checked before it is installed: its manifest must match the app's schema
version, the database checksum must match, and the archive may contain only the database,
`models/`, `raw_files/` and `manifest.json` (no absolute paths or path traversal). Stored file
paths inside it are relative, so it works in any folder on any host.

## 5. Verification performed

The `deploy` branch was checked as a fresh deployment would be:

1. Fresh `git clone` into an empty folder, fresh Python 3.12 virtual environment,
   `pip install -r requirements.txt` only (24 s).
2. `streamlit run app.py` with no `storage/` folder: the snapshot auto-installed, and the
   Executive overview loaded with all data (first view about 10 s including unpacking).
3. `scripts/smoke_test.py --restore` against that server: **10 of 10 steps passed**:
   - disclaimer and overview;
   - overview drill-down to filtered alerts;
   - executive Excel report download (opened and checked);
   - Operations insights and mixers;
   - hardness estimate for a batch and typed-in values (logged);
   - MIX-02 anomalies and model details;
   - alert assignment and note;
   - KPI definitions;
   - CSV upload → validation report;
   - every data page and Audit;
   - restore of the demo data.
4. No Python errors on any page; server log clean; peak server memory about 0.8 GB.

Docker was not used: the build environment could not pull base images, and an untested
Dockerfile is not shipped. Any host that can run `pip install -r requirements.txt` and
`streamlit run app.py --server.port $PORT --server.address 0.0.0.0` will run the app the same
way.

## 6. Troubleshooting

| Symptom | Fix |
|---|---|
| Build fails installing packages on Community Cloud | Check Python is 3.12 in Advanced settings (delete and redeploy to change it) |
| "The demo data could not be prepared automatically" warning | The snapshot is missing or damaged: re-download the repo or run `python scripts/build_demo_snapshot.py` |
| "This database was made by an older version of the app" | Restore the demo data from Audit Trail & Admin, or `python scripts/reset_demo.py` |
| Predictions say "Data has been loaded since these models were trained" | Expected after an upload; restore the demo data, or press **Retrain all models** on Model details |
| A page is slow the first time | Results are cached after the first visit; click through the pages once before presenting |
| "This app has gone over its resource limits" | Reboot from Manage app; see Memory above |
