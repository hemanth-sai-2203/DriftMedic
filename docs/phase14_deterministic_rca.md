# DriftMedic — Official Phase 14: Deterministic Root-Cause Analysis

## 1. Overview

Extends `analytics/root_cause/` (preserving all existing explainer/report interfaces) with a deterministic, evidence-driven Root-Cause Analysis engine that fuses:

- **Phase 11** (`analytics/dq_engine/`): deterministic DQ rule results.
- **Phase 12** (`analytics/anomaly_detection/`): statistical anomaly observations (`M1`–`M5`; PSI, robust Median/MAD z-score, two-proportion z-test — not ML).
- **Phase 13** (`analytics/lineage/`): SQLGlot-parsed column-level lineage & blast radius.

No LLM calls, no ground-truth/scenario-ID leakage, and no live database/Neon connections.

## 2. New Modules (`analytics/root_cause/`)

| Module | Purpose |
|---|---|
| `evidence_normalizer.py` | Normalizes Phase 11, 12, and 13 findings into `NormalizedEvidence` while preserving original source IDs and limitations. |
| `ranking.py` | Deterministic candidate generation, heuristic evidence fusion, source-vs-transformation classification, and non-probabilistic confidence rubric (`HIGH`, `MEDIUM`, `LOW`, `INCONCLUSIVE`). |
| `rca_engine.py` | `DeterministicRCAEngine` producing `DeterministicRCAReport` (JSON & Markdown, zero wall-clock timestamps). |

## 3. Documented Heuristic Scoring Weights

- `WEIGHT_DQ_FAILURE = 40` (contract violation evidence; counted once per bucket to avoid correlated double-counting).
- `WEIGHT_STATISTICAL_ANOMALY = 25` (statistical shift evidence).
- `WEIGHT_LINEAGE_CORROBORATION = 20` (verified Phase 13 SQL lineage/blast radius).
- `WEIGHT_CROSS_PHASE_BONUS = 15` (corroboration across ≥2 distinct phases).
- `PENALTY_CONTRADICTION = 15` (overlapping passing DQ rule on the same scope).

Scores are **deterministic heuristic rankings**, never calibrated probabilities.

## 4. Source-vs-Transformation Logic

- `SOURCE_LEVEL`: Deterministic source DQ group failure without downstream-only anomaly.
- `TRANSFORMATION_LEVEL`: Downstream anomaly (e.g., `int_*`, `fct_*`, `marts.*`) without upstream DQ failure. Explicitly notes that **absence of an upstream anomaly is NOT proof that source data is healthy**.
- `BOTH_OR_CASCADE`: Both source DQ failure and statistical anomaly on the same implicated column.
- `INCONCLUSIVE`: Ambiguous, tied, or insufficient evidence.

## 5. CLI Usage

```powershell
python -m analytics.root_cause.cli diagnose --incident-id inc_01 --dq-report dq.json --anomaly-report anom.json --dbt-dir analytics/dbt --json-out rca.json --md-out rca.md
```
