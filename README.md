# Telco Churn & Next-Best-Offer Analytics

Scores 7,043 telecom customers for churn, assigns each a retention offer, and compares
a targeted campaign with a blanket one. Python produces the scores; Power BI provides
the interactive what-if report. Data: IBM's public Telco Customer Churn dataset.

## Run the pipeline

Built and tested on Python 3.14. On macOS, LightGBM also needs OpenMP:
`brew install libomp`.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python src/fetch_data.py
python src/train_and_score.py
pytest
```

| Path | Purpose |
|---|---|
| `src/fetch_data.py` | Downloads the CSV and verifies its row count and SHA-256 |
| `src/train_and_score.py` | Cleans, trains, calibrates, assigns offers, exports, prints the summary |
| `tests/test_pipeline.py` | Checks the export, calibration, offer rules and campaign arithmetic |
| `data/processed/` | Scored customers (CSV) and metrics (JSON), both committed |
| `powerbi/` | Power Query script, DAX measures and dashboard build guide |

## Check calibration

| Metric (20% hold-out) | Value |
|---|---:|
| ROC-AUC | 0.848 |
| Brier score | 0.135 (0.195 if everyone is given the average churn rate) |
| Mean predicted vs. actual churn | 26.6% vs. 26.5% |

`pytest` also checks calibration within each fifth of customers ranked by risk.

The exported scores come from a model refitted on all customers, so they are in-sample
and slightly optimistic. The summary therefore repeats the campaign on out-of-fold
scores. The result barely moves: $101,407 net value against $101,121.

## Connect Power BI

Follow [powerbi/DASHBOARD_SPEC.md](powerbi/DASHBOARD_SPEC.md). Its last section lists
the figures Power BI should reproduce. The M and DAX were written on macOS and have not
been run in Power BI Desktop, so do that reconciliation before relying on the report.

## How value is calculated

- **Margin at risk** = churn probability x monthly charge x gross margin x months.
- **Saved margin** = min(uplift, churn probability) x monthly charge x gross margin x months.
- **Net value** = saved margin - offer cost.
- **Targeted** = churn probability at or above the threshold, and saved margin above cost.

Uplift is an absolute drop in churn probability: 0.22 means 22 percentage points. It is
capped at the customer's own churn probability, which cannot fall below zero.

Each customer is assigned the eligible offer with the highest net value at a 65% margin
over 12 months. If every eligible offer loses money, they keep the best of them, so the
blanket campaign still covers everyone eligible.

The assignment is fixed in the CSV. Moving the Power BI margin or horizon sliders
revalues the assigned offers but does not choose new ones. To optimise for other
settings, change `GROSS_MARGIN` and `HORIZON_MONTHS` in `src/train_and_score.py`, rerun
it and refresh Power BI.

## Reading the results

At the defaults (zero threshold, 65% margin, 12 months), targeting 3,162 customers nets
$101,121 on a $160,285 budget, a 63.1% return. That is $24,261 more than the blanket
campaign. Three things matter when reading that:

1. **Raising the threshold loses money.** At zero, the ROI test alone decides who is
   targeted. At 0.40 the campaign nets $54,594, less than the blanket campaign's $76,860.
   Uplift does not grow with churn risk, so a threshold mostly removes customers who
   would have been profitable.
2. **The contract upgrade never pays back at the defaults.** It costs 1.80x the monthly
   charge and saves at most 1.716x. The 979 customers assigned it have no better eligible
   offer, and none are targeted. It breaks even at 12.6 months, or at a 68.2% margin.
3. **Longer horizons make a threshold costlier.** At 18 months and a 0.40 threshold, with
   the same assignments, blanket nets $241,063 and targeting nets $129,776.

The uplift figures are assumptions, not estimates from data. Run a randomised holdout
test before committing budget.
