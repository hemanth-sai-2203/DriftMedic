# DriftMedic — Phase 9 Fault & Control Scenario Catalogue

**Status:** Phase 9 Closeout Complete (Design & Specification Only — Zero Faults Injected)  
**Canonical Machine-Readable Catalogue:** [`analytics/config/fault_scenarios.yaml`](../analytics/config/fault_scenarios.yaml)  
**Detailed Ground-Truth Reference:** [`docs/fault_scenario_ground_truth.md`](fault_scenario_ground_truth.md)  
**Offline Validator:** [`analytics/validate_fault_scenarios.py`](../analytics/validate_fault_scenarios.py) | **Test Suite:** [`tests/test_fault_scenario_catalogue.py`](../tests/test_fault_scenario_catalogue.py)  
**Approved Source SHA-256:** `bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980`

---

## 1. Observed Clean Baseline vs. Future Fault-Injection Hypotheses

- **Observed Baseline Facts (Verified in `driftmedic_dev`):** `raw.online_retail_ii` holds `1,067,371` rows, `staging.stg_online_retail_ii` holds `1,033,036` rows (`1,003,134` `VALID_SALE`, `17,913` `CANCELLATION_RETURN`, `4,263` `NON_MERCHANDISE_FEE`, `3,393` `INVENTORY_ADJUSTMENT`, `2,563` `ZERO_PRICE_LINE`, `1,620` `ACCOUNTING_ADJUSTMENT`, `150` `ANOMALOUS_RECORD`), `intermediate.int_online_retail_ii__dq_baseline` holds `66` rows (`52` `BASELINE_MATCH`, `13` `INFORMATIONAL`, `1` `DEFERRED`, `0` `BASELINE_DEVIATION`), and `marts.fct_daily_retail_kpis` spans `739` days.
- **Expected Injected-Fault Outcomes (Phase 10+):** All fault mechanics (`F01`–`F14`) and validation oracles describe expected behaviour when executed in **isolated disposable Neon child branches or isolated local fixture copies** during Phase 10+. Neither `driftmedic_dev` nor `production` is ever mutated.

---

## 2. Reference Trading Day (`2011-10-12`, Wednesday)

Verified directly in `marts.fct_daily_retail_kpis` and `staging.stg_online_retail_ii`:
- **Calendar Flags:** `EXPECTED_TRADING_DAY`, `is_full_day_comparable = true`
- **Staged & Sales Volumes:** `2,179` canonical rows; `1,995` `VALID_SALE` lines (100% 2-decimal `price`); `86` invoices; `17,590` gross units sold; `1,592` returned units
- **Financial KPIs (Exact `NUMERIC`):** Gross sales `£30,762.880`, Net sales `£28,056.450`, AIV `£357.707907`, ASP `£1.748885`

---

## 3. Scenario Catalogue Overview (19 Scenarios)

### 14 Fault Scenarios (`F01`–`F14`)

| ID | Scenario Name | Family | Layer | Remediation Mode | Severity |
|---|---|---|---|---|---|
| `F01` | Missing expected source batch | Ingestion and volume | `ingestion` | `RETRY_OR_REPLAY` | `HIGH` |
| `F02` | Partial or truncated source file | Ingestion integrity | `ingestion` | `RETRY_OR_REPLAY` | `CRITICAL` |
| `F03` | Duplicate batch replay with a new batch identity | Ingestion idempotency | `ingestion` | `PATCH_CANDIDATE` | `MEDIUM` |
| `F04` | Breaking schema drift (`InvoiceDate` rename & dropped `Price`) | Schema contract | `source` | `ESCALATE_UPSTREAM` | `CRITICAL` |
| `F05` | Numeric type drift (`Price='TBD'` & `Quantity='1.5'`) | Schema and type validity | `source` | `ESCALATE_UPSTREAM` | `HIGH` |
| `F06` | Customer ID completeness regression (`1,000` NULLs) | Completeness | `raw` | `ESCALATE_UPSTREAM` | `MEDIUM` |
| `F07` | Unknown StockCode leakage into merchandise sales | Classification & semantic validity | `staging` | `PATCH_CANDIDATE` | `HIGH` |
| `F08` | Unit-price scale corruption (`100x` on `2011-10-12`) | Financial transformation integrity | `staging` | `PATCH_CANDIDATE` | `CRITICAL` |
| `F09` | Compensating quantity (`*10`) & price (`/10`) corruption | Financial & distribution anomaly | `staging` | `PATCH_CANDIDATE` | `HIGH` |
| `F10` | SQL join fan-out (`2x` line multiplication) | Transformation regression | `intermediate` | `PATCH_CANDIDATE` | `CRITICAL` |
| `F11` | Over-filtering (`customer_id IS NOT NULL` drops `226,636` rows) | Transformation regression | `intermediate` | `PATCH_CANDIDATE` | `HIGH` |
| `F12` | `InvoiceDate` shift (`+1 day` on `2011-10-12`) | Temporal transformation integrity | `staging` | `PATCH_CANDIDATE` | `HIGH` |
| `F13` | Classification precedence regression (`3,393` write-offs -> `ZERO_PRICE_LINE`) | Deterministic business-rule regression | `staging` | `PATCH_CANDIDATE` | `MEDIUM` |
| `F14` | Delayed ingestion & freshness regression (`16h` vs `4h` SLA) | Freshness & operational monitoring | `replay` | `ESCALATE_UPSTREAM` | `MEDIUM` |

