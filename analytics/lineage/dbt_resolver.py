"""Deterministic offline dbt project discovery and Jinja preprocessing."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from analytics.lineage.models import Diagnostic, DiagnosticSeverity, EvidenceKind

_CONFIG_RE = re.compile(r"\{\{-?\s*config\s*\(.*?\)\s*-?\}\}", re.DOTALL | re.IGNORECASE)
_REF_RE = re.compile(
    r"\{\{-?\s*ref\s*\(\s*['\"]([^'\"]+)['\"]\s*\)\s*-?\}\}", re.IGNORECASE
)
_SOURCE_RE = re.compile(
    r"\{\{-?\s*source\s*\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)\s*-?\}\}",
    re.IGNORECASE,
)
_VAR_RE = re.compile(
    r"\{\{-?\s*var\s*\(\s*['\"]([^'\"]+)['\"](?:\s*,\s*['\"]([^'\"]*)['\"])?\s*\)\s*-?\}\}",
    re.IGNORECASE,
)
_ANY_JINJA_RE = re.compile(r"(\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\})", re.DOTALL)


@dataclass(frozen=True)
class SourceMetadata:
    source_name: str
    table_name: str
    schema: str
    columns: tuple[str, ...]

    @property
    def qualified_name(self) -> str:
        return f"{self.schema}.{self.table_name}"


@dataclass(frozen=True)
class SeedMetadata:
    name: str
    path: Path
    columns: tuple[str, ...]


@dataclass(frozen=True)
class ResolvedDbtModel:
    name: str
    layer: str
    path: Path
    raw_sql: str
    resolved_sql: str
    materialization: str | None
    refs: tuple[str, ...]
    sources: tuple[tuple[str, str], ...]  # (source_name, table_name)
    diagnostics: tuple[Diagnostic, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class DbtProjectContext:
    project_name: str
    project_dir: Path
    vars: dict[str, Any]
    sources: dict[tuple[str, str], SourceMetadata]
    seeds: dict[str, SeedMetadata]
    models: dict[str, ResolvedDbtModel]


def _extract_materialization(raw_sql: str) -> str | None:
    m = _CONFIG_RE.search(raw_sql)
    if not m:
        return None
    mat = re.search(r"materialized\s*=\s*['\"]([a-zA-Z_]+)['\"]", m.group(0))
    return mat.group(1).lower() if mat else None


def _load_sources(models_dir: Path) -> dict[tuple[str, str], SourceMetadata]:
    out: dict[tuple[str, str], SourceMetadata] = {}
    for yml_path in sorted(models_dir.rglob("*.yml")):
        data = yaml.safe_load(yml_path.read_text(encoding="utf-8")) or {}
        for src in data.get("sources") or []:
            src_name = str(src["name"])
            schema = str(src.get("schema", src_name))
            for tbl in src.get("tables") or []:
                tbl_name = str(tbl["name"])
                cols = tuple(str(c["name"]) for c in (tbl.get("columns") or []) if "name" in c)
                out[(src_name, tbl_name)] = SourceMetadata(
                    source_name=src_name,
                    table_name=tbl_name,
                    schema=schema,
                    columns=cols,
                )
    return out


def _load_seeds(seeds_dir: Path) -> dict[str, SeedMetadata]:
    out: dict[str, SeedMetadata] = {}
    if not seeds_dir.is_dir():
        return out
    for csv_path in sorted(seeds_dir.glob("*.csv")):
        with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.reader(fh)
            header = next(reader, [])
        cols = tuple(c.strip() for c in header if c.strip())
        out[csv_path.stem] = SeedMetadata(name=csv_path.stem, path=csv_path, columns=cols)
    return out


def resolve_dbt_jinja(
    *,
    model_name: str,
    raw_sql: str,
    dbt_vars: dict[str, Any],
    sources: dict[tuple[str, str], SourceMetadata],
) -> tuple[str, tuple[str, ...], tuple[tuple[str, str], ...], tuple[Diagnostic, ...]]:
    """Deterministically preprocess dbt Jinja into parseable SQL with explicit diagnostics."""
    refs: list[str] = []
    src_refs: list[tuple[str, str]] = []
    diagnostics: list[Diagnostic] = []

    sql = _CONFIG_RE.sub("", raw_sql)

    def _sub_source(match: re.Match[str]) -> str:
        sname, tname = match.group(1), match.group(2)
        src_refs.append((sname, tname))
        meta = sources.get((sname, tname))
        if meta is None:
            diagnostics.append(
                Diagnostic(
                    model_name=model_name,
                    severity=DiagnosticSeverity.WARNING,
                    evidence_kind=EvidenceKind.UNRESOLVED,
                    code="UNRESOLVED_DBT_SOURCE",
                    message=f"source('{sname}', '{tname}') not declared in sources YAML.",
                )
            )
            return f"{sname}.{tname}"
        return meta.qualified_name

    def _sub_ref(match: re.Match[str]) -> str:
        target = match.group(1)
        refs.append(target)
        return target

    def _sub_var(match: re.Match[str]) -> str:
        key, default = match.group(1), match.group(2)
        if key in dbt_vars:
            return str(dbt_vars[key])
        if default is not None:
            return default
        diagnostics.append(
            Diagnostic(
                model_name=model_name,
                severity=DiagnosticSeverity.WARNING,
                evidence_kind=EvidenceKind.UNRESOLVED,
                code="UNRESOLVED_DBT_VAR",
                message=f"dbt var('{key}') not found in dbt_project.yml.",
            )
        )
        return f"__unresolved_var_{key}__"

    sql = _SOURCE_RE.sub(_sub_source, sql)
    sql = _REF_RE.sub(_sub_ref, sql)
    sql = _VAR_RE.sub(_sub_var, sql)

    # Flag any remaining unhandled Jinja constructs (macros, control flow, etc.)
    for leftover in _ANY_JINJA_RE.findall(sql):
        if leftover.startswith("{#"):
            continue
        diagnostics.append(
            Diagnostic(
                model_name=model_name,
                severity=DiagnosticSeverity.WARNING,
                evidence_kind=EvidenceKind.UNSUPPORTED,
                code="UNSUPPORTED_JINJA_CONSTRUCT",
                message="Unresolved dbt Jinja construct remained after preprocessing.",
                detail=leftover.strip()[:120],
            )
        )
    sql = _ANY_JINJA_RE.sub("", sql)

    return sql.strip(), tuple(dict.fromkeys(refs)), tuple(dict.fromkeys(src_refs)), tuple(diagnostics)


def load_dbt_project(project_dir: Path) -> DbtProjectContext:
    """Load dbt_project.yml, sources, seeds, and all SQL models offline."""
    root = Path(project_dir).resolve()
    proj_yml = root / "dbt_project.yml"
    if not proj_yml.is_file():
        raise FileNotFoundError(f"dbt_project.yml not found under '{root}'.")
    proj_data = yaml.safe_load(proj_yml.read_text(encoding="utf-8")) or {}
    project_name = str(proj_data.get("name", root.name))
    dbt_vars = dict(proj_data.get("vars") or {})

    model_paths = proj_data.get("model-paths") or ["models"]
    seed_paths = proj_data.get("seed-paths") or ["seeds"]
    models_dir = root / model_paths[0]
    seeds_dir = root / seed_paths[0]

    sources = _load_sources(models_dir)
    seeds = _load_seeds(seeds_dir)
    models: dict[str, ResolvedDbtModel] = {}

    for sql_path in sorted(models_dir.rglob("*.sql")):
        rel = sql_path.relative_to(models_dir)
        layer = rel.parts[0] if len(rel.parts) > 1 else "unknown"
        name = sql_path.stem
        raw_sql = sql_path.read_text(encoding="utf-8")
        mat = _extract_materialization(raw_sql)
        resolved_sql, refs, src_refs, diags = resolve_dbt_jinja(
            model_name=name,
            raw_sql=raw_sql,
            dbt_vars=dbt_vars,
            sources=sources,
        )
        models[name] = ResolvedDbtModel(
            name=name,
            layer=layer,
            path=sql_path,
            raw_sql=raw_sql,
            resolved_sql=resolved_sql,
            materialization=mat,
            refs=refs,
            sources=src_refs,
            diagnostics=diags,
        )

    return DbtProjectContext(
        project_name=project_name,
        project_dir=root,
        vars=dbt_vars,
        sources=sources,
        seeds=seeds,
        models=models,
    )
