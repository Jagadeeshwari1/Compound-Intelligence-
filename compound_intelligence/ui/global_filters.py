"""Global date and compound filters, shared by the Executive Overview, Operations and the
executive report.

The sidebar widgets are only shown on pages that use them. Their values are mirrored in
session state, so the selection survives a visit to another page.
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st
from sqlalchemy import func, select

from compound_intelligence.db.database import Database
from compound_intelligence.services.filters import Filters

PRESETS = {"Last 7 days": 7, "Last 30 days": 30, "Last 90 days": 90, "All data": None,
           "Custom range": "custom"}
DEFAULT = "Last 30 days"
_WIDGETS = {"g_period": "gf_period", "g_range": "gf_range", "g_compounds": "gf_compounds"}


def bounds(db: Database) -> tuple[date | None, date | None, list[str]]:
    """First and last production day, and the compounds that have batches."""
    b = db.clean["production_batches"]
    with db.connect() as conn:
        lo, hi = conn.execute(select(func.min(b.c.start_time), func.max(b.c.start_time))).one()
        comps = conn.execute(select(b.c.compound_code).distinct()
                             .order_by(b.c.compound_code)).scalars().all()
    first = pd.Timestamp(lo).date() if lo else None
    last = pd.Timestamp(hi).date() if hi else None
    return first, last, [c for c in comps if c]


def _mirror(widget_key: str) -> None:
    st.session_state[_WIDGETS[widget_key]] = st.session_state.get(widget_key)


def current(first: date | None, last: date | None) -> Filters:
    """The global filters as a Filters object (works on any page, widgets shown or not)."""
    preset = st.session_state.get("gf_period", DEFAULT)
    comps = tuple(st.session_state.get("gf_compounds") or ())
    if first is None or last is None:
        return Filters(compounds=comps)
    days = PRESETS.get(preset, 30)
    if days == "custom":
        picked = st.session_state.get("gf_range")
        if isinstance(picked, (tuple, list)) and len(picked) == 2:
            start, end = picked
        elif isinstance(picked, (tuple, list)) and picked:
            start, end = picked[0], last
        else:
            start, end = max(first, last - timedelta(days=29)), last
    elif days is None:
        start, end = first, last
    else:
        start, end = max(first, last - timedelta(days=days - 1)), last
    return Filters(start=start, end=end, compounds=comps)


def describe(f: Filters) -> str:
    comp = (", ".join(f.compounds) if len(f.compounds) <= 3 else
            f"{len(f.compounds)} compounds") if f.compounds else "all compounds"
    if f.start is None:
        return comp
    return f"{f.start:%d %b %Y} – {f.end:%d %b %Y} · {comp}"


def sidebar(db: Database) -> Filters:
    """Draw the global filters in the sidebar and return them."""
    first, last, comps = bounds(db)
    for w, m in _WIDGETS.items():          # restore the selection after visiting other pages
        if w not in st.session_state and m in st.session_state:
            st.session_state[w] = st.session_state[m]
    st.markdown("**Filters for this page**")
    if first is None:
        st.caption("No production data yet.")
        return Filters()
    if "g_period" not in st.session_state:
        st.session_state["g_period"] = DEFAULT
    preset = st.selectbox("Period", list(PRESETS), key="g_period", on_change=_mirror, args=("g_period",),
                          help="Dates are the day a batch started (and the day an order is "
                               "due). 'Today' is the latest day with production data.")
    if PRESETS[preset] == "custom":
        if "g_range" not in st.session_state:
            st.session_state["g_range"] = (max(first, last - timedelta(days=29)), last)
        st.date_input("Dates", min_value=first, max_value=last, key="g_range",
                      format="DD/MM/YYYY",
                      on_change=_mirror, args=("g_range",))
    st.multiselect("Compounds", comps, key="g_compounds", placeholder="All compounds",
                   on_change=_mirror, args=("g_compounds",))
    for w in _WIDGETS:                     # keep the mirror in step on the first run too
        if w in st.session_state:
            st.session_state[_WIDGETS[w]] = st.session_state[w]
    f = current(first, last)
    st.caption(f"Showing {describe(f)}. Data runs to {last:%d %b %Y}.")
    return f
