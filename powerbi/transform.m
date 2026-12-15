// =============================================================================
// Telco Churn & Next-Best-Offer: Power Query (M)
//
// This file is one valid M section document holding six queries. Power BI's
// Advanced Editor takes one query at a time, so for each query below:
//   1. Home > Transform data > New Source > Blank Query > Advanced Editor.
//   2. Paste the text between "shared <Name> =" and the closing semicolon
//      (leave out both the "shared <Name> =" part and the semicolon).
//   3. Rename the query to <Name>.
// Create them in the order shown. Turn off "Enable load" for Scored_Source.
//
//   Scored_File_Path   parameter   full path to Scored_Telco_Customers.csv
//   Scored_Source      staging     typed and validated CSV (not loaded)
//   Dim_Customer       dimension   one row per customer
//   Dim_Segment        dimension   Contract x InternetService x Tenure_Bucket
//   Dim_Offer          dimension   one row per next-best-offer
//   Fact_Churn_Score   fact        one row per customer, numeric values and keys
// =============================================================================
section TelcoChurnNBO;

// ----- 1. Parameter: change this to the path on your machine ------------------
shared Scored_File_Path =
    "C:\Projects\telco-churn-nbo\data\processed\Scored_Telco_Customers.csv"
        meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true];

// ----- 2. Staging: load the CSV and enforce types -----------------------------
// Money is typed as Decimal Number, not Fixed Decimal. Fixed Decimal rounds
// intermediate products to 4 places in DAX and would drift from the Python totals.
shared Scored_Source =
    let
        Source = Csv.Document(
            File.Contents(Scored_File_Path),
            [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]
        ),
        Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
        Typed = Table.TransformColumnTypes(
            Headers,
            {
                {"customerID", type text},
                {"gender", type text},
                {"SeniorCitizen", Int64.Type},
                {"Partner", type text},
                {"Dependents", type text},
                {"tenure", Int64.Type},
                {"PhoneService", type text},
                {"MultipleLines", type text},
                {"InternetService", type text},
                {"OnlineSecurity", type text},
                {"OnlineBackup", type text},
                {"DeviceProtection", type text},
                {"TechSupport", type text},
                {"StreamingTV", type text},
                {"StreamingMovies", type text},
                {"Contract", type text},
                {"PaperlessBilling", type text},
                {"PaymentMethod", type text},
                {"MonthlyCharges", type number},
                {"TotalCharges", type number},
                {"Churn", type text},
                {"Tenure_Bucket", type text},
                {"Churn_Prob", type number},
                {"Assigned_NBO", type text},
                {"Offer_Cost", type number},
                {"Expected_Uplift", type number}
            },
            "en-US"
        ),
        WithSegmentKey = Table.AddColumn(
            Typed,
            "SegmentKey",
            each Text.Combine({[Contract], [InternetService], [Tenure_Bucket]}, " | "),
            type text
        ),
        // Stop the refresh rather than load duplicated customers.
        Validated =
            if Table.IsDistinct(WithSegmentKey, {"customerID"}) then
                WithSegmentKey
            else
                error Error.Record("DataQuality", "Duplicate customerID values in the scored CSV")
    in
        Validated;

// ----- 3. Dimension: customer attributes --------------------------------------
shared Dim_Customer =
    let
        Selected = Table.SelectColumns(
            Scored_Source,
            {
                "customerID", "gender", "SeniorCitizen", "Partner", "Dependents", "tenure",
                "PhoneService", "MultipleLines", "OnlineSecurity", "OnlineBackup",
                "DeviceProtection", "TechSupport", "StreamingTV", "StreamingMovies",
                "PaperlessBilling", "PaymentMethod"
            }
        ),
        SeniorAsText = Table.TransformColumns(
            Selected,
            {{"SeniorCitizen", each if _ = 1 then "Yes" else "No", type text}}
        )
    in
        SeniorAsText;

// ----- 4. Dimension: segment --------------------------------------------------
shared Dim_Segment =
    let
        Selected = Table.SelectColumns(
            Scored_Source,
            {"SegmentKey", "Contract", "InternetService", "Tenure_Bucket"}
        ),
        Distinct = Table.Distinct(Selected),
        WithContractSort = Table.AddColumn(
            Distinct,
            "Contract_Sort",
            each if [Contract] = "Month-to-month" then 1 else if [Contract] = "One year" then 2 else 3,
            Int64.Type
        )
    in
        WithContractSort;

// ----- 5. Dimension: offer ----------------------------------------------------
shared Dim_Offer =
    let
        Selected = Table.SelectColumns(Scored_Source, {"Assigned_NBO"}),
        Distinct = Table.Distinct(Selected),
        WithEligible = Table.AddColumn(
            Distinct,
            "Is_Offer",
            each if [Assigned_NBO] = "Low-Touch / No Offer" then 0 else 1,
            Int64.Type
        )
    in
        WithEligible;

// ----- 6. Fact: scores and economics ------------------------------------------
shared Fact_Churn_Score =
    let
        WithActual = Table.AddColumn(
            Scored_Source,
            "Churn_Actual",
            each if [Churn] = "Yes" then 1 else 0,
            Int64.Type
        ),
        Selected = Table.SelectColumns(
            WithActual,
            {
                "customerID", "SegmentKey", "Assigned_NBO", "MonthlyCharges", "TotalCharges",
                "Churn_Actual", "Churn_Prob", "Offer_Cost", "Expected_Uplift"
            }
        )
    in
        Selected;
