"""Train a calibrated churn model, assign next-best-offers and export scores.

Usage:
    python src/train_and_score.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.fetch_data import fetch  # noqa: E402

SCORED_PATH = PROJECT_ROOT / "data" / "processed" / "Scored_Telco_Customers.csv"
METRICS_PATH = PROJECT_ROOT / "data" / "processed" / "model_metrics.json"

SEED = 42

# Defaults of the three Power BI What-If parameters.
THRESHOLD = 0.40
GROSS_MARGIN = 0.65
HORIZON_MONTHS = 12

# Isotonic regression can output exactly 0 or 1. No customer is a certainty, so
# scores are clipped to the open interval (0, 1).
PROB_FLOOR = 0.001

OFFER_CONTRACT = "Contract Upgrade (1-Yr, 15% off)"
OFFER_BUNDLE = "Tech & Security Bundle (6-Mo Free)"
OFFER_AUTOPAY = "Auto-Pay Bill Credit ($25)"
OFFER_NONE = "Low-Touch / No Offer"

TENURE_BUCKETS = ["00-12 Months", "13-24 Months", "25-48 Months", "49-72 Months"]

NUMERIC_FEATURES = ["SeniorCitizen", "tenure", "MonthlyCharges", "Charges_Ratio"]
CATEGORICAL_FEATURES = [
    "gender", "Partner", "Dependents", "PhoneService", "MultipleLines",
    "InternetService", "OnlineSecurity", "OnlineBackup", "DeviceProtection",
    "TechSupport", "StreamingTV", "StreamingMovies", "Contract",
    "PaperlessBilling", "PaymentMethod", "Tenure_Bucket",
]  # fmt: skip


# --------------------------------------------------------------------------- #
# Cleaning and features
# --------------------------------------------------------------------------- #
def clean(raw: pd.DataFrame) -> pd.DataFrame:
    """Fix TotalCharges and add the engineered features."""
    df = raw.copy()
    total = pd.to_numeric(df["TotalCharges"], errors="coerce")
    unexpected = total.isna() & (df["tenure"] != 0)
    if unexpected.any():
        raise ValueError(f"{unexpected.sum()} unparseable TotalCharges with tenure > 0")
    df["TotalCharges"] = total.fillna(0.0).astype(float)

    df["Charges_Ratio"] = df["TotalCharges"] / (
        df["tenure"] * df["MonthlyCharges"] + 1e-5
    )
    df["Tenure_Bucket"] = pd.cut(
        df["tenure"], bins=[-1, 12, 24, 48, 72], labels=TENURE_BUCKETS
    ).astype(str)
    return df


def model_matrix(df: pd.DataFrame) -> pd.DataFrame:
    """Select model inputs. Raw TotalCharges is deliberately left out."""
    return df[NUMERIC_FEATURES + CATEGORICAL_FEATURES]


# --------------------------------------------------------------------------- #
# Model
# --------------------------------------------------------------------------- #
def build_model() -> Pipeline:
    """One-hot encoding followed by an isotonic-calibrated LightGBM classifier.

    The trees are small and regularised on purpose: the final model scores the
    rows it was fitted on, so an overfit learner would give overconfident scores.
    """
    encoder = ColumnTransformer(
        [("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False),
          CATEGORICAL_FEATURES)],
        remainder="passthrough",
        verbose_feature_names_out=False,
    ).set_output(transform="pandas")  # fmt: skip
    booster = LGBMClassifier(
        n_estimators=200,
        learning_rate=0.03,
        num_leaves=8,
        min_child_samples=50,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.7,
        reg_lambda=5.0,
        random_state=SEED,
        deterministic=True,
        force_row_wise=True,
        n_jobs=1,  # makes results independent of the machine's core count
        verbose=-1,
    )
    return Pipeline(
        [
            ("encode", encoder),
            ("model", CalibratedClassifierCV(booster, method="isotonic", cv=5)),
        ]
    )


def clip_probability(prob: np.ndarray) -> np.ndarray:
    return np.clip(prob, PROB_FLOOR, 1 - PROB_FLOOR).round(6)


def evaluate_holdout(X: pd.DataFrame, y: pd.Series) -> dict[str, float]:
    """Out-of-sample metrics from a stratified 80/20 split."""
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.20, stratify=y, random_state=SEED
    )
    prob = clip_probability(build_model().fit(X_train, y_train).predict_proba(X_test)[:, 1])
    return {
        "roc_auc": float(roc_auc_score(y_test, prob)),
        "brier": float(brier_score_loss(y_test, prob)),
        "brier_baseline": float(brier_score_loss(y_test, np.full(len(y_test), y_train.mean()))),
        "mean_predicted": float(prob.mean()),
        "actual_rate": float(y_test.mean()),
    }


# --------------------------------------------------------------------------- #
# Next-best-offer rules
# --------------------------------------------------------------------------- #
def assign_offers(
    df: pd.DataFrame,
    gross_margin: float = GROSS_MARGIN,
    horizon_months: int = HORIZON_MONTHS,
) -> pd.DataFrame:
    """Give each customer the eligible offer with the highest expected net value.

    Net value is saved margin less offer cost, at the given margin and horizon. Ties
    go to the offer listed first. A customer whose eligible offers all lose money
    still gets the best of them; the ROI test keeps them out of the targeted campaign.
    """
    month_to_month = (df["Contract"] == "Month-to-month") & (df["tenure"] >= 3)
    unprotected_fiber = (df["InternetService"] == "Fiber optic") & (
        (df["TechSupport"] == "No") | (df["OnlineSecurity"] == "No")
    )
    electronic_check = df["PaymentMethod"] == "Electronic check"
    offers = [  # name, eligibility, cost, uplift
        (OFFER_CONTRACT, month_to_month, 0.15 * df["MonthlyCharges"] * 12, 0.22),
        (OFFER_BUNDLE, unprotected_fiber, 60.0, 0.14),
        (OFFER_AUTOPAY, electronic_check, 25.0, 0.08),
    ]
    margin = df["MonthlyCharges"] * gross_margin * horizon_months
    net_values = np.column_stack(
        [
            np.where(eligible, margin * np.minimum(uplift, df["Churn_Prob"]) - cost, -np.inf)
            for _, eligible, cost, uplift in offers
        ]
    )
    best = net_values.argmax(axis=1)
    has_offer = np.isfinite(net_values).any(axis=1)
    chosen = [has_offer & (best == i) for i in range(len(offers))]

    out = df.copy()
    out["Assigned_NBO"] = np.select(chosen, [o[0] for o in offers], OFFER_NONE)
    out["Offer_Cost"] = np.select(chosen, [o[2] for o in offers], 0.0).round(4)
    out["Expected_Uplift"] = np.select(chosen, [o[3] for o in offers], 0.0)
    return out


# --------------------------------------------------------------------------- #
# Campaign economics (mirrored by powerbi/measures.dax)
# --------------------------------------------------------------------------- #
def campaign_economics(
    scored: pd.DataFrame,
    threshold: float = THRESHOLD,
    gross_margin: float = GROSS_MARGIN,
    horizon_months: int = HORIZON_MONTHS,
) -> dict[str, float]:
    """Margin at risk, and the value of targeted and blanket campaigns.

    Expected_Uplift is an absolute reduction in churn probability (delta P). It is
    capped at Churn_Prob because a probability cannot be reduced below zero.
    """
    margin = scored["MonthlyCharges"] * gross_margin * horizon_months
    prob, cost = scored["Churn_Prob"], scored["Offer_Cost"]
    saved = margin * np.minimum(scored["Expected_Uplift"], prob)
    net = saved - cost

    eligible = scored["Assigned_NBO"] != OFFER_NONE
    targeted = (prob >= threshold) & (saved > cost)
    budget = float(cost[targeted].sum())
    targeted_net = float(net[targeted].sum())
    blanket_net = float(net[eligible].sum())
    return {
        "expected_margin_at_risk": float((margin * prob).sum()),
        "targeted_customers": int(targeted.sum()),
        "campaign_budget": budget,
        "targeted_net_value": targeted_net,
        "campaign_roi": targeted_net / budget if budget else float("nan"),
        "blanket_customers": int(eligible.sum()),
        "blanket_net_value": blanket_net,
        "incremental_value": targeted_net - blanket_net,
    }


# --------------------------------------------------------------------------- #
# Reporting and entry point
# --------------------------------------------------------------------------- #
def money(value: float) -> str:
    return f"{'-' if value < 0 else ''}${abs(value):,.2f}"


def print_summary(
    holdout: dict[str, float], econ: dict[str, float], econ_oof: dict[str, float]
) -> None:
    def line(label: str, value: str) -> None:
        print(f"  {label:<46}{value:>18}")

    rule = "=" * 68
    print(f"\n{rule}\n  TELCO CHURN & NEXT-BEST-OFFER SUMMARY\n{rule}")
    print("Model (20% hold-out)")
    line("ROC-AUC", f"{holdout['roc_auc']:.4f}")
    line("Model Brier Score", f"{holdout['brier']:.4f}")
    line("Brier Score, base-rate baseline", f"{holdout['brier_baseline']:.4f}")
    line("Mean predicted / actual churn",
         f"{holdout['mean_predicted']:.1%} / {holdout['actual_rate']:.1%}")  # fmt: skip
    print(f"\nCampaign ({GROSS_MARGIN:.0%} margin, {HORIZON_MONTHS} months, "
          f"{THRESHOLD:.2f} threshold)")  # fmt: skip
    line("Total Expected Margin at Risk", money(econ["expected_margin_at_risk"]))
    line("Targeted Customer Count", f"{econ['targeted_customers']:,}")
    line("Campaign Budget", money(econ["campaign_budget"]))
    line("Campaign ROI %", f"{econ['campaign_roi']:.1%}")
    line("Targeted Net Value", money(econ["targeted_net_value"]))
    line("Blanket Net Value", money(econ["blanket_net_value"]))
    line("Incremental Value vs. Blanket", money(econ["incremental_value"]))
    print("\nSensitivity: same campaign on out-of-fold scores (not in Power BI)")
    line("Targeted Customer Count", f"{econ_oof['targeted_customers']:,}")
    line("Targeted Net Value", money(econ_oof["targeted_net_value"]))
    line("Incremental Value vs. Blanket", money(econ_oof["incremental_value"]))
    print(rule)


def main() -> None:
    raw = pd.read_csv(fetch())
    df = clean(raw)
    X, y = model_matrix(df), (df["Churn"] == "Yes").astype(int)

    holdout = evaluate_holdout(X, y)

    final_prob = build_model().fit(X, y).predict_proba(X)[:, 1]
    scored = assign_offers(df.assign(Churn_Prob=clip_probability(final_prob)))

    # The final model has seen every row it scores. Out-of-fold scores show how
    # much that flatters the campaign numbers.
    folds = StratifiedKFold(n_splits=5, shuffle=True, random_state=SEED)
    oof_prob = cross_val_predict(build_model(), X, y, cv=folds, method="predict_proba")[:, 1]
    scored_oof = assign_offers(df.assign(Churn_Prob=clip_probability(oof_prob)))

    export_columns = [
        *raw.columns, "Tenure_Bucket", "Churn_Prob",
        "Assigned_NBO", "Offer_Cost", "Expected_Uplift",
    ]  # fmt: skip
    scored = scored[export_columns]
    SCORED_PATH.parent.mkdir(parents=True, exist_ok=True)
    scored.to_csv(SCORED_PATH, index=False)

    econ, econ_oof = campaign_economics(scored), campaign_economics(scored_oof)
    METRICS_PATH.write_text(
        json.dumps(
            {"holdout": holdout, "campaign": econ, "campaign_out_of_fold": econ_oof},
            indent=2,
        )
        + "\n"
    )
    print(f"Wrote {SCORED_PATH.relative_to(PROJECT_ROOT)} ({len(scored):,} rows)")
    print_summary(holdout, econ, econ_oof)


if __name__ == "__main__":
    main()
