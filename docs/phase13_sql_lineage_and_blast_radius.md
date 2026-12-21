# DriftMedic — Official Phase 13: SQL Analysis, Column Lineage & Blast-Radius Engine

## 1. Overview

`analytics/lineage/` is a deterministic, offline SQL analysis and column-level lineage engine built with **SQLGlot `30.41.0`** (`postgres` dialect). It inspects the real dbt SQL models under `analytics/dbt/models/`, resolves dbt `ref()`/`source()`/`var()` constructs, builds model-level and column-level dependency graphs, and calculates deterministic downstream blast radius.

No live Neon connection, PostgreSQL database, or dbt execution is required.

## 2. Package Layout (`analytics/lineage/`)

| Module | Purpose |
|---|---|
| `models.py` | `ModelNode`, `ColumnNode`, `ModelEdge`, `ColumnEdge`, `Diagnostic`, `BlastRadiusResult`, `LineageProjectGraph`, `EvidenceKind`, `MappingType` |
| `dbt_resolver.py` | Offline dbt project loader (`dbt_project.yml`, `sources.yml`, `seeds/*.csv` headers) and deterministic Jinja preprocessor (`config`, `ref`, `source`, `var`) |
| `sql_parser.py` | SQLGlot (`postgres`) AST parser with explicit `SQL_PARSE_ERROR` / `EMPTY_SQL` diagnostics |
| `column_lineage.py` | Recursive AST column lineage extractor supporting CTEs, nested subqueries, joins, `UNION`/`UNION ALL`, aggregations, `CASE`, `FILTER`, `OVER`, wildcard expansion (`*` / `alias.*`), and table-valued functions (`generate_series`) |
| `graph.py` | Topological model ordering, model- and column-level graph builder, cycle-safe BFS upstream/downstream traversal |
| `blast_radius.py` | Deterministic direct vs. transitive downstream impact analysis with deduplicated counts and explicit unresolved-edge limitations |
| `report.py` | Deterministic JSON serialization (no wall-clock timestamps) and Markdown summary renderer |
| `cli.py` | Offline CLI: `build`, `summary`, `inspect`, `blast-radius`, `export` |

## 3. Verified Real-Project Coverage (`analytics/dbt/`)

- **dbt models discovered:** `9` (`9` `PARSED`, `0` `PARTIAL`, `0` `FAILED`, `0` diagnostics)
- **Sources / Seeds:** `3` / `4` (`16` total relations)
- **Model edges:** `20`
- **Column nodes / Column edges:** `176` / `225`
- **Blast radius example (`raw.online_retail_ii.quantity`):** `7` affected models, `31` distinct affected columns (`3` direct, `28` transitive).

## 4. Supported vs. Partially Supported / Unsupported Constructs

- **Supported:** `SELECT`, aliases, derived expressions, `CASE`, `CAST`/`::`, `COALESCE`/`NULLIF`, `COUNT(*)`, `FILTER (WHERE ...)`, window functions (`OVER`), CTE chains, nested subqueries, joins, `UNION`/`UNION ALL`, `SELECT *`/`alias.*` expansion (when upstream schema is known), dbt `config()`, `ref()`, `source()`, `var()`.
- **Partially supported / flagged explicitly:** Wildcards against unknown external schemas (`WILDCARD_UNRESOLVED` / `PARTIALLY_RESOLVED`), table-valued functions (`generate_series`, flagged `INFO`), arbitrary dbt macros/control-flow Jinja (`UNSUPPORTED_JINJA_CONSTRUCT`).
- **Not performed:** Live dbt compilation, database execution, or Phase 14 deterministic RCA ranking.

## 5. CLI Usage

```powershell
python -m analytics.lineage.cli summary
python -m analytics.lineage.cli inspect --model fct_daily_retail_kpis --column net_merchandise_sales
python -m analytics.lineage.cli blast-radius --relation raw.online_retail_ii --column quantity
python -m analytics.lineage.cli export --output data/processed/lineage/project_lineage.json
```

## 6. Relationship to Existing `analytics/root_cause/lineage.py`

The earlier static monitor-to-table mapping in `analytics/root_cause/lineage.py` is preserved untouched so existing Phase 13–18 tests remain intact. Phase 14 (Deterministic Root-Cause Analysis) should consume `analytics/lineage/` directly for automated SQL-parsed lineage and blast-radius evidence.
