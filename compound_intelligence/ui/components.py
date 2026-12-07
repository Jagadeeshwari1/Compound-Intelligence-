"""Shared UI helpers: styling, cached services, consistent tables, charts and messages."""
from __future__ import annotations

import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from compound_intelligence.core import config
from compound_intelligence.core.schemas import DATASETS
from compound_intelligence.data import reporting
from compound_intelligence.data.pipeline import Pipeline
from compound_intelligence.db.database import Database

# Status colors (reserved; always paired with a text label)
COLOR_GOOD = "#0aac23"
COLOR_WARNING = "#fbb315"
COLOR_CRITICAL = "#dc3c3d"
COLOR_INFO = "#257de0"
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
SEVERITY_COLORS = {"Error": COLOR_CRITICAL, "Warning": COLOR_WARNING, "Info": COLOR_INFO}

CSS = """
<style>
:root { --ci-navy:#14324f; --ci-ink:#1d2733; --ci-muted:#5b6876; --ci-line:#e3e8ee; }
.block-container { padding-top: 3.2rem; max-width: 1350px; }
h1, h2, h3 { color: var(--ci-ink); letter-spacing: -0.01em; }
.ci-header { border-bottom: 1px solid var(--ci-line); padding-bottom: .6rem; margin-bottom: 1rem; }
.ci-header h1 { font-size: 1.75rem; margin: 0 0 .2rem 0; padding: 0; }
.ci-header p { color: var(--ci-muted); margin: 0; font-size: 1rem; }
.ci-notice { background:#f4f7fb; border:1px solid #d9e3ef; border-left:4px solid #257de0;
  padding:.55rem .8rem; border-radius:6px; color:#33475b; font-size:.86rem; margin:.2rem 0 1rem 0; }
.ci-card { border:1px solid var(--ci-line); border-radius:10px; padding:.85rem 1rem;
  background:#ffffff; height:100%; }
.ci-card .lbl { color:var(--ci-muted); font-size:.8rem; text-transform:uppercase;
  letter-spacing:.04em; }
.ci-card .val { color:var(--ci-ink); font-size:1.6rem; font-weight:650; line-height:1.25; }
.ci-card .sub { color:var(--ci-muted); font-size:.82rem; }
.ci-badge { display:inline-block; padding:.08rem .55rem; border-radius:999px; font-size:.78rem;
  font-weight:600; border:1px solid; }
.ci-badge.good { color:#05651a; background:#e8f7ea; border-color:#b4e2bb; }
.ci-badge.warn { color:#7a5200; background:#fff6de; border-color:#f3d48a; }
.ci-badge.bad { color:#9b1c1d; background:#fdecec; border-color:#f2b8b8; }
.ci-badge.neutral { color:#3c4a59; background:#eef2f6; border-color:#d3dbe4; }
section[data-testid="stSidebar"] { background:#f6f8fb; }
section[data-testid="stSidebar"] .ci-brand { font-weight:700; font-size:1.15rem; color:var(--ci-navy); }
section[data-testid="stSidebar"] .ci-brand-sub { color:var(--ci-muted); font-size:.8rem; margin-bottom:.6rem; }
div[data-testid="stMetricValue"] { font-size: 1.55rem; }
/* responsive: rows of cards or tiles wrap to two per row on tablets, one on phones */
@media (max-width: 1100px) {
  div[data-testid="stHorizontalBlock"]:has(.ci-card),
  div[data-testid="stHorizontalBlock"]:has(.ci-tile) { flex-wrap: wrap; gap: .75rem; }
  div[data-testid="stHorizontalBlock"]:has(.ci-card) > div[data-testid="stColumn"],
  div[data-testid="stHorizontalBlock"]:has(.ci-tile) > div[data-testid="stColumn"] {
    flex: 1 1 calc(50% - .75rem) !important; min-width: calc(50% - .75rem) !important; }
}
@media (max-width: 640px) {
  div[data-testid="stHorizontalBlock"]:has(.ci-card) > div[data-testid="stColumn"],
  div[data-testid="stHorizontalBlock"]:has(.ci-tile) > div[data-testid="stColumn"] {
    flex: 1 1 100% !important; min-width: 100% !important; }
  .ci-header h1 { font-size: 1.5rem; }
}
.ci-tile, .ci-card { overflow-wrap: normal; word-break: normal; hyphens: manual; }
table.ci-facts { width:100%; border-collapse:collapse; font-size:.9rem; margin:.1rem 0 .8rem 0; }
table.ci-facts td { border-bottom:1px solid var(--ci-line); padding:.32rem .4rem;
  vertical-align:top; }
table.ci-facts td:first-child { color:var(--ci-muted); width:42%; }
</style>
"""