### 5 Legitimate-Behaviour Control Scenarios (`C01`–`C05`)

| ID | Scenario Name | Layer | Remediation Mode | Severity | Control Purpose |
|---|---|---|---|---|---|
| `C01` | Expected `Customer ID` missingness (`22.77%` raw) | `raw` | `NO_ACTION_EXPECTED` | `LOW` | Prevent false alerts on normal guest checkouts & seasonal wave (`14.6%–37.9%`) |
| `C02` | Legitimate cancellation returns & inventory adjustments | `staging` | `NO_ACTION_EXPECTED` | `LOW` | Prevent `17,913` returns & `3,393` `INVENTORY_ADJUSTMENT` rows from triggering invalid-quantity alerts |
| `C03` | Legitimate repeated `(Invoice, StockCode)` lines | `staging` | `NO_ACTION_EXPECTED` | `LOW` | Prevent `11,162` original pairs (`11,165` normalized) from being treated as exact duplicates or deleted |
| `C04` | Legitimate non-trading closures & special Saturday (`2009-12-05`) | `mart` | `NO_ACTION_EXPECTED` | `LOW` | Prevent false `MISSING_BATCH` alerts on `135` closures while keeping `2009-12-05` active |
| `C05` | Partial dataset-boundary day (`2011-12-09`) | `mart` | `NO_ACTION_EXPECTED` | `LOW` | Preserve `£198,094.640` partial-day KPIs without full-day volume-drop false positives (`is_full_day_comparable = false`) |

---

## 4. Nine-Group DQ Metric Coverage Matrix

Every approved DQ metric group (Phase 8) has explicit, machine-verifiable scenario coverage in `analytics/config/fault_scenarios.yaml`:

| Group # | Metric Group ID | Status | Fault Coverage | Control Coverage |
|---:|---|---|---|---|
| `1` | `GROUP_1_COLUMN_NULL_RATES` | `MEASURED` | `F06` | `C01` |
| `2` | `GROUP_2_EXACT_AND_OVERLAP_DUPLICATES` | `MEASURED` | `F03` | — |
| `3` | `GROUP_3_REPEATED_INVOICE_STOCKCODE` | `MEASURED` | `F10` | `C03` |
| `4` | `GROUP_4_INVALID_QUANTITY` | `MEASURED` | `F05`, `F09`, `F13` | `C02` |
| `5` | `GROUP_5_INVALID_PRICE` | `MEASURED` | `F05`, `F08`, `F09` | — |
| `6` | `GROUP_6_INVALID_DATE_AND_ID_FORMATS` | `MEASURED` | `F06`, `F07`, `F12` | — |
| `7` | `GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY` | `MEASURED` | `F04` | — |
| `8` | `GROUP_8_VOLUME_AND_MISSING_BATCH` | `MEASURED` | `F01`, `F02`, `F03`, `F04`, `F10`, `F11`, `F12` | `C04`, `C05` |
| `9` | `GROUP_9_SIMULATED_FRESHNESS` | `DEFERRED` | `F01`, `F14` | — |

---

## 5. Remediation Modes, Reproducibility & Isolation Rules

- **Remediation Modes:**
  - `PATCH_CANDIDATE`: Automated SQL/dbt or Python logic patch is plausible **only** after branch-isolated testing and human approval (`F03`, `F07`–`F13`).
  - `ESCALATE_UPSTREAM`: Upstream source schema, serialization, customer attribution, or transport SLA requires external coordination (`F04`, `F05`, `F06`, `F14`).
  - `RETRY_OR_REPLAY`: Missing or truncated batch delivery requires controlled retry or clean source re-extraction (`F01`, `F02`).
  - `NO_ACTION_EXPECTED`: Verified legitimate source or calendar behaviour (`C01`–`C05`).
- **Reproducibility:** Every `DETERMINISTIC_SUBSET` scenario declares exact `source_relation`, `filter_conditions`, `ordering_key`, `expected_selected_count`, `tie_breaker`, and `eligibility_and_safety_constraints`; full-slice and schema-level scenarios explicitly declare `FULL_SLICE`, `SCHEMA_LEVEL`, or `BASELINE_FULL_POPULATION`.
- **Isolation Policy:** Every scenario sets `isolated_branch_or_copy_only: true` and `mutates_production_or_clean_dev: false`. Neither `driftmedic_dev`, `production`, `data/raw/online_retail_II.xlsx`, nor Phase 3 raw landing artifacts may ever be mutated during fault testing.

---

## 6. F14 Simulated-Ingestion Metadata Contract

Static UCI Online Retail II ends in December 2011 and contains no real-time arrival timestamps. For Phase 10+ replay (`F14`), simulated ingestion metadata tracks:
`replay_batch_id` (`TEXT`), `event_window_start_utc` (`TIMESTAMP`), `event_window_end_utc` (`TIMESTAMP`), `expected_arrival_utc` (`TIMESTAMPTZ`), `simulated_ingested_at_utc` (`TIMESTAMPTZ`), `batch_delivery_status` (`ON_TIME | DELAYED | MISSING`), `sla_threshold_hours` (`NUMERIC(10,2)` = `4.00`), `ingestion_delay_hours` (`NUMERIC(10,2)` = `16.00` in F14), and `event_to_ingestion_lag_hours` (`NUMERIC(10,2)`). Simulated replay timing must never be conflated with historical `invoice_date` or warehouse `loaded_at_utc`.
