# Data Dictionary

Field reference for the Freddie Mac Single-Family Loan-Level Dataset
(Standard Dataset, January 2026 User Guide).

## Origination file (32 columns, pipe-delimited)

| # | Field | Type | Description |
|---|---|---|---|
| 1 | credit_score | int | Borrower FICO at origination (300-850, 9999 = N/A) |
| 2 | first_payment_date | string | First scheduled payment (YYYYMM) |
| 3 | first_time_homebuyer | string | Y/N/9 |
| 4 | maturity_date | string | Final payment date (YYYYMM) |
| 5 | msa | string | Metropolitan Statistical Area code (5-digit, null if rural) |
| 6 | mi_pct | int | Mortgage insurance percentage (0 = none, 999 = N/A) |
| 7 | num_units | int | Property units (1-4, 99 = N/A) |
| 8 | occupancy_status | string | P = primary, I = investment, S = second home |
| 9 | orig_cltv | int | Combined loan-to-value at origination (999 = N/A) |
| 10 | orig_dti | int | Debt-to-income ratio (999 = N/A) |
| 11 | orig_upb | float | Original unpaid principal balance (rounded to $1K) |
| 12 | orig_ltv | int | Loan-to-value at origination (999 = N/A) |
| 13 | orig_interest_rate | float | Note rate at origination |
| 14 | channel | string | R = retail, B = broker, C = correspondent, T = TPO |
| 15 | ppm_flag | string | Prepayment penalty mortgage (Y/N) |
| 16 | amortization_type | string | FRM or ARM |
| 17 | property_state | string | Two-letter state code |
| 18 | property_type | string | SF/CO/PU/MH/CP |
| 19 | postal_code | string | 3-digit zip prefix (stored as ###00 in spec) |
| 20 | loan_sequence_number | string | Unique loan identifier (PYYQnXXXXXXX) |
| 21 | loan_purpose | string | P = purchase, C = cash-out refi, N = no cash-out refi |
| 22 | orig_loan_term | int | Months from first payment to maturity |
| 23 | num_borrowers | int | Count of borrowers on the note (99 = N/A) |
| 24 | seller_name | string | Selling entity (aggregated to "Other Sellers" if < 1% UPB) |
| 25 | servicer_name | string | Current servicer (aggregated to "Other Servicers" if < 1% UPB) |
| 26 | super_conforming_flag | string | Y if above standard conforming limits |
| 27 | pre_relief_refi_seq | string | Links Relief Refinance loans to their predecessor |
| 28 | special_eligibility_program | string | H = Home Possible, F = HFA Advantage, R = Refi Possible |
| 29 | relief_refinance_indicator | string | Y = Relief Refinance loan |
| 30 | property_valuation_method | int | 1 = ACE, 2 = appraisal, 3 = other, 4 = ACE+PDR |
| 31 | io_indicator | string | Y/N for interest-only |
| 32 | mi_cancellation_indicator | string | Y = MI cancelled post-purchase |

## Monthly performance file (32 columns, pipe-delimited)

| # | Field | Type | Description |
|---|---|---|---|
| 1 | loan_sequence_number | string | Matches origination file |
| 2 | monthly_reporting_period | string | As-of month (YYYYMM) |
| 3 | current_upb | float | Ending balance for the period |
| 4 | delinquency_status | string | 0 = current, 1 = 30 days, 2 = 60 days, RA = REO |
| 5 | loan_age | int | Months since origination (resets on modification) |
| 6 | remaining_months | int | Months to maturity |
| 7 | defect_settlement_date | string | Date defect was confirmed (YYYYMM) |
| 8 | modification_flag | string | Y = modified this period, P = previously modified |
| 9 | zero_balance_code | string | 01 = prepaid, 02 = third party sale, 03 = short sale, 09 = REO |
| 10 | zero_balance_date | string | Date of termination event (YYYYMM) |
| 11 | current_interest_rate | float | May differ from origination rate after modification |
| 12 | current_non_interest_bearing_upb | float | Deferred principal from modification |
| 13 | ddlpi | string | Due date of last paid installment (YYYYMM) |
| 14 | mi_recoveries | float | Insurance proceeds after default |
| 15 | net_sale_proceeds | string | Amount from property disposition (U = unknown) |
| 16 | non_mi_recoveries | float | Non-insurance recovery proceeds |
| 17 | total_expenses | float | Aggregate disposition expenses |
| 18 | legal_costs | float | Legal costs associated with disposition |
| 19 | maintenance_costs | float | Property maintenance and preservation |
| 20 | taxes_and_insurance | float | Tax and insurance costs during disposition |
| 21 | misc_expenses | float | Other disposition expenses |
| 22 | actual_loss | float | Computed loss at disposition |
| 23 | cumulative_modification_cost | float | Total modification cost since first mod |
| 24 | step_modification_flag | string | Y if modification includes a step rate |
| 25 | payment_deferral_flag | string | Y = current period, P = prior period deferral |
| 26 | estimated_ltv | int | AVM-based current LTV (999 = unknown, available from April 2017) |
| 27 | zero_balance_removal_upb | float | UPB immediately before termination |
| 28 | delinquent_accrued_interest | float | Interest owed at default |
| 29 | delinquency_due_to_disaster | string | Y if disaster-related |
| 30 | borrower_assistance_status | string | F = forbearance, R = repayment, T = trial |
| 31 | current_month_mod_cost | float | This month's modification cost |
| 32 | interest_bearing_upb | float | Amortizing portion of the balance |

## Zero balance codes (termination events)

| Code | Meaning | Priority |
|---|---|---|
| 01 | Prepaid or matured (voluntary payoff) | 7 (lowest) |
| 02 | Third party sale (foreclosure auction) | 6 |
| 03 | Short sale or charge off | 5 |
| 09 | REO disposition | 3 |
| 15 | Whole loan sale | 1 (highest) |
| 16 | Reperforming loan securitization | 2 |
| 96 | Defect prior to property disposition | 4 |

For this project, code 01 is the prepayment target. Codes 02, 03, 09, 15, 16
are treated as default/loss events and excluded from the training set.

## Sentinel values

| Value | Fields | Meaning |
|---|---|---|
| 9999 | credit_score | Not available |
| 999 | orig_dti, orig_ltv, orig_cltv, mi_pct, estimated_ltv | Not available |
| 99 | num_units, num_borrowers | Not available |
| 9 | first_time_homebuyer, occupancy_status, channel, loan_purpose | Not available |

Source: [Freddie Mac SFLLD User Guide](https://www.freddiemac.com/fmac-resources/research/pdf/user_guide.pdf) (January 2026)