"""Record-level validation: missing values, types, dates, ranges, categories, duplicates."""
import pandas as pd
from conftest import batch, formulation, master_keys, order

from compound_intelligence.core.schemas import DATASETS
from compound_intelligence.data.validation import ReferenceContext
from compound_intelligence.data.validation import validate as _validate


def frame(rows, dataset):
    cols = DATASETS[dataset].field_names
    return pd.DataFrame([{c: r.get(c, "") for c in cols} for r in rows], dtype=str)


def rules(result, severity=None):
    return [(i.source_row_number, i.rule_id, i.field) for i in result.issues
            if severity is None or i.severity == severity]


def validate(spec, frame, ctx=None):
    """Validation with the test masters (compounds, customers, materials) already loaded."""
    return _validate(spec, frame, ctx or ReferenceContext(keys=master_keys()))


def ctx_full():
    return ReferenceContext(keys={**master_keys(),
                                  "production_orders": {"PO-2025-0001"},
                                  "formulations": {"F-CMP101-V01"},
                                  "equipment": {"MIX-01", "DUR-01"}},
                            formulations={"F-CMP101-V01": {"compound_code": "CMP-101",
                                                           "version": 1,
                                                           "formulation_status": "Approved",
                                                           "effective_date": None}})


# ---------------------------------------------------------------- missing values

def test_missing_value_severity_follows_field_rules():
    rows = [order(1, order_id=""),                 # key -> error
            order(2, order_date=""),               # required date -> error
            order(3, due_date=""),                 # flagged -> warning
            order(4, customer_code=""),            # flagged reference -> warning
            order(5, priority="")]                 # label -> info
    res = validate(DATASETS["production_orders"], frame(rows, "production_orders"))
    r = rules(res)
    assert (1, "MISSING_KEY", "order_id") in r
    assert (2, "MISSING_REQUIRED", "order_date") in r
    assert (3, "MISSING_VALUE", "due_date") in r
    assert (4, "MISSING_VALUE", "customer_code") in r
    assert (5, "MISSING_OPTIONAL", "priority") in r
    assert [res.status_for(i) for i in range(5)] == ["Error", "Error", "Warning", "Warning",
                                                     "Valid"]


def test_missing_measurement_is_warning_not_error():
    res = validate(DATASETS["production_batches"],
                   frame([batch(1, dump_temperature="", temperature_unit="")],
                         "production_batches"), ctx_full())
    assert rules(res, "warning") == [(1, "MISSING_MEASUREMENT", "dump_temperature")]
    assert not rules(res, "error")


def test_placeholder_tokens_count_as_missing():
    res = validate(DATASETS["production_orders"],
                   frame([order(1, due_date="N/A"), order(2, due_date=" null ")],
                         "production_orders"))
    assert [r[1] for r in rules(res, "warning")] == ["MISSING_VALUE", "MISSING_VALUE"]


# ---------------------------------------------------------------- types, dates, ranges

def test_invalid_number_and_integer():
    res = validate(DATASETS["formulations"],
                   frame([formulation(sulfur_phr="abc"), formulation("F-X", version="1.5")],
                         "formulations"))
    assert (1, "INVALID_TYPE", "sulfur_phr") in rules(res, "error")
    assert (2, "INVALID_TYPE", "version") in rules(res, "error")


def test_thousands_separator_accepted():
    res = validate(DATASETS["production_orders"],
                   frame([order(1, ordered_quantity="1,250")], "production_orders"))
    assert not rules(res, "error")


def test_invalid_dates_and_formats():
    rows = [order(1, order_date="2025-02-30"),      # impossible -> error (required)
            order(2, due_date="31/31/2025"),        # invalid optional -> warning
            order(3, order_date="03/15/2025"),      # US format -> info
            order(4, order_date="15-Mar-2025")]     # DD-Mon-YYYY -> info
    res = validate(DATASETS["production_orders"], frame(rows, "production_orders"))
    assert (1, "INVALID_DATE", "order_date") in rules(res, "error")
    assert (2, "INVALID_DATE", "due_date") in rules(res, "warning")
    assert (3, "DATE_FORMAT", "order_date") in rules(res, "info")
    assert (4, "DATE_FORMAT", "order_date") in rules(res, "info")


def test_date_logic_and_future_dates():
    res = validate(DATASETS["production_batches"],
                   frame([batch(1, end_time="2025-01-10 07:00"),
                          batch(2, start_time="2099-01-01 08:00", end_time="2099-01-01 09:00")],
                         "production_batches"), ctx_full())
    assert (1, "DATE_LOGIC", "end_time") in rules(res, "error")
    assert (2, "FUTURE_DATE", "start_time") in rules(res, "warning")


def test_hard_and_soft_ranges():
    rows = [batch(1, batch_weight="-5"), batch(2, dump_temperature="320"),
            batch(3, dump_temperature="175"), batch(4, mix_time_min="0")]
    res = validate(DATASETS["production_batches"], frame(rows, "production_batches"), ctx_full())
    assert (1, "OUT_OF_RANGE_HARD", "batch_weight") in rules(res, "error")
    assert (2, "OUT_OF_RANGE_HARD", "dump_temperature") in rules(res, "error")
    assert (3, "OUT_OF_RANGE_SOFT", "dump_temperature") in rules(res, "warning")
    assert (4, "OUT_OF_RANGE_HARD", "mix_time_min") in rules(res, "error")  # must be > 0
    soft = [i for i in res.issues if i.rule_id == "OUT_OF_RANGE_SOFT"][0]
    assert "illustrative" in soft.message


def test_categories_case_insensitive_and_strictness():
    res = validate(DATASETS["production_batches"],
                   frame([batch(1, batch_status=" completed "), batch(2, batch_status="Done")],
                         "production_batches"), ctx_full())
    assert not [r for r in rules(res) if r[0] == 1 and r[1] == "INVALID_CATEGORY"]
    assert (2, "INVALID_CATEGORY", "batch_status") in rules(res, "warning")  # non-strict


def test_strict_category_is_error():
    from conftest import lab_row
    res = validate(DATASETS["lab_tests"], frame([lab_row(test_type="Abrasion")], "lab_tests"))
    assert (1, "INVALID_CATEGORY", "test_type") in rules(res, "error")


# ---------------------------------------------------------------- duplicates

def test_exact_duplicates_detected_first_kept():
    rows = [order(1), order(2), order(1), dict(order(1), customer_code=" cust-001 ")]
    res = validate(DATASETS["production_orders"], frame(rows, "production_orders"))
    assert res.exact_duplicate_of == {2: 0, 3: 0}     # whitespace/case-insensitive identical
    assert not res.key_conflict_rows
    assert res.status_for(0) == "Valid"
    assert res.status_for(2) == "Warning"


def test_same_key_different_values_is_conflict_for_all_copies():
    rows = [order(1), order(1, ordered_quantity="2000"), order(2)]
    res = validate(DATASETS["production_orders"], frame(rows, "production_orders"))
    assert res.key_conflict_rows == {0, 1}
    assert res.status_for(0) == res.status_for(1) == "Error"
    assert res.status_for(2) == "Valid"


def test_identifiers_compared_case_insensitively():
    rows = [order(1), order(1, order_id="po-2025-0001 ", ordered_quantity="5")]
    res = validate(DATASETS["production_orders"], frame(rows, "production_orders"))
    assert res.key_conflict_rows == {0, 1}


def test_validation_does_not_modify_input():
    f = frame([order(1, priority=" normal ")], "production_orders")
    before = f.copy()
    validate(DATASETS["production_orders"], f)
    pd.testing.assert_frame_equal(f, before)
