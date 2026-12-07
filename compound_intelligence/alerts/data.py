"""Everything the alert rules look at, loaded once per check."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from compound_intelligence.db import repositories
from compound_intelligence.db.database import Database
from compound_intelligence.ml import anomaly, registry, supervised
from compound_intelligence.ml.features import ModelData, load_model_data


@dataclass
class PlantData:
    model: ModelData                 # batches with inputs and first lab results (ml.features)
    lab_all: pd.DataFrame            # every lab result, including retests
    equipment: pd.DataFrame
    events: pd.DataFrame
    lots: pd.DataFrame
    consumption: pd.DataFrame
    materials: pd.DataFrame
    as_of: pd.Timestamp              # latest production moment in the data
    models: dict = field(default_factory=dict)        # target -> (register row, bundle)
    model_notes: dict = field(default_factory=dict)   # target -> why it is not used

    @property
    def batches(self) -> pd.DataFrame:
        return self.model.frame


def _active_models(db: Database) -> tuple[dict, dict]:
    models, notes = {}, {}
    for target in registry.TARGETS:
        try:
            row, bundle = registry.load(db, target)
        except registry.ModelIntegrityError as exc:
            notes[target] = str(exc)
            continue
        if row is None:
            notes[target] = "Not trained yet."
        elif bundle is None:
            notes[target] = "Not deployed: " + row["metrics"].get("reason", "did not pass "
                                                                   "its evaluation.")
        else:
            models[target] = (row, bundle)
    return models, notes


def load_plant_data(db: Database) -> PlantData:
    md = load_model_data(db)
    models, notes = _active_models(db)
    f = md.frame
    if not f.empty:
        if "process_anomaly" in models:
            f = f.join(anomaly.score(models["process_anomaly"][1], f))
        if "quality_risk" in models:
            f["risk"] = supervised.predict_risk(models["quality_risk"][1], f,
                                                with_checks=False)["probability"]
        if "hardness" in models:
            p = supervised.predict_property(models["hardness"][1], f, with_checks=False)
            f = f.join(p.rename(columns={"predicted": "h_pred", "low": "h_low",
                                         "high": "h_high"}))
        md.frame = f
    lab_all = repositories.lab_results(db)
    lab_all["result_value"] = pd.to_numeric(lab_all["result_value"], errors="coerce")
    as_of = f["start_time"].max() if not f.empty else pd.NaT
    return PlantData(model=md, lab_all=lab_all, equipment=repositories.equipment(db),
                     events=repositories.maintenance_events(db),
                     lots=repositories.inventory_lots(db),
                     consumption=repositories.material_consumption(db),
                     materials=repositories.materials(db), as_of=as_of, models=models,
                     model_notes=notes)
