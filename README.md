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
scores. The result barely moves: $9,480 net value against $9,414.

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

Offer rules run in order and the first match wins: contract upgrade, then tech and
security bundle, then auto-pay credit.

## Reading the results

At the defaults (0.40 threshold, 65% margin, 12 months), targeting 438 customers nets
$9,414, against a $7,507 loss for the blanket campaign. Three things drive that result:

1. **The contract upgrade never pays back at the defaults.** It costs 1.80x the monthly
   charge and saves 1.716x. None of the 3,041 customers assigned it are targeted,
   although they hold $712,517 of the $1,085,034 margin at risk. It breaks even at 12.6
   months, or at a 68.2% margin.
2. **Blanket wins at longer horizons.** At 18 months it nets $216,590 against $113,943.
   Uplift does not grow with churn risk, so a probability threshold mostly removes
   customers who would have been profitable. At 12 months, a threshold of zero nets
   $34,088.
3. **Rule order costs money.** Giving each customer at or above the threshold their most
   valuable eligible offer would net $54,594 instead of $9,414.

The uplift figures are assumptions, not estimates from data. Run a randomised holdout
test before committing budget.
