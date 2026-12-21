# DriftMedic — Phase 13 Anomaly Root-Cause Analysis and Data Lineage

**Package:** `analytics/root_cause/` (`ROOT_CAUSE_ENGINE_VERSION = 1.0.0`)  
**Default Output Root:** `data/processed/root_cause_reports/` (gitignored via `data/processed/*`)  
**Scope:** Offline, deterministic, evidence-based anomaly explanations and source-to-monitor data lineage (no automated remediation, no agents, no live DB calls).

---

## 1. Architecture

```text
analytics/root_cause/
  __init__.py      # Public exports
  models.py        # FindingCertainty, LineageNode, LineageEdge, LineageGraph, RootCauseExplanation, InvestigationReport
  lineage.py       # Verified source -> extraction -> raw -> staging -> intermediate/mart -> monitor lineage
  explainer.py     # Deterministic non-speculative explainers for M1–M5
  reports.py       # Deterministic JSON + Markdown writer, validator, comparator
  analyzer.py      # RootCauseAnalyzer consuming Phase 12 evaluation reports
  cli.py           # CLI: analyze-report, lineage, show, list, validate, compare
```

---

## 2. Epistemic Certainty Levels (No Speculative Causal Claims)

Every explanation explicitly separates:
- `DIRECTLY_OBSERVED_EVIDENCE` — exact counts, summaries, sample sizes, scores, and thresholds from Phase 12.
- `STATISTICALLY_SUPPORTED_EXPLANATION` — factual description of how observed metrics diverged from baseline.
- `POSSIBLE_CONTRIBUTING_FACTOR` — plausible business or technical hypotheses (explicitly non-causal).
- `UNKNOWN_OR_UNVERIFIED` — explicit gaps that cannot be proven from statistical metrics alone.

---

## 3. Data Lineage Representation

Tracks exact repository components:
`data/raw/online_retail_II.xlsx` → `analytics/ingest_online_retail_ii.py` → `raw.online_retail_ii` → `stg_online_retail_ii__source_audit` → `stg_online_retail_ii` → (`int_online_retail_ii__invoice_metrics` / `int_online_retail_ii__daily_kpi_components` / `marts.fct_daily_retail_kpis`) → `M1..M5`.

Unverified external segments (e.g., upstream ERP/POS system prior to UCI Excel export, or unmapped monitor IDs) are explicitly flagged `verified=False`, `availability="UNAVAILABLE"`.

---

## 4. CLI Usage

```bash
python -m analytics.root_cause.cli analyze-report <phase12_report.json>
python -m analytics.root_cause.cli lineage M4_WEEKDAY_ROBUST_KPI gross_merchandise_sales
python -m analytics.root_cause.cli list
python -m analytics.root_cause.cli show <investigation_id>
python -m analytics.root_cause.cli validate <investigation_id>
python -m analytics.root_cause.cli compare <id_1> <id_2>
```

---

## 5. Limitations
- Explanations describe observed evidence and plausible contributing factors; they do **not** claim confirmed causal attribution without deterministic/upstream verification.
- Automated remediation and patching are strictly deferred to **Phase 14+**.
