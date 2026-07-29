-- Redshift star schema for EarlyBird mortgage prepayment data.
-- Run this against the earlybird database after cluster creation.
--
-- Design decisions:
--   DISTSTYLE KEY on loan_sequence_number for fact tables so joins
--   between facts and dims co-locate on the same node.
--   SORTKEY on reporting period for time-range queries.
--   Dimension tables use DISTSTYLE ALL (small enough to replicate).

-- Dimensions

CREATE TABLE IF NOT EXISTS dim_loan (
    loan_sequence_number VARCHAR(12) NOT NULL,
    credit_score         INTEGER,
    orig_upb             DECIMAL(12,2),
    orig_ltv             INTEGER,
    orig_cltv            INTEGER,
    orig_dti             INTEGER,
    orig_interest_rate   DECIMAL(6,3),
    orig_loan_term       INTEGER,
    first_payment_date   VARCHAR(6),
    maturity_date        VARCHAR(6),
    channel              VARCHAR(1),
    loan_purpose         VARCHAR(1),
    amortization_type    VARCHAR(5),
    ppm_flag             VARCHAR(1),
    num_units            INTEGER,
    num_borrowers        INTEGER,
    first_time_homebuyer VARCHAR(1),
    mi_pct               INTEGER,
    io_indicator         VARCHAR(1),
    PRIMARY KEY (loan_sequence_number)
)
DISTSTYLE ALL
SORTKEY (loan_sequence_number);

CREATE TABLE IF NOT EXISTS dim_property (
    loan_sequence_number VARCHAR(12) NOT NULL,
    property_state       VARCHAR(2),
    property_type        VARCHAR(2),
    postal_code          VARCHAR(5),
    msa                  VARCHAR(5),
    occupancy_status     VARCHAR(1),
    PRIMARY KEY (loan_sequence_number)
)
DISTSTYLE ALL
SORTKEY (loan_sequence_number);

CREATE TABLE IF NOT EXISTS dim_seller_servicer (
    loan_sequence_number VARCHAR(12) NOT NULL,
    seller_name          VARCHAR(60),
    servicer_name        VARCHAR(60),
    PRIMARY KEY (loan_sequence_number)
)
DISTSTYLE ALL
SORTKEY (loan_sequence_number);

CREATE TABLE IF NOT EXISTS dim_date (
    date_key             VARCHAR(6) NOT NULL,  -- YYYYMM
    calendar_year        INTEGER,
    calendar_month       INTEGER,
    calendar_quarter     INTEGER,
    PRIMARY KEY (date_key)
)
DISTSTYLE ALL
SORTKEY (date_key);

-- Generate dim_date rows for 2019-01 through 2026-12
INSERT INTO dim_date (date_key, calendar_year, calendar_month, calendar_quarter)
SELECT
    TO_CHAR(d, 'YYYYMM') AS date_key,
    EXTRACT(YEAR FROM d)  AS calendar_year,
    EXTRACT(MONTH FROM d) AS calendar_month,
    EXTRACT(QUARTER FROM d) AS calendar_quarter
FROM (
    SELECT DATEADD(MONTH, seq, '2019-01-01'::DATE) AS d
    FROM (SELECT ROW_NUMBER() OVER () - 1 AS seq FROM stl_scan LIMIT 96)
)
WHERE d <= '2026-12-01';

CREATE TABLE IF NOT EXISTS dim_geography (
    state_code   VARCHAR(2) NOT NULL,
    state_name   VARCHAR(30),
    fhfa_division VARCHAR(50),
    PRIMARY KEY (state_code)
)
DISTSTYLE ALL
SORTKEY (state_code);

-- Facts

CREATE TABLE IF NOT EXISTS fact_monthly_performance (
    loan_sequence_number     VARCHAR(12) NOT NULL,
    monthly_reporting_period  VARCHAR(6) NOT NULL,
    current_upb              DECIMAL(12,2),
    delinquency_status       VARCHAR(3),
    delinquency_months       INTEGER,
    loan_age                 INTEGER,
    remaining_months         INTEGER,
    current_interest_rate    DECIMAL(6,3),
    modification_flag        VARCHAR(1),
    zero_balance_code        VARCHAR(2),
    zero_balance_date        VARCHAR(6),
    estimated_ltv            INTEGER,
    interest_bearing_upb     DECIMAL(12,2),
    is_prepaid               INTEGER,
    is_defaulted             INTEGER,
    PRIMARY KEY (loan_sequence_number, monthly_reporting_period)
)
DISTSTYLE KEY
DISTKEY (loan_sequence_number)
SORTKEY (monthly_reporting_period, loan_sequence_number);

CREATE TABLE IF NOT EXISTS fact_loan_features (
    loan_sequence_number     VARCHAR(12) NOT NULL,
    monthly_reporting_period  VARCHAR(6) NOT NULL,
    target_prepaid           INTEGER,
    credit_score             INTEGER,
    credit_bucket            VARCHAR(15),
    orig_upb                 DECIMAL(12,2),
    orig_ltv                 INTEGER,
    orig_cltv                INTEGER,
    orig_dti                 INTEGER,
    orig_interest_rate       DECIMAL(6,3),
    orig_loan_term           INTEGER,
    loan_age                 INTEGER,
    remaining_months         INTEGER,
    current_upb              DECIMAL(12,2),
    current_interest_rate    DECIMAL(6,3),
    delinquency_months       INTEGER,
    rate_incentive           DECIMAL(8,4),
    market_rate_proxy        DECIMAL(6,3),
    burnout_index            INTEGER,
    seasoning_bucket         VARCHAR(10),
    ltv_refreshed            INTEGER,
    has_refi_equity          INTEGER,
    upb_ratio                DECIMAL(8,4),
    channel                  VARCHAR(1),
    loan_purpose             VARCHAR(1),
    occupancy_status         VARCHAR(1),
    property_type            VARCHAR(2),
    property_state           VARCHAR(2),
    num_units                INTEGER,
    num_borrowers            INTEGER,
    first_time_homebuyer     VARCHAR(1),
    mi_pct                   INTEGER,
    PRIMARY KEY (loan_sequence_number, monthly_reporting_period)
)
DISTSTYLE KEY
DISTKEY (loan_sequence_number)
SORTKEY (monthly_reporting_period, loan_sequence_number);

-- Analytical views

CREATE OR REPLACE VIEW v_monthly_prepayment_rate AS
SELECT
    d.calendar_year,
    d.calendar_month,
    COUNT(*) AS active_loans,
    SUM(f.target_prepaid) AS prepayments,
    ROUND(SUM(f.target_prepaid)::FLOAT / COUNT(*) * 100, 4) AS cpr_monthly
FROM fact_loan_features f
JOIN dim_date d ON f.monthly_reporting_period = d.date_key
GROUP BY d.calendar_year, d.calendar_month
ORDER BY d.calendar_year, d.calendar_month;

CREATE OR REPLACE VIEW v_prepayment_by_rate_bucket AS
SELECT
    CASE
        WHEN rate_incentive > 1.0  THEN 'strong_incentive'
        WHEN rate_incentive > 0.5  THEN 'moderate_incentive'
        WHEN rate_incentive > 0.0  THEN 'weak_incentive'
        ELSE 'no_incentive'
    END AS incentive_tier,
    seasoning_bucket,
    COUNT(*) AS loan_months,
    SUM(target_prepaid) AS prepayments,
    ROUND(SUM(target_prepaid)::FLOAT / COUNT(*) * 100, 4) AS prepay_rate
FROM fact_loan_features
GROUP BY 1, 2
ORDER BY 1, 2;