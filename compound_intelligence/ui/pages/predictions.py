"""Predictions: estimated hardness, batch quality risk and unusual mixer behaviour.

Every number comes from models trained on the database (compound_intelligence.ml). The page
always shows estimates next to the actual lab result when one exists, says how reliable the
estimate is, and never presents an estimate as a guarantee or an approval.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from compound_intelligence.db import model_registry, repositories
from compound_intelligence.ml import anomaly, explain, registry, supervised
from compound_intelligence.ml.evaluation import risk_band
from compound_intelligence.ml.features import (
    CATEGORICAL,
    EXCLUDED_INPUTS,
    FEATURE_LABELS,
    INPUT_LIMITS,
    NUMERIC,
    PROPERTY_UNIT,
    RECIPE,
    load_model_data,
)
from compound_intelligence.ml.training import train_all

from .. import charts
from .. import components as ui
from ..components import num_col, table

UNIT = PROPERTY_UNIT
DISCLAIMER = (
    "Estimates come from patterns in past batches. They are not guaranteed outcomes, not an "
    "engineering approval and not a reason to skip a lab test: the lab result always decides."
    " Nothing on this page changes a batch, a machine setting or a schedule."
)
NEW_COMPOUND = "Unlisted / new compound"
NEW_MIXER = "Unlisted / new mixer"
SHIFTS = ["A", "B", "C", "Not recorded"]
BAND_BADGE = {"High": "bad", "Medium": "warn", "Low": "good", "Unknown": "neutral"}
CHECK_FN = {"ok": st.success, "watch": st.warning, "act": st.warning}


# ------------------------------------------------------------------------------ loading

def _models_key(db) -> tuple:
    reg = model_registry.list_models(db)
    return tuple(reg[["model_id", "status"]].itertuples(index=False, name=None))


@st.cache_resource(show_spinner="Loading the models…")
def _models(url: str, key: tuple) -> dict:  # noqa: ARG001 (cache key)
    db = ui.get_db()
    return {t: registry.load(db, t) for t in registry.TARGETS}


@st.cache_data(show_spinner="Scoring batches…")
def _scored(url: str, version: tuple, key: tuple):  # noqa: ARG001 (cache key)
    data = load_model_data(ui.get_db())
    models = _models(url, key)
    f = data.frame
    h = models["hardness"][1]
    if h is not None:
        p = supervised.predict_property(h, f, with_checks=False)
        f = f.join(p.rename(columns={"predicted": "h_pred", "low": "h_low", "high": "h_high"}))
    r = models["quality_risk"][1]
    if r is not None:
        f["risk"] = supervised.predict_risk(r, f, with_checks=False)["probability"]
    a = models["process_anomaly"][1]
    if a is not None:
        f = f.join(anomaly.score(a, f))
    data.frame = f
    return data


def _train(label: str, key: str, primary: bool = True) -> None:
    if st.button(label, key=key, type="primary" if primary else "secondary"):
        with st.spinner("Training the models. This takes about half a minute on the full "
                        "demo data…"):
            train_all(ui.get_db(), log=lambda _m: None)
        _models.clear()
        _scored.clear()
        st.rerun()


def _badge(text: str, cls: str) -> ui.Safe:
    return ui.Safe(f'<span class="ci-badge {cls}">{ui.esc(text)}</span>')


def _fmt(v, nd=1, unit=""):
    return "—" if v is None or pd.isna(v) else f"{v:.{nd}f}{(' ' + unit) if unit else ''}"


def _caution(pred_row: pd.Series) -> None:
    lines = []
    if pred_row["unseen"]:
        lines.append("**Not seen in the past data** (treated as unknown): "
                     + ", ".join(pred_row["unseen"]))
    if pred_row["outside"]:
        lines.append("**Outside the training range** (less reliable): "
                     + "; ".join(pred_row["outside"]))
    if pred_row["missing"]:
        lines.append("**Missing** (filled with a typical value): "
                     + ", ".join(pred_row["missing"]))
    if lines:
        st.warning("Use this estimate with extra caution.\n\n" + "\n\n".join(lines))


# ------------------------------------------------------------------------- batch picker

def batch_picker(f: pd.DataFrame, key: str) -> pd.Series | None:
    c1, c2, c3 = st.columns([1, 1, 2.2])
    mixers = ["All mixers"] + sorted(f["machine_id"].dropna().astype(str).unique())
    mixer = c1.selectbox("Mixer", mixers, key=f"{key}_mixer")
    sel = f if mixer == "All mixers" else f[f["machine_id"] == mixer]
    comps = ["All compounds"] + sorted(sel["compound_code"].dropna().astype(str).unique())
    comp = c2.selectbox("Compound", comps, key=f"{key}_comp")
    if comp != "All compounds":
        sel = sel[sel["compound_code"] == comp]
    sel = sel.sort_values("start_time", ascending=False).head(2000)
    if sel.empty:
        st.info("No batches match. Choose another mixer or compound.")
        return None
    labels = {r.batch_id: f"{r.batch_id} · {r.compound_code} · {r.machine_id} · "
                          f"{r.start_time:%d %b %Y %H:%M}" for r in sel.itertuples()}
    bid = c3.selectbox("Batch (newest first; type to search)", list(labels),
                       format_func=labels.get, key=f"{key}_batch")
    return f[f["batch_id"] == bid].iloc[0]


def _role(row: pd.Series, cutoff, known_col: str, target: str) -> str:
    if row["start_time"] >= cutoff:
        return ("This batch is from the recent weeks the model was tested on: it never saw "
                "it, so this is a "
                "fair check of the estimate.")
    if pd.notna(row[target]) and pd.notna(row[known_col]) and row[known_col] < cutoff:
        return ("This batch was used to train the model, so the comparison with its actual "
                "result looks better than a new batch would.")
    return "This batch was not used to train the model."


# ----------------------------------------------------------------------------- hardness

def tab_hardness(data, models) -> None:
    row_meta, bundle = models["hardness"]
    if bundle is None:
        st.info("No hardness model is available. Train the models on the Model details tab.")
        return
    s = bundle["summary"]
    st.markdown(f"Estimates the **first hardness result** ({UNIT}) from the recipe, the mixer, "
                f"the shift and the recorded process conditions. About "
                f"{bundle['level']:.0%} of results are expected inside the range shown, if "
                f"the process behaves as it did in the past data (in the most recent weeks "
                f"{s['interval']['test_coverage']:.0%} were).")
    mode = st.radio("How do you want to estimate?", ["Look up a batch", "Try your own values"],
                    horizontal=True, key="pred_mode", label_visibility="collapsed")
    if mode == "Look up a batch":
        _hardness_batch(data, bundle)
    else:
        _hardness_manual(data, bundle, row_meta)


def _result_cards(p: pd.Series, actual, lower, upper) -> None:
    spec = ("—" if pd.isna(lower) and pd.isna(upper) else
            f"{_fmt(lower, 0)} to {_fmt(upper, 0)}" if pd.notna(lower) and pd.notna(upper)
            else f"at least {lower:g}" if pd.notna(lower) else f"at most {upper:g}")
    ui.card_row([
        ("Estimated hardness", _fmt(p["predicted"], 1, UNIT), "model estimate"),
        ("Expected range", f"{p['low']:.1f} – {p['high']:.1f}", f"{UNIT}, see note above"),
        ("Actual first result", _fmt(actual, 1, UNIT),
         "from the lab" if pd.notna(actual) else "not tested yet"),
        ("Spec in force", spec, UNIT),
    ])


def _hardness_batch(data, bundle) -> None:
    f = data.frame
    row = batch_picker(f, "hb")
    if row is None:
        return
    p = supervised.predict_property(bundle, f[f["batch_id"] == row["batch_id"]]).iloc[0]
    lower, upper = explain.spec_for_batch(data, row, "Hardness")
    actual = row["hardness"]
    if p["no_estimate"]:
        st.warning("No estimate for this batch: its recorded values are so unusual that the "
                   "model's answer would be off the hardness scale. Check the batch record.")
        return
    _result_cards(p, actual, lower, upper)
    st.plotly_chart(charts.prediction_range(
        p["predicted"], p["low"], p["high"], actual, lower, upper, UNIT,
        f"{row['batch_id']}: estimate, range and actual result"), width="stretch")
    level, text = explain.spec_check(p["predicted"], p["low"], p["high"], lower, upper)
    CHECK_FN[level](text)
    note = explain.actual_vs_range(actual, p["low"], p["high"], UNIT)
    if note:
        st.markdown(note)
    _caution(p)
    cutoff = pd.Timestamp(bundle["summary"]["split"]["cutoff"])
    st.caption(_role(row, cutoff, "hardness_known_at", "hardness"))
    with st.expander("Inputs used for this estimate"):
        _inputs_table(row, bundle["ranges"])
    st.divider()
    _residuals(f, bundle, st.session_state.get("hb_mixer", "All mixers"))


def _inputs_table(row: pd.Series, ranges: dict) -> None:
    rows = []
    for c in CATEGORICAL + NUMERIC:
        v = row.get(c)
        r = ranges["numeric"].get(c) if c in NUMERIC else None
        rows.append({"Input": FEATURE_LABELS[c],
                     "Value": "—" if v is None or (not isinstance(v, str) and pd.isna(v))
                     else (f"{v:.4g}" if isinstance(v, float) else str(v)),
                     "Typical in past data": f"{r['p01']:.4g} – {r['p99']:.4g}" if r else ""})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def _residuals(f: pd.DataFrame, bundle, mixer: str) -> None:
    half = bundle["half_width"]
    t = f[f["hardness"].notna() & f["h_pred"].notna()]
    if mixer != "All mixers":
        t = t[t["machine_id"] == mixer]
    if t.empty:
        return
    t = t[t["start_time"] >= t["start_time"].max() - pd.Timedelta(days=120)]
    t = t.assign(residual=t["hardness"] - t["h_pred"])
    t = t.assign(outside=t["residual"].abs() > half)
    st.markdown("**How well estimates matched recent lab results**")
    if mixer == "All mixers":
        daily = (t.assign(day=t["start_time"].dt.floor("D"))
                 .groupby(["machine_id", "day"], observed=True)
                 .agg(residual=("residual", "mean"), batches=("residual", "size"))
                 .reset_index())
        last = t[t["start_time"] >= t["start_time"].max() - pd.Timedelta(days=30)]
        gap = last.groupby("machine_id", observed=True)["residual"].mean()
        worst = gap.abs().idxmax() if len(gap) else None
        if worst is not None and abs(gap[worst]) > half / 2:
            title = (f"{worst}'s results have moved {abs(gap[worst]):.1f} {UNIT} "
                     f"{'above' if gap[worst] > 0 else 'below'} the estimates over the last "
                     "30 days")
        else:
            title = "Every mixer's recent results are close to the estimates on average"
        st.plotly_chart(charts.residual_by_mixer(daily, half, UNIT, title), width="stretch")
        note = "Each line is a mixer's daily average"
    else:
        share = 1 - t["outside"].mean()
        title = (f"{mixer}: {share:.0%} of the last 120 days' results were inside the "
                 "expected range")
        st.plotly_chart(charts.residual_trend(t, half, UNIT, title), width="stretch")
        note = "Each point is a tested batch"
    st.caption(f"{note} of actual result minus estimate. The grey band is ±{half:.1f} {UNIT}, "
               "the typical error the model expects. A line or points drifting away from zero "
               "mean the process has moved away from what the model learned. Choose a mixer "
               "above to see its batches.")
    show = t.sort_values("start_time", ascending=False)[
        ["batch_id", "start_time", "machine_id", "compound_code", "h_pred", "hardness",
         "residual"]]
    table(show, {"batch_id": "Batch", "start_time": st.column_config.DatetimeColumn(
        "Started", format="DD MMM YYYY HH:mm"), "machine_id": "Mixer",
        "compound_code": "Compound", "h_pred": num_col(f"Estimate ({UNIT})"),
        "hardness": num_col(f"Actual ({UNIT})"),
        "residual": num_col(f"Actual − estimate ({UNIT})", "%+.1f")},
        "hardness_estimates_vs_actual.csv", "dl_resid", height=300)


def _hardness_manual(data, bundle, row_meta) -> None:
    forms = data.formulations
    ranges = bundle["ranges"]
    med = {c: (r or {}).get("median") for c, r in ranges["numeric"].items()}
    st.caption("Start from an existing recipe and change any value to see how the estimate "
               "moves. Leave a box empty if a value is unknown. This explores the model; it is "
               "not a recipe recommendation.")
    c1, c2 = st.columns(2)
    compounds = sorted(forms["compound_code"].dropna().astype(str).unique())
    comp = c1.selectbox("Compound", compounds + [NEW_COMPOUND], key="pi_comp")
    defaults = dict(med)
    polymer = None
    if comp == NEW_COMPOUND:
        code = c2.text_input("New compound code", "CMP-NEW", key="pi_code")
        fid = "new"
        polymer = st.selectbox("Polymer type", ranges["categorical"].get("polymer_type", []),
                               key="pi_poly")
    else:
        code = comp
        fv = forms[forms["compound_code"] == comp].sort_values("version", ascending=False)
        opts = {r.formulation_id: f"{r.formulation_id} (v{int(r.version)}, "
                                  f"{r.formulation_status})" for r in fv.itertuples()}
        approved = [r.formulation_id for r in fv.itertuples()
                    if r.formulation_status == "Approved"]
        fid = c2.selectbox("Recipe version", list(opts), format_func=opts.get,
                           index=list(opts).index(approved[0]) if approved else 0,
                           key=f"pi_form_{comp}")
        frow = fv[fv["formulation_id"] == fid].iloc[0]
        polymer = frow["polymer_type"]
        for c in RECIPE:
            defaults[c] = None if pd.isna(frow[c]) else float(frow[c])
    with st.form("pi_form"):
        m1, m2 = st.columns(2)
        mixers = ranges["categorical"].get("machine_id", [])
        mixer = m1.selectbox("Mixer", mixers + [NEW_MIXER], key="pi_mixer")
        shift = m2.selectbox("Shift", SHIFTS, key="pi_shift")
        st.markdown("**Process conditions** (prefilled with typical values)")
        values = {}
        cols = st.columns(4)
        process = [c for c in NUMERIC if c not in RECIPE]
        for i, c in enumerate(process):
            lo, hi = INPUT_LIMITS[c]
            values[c] = cols[i % 4].number_input(
                FEATURE_LABELS[c], value=_clip(defaults.get(c), lo, hi), key=f"pi_{fid}_{c}",
                min_value=lo, max_value=hi,
                format="%.3f" if c == "energy_per_kg" else "%.1f")
        st.markdown(f"**Recipe** (phr, from {fid if fid != 'new' else 'typical values'})")
        cols = st.columns(4)
        for i, c in enumerate(RECIPE):
            lo, hi = INPUT_LIMITS[c]
            values[c] = cols[i % 4].number_input(
                FEATURE_LABELS[c], value=_clip(defaults.get(c), lo, hi), key=f"pi_{fid}_{c}",
                min_value=lo, max_value=hi)
        submitted = st.form_submit_button("Estimate hardness", type="primary")
    if not submitted:
        return
    inputs = {"compound_code": code, "polymer_type": polymer,
              "machine_id": "Unlisted" if mixer == NEW_MIXER else mixer, "shift": shift,
              **values}
    p = supervised.predict_property(bundle, pd.DataFrame([inputs]), refuse_far=True).iloc[0]
    if p["no_estimate"]:
        far = ", ".join(p["too_far"]) or "the combination of values"
        st.warning(f"**No estimate for these values.** {far} is far outside anything the "
                   "model learned from, so any number would be a guess. Try values closer "
                   "to the typical ones.")
        return
    probe = pd.Series({"batch_id": None, "compound_code": code,
                       "start_time": data.frame["start_time"].max()})
    lower, upper = explain.spec_for_batch(data, probe, "Hardness")
    _result_cards(p, None, lower, upper)
    st.plotly_chart(charts.prediction_range(
        p["predicted"], p["low"], p["high"], None, lower, upper, UNIT,
        "Your values: estimate and range"), width="stretch")
    level, text = explain.spec_check(p["predicted"], p["low"], p["high"], lower, upper)
    CHECK_FN[level](text)
    _caution(p)
    pid = model_registry.record_prediction(
        ui.get_db(), row_meta["model_id"], inputs, p["predicted"], p["low"], p["high"],
        bool(p["caution"]))
    st.caption(f"Recorded in the prediction log as #{pid} (model {row_meta['model_id']}).")


def _round(v):
    return None if v is None or pd.isna(v) else round(float(v), 3)


def _clip(v, lo: float, hi: float):
    v = _round(v)
    return None if v is None else min(max(v, lo), hi)


# ------------------------------------------------------------------------- quality risk

def tab_risk(data, models) -> None:
    row_meta, bundle = models["quality_risk"]
    if row_meta is None:
        st.info("The quality-risk model has not been trained yet. Train the models on the "
                "Model details tab.")
        return
    s = row_meta["metrics"]
    if bundle is None:
        st.warning("**No quality-risk model is offered.** " + s.get("reason", ""))
        st.markdown("A risk model is only switched on when the data holds enough failed "
                    "batches to learn from and to test on, and when it beats a simple "
                    "baseline. Retraining checks this again automatically.")
        _checks_table(s)
        if s.get("candidates"):
            with st.expander("For information only: how the models did on the most recent "
                             "period anyway"):
                st.caption("These results were not used to decide, because the decision must "
                           "be made before looking at the most recent weeks.")
                _risk_candidates(s)
        st.info("Meanwhile, the **Hardness** tab compares each estimate with the spec, and the "
                "**Process anomalies** tab flags unusual mixer behaviour.")
        return
    st.markdown("Estimates the chance that a batch **fails at least one first lab test**. "
                "Bands: High at 20% or more, Medium 5–20%, Low under 5% (illustrative).")
    f = data.frame
    row = batch_picker(f, "rb")
    if row is None:
        return
    p = supervised.predict_risk(bundle, f[f["batch_id"] == row["batch_id"]]).iloc[0]
    if pd.isna(row["failed_first_test"]):
        outcome, sub = "Not tested yet", "no lab verdict"
    elif row["failed_first_test"] == 1:
        outcome, sub = "Failed", row["failed_tests"] or "a first test"
    else:
        outcome, sub = "Passed", "all first tests in spec"
    ui.card_row([("Estimated risk", f"{p['probability']:.0%}",
                  _badge(f"{p['band']} risk", BAND_BADGE[p["band"]])),
                 ("Actual first-test outcome", outcome, sub),
                 ("Mixer", row["machine_id"], row["compound_code"])])
    _caution(p)
    cutoff = pd.Timestamp(s["split"]["cutoff"])
    st.caption(_role(row, cutoff, "failed_known_at", "failed_first_test"))
    st.divider()
    pending = f[f["failed_first_test"].isna() & f["risk"].notna()].copy()
    st.markdown("**Batches not tested yet, highest estimated risk first**")
    if pending.empty:
        st.info("Every batch has a lab verdict.")
    else:
        pending["band"] = pending["risk"].map(risk_band)
        show = pending.sort_values("risk", ascending=False).head(50)[
            ["batch_id", "start_time", "machine_id", "compound_code", "risk", "band"]]
        table(show, {"batch_id": "Batch", "start_time": st.column_config.DatetimeColumn(
            "Started", format="DD MMM YYYY HH:mm"), "machine_id": "Mixer",
            "compound_code": "Compound",
            "risk": st.column_config.ProgressColumn("Estimated risk", format="percent",
                                                    min_value=0.0, max_value=1.0),
            "band": "Band"}, "untested_batches_by_risk.csv", "dl_risk")
        st.caption("A ranking to help decide what to look at first, not a judgement on any "
                   "batch.")


def _checks_table(s: dict) -> None:
    rows = [{"Check": c["check"], "Found": c["value"], "Needed": c["needed"],
             "Result": "✓ met" if c["ok"] else "✗ not met"} for c in s.get("data_checks", [])]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def _risk_candidates(s: dict) -> None:
    rows = []
    for c in s["candidates"]:
        t = c["test"]
        rows.append({"Method": c["label"] + (" ✓ chosen" if c["name"] == s.get("selected")
                                             else ""),
                     "Batches put in High band": t["high_band_batches"],
                     "Of those, really failed": t["high_band_precision"],
                     "Failures caught in High band": t["high_band_recall"]})
    pc = st.column_config.NumberColumn(format="percent")
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={"Of those, really failed": pc,
                                "Failures caught in High band": pc})
    t = s["test"]
    st.caption(f"Recent weeks: {t['rows']:,} batches, {t['failures']:,} of them failed a first "
               f"test ({t['failure_rate']:.0%}). A useful method puts most failures in the High "
               "band without flagging too many good batches. Detailed statistics are under "
               "Technical details on the Model details tab.")
    if s.get("calibration"):
        st.markdown("Estimated risk compared with what really happened (recent weeks)")
        st.dataframe(pd.DataFrame(s["calibration"]).rename(columns={
            "band": "Estimated risk", "batches": "Batches",
            "avg_predicted": "Average estimate", "observed": "Share that failed"}),
            hide_index=True, width="stretch",
            column_config={"Average estimate": pc, "Share that failed": pc})


# --------------------------------------------------------------------- process anomalies

def tab_anomalies(data, models) -> None:
    row_meta, bundle = models["process_anomaly"]
    if bundle is None:
        st.info("The anomaly detector has not been trained yet. Train the models on the "
                "Model details tab.")
        return
    s = bundle["summary"]
    st.markdown(f"Compares every batch with **its own mixer's usual readings** during a "
                f"reference period ({pd.Timestamp(s['reference']['from']):%d %b %Y} to "
                f"{pd.Timestamp(s['reference']['to']):%d %b %Y}). About 1 in 100 normal "
                "batches is flagged by design. Unusual is a prompt to look, not a fault.")
    msgs = explain.drift_messages(s["recent_drift"])
    for _, text in msgs:
        st.warning(text + " Worth checking with maintenance.")
    if not msgs:
        st.success("Every mixer's last 50 batches are close to its usual readings.")
    f = data.frame[data.frame["anomaly_score"].notna()]
    if f.empty:
        st.info("No batches on mixers with a reference history.")
        return
    c1, c2, c3 = st.columns(3)
    mixers = sorted(bundle["stats"])
    default = msgs[0][0] if msgs and msgs[0][0] in mixers else mixers[0]
    mixer = c1.selectbox("Mixer", mixers, index=mixers.index(default), key="an_mixer")
    params = list(anomaly.PARAMS)
    param = c2.selectbox("Reading", params, format_func=anomaly.PARAM_LABELS.get,
                         key="an_param")
    period = c3.selectbox("Period", ["Last 90 days", "Last 30 days", "All data"],
                          key="an_period")
    g = f[f["machine_id"] == mixer]
    days = {"Last 90 days": 90, "Last 30 days": 30}.get(period)
    if days:
        g = g[g["start_time"] >= f["start_time"].max() - pd.Timedelta(days=days)]
    if g.empty:
        st.info("No batches on this mixer in this period.")
        return
    st_ = bundle["stats"][mixer].get(param)
    label, unit = anomaly.PARAM_LABELS[param], anomaly.PARAM_UNITS[param]
    flagged = g["flag_forest"].astype(bool)
    title = (f"{mixer}: {int(flagged.sum())} of {len(g):,} batches flagged as unusual "
             f"({flagged.mean():.1%})")
    plot = g.assign(value=pd.to_numeric(g[param], errors="coerce"), flagged=flagged)
    lo = st_["median"] - anomaly.Z_LIMIT * st_["scale"]
    hi = st_["median"] + anomaly.Z_LIMIT * st_["scale"]
    st.plotly_chart(charts.anomaly_timeline(plot.dropna(subset=["value"]), label, unit,
                                            round(st_["median"], 3), lo, hi, title),
                    width="stretch")
    st.caption(f"Dashed line: {mixer}'s usual {label.lower()} "
               f"({st_['median']:.{anomaly.PARAM_DECIMALS[param]}f} {unit}). Grey band: its "
               "normal variation. Orange points were flagged by the pattern detector, which "
               "looks at all five readings together, so a flagged batch can sit inside the "
               "band for this one reading.")
    rows = g[flagged].sort_values("start_time", ascending=False)
    st.markdown(f"**Flagged batches on {mixer}** ({len(rows)})")
    table(rows[["batch_id", "start_time", "compound_code", "anomaly_score", "flag_rule",
                "reason"]],
          {"batch_id": "Batch", "start_time": st.column_config.DatetimeColumn(
              "Started", format="DD MMM YYYY HH:mm"), "compound_code": "Compound",
           "anomaly_score": num_col("Unusualness score", "%.3f"),
           "flag_rule": st.column_config.CheckboxColumn("Also flagged by the simple rule"),
           "reason": "What was unusual"}, f"unusual_batches_{mixer}.csv", "dl_anom",
          height=320)


# ---------------------------------------------------------------------- model details

def tab_details(models) -> None:
    st.markdown("How each model was built and how well it did. Every model was checked on "
                "the **most recent weeks of data**, which it never saw while it was being "
                "built, so the results below are a fair test. Statistics for data analysts "
                "are in the *Technical details* boxes.")
    for target, title in registry.TARGETS.items():
        row, bundle = models[target]
        st.subheader(title)
        if row is None:
            st.info("Not trained yet.")
            continue
        s = row["metrics"]
        status = "In use" if row["status"] == "Active" else "Not in use"
        method = s.get("selected_label", "Pattern detector" if target == "process_anomaly"
                       else "—")
        ui.card_row([("Model", row["model_id"], f"version {s.get('version', '?')}"),
                     ("Status", status, method),
                     ("Built", pd.Timestamp(row["trained_at"]).strftime("%d %b %Y %H:%M"),
                      f"from {row['training_rows']:,} past batches")])
        note = registry.version_note(row)
        if note:
            st.warning(note)
        if target == "hardness" and bundle is not None:
            _details_hardness(s)
        elif target == "quality_risk":
            if s.get("reason"):
                st.markdown(f"_Not offered for use: {s['reason']}_")
            _checks_table(s)
            if s.get("candidates"):
                _risk_candidates(s)
        elif target == "process_anomaly" and bundle is not None:
            _details_anomaly(s)
        if s.get("importance"):
            imp = pd.DataFrame(s["importance"]).head(10)
            imp = imp[imp["drop"] > 0]
            if not imp.empty:
                st.plotly_chart(charts.importance_bars(
                    imp, f"What the {title.split(' (')[0].lower()} model relies on most",
                    "how much worse it gets without this input"), width="stretch")
                st.caption("Shows how much the model's accuracy depends on each input in past "
                           "data. It is an association, not proof that changing the input "
                           "would change the result.")
        if s.get("split"):
            sp = s["split"]
            st.caption(f"Learned from batches made {pd.Timestamp(sp['train_from']):%d %b %Y} – "
                       f"{pd.Timestamp(sp['train_to']):%d %b %Y} ({sp['train_rows']:,}); "
                       f"tested on {sp['test_rows']:,} batches from "
                       f"{pd.Timestamp(sp['cutoff']):%d %b %Y} onwards.")
        with st.expander("Technical details (for data analysts)"):
            _technical(target, row, s)
        with st.expander("Limitations"):
            for item in s.get("limitations", []):
                st.markdown(f"- {item}")
        st.divider()
    with st.expander("Inputs deliberately not used, and why"):
        st.dataframe(pd.DataFrame({"Not used": list(EXCLUDED_INPUTS),
                                   "Why": list(EXCLUDED_INPUTS.values())}),
                     hide_index=True, width="stretch")
    with st.expander("All model versions"):
        reg = model_registry.list_models(ui.get_db())
        st.dataframe(pd.DataFrame({
            "Model": reg["model_id"], "Predicts": reg["target"].map(registry.TARGETS),
            "Status": reg["status"].map({"Active": "In use", "Retired": "Replaced",
                                         "Candidate": "Not in use"}),
            "Built": reg["trained_at"], "Past batches used": reg["training_rows"]}),
            hide_index=True, width="stretch")
    st.caption("In a live system retraining would be limited to data analysts. Models are "
               "never retrained automatically while the page is open.")
    _train("Retrain all models", "retrain", primary=False)


def _details_hardness(s: dict) -> None:
    rows = []
    for c in s["candidates"]:
        t = c["test"]
        rows.append({"Method": c["label"] + (" ✓ chosen" if c["name"] == s["selected"]
                                             else ""),
                     f"Typical miss, recent weeks ({UNIT})": t["mae"],
                     "Results within ±2 Shore A": t["within_2"]})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={"Results within ±2 Shore A": st.column_config.NumberColumn(
                     format="percent"),
                     f"Typical miss, recent weeks ({UNIT})": st.column_config.NumberColumn(
                         format="%.1f")})
    iv = s["interval"]
    st.caption(f"The simple compound average is the yardstick: a method is only worth using "
               f"if it misses by less. The expected range is ±{iv['half_width']:.1f} {UNIT}; in "
               f"the recent weeks {iv['test_coverage']:.0%} of results fell inside it (the aim "
               f"is {iv['level']:.0%}).")
    by = pd.DataFrame(s.get("test_by_mixer", []))
    if not by.empty:
        st.markdown("Recent weeks, by mixer")
        st.dataframe(by.rename(columns={"machine_id": "Mixer", "batches": "Batches",
                                        "mae": f"Typical miss ({UNIT})",
                                        "bias": f"On average ({UNIT}, + = too high)",
                                        "coverage": "Inside the range"}),
                     hide_index=True, width="stretch",
                     column_config={"Inside the range": st.column_config.NumberColumn(
                         format="percent"),
                         f"Typical miss ({UNIT})": st.column_config.NumberColumn(format="%.1f"),
                         f"On average ({UNIT}, + = too high)": st.column_config.NumberColumn(
                             format="%+.1f")})
        worst = by.sort_values("coverage").iloc[0]
        if worst["coverage"] < iv["level"] - 0.1:
            st.warning(f"On {worst['machine_id']} only {worst['coverage']:.0%} of recent results "
                       f"fell inside the range and the model was {abs(worst['bias']):.1f} "
                       f"{UNIT} too {'low' if worst['bias'] < 0 else 'high'} on average: "
                       "results there moved away from what the model learned. Check that "
                       "mixer on the Process anomalies tab.")
    daily = pd.DataFrame(s.get("test_predictions", []))
    if not daily.empty:
        daily["day"] = pd.to_datetime(daily["day"])
        st.plotly_chart(charts.actual_vs_estimate(
            daily, UNIT, "Recent weeks: actual hardness against the estimate, all mixers"),
            width="stretch")


PLAIN_DETECTOR = {"flag_rule": "Simple rule (one reading far from normal)",
                  "flag_forest": "Pattern detector (all readings together)"}


def _technical(target: str, row: dict, s: dict) -> None:
    """Statistics and identifiers for data analysts (kept off the main view)."""
    facts = [("Algorithm", row["algorithm"]),
             ("Training data fingerprint", row["data_snapshot_hash"][:16]),
             ("Model file fingerprint (SHA-256)", s.get("sha256", "")[:16]),
             ("Library versions", ", ".join(f"{k} {v}" for k, v in
                                            s.get("environment", {}).items()))]
    if s.get("split"):
        sp = s["split"]
        facts += [("Validation", f"{sp['validation_folds']} expanding time-ordered folds "
                                 "inside the training period"),
                  ("Left out at the cut-off", f"{sp['dropped_not_yet_known']} batches whose "
                                              "lab result came after the test period began")]
    if s.get("selection_rule"):
        facts.append(("Selection rule", s["selection_rule"]))
    st.dataframe(pd.DataFrame(facts, columns=["Item", "Value"]), hide_index=True,
                 width="stretch")
    if target == "hardness" and s.get("candidates"):
        st.dataframe(pd.DataFrame([{
            "Model": c["label"], "Validation MAE": c["cv_mae"], "Test MAE": c["test"]["mae"],
            "Test RMSE": c["test"]["rmse"], "Test R²": c["test"]["r2"],
            "Test bias": c["test"]["bias"]} for c in s["candidates"]]),
            hide_index=True, width="stretch")
        st.caption("Range: split-conformal, from out-of-fold validation errors. Importance: "
                   "permutation importance on the test period (MAE).")
    if target == "quality_risk" and s.get("candidates"):
        st.dataframe(pd.DataFrame([{
            "Model": c["label"], "Validation avg. precision": c["cv_average_precision"],
            "Test avg. precision": c["test"]["average_precision"],
            "Test ROC AUC": c["test"]["roc_auc"], "Test Brier score": c["test"]["brier"]}
            for c in s["candidates"]]), hide_index=True, width="stretch")
    if target == "process_anomaly":
        st.caption(f"Isolation forest on robust z-scores (median / 1.4826 × MAD per mixer); "
                   f"threshold at the {1 - s['reference_alarm_rate']:.0%} quantile of reference "
                   f"scores. Baseline: any |z| > {s['z_limit']}.")


def _details_anomaly(s: dict) -> None:
    rows = []
    for e in s["evaluation"]:
        def pct(d):
            return None if d["rate"] is None else d["rate"]
        rows.append({"Detector": PLAIN_DETECTOR.get(e["key"], e["detector"]),
                     "Flagged, reference period": pct(e["reference_period"]),
                     "Flagged, mixer maintenance overdue": pct(e["maintenance_overdue"]),
                     "Flagged, maintenance not overdue": pct(e["maintenance_not_overdue"])})
    pc = st.column_config.NumberColumn(format="percent")
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={k: pc for k in list(rows[0])[1:]})
    st.caption("There is no lab result that says a batch was 'unusual', so this compares how "
               "often each method raises a flag. In the reference period every flag is a false "
               "alarm. After it, batches mixed while the mixer's maintenance was overdue should "
               "be flagged more often than the rest. Readings used: "
               + ", ".join(s["params"]).lower() + ".")


# ------------------------------------------------------------------------------- page

def render() -> None:
    ui.page_header("Predictions", "Estimated hardness, batch quality risk and unusual mixer "
                   "behaviour, learned from past batches.")
    st.info(DISCLAIMER)
    db = ui.get_db()
    if db.clean_count("production_batches") == 0:
        st.info("There is no production data yet. Load the illustrative sample data from the "
                "**Home** page, or upload files on **Data Upload**, then train the models.")
        return
    key = _models_key(db)
    if not key:
        st.markdown("No models have been trained on this data yet. Training uses the batches, "
                    "recipes, lab results and maintenance records in the database.")
        _train("Train the models", "train_first")
        return
    try:
        models = _models(db.url, key)
    except registry.ModelIntegrityError as exc:
        st.warning(str(exc))
        _train("Retrain all models", "train_integrity")
        return
    version = repositories.data_version(db)
    data = _scored(db.url, version, key)
    trained = max(pd.Timestamp(r["trained_at"]) for r, _ in models.values() if r is not None)
    stale = explain.stale_data_note(trained, version[1])
    if stale:
        st.warning(stale)
    tabs = st.tabs(["Hardness", "Quality risk", "Process anomalies", "Model details"])
    with tabs[0]:
        tab_hardness(data, models)
    with tabs[1]:
        tab_risk(data, models)
    with tabs[2]:
        tab_anomalies(data, models)
    with tabs[3]:
        tab_details(models)
