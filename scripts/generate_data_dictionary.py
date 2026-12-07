"""Write docs/DATA_DICTIONARY.md from compound_intelligence/core/schemas.py.

The dictionary is generated, never hand-edited, so it always matches the code.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from compound_intelligence.core import units  # noqa: E402
from compound_intelligence.core.schemas import (  # noqa: E402
    ALLOW,
    DATASETS,
    FLAG,
    IGNORE,
    LABEL,
    REJECT,
)

REQ = {REJECT: "Y", FLAG: "F", ALLOW: "N", LABEL: "N (labeled)", IGNORE: "N"}
TYPE = {"id": "TEXT", "text": "TEXT", "category": "TEXT", "unit": "TEXT", "int": "INT",
        "float": "REAL", "date": "DATE", "datetime": "DATETIME"}


def _rng(lo, hi) -> str:
    return f"{'' if lo is None else f'{lo:g}'}–{'' if hi is None else f'{hi:g}'}"


def describe(spec, f) -> str:
    parts = []
    if f.name == spec.primary_key:
        parts.append("primary key")
    if f.references:
        ds, col = f.references
        parts.append(f"→ {DATASETS[ds].clean_table}.{col}"
                     + ("" if f.reference_required else " (checked, optional)"))
    if f.allowed:
        parts.append(", ".join(a for a in f.allowed))
    if f.kind:
        parts.append(f"stored in {units.display(units.standard_unit(f.kind))}")
    if f.hard_min is not None or f.hard_max is not None:
        parts.append(f"plausible {_rng(f.hard_min, f.hard_max)}")
    if f.soft_min is not None or f.soft_max is not None:
        parts.append(f"typical {_rng(f.soft_min, f.soft_max)}")
    if f.description:
        parts.append(f.description)
    return "; ".join(parts)


def build() -> str:
    out = ["# Data dictionary", "",
           "Generated from `compound_intelligence/core/schemas.py` by "
           "`scripts/generate_data_dictionary.py`. Do not edit by hand.", "",
           "All limits and allowed values are ILLUSTRATIVE for a fictional manufacturer.", "",
           "Req: **Y** = record held in quarantine if blank; **F** = kept blank and flagged "
           "(never estimated); **N** = optional.", ""]
    for n, spec in enumerate(DATASETS.values(), 1):
        out += [f"## {n}. {spec.label} (`{spec.clean_table}`)", "", spec.description, "",
                f"Owner: {spec.owner}. About {spec.approx_rows:,} sample rows. "
                + (f"Loads after: {', '.join(DATASETS[d].label for d in spec.depends_on)}. "
                   if spec.depends_on else "")
                + (f"Unique business keys: "
                   f"{'; '.join(' + '.join(c) for c in spec.unique_together)}."
                   if spec.unique_together else ""), "",
                "| Field | Type | Req | Details |", "| --- | --- | --- | --- |"]
        for f in spec.fields:
            req = "Y" if f.name == spec.primary_key else REQ[f.missing_rule]
            out.append(f"| `{f.name}` | {TYPE[f.dtype]} | {req} | {describe(spec, f)} |")
        out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    path = ROOT / "docs" / "DATA_DICTIONARY.md"
    path.write_text(build(), encoding="utf-8")
    print(f"Wrote {path}")