@st.cache_resource(show_spinner=False)
def get_db() -> Database:
    return Database()


DB_PROBLEM_TITLE = {
    "old_version": "This database was made by an older version of the app",
    "unreadable": "The database file cannot be opened",
    "unwritable": "The database cannot be written",
}


def database_problem(exc: Exception) -> None:
    """A plain explanation of a database problem, instead of a technical error."""
    kind = getattr(exc, "kind", "other")
    st.error(f"**{DB_PROBLEM_TITLE.get(kind, 'The database is not available')}.** "
             f"{str(exc).rstrip('.')}.")
    st.caption("Nothing has been changed. Ask whoever runs this demo to rebuild the database; "
               "it takes about three minutes.")


def get_pipeline() -> Pipeline:
    return Pipeline(get_db())


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def page_header(title: str, description: str) -> None:
    st.markdown(f'<div class="ci-header"><h1>{title}</h1><p>{description}</p></div>',
                unsafe_allow_html=True)


def illustrative_notice() -> None:
    st.markdown(f'<div class="ci-notice"><b>ⓘ {config.DISCLAIMER_TITLE}.</b> '
                f'{config.DISCLAIMER}</div>',
                unsafe_allow_html=True)


class Safe(str):
    """HTML built by the app itself (badges, layout). Everything else is escaped."""


def esc(value) -> str:
    """Escape a value for HTML unless it is a trusted fragment (Safe). Data from files
    (identifiers, names, file names, notes) always goes through here before it is shown in
    a card, badge or sentence rendered as HTML."""
    if isinstance(value, Safe):
        return value
    return html.escape("" if value is None else str(value))


def card(label: str, value, sub="") -> str:
    return (f'<div class="ci-card"><div class="lbl">{esc(label)}</div>'
            f'<div class="val">{esc(value)}</div><div class="sub">{esc(sub)}</div></div>')


def card_row(cards: list[tuple[str, object, str]]) -> None:
    cols = st.columns(len(cards))
    for col, (label, value, sub) in zip(cols, cards, strict=True):
        col.markdown(card(label, value, sub), unsafe_allow_html=True)


def status_badge(status: str | None) -> str:
    s = (status or "").lower()
    if s.startswith("completed with") or "held for review" in s or "waiting" in s:
        cls = "warn"
    elif s.startswith("completed") or s in ("loaded", "ok"):
        cls = "good"
    elif s in ("failed", "rejected") or s.startswith("duplicate"):
        cls = "bad"
    else:
        cls = "neutral"
    return Safe(f'<span class="ci-badge {cls}">{esc(status or "Not loaded")}</span>')


def show_table(df: pd.DataFrame, height: int | str = "auto", **kw) -> None:
    if df is None or df.empty:
        st.info("Nothing to show yet.")
        return
    st.dataframe(df, hide_index=True, width="stretch", height=height, **kw)


def dataset_label(key: str) -> str:
    return DATASETS[key].label if key in DATASETS else key


def friendly_columns(df: pd.DataFrame, dataset: str | None = None) -> pd.DataFrame:
    """Rename technical column names to readable labels for display."""
    labels = {"import_id": "Import #", "source_row_number": "Row in file",
              "dq_status": "Data quality", "needs_review": "Needs review",
              "dq_notes": "Review notes", "loaded_at": "Loaded at"}
    if dataset and dataset in DATASETS:
        labels.update({f.name: f.label for f in DATASETS[dataset].fields})
    return df.rename(columns={c: labels.get(c, c.replace("_", " ").capitalize())
                              for c in df.columns})


def style_figure(fig: go.Figure, height: int = 340) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=10, r=10, t=86, b=10), plot_bgcolor="#ffffff",
        paper_bgcolor="rgba(0,0,0,0)", font=dict(color="#1d2733", size=13),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0, title=None),
        title=dict(y=0.98, yanchor="top", x=0.0, xanchor="left", font=dict(size=15)),
        hoverlabel=dict(bgcolor="#ffffff", font_size=13),
        bargap=0.35,
    )
    fig.update_xaxes(showgrid=False, linecolor="#c9d2dc", ticks="")
    fig.update_yaxes(gridcolor="#eef1f4", zeroline=False, linecolor="#c9d2dc")
    fig.update_traces(marker_line_color="#ffffff", marker_line_width=2, selector=dict(type="bar"))
    if len(fig.data) <= 1:  # single series: the title names it, no legend needed
        fig.update_layout(showlegend=False, margin=dict(t=48))
    return fig


