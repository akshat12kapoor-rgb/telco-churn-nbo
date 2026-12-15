"""Validation suite. Run `python src/train_and_score.py` first, then `pytest`."""

from __future__ import annotations

import csv
import json

import pandas as pd
import pytest

from src.fetch_data import EXPECTED_ROWS, RAW_PATH, verify
from src.train_and_score import (
    METRICS_PATH,
    OFFER_AUTOPAY,
    OFFER_BUNDLE,
    OFFER_CONTRACT,
    OFFER_NONE,
    SCORED_PATH,
    assign_offers,
    campaign_economics,
    clean,
    model_matrix,
)


@pytest.fixture(scope="session")
def raw() -> pd.DataFrame:
    return pd.read_csv(RAW_PATH)


@pytest.fixture(scope="session")
def scored() -> pd.DataFrame:
    return pd.read_csv(SCORED_PATH)


@pytest.fixture(scope="session")
def metrics() -> dict:
    return json.loads(METRICS_PATH.read_text())


# --- Export integrity ------------------------------------------------------ #
def test_no_nulls_in_scoring_columns(scored):
    assert scored[["Churn_Prob", "Offer_Cost", "Expected_Uplift"]].notna().all().all()


def test_customer_ids_preserved_uniquely(raw, scored):
    assert len(scored) == EXPECTED_ROWS
    assert scored["customerID"].is_unique
    assert set(scored["customerID"]) == set(raw["customerID"])


def test_original_attributes_unchanged(raw, scored):
    columns = [c for c in raw.columns if c != "TotalCharges"]
    pd.testing.assert_frame_equal(scored[columns], raw[columns])


