# Dashboard build guide

How to turn `transform.m` and `measures.dax` into a one-page executive report.
You need Power BI Desktop (Windows) and `data/processed/Scored_Telco_Customers.csv`.

## 1. Load the data

1. Turn off **File > Options and settings > Options > Current File > Data Load >
   Autodetect new relationships after data is loaded**.
2. Open **Home > Transform data**. For each query in `transform.m`, in order, add a
   **Blank Query**, open **Advanced Editor**, and paste the text between
   `shared <Name> =` and the closing semicolon. Rename the query to `<Name>`.
3. Set `Scored_File_Path` to the CSV's full path on your machine.
4. Right-click `Scored_Source` and clear **Enable load**.
5. Select **Close & Apply**. `Fact_Churn_Score` and `Dim_Customer` should each have
   7,043 rows, and `Dim_Offer` should have 4.

## 2. Build the model

Create these relationships in Model view. All are active, with a single
cross-filter direction from dimension to fact.

| Fact column | Dimension column | Cardinality |
|---|---|---|
| `Fact_Churn_Score[customerID]` | `Dim_Customer[customerID]` | Many to one |
| `Fact_Churn_Score[SegmentKey]` | `Dim_Segment[SegmentKey]` | Many to one |
| `Fact_Churn_Score[Assigned_NBO]` | `Dim_Offer[Assigned_NBO]` | Many to one |

Power BI suggests one-to-one for `customerID` because it is unique on both sides.
Change it to many-to-one.

Then:

- Sort `Dim_Segment[Contract]` by `Contract_Sort`.
- Hide `SegmentKey`, `Contract_Sort`, and the fact table's `customerID` and
  `Assigned_NBO`, so that visuals use the dimension columns.

## 3. Add What-If parameters

Use **Modeling > New parameter > Numeric range**, with **Add slicer to this page**
ticked.

| Name | Type | Min | Max | Increment | Default |
|---|---|---|---|---|---|
| `Propensity Threshold` | Decimal number | 0 | 1 | 0.01 | 0.00 |
| `Gross Margin %` | Decimal number | 0.10 | 0.90 | 0.01 | 0.65 |
| `Horizon Months` | Whole number | 6 | 24 | 1 | 12 |

Power BI creates a table and a `... Value` measure for each. Replace each generated
measure with the version in `measures.dax`.

## 4. Add the measures

1. Use **Home > Enter data** to create an empty table named `_Measures`.
2. Add each `[MEASURE]` from sections 2 to 5 of `measures.dax`, one at a time and in
   order. Set the format given in its comment.
3. Add the `Value Bridge` table with **Modeling > New table**. Sort `Step` by
   `Step_Sort`, and create no relationships to it.

## 5. Lay out the page

Canvas: 1280 x 720. Positions are x, y, width, height in pixels.

| Zone | Visual | Position |
|---|---|---|
| 1. KPI ribbon | Six cards | 16, 16, 1248, 96 |
| 2. Slicer panel | Three sliders, four dropdowns | 16, 128, 216, 576 |
| 3. Segment matrix | Matrix | 248, 128, 1016, 268 |
| 4. Campaign analysis | Scatter plot | 248, 412, 500, 292 |
| 4. Campaign analysis | Waterfall chart | 764, 412, 500, 292 |

### Zone 1: KPI ribbon

Cards, left to right: `Expected Margin at Risk`, `Targeted Customer Count`,
`Campaign Budget`, `Targeted Net Value`, `Incremental Value vs Blanket`,
`Campaign ROI %`.

### Zone 2: Slicer panel

- Sliders: `Propensity Threshold`, `Gross Margin %`, `Horizon Months`. Set each to
  **Single value**.
- Dropdowns: `Dim_Segment[Contract]`, `Dim_Segment[InternetService]`,
  `Dim_Segment[Tenure_Bucket]`, `Dim_Offer[Assigned_NBO]`.

### Zone 3: Segment matrix

- **Rows:** `Contract`, then `InternetService`.
- **Columns:** `Tenure_Bucket`.
- **Values:** `Expected Margin at Risk`, `Average Churn Probability`,
  `Targeted Net Value`.
- Apply a white-to-red background scale to `Average Churn Probability`, and data bars
  to `Expected Margin at Risk`.

### Zone 4: Quadrant scatter plot

- **Values:** `Dim_Customer[customerID]`.
- **X axis:** `Fact_Churn_Score[Churn_Prob]` (average), range 0 to 1.
- **Y axis:** `Fact_Churn_Score[MonthlyCharges]` (average), range 0 to 120.
- **Marker colour:** leave Legend empty and use **Format > Markers > Color > fx >
  Field value > `Target Colour`**. Red customers are targeted.
- **Number of data points:** 10,000. The default is lower and would show a sample.
- **Quadrant lines** (Analytics pane): an average line on each axis.
- **Threshold line** (Analytics pane): an X-axis constant line set with **fx** to
  `Propensity Threshold Value`. At the default of 0.00 it sits on the left edge. If your
  version has no **fx** option there, enter the value by hand when the threshold changes.

| | Below-average risk | Above-average risk |
|---|---|---|
| **Above-average charges** | Protect: high value, low risk | **Act first** |
| **Below-average charges** | Leave alone | Low-cost offers only |

### Zone 4: Waterfall, blanket to targeted

- **Category:** `Value Bridge[Step]`, sorted ascending by `Step_Sort`.
- **Y axis:** `Value Bridge Amount`.
- The automatic **Total** bar equals `Targeted Net Value`.
- Title: `From blanket to targeted net value`.

A "Drop" bar rises when the customers it removes were losing money, and falls when
they were profitable. A falling "below threshold" bar means the threshold is too high.

## 6. Reconcile with Python

Clear all dropdown slicers, set the sliders, and compare. Everything should match to
the cent.

| Measure | 0.00 / 65% / 12 months (defaults) | 0.40 / 65% / 12 months | 0.40 / 65% / 18 months |
|---|---:|---:|---:|
| Expected Margin at Risk | $1,085,033.56 | $1,085,033.56 | $1,627,550.35 |
| Targeted Customer Count | 3,162 | 1,702 | 1,797 |
| Campaign Budget | $160,285.00 | $89,660.00 | $96,871.43 |
| Campaign ROI % | 63.1% | 60.9% | 134.0% |
| Targeted Net Value | $101,121.44 | $54,594.49 | $129,776.18 |
| Blanket Net Value | $76,860.21 | $76,860.21 | $241,063.26 |
| Incremental Value vs Blanket | $24,261.23 | -$22,265.71 | -$111,287.08 |

If the totals are slightly off, check that `MonthlyCharges` and `Offer_Cost` are
Decimal Number and not Fixed Decimal Number.

Incremental value is negative at a 0.40 threshold. That is a finding, not an error: see
"Reading the results" in the [README](../README.md). Offers stay as assigned in the CSV
when the margin or horizon slider moves.