def import_options(db: Database, dataset: str | None = None) -> dict[str, int]:
    hist = db.import_history_df()
    if dataset:
        hist = hist[hist["dataset"] == dataset]
    out = {}
    for _, r in hist.iterrows():
        when = pd.to_datetime(r["uploaded_at"]).strftime("%Y-%m-%d %H:%M")
        out[f"#{r['import_id']} · {dataset_label(r['dataset'])} · {r['original_filename']} · "
            f"{when} · {r['status']}"] = int(r["import_id"])
    return out


def select_import(db: Database, key: str, label: str = "Choose an import") -> int | None:
    opts = import_options(db)
    if not opts:
        st.info("No files have been imported yet. Go to **Data Upload** to add a file, or load "
                "the illustrative sample data from the **Home** page.")
        return None
    labels = list(opts)
    default = 0
    wanted = st.session_state.get("last_import_id")
    if wanted is not None:
        for i, lbl in enumerate(labels):
            if opts[lbl] == wanted:
                default = i
    choice = st.selectbox(label, labels, index=default, key=key)
    return opts[choice]


def dash(df: pd.DataFrame, columns: dict[str, str]) -> pd.DataFrame:
    """Show blank values as a dash instead of 'None' (columns: name -> format string)."""
    df = df.copy()
    for col, fmt in columns.items():
        if col in df:
            df[col] = df[col].map(lambda v, f=fmt: f.format(v) if pd.notna(v) else "—")
    return df


def table(df: pd.DataFrame, config: dict, filename: str, key: str,
          height: int | str = "auto", dashed: dict[str, str] | None = None) -> None:
    if df.empty:
        st.info("No rows for this selection.")
        return
    shown = dash(df, dashed) if dashed else df
    if isinstance(height, int) and len(df) < 8:
        height = "auto"     # short tables fit their rows instead of showing empty ones
    if dashed:  # a dashed column is text now: keep its label, drop the number format
        numeric = {k for k in dashed if pd.api.types.is_numeric_dtype(df[k]) or
                   pd.api.types.is_datetime64_any_dtype(df[k])}
        config = {k: st.column_config.TextColumn(
            v.get("label") if isinstance(v, dict) else v,
            alignment="right" if k in numeric else "left")
            if k in dashed else v for k, v in config.items()}
    st.dataframe(shown, hide_index=True, width="stretch", height=height, column_config=config)
    st.download_button("Download table (CSV)", reporting.dataframe_csv(df), filename,
                       "text/csv", key=key)


def num_col(label, fmt="%.1f", **kw):
    return st.column_config.NumberColumn(label, format=fmt, **kw)


# ------------------------------------------------------------------ KPI cards and status

STATUS_BADGE = {"On track": "good", "Watch": "warn", "Act now": "bad", "No data": "neutral"}
STATUS_ICON = {"On track": "●", "Watch": "▲", "Act now": "■", "No data": "○"}


def badge(status: str) -> Safe:
    """Status badge used on every page: colour plus icon plus words, never colour alone."""
    return Safe(f'<span class="ci-badge {STATUS_BADGE.get(status, "neutral")}">'
                f'{STATUS_ICON.get(status, "")} {esc(status)}</span>')


def kpi_card_html(k, snapshot: bool = False) -> str:
    """A KPI card (services.operations.KpiResult). Definitions come from the KPI registry."""
    if k.value is None:
        sub = k.note or "No data"
    elif snapshot:
        sub = "status now (latest data)"
    else:
        sub = k.change_text
    note = f'<div class="sub" style="margin-top:.25rem">{esc(k.note)}</div>' \
        if k.note and k.value is not None else ""
    return (f'<div class="ci-card"><div class="lbl">{esc(k.label)}</div>'
            f'<div class="val">{esc(k.value_text)}</div>'
            f'<div style="margin:.2rem 0">{badge(k.status)}</div>'
            f'<div class="sub">{esc(sub)}</div>{note}</div>')


def kpi_cards(results, per_row: int = 4, snapshot_keys: set[str] | None = None) -> None:
    snapshot_keys = snapshot_keys or set()
    for i in range(0, len(results), per_row):
        row = results[i:i + per_row]
        cols = st.columns(per_row)
        for col, k in zip(cols, row, strict=False):
            col.markdown(kpi_card_html(k, k.key in snapshot_keys), unsafe_allow_html=True,
                         help=f"**{k.label}.** {k.definition}\n\n"
                              f"*How it is calculated:* {k.formula}")
        st.write("")


# ------------------------------------------------------------------------- navigation

def go_to(page: str, **state) -> None:
    """Open another page (for buttons' on_click), optionally presetting its filters."""
    st.session_state["page"] = page
    for key, value in state.items():
        st.session_state[key] = value
