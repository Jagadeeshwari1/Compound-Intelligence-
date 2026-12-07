"""Downloadable executive report: one Excel workbook built from the same figures the page
shows, so the report and the screen always agree.

Sheets: About (period, filters, data date, notice), Summary (every KPI with status,
previous value and definition), Needs attention, one sheet per area with its records, and
KPI definitions. Text cells are protected against spreadsheet formula injection.
"""
from __future__ import annotations

import io
import re

import pandas as pd

from compound_intelligence.core import config
from compound_intelligence.core.kpi_definitions import KPI_AREAS, KPIS, SNAPSHOT
from compound_intelligence.data.reporting import sanitize
from compound_intelligence.overview.executive import Overview, target_text


def summary_table(ov: Overview) -> pd.DataFrame:
    rows = []
    for a in ov.areas:
        for r in a.kpis:
            rows.append({"Area": a.name, "Area status": a.status, "KPI": r.label,
                         "Value": r.value_text, "Status": r.status,
                         "Compared with previous period": "status now" if r.key in SNAPSHOT
                         else r.change_text,
                         "Target": target_text(r.key), "Note": r.note,
                         "Definition": r.definition})
    return pd.DataFrame(rows)


def definitions_table() -> pd.DataFrame:
    rows = []
    for area, keys in KPI_AREAS.items():
        for k in keys:
            d = KPIS[k]
            rows.append({"Area": area, "KPI": d.label, "Unit": d.unit,
                         "What it means": d.definition, "How it is calculated": d.formula,
                         "Status rule": target_text(k),
                         "Scope": "Now (latest data)" if k in SNAPSHOT else
                         "Selected period"})
    return pd.DataFrame(rows)


def filters_text(ov: Overview) -> str:
    f = ov.filters
    comp = ", ".join(f.compounds) if f.compounds else "all compounds"
    return f"{f.start:%d %b %Y} to {f.end:%d %b %Y}, {comp}"


def _sheet_name(title: str, used: set[str]) -> str:
    name = re.sub(r"[\[\]:*?/\\]", "", title)[:31]
    base, i = name, 2
    while name in used:
        name = f"{base[:28]} {i}"
        i += 1
    used.add(name)
    return name


def executive_workbook(ov: Overview, records: dict[str, list[tuple[str, pd.DataFrame]]]
                       ) -> bytes:
    """Excel workbook of the overview. ``records`` maps area name -> (title, table) pairs."""
    about = pd.DataFrame({"Item": ["Report", "Period and filters", "Data up to",
                                   "Generated", "Overall", "Notice"],
                          "Value": [f"{config.APP_NAME} executive overview", filters_text(ov),
                                    f"{ov.as_of:%d %b %Y %H:%M}" if ov.as_of is not None
                                    else "—", f"{ov.generated_at:%d %b %Y %H:%M}",
                                    ov.headline,
                                    f"{config.DISCLAIMER_TITLE}. {config.DISCLAIMER}"]})
    attention = pd.DataFrame(ov.attention, columns=["Status", "Area", "What"])
    buf = io.BytesIO()
    used: set[str] = set()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for title, df in (("About", about), ("Summary", summary_table(ov)),
                          ("Needs attention", attention)):
            sanitize(df).to_excel(xw, sheet_name=_sheet_name(title, used), index=False)
        for area, tables in records.items():
            for title, df in tables:
                if df is None or df.empty:
                    continue
                sanitize(df).to_excel(xw, sheet_name=_sheet_name(f"{area} - {title}", used),
                                      index=False)
        sanitize(definitions_table()).to_excel(
            xw, sheet_name=_sheet_name("KPI definitions", used), index=False)
        for ws in xw.book.worksheets:
            ws.freeze_panes = "A2"
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in list(col)[:200])
                ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 70)
    return buf.getvalue()
