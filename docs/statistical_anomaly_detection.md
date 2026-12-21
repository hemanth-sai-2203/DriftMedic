# DriftMedic — Phase 12 Statistical Anomaly Detection

**Package:** `analytics/anomaly_detection/` (`ANOMALY_ENGINE_VERSION = 1.0.0`, `CALIBRATION_VERSION = 1.0.0`)  
**Default Output Root:** `data/processed/anomaly_evaluations/` (gitignored via `data/processed/*`)  
**Scope:** Explainable, CPU-friendly statistical monitoring complementing Phase 11 deterministic DQ rules (zero deep learning, zero GPU, zero root-cause claims).

---

## 1. Architecture & Five Approved Monitoring Families

1. **`M1_INVOICE_REVENUE_DISTRIBUTION`:** Invoice-level revenue (`VALID_SALE` aggregated by `invoice_normalized` in exact `Decimal`), median/p90/p95/p99/max, top-1 invoice share, and **PSI** (`epsilon = 1e-6`, `10` quantile bins).
2. **`M2_QUANTITY_DISTRIBUTION`:** `VALID_SALE` transaction-line quantities (returns and write-offs excluded), empirical quantiles, and **PSI**.
3. **`M3_UNIT_PRICE_DISTRIBUTION`:** `VALID_SALE` unit prices (malformed values excluded and counted explicitly, never coerced to `0`), empirical quantiles, and **PSI**.
4. **`M4_WEEKDAY_ROBUST_KPI`:** Weekday-aware **Median / MAD** robust standardized deviation (`0.67448975 * (x - median) / MAD`, IQR fallback if `MAD == 0`, threshold `|z| >= 3.5`) across the 7 comparable daily KPIs (`gross_merchandise_sales`, `net_merchandise_sales`, `invoice_count`, `transaction_line_count`, `gross_quantity_sold`, `average_invoice_value`, `average_selling_price`).
5. **`M5_CUSTOMER_ID_NULL_RATE`:** Canonical `Customer ID` NULL-rate **two-proportion z-test** (`|z| >= 3.5`) comparing observed proportions against causal baseline (~`22.76%`).

---

## 2. Temporal Splitting, Calibration & Anti-Leakage Guarantees

- **Chronological split:** Training/calibration = **`2009-12-01`..`2011-06-30`**; evaluation/backtest = **`2011-07-01`..`2011-12-08`**. Partial boundary day `2011-12-09` (`is_full_day_comparable = false`) and all `135` closed days are excluded.
- **No future leakage:** `causal_weekday_history` enforces `date_day < target_date`.
- **Small-sample protection:** Weekday minimum = `10` observations; distribution minimum = `100` observations (`INSUFFICIENT_DATA` otherwise).
- **No ground-truth leakage:** Adapters strip all Phase 9 expectation fields; monitors never branch on `scenario_id`.
- **Multiple comparisons:** Bonferroni awareness across 7 simultaneous daily KPIs is explicitly recorded in calibration metadata; robust z-scores are **not** interpreted as calibrated probabilities.

---

## 3. CLI Usage

```bash
python -m analytics.anomaly_detection.cli calibrate
python -m analytics.anomaly_detection.cli evaluate-baseline
python -m analytics.anomaly_detection.cli evaluate-run <run_id>
python -m analytics.anomaly_detection.cli evaluate-artifact <path>
python -m analytics.anomaly_detection.cli backtest
python -m analytics.anomaly_detection.cli list
python -m analytics.anomaly_detection.cli show <evaluation_id>
python -m analytics.anomaly_detection.cli validate <evaluation_id>
python -m analytics.anomaly_detection.cli compare <id_1> <id_2>
```

---

## 4. Phase 11 Integration & Limitations

- Statistical anomalies **never** suppress or replace Phase 11 deterministic DQ failures, and never claim confirmed root cause (deferred to Phases 13–14).
- Synthetic fault-injection detections reflect controlled experiments, not real-world production precision/recall.
- Known seasonal `Customer ID` missingness waves (`14.6%–37.9%`) and holiday retail spikes can trigger statistical deviations on clean archive data.