def test_verify_rejects_altered_data():
    content = RAW_PATH.read_bytes()
    with pytest.raises(ValueError, match="Row count"):
        verify(content[: len(content) // 2])
    with pytest.raises(ValueError, match="SHA-256"):
        verify(content.replace(b"Female", b"female", 1))


# --- Calibration ----------------------------------------------------------- #
def test_probabilities_strictly_between_zero_and_one(scored):
    assert scored["Churn_Prob"].gt(0).all()
    assert scored["Churn_Prob"].lt(1).all()


def test_mean_probability_matches_churn_rate(scored):
    actual = (scored["Churn"] == "Yes").mean()
    assert actual == pytest.approx(0.265, abs=0.001)
    assert scored["Churn_Prob"].mean() == pytest.approx(actual, abs=0.02)


def test_calibrated_within_each_risk_band(scored):
    """A matching overall mean is weak evidence, so check each quintile as well."""
    churned = (scored["Churn"] == "Yes").astype(float)
    band = pd.qcut(scored["Churn_Prob"], 5, labels=False, duplicates="drop")
    gap = (scored["Churn_Prob"].groupby(band).mean() - churned.groupby(band).mean()).abs()
    assert gap.max() < 0.06


def test_holdout_performance(metrics):
    holdout = metrics["holdout"]
    assert holdout["roc_auc"] > 0.80
    assert holdout["brier"] < holdout["brier_baseline"]
    assert holdout["mean_predicted"] == pytest.approx(holdout["actual_rate"], abs=0.02)


# --- Cleaning -------------------------------------------------------------- #
def test_cleaning_fills_new_customers_with_zero(raw):
    cleaned = clean(raw)
    new = cleaned["tenure"] == 0
    assert new.sum() == 11
    assert (cleaned.loc[new, "TotalCharges"] == 0.0).all()
    assert cleaned["TotalCharges"].dtype == float
    assert "TotalCharges" not in model_matrix(cleaned).columns


# --- Offer rules ----------------------------------------------------------- #
CONTRACT_ONLY = {"InternetService": "DSL", "PaymentMethod": "Mailed check"}


@pytest.mark.parametrize(
    ("overrides", "offer", "cost", "uplift"),
    [
        # Eligible for all three. Net values: contract -8.40, bundle 49.20, credit 37.40.
        ({}, OFFER_BUNDLE, 60.0, 0.14),
        # At low risk the saving is capped, so the cheapest offer wins.
        ({"Churn_Prob": 0.05}, OFFER_AUTOPAY, 25.0, 0.08),
        ({"TechSupport": "Yes"}, OFFER_BUNDLE, 60.0, 0.14),
        ({"TechSupport": "Yes", "OnlineSecurity": "Yes"}, OFFER_AUTOPAY, 25.0, 0.08),
        # Only the contract upgrade is open, from tenure 3: assigned despite losing money.
        ({**CONTRACT_ONLY, "tenure": 3}, OFFER_CONTRACT, 180.0, 0.22),
        ({**CONTRACT_ONLY, "tenure": 2}, OFFER_NONE, 0.0, 0.0),
    ],
)
def test_offer_rules(overrides, offer, cost, uplift):
    customer = {
        "Contract": "Month-to-month",
        "tenure": 24,
        "InternetService": "Fiber optic",
        "TechSupport": "No",
        "OnlineSecurity": "No",
        "PaymentMethod": "Electronic check",
        "MonthlyCharges": 100.0,
        "Churn_Prob": 0.5,
    }
    row = assign_offers(pd.DataFrame([customer | overrides])).iloc[0]
    assert row["Assigned_NBO"] == offer
    assert row["Offer_Cost"] == pytest.approx(cost)
    assert row["Expected_Uplift"] == pytest.approx(uplift)


def test_longer_horizon_favours_contract_upgrade(scored):
    """Assignment depends on the horizon, so scores are only optimal at the defaults."""
    upgrades = [
        (assign_offers(scored, horizon_months=h)["Assigned_NBO"] == OFFER_CONTRACT).sum()
        for h in (12, 24)
    ]
    assert upgrades[1] > upgrades[0]


# --- Campaign economics ---------------------------------------------------- #
@pytest.mark.parametrize(
    ("threshold", "margin", "horizon"), [(0.40, 0.65, 12), (0.0, 0.65, 12), (0.25, 0.80, 18)]
)
def test_economics_match_row_by_row_dax_logic(scored, threshold, margin, horizon):
    """Recompute each measure one row at a time, the way SUMX does in measures.dax."""
    emar = targeted = blanket = budget = below_threshold = fails_roi = 0.0
    count = 0
    with SCORED_PATH.open(newline="") as handle:
        for row in csv.DictReader(handle):
            prob, cost = float(row["Churn_Prob"]), float(row["Offer_Cost"])
            value = float(row["MonthlyCharges"]) * margin * horizon
            saved = value * min(float(row["Expected_Uplift"]), prob)
            emar += value * prob
            if row["Assigned_NBO"] == OFFER_NONE:
                continue
            blanket += saved - cost
            if prob < threshold:
                below_threshold -= saved - cost
            elif saved <= cost:
                fails_roi -= saved - cost
            else:
                targeted += saved - cost
                budget += cost
                count += 1

    econ = campaign_economics(scored, threshold, margin, horizon)
    assert econ["expected_margin_at_risk"] == pytest.approx(emar)
    assert econ["targeted_net_value"] == pytest.approx(targeted)
    assert econ["blanket_net_value"] == pytest.approx(blanket)
    assert econ["campaign_budget"] == pytest.approx(budget)
    assert econ["targeted_customers"] == count
    assert econ["incremental_value"] == pytest.approx(targeted - blanket)
    # The waterfall steps must bridge blanket to targeted exactly.
    assert blanket + below_threshold + fails_roi == pytest.approx(targeted)


def test_contract_upgrade_breaks_even_between_12_and_13_months(scored):
    """Cost is 1.80x MonthlyCharges; saving is margin * horizon * 0.22 * MonthlyCharges.

    At the default 65% margin and 12 months the saving is 1.716x, so no contract
    upgrade can pass the ROI gate. This pins down that documented behaviour.
    """
    upgrades = scored[scored["Assigned_NBO"] == OFFER_CONTRACT]
    assert campaign_economics(upgrades, horizon_months=12)["targeted_customers"] == 0
    assert campaign_economics(upgrades, horizon_months=13)["targeted_customers"] > 0


def test_reported_metrics_match_exported_csv(scored, metrics):
    assert campaign_economics(scored) == pytest.approx(metrics["campaign"])
