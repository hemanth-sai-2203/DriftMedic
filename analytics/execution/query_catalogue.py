"""Phase 17: Fixed, reviewed, parameterized read-only SQL query catalogue (M1-M5).

Arbitrary SQL strings from CLI inputs are never accepted. Every query template
is read-only, parameterized, and paired with its approved read-only dbt test selector.
"""

from __future__ import annotations

from dataclasses import dataclass

from analytics.execution.dbt_adapter import ALLOWED_DBT_SELECTORS
from analytics.execution.postgres_adapter import assert_sql_read_only


class QueryCatalogueError(RuntimeError):
    """Raised when an unknown action or invalid query template parameter is requested."""


@dataclass(frozen=True)
class QueryTemplate:
    template_id: str
    action_id: str
    monitor_id: str
    description: str
    sql: str
    required_params: tuple[str, ...]
    dbt_selector: str
    read_only: bool = True

    def __post_init__(self) -> None:
        if not self.read_only:
            raise QueryCatalogueError(f"Template '{self.template_id}' must be read_only=True.")
        assert_sql_read_only(self.sql)
        if self.dbt_selector not in ALLOWED_DBT_SELECTORS:
            raise QueryCatalogueError(
                f"Template '{self.template_id}' dbt_selector '{self.dbt_selector}' is not allowlisted."
            )


QUERY_CATALOGUE: dict[str, QueryTemplate] = {
    "ACT_M1_INVESTIGATE_REVENUE_CONCENTRATION": QueryTemplate(
        template_id="Q_M1_TOP_INVOICE_REVENUE",
        action_id="ACT_M1_INVESTIGATE_REVENUE_CONCENTRATION",
        monitor_id="M1_INVOICE_REVENUE_DISTRIBUTION",
        description="Read-only top-invoice revenue concentration reconciliation.",
        sql=(
            "SELECT invoice_normalized, gross_merchandise_sales "
            "FROM intermediate.int_online_retail_ii__invoice_metrics "
            "WHERE invoice_date_day = %s "
            "ORDER BY gross_merchandise_sales DESC "
            "LIMIT %s"
        ),
        required_params=("date_day", "limit"),
        dbt_selector="int_online_retail_ii__invoice_metrics",
    ),
    "ACT_M2_AUDIT_QUANTITY_TRANSFORMATION": QueryTemplate(
        template_id="Q_M2_QUANTITY_SCALE_CHECK",
        action_id="ACT_M2_AUDIT_QUANTITY_TRANSFORMATION",
        monitor_id="M2_QUANTITY_DISTRIBUTION",
        description="Read-only VALID_SALE quantity distribution summary.",
        sql=(
            "SELECT COUNT(*), MIN(quantity), MAX(quantity), AVG(quantity) "
            "FROM staging.stg_online_retail_ii "
            "WHERE record_class = %s AND invoice_date::date = %s"
        ),
        required_params=("record_class", "date_day"),
        dbt_selector="assert_dq_group4_quantity_invariants",
    ),
    "ACT_M3_AUDIT_PRICE_SCALE_AND_PRECISION": QueryTemplate(
        template_id="Q_M3_DECIMAL_PRICE_SCALE_AUDIT",
        action_id="ACT_M3_AUDIT_PRICE_SCALE_AND_PRECISION",
        monitor_id="M3_UNIT_PRICE_DISTRIBUTION",
        description="Read-only Decimal NUMERIC(14,3) unit-price scale and precision audit (zero correction).",
        sql=(
            "SELECT COUNT(*), MIN(price), MAX(price) "
            "FROM staging.stg_online_retail_ii "
            "WHERE record_class = %s AND invoice_date::date = %s"
        ),
        required_params=("record_class", "date_day"),
        dbt_selector="assert_dq_group5_price_invariants",
    ),
    "ACT_M4_REVIEW_WEEKDAY_KPI_VARIANCE": QueryTemplate(
        template_id="Q_M4_WEEKDAY_KPI_CHECK",
        action_id="ACT_M4_REVIEW_WEEKDAY_KPI_VARIANCE",
        monitor_id="M4_WEEKDAY_ROBUST_KPI",
        description="Read-only daily KPI variance inspection against trading calendar.",
        sql=(
            "SELECT date_day, gross_merchandise_sales, net_merchandise_revenue, invoice_count "
            "FROM marts.fct_daily_retail_kpis "
            "WHERE date_day = %s"
        ),
        required_params=("date_day",),
        dbt_selector="fct_daily_retail_kpis",
    ),
    "ACT_M5_ESCALATE_CUSTOMER_ID_ATTRIBUTION": QueryTemplate(
        template_id="Q_M5_CUSTOMER_NULL_RATE_AUDIT",
        action_id="ACT_M5_ESCALATE_CUSTOMER_ID_ATTRIBUTION",
        monitor_id="M5_CUSTOMER_ID_NULL_RATE",
        description="Read-only canonical Customer ID NULL-rate attribution check.",
        sql=(
            "SELECT COUNT(*), COUNT(*) FILTER (WHERE customer_id IS NULL) "
            "FROM staging.stg_online_retail_ii "
            "WHERE invoice_date::date = %s"
        ),
        required_params=("date_day",),
        dbt_selector="assert_dq_group1_completeness_invariants",
    ),
}


def get_query_template(action_id: str) -> QueryTemplate:
    tpl = QUERY_CATALOGUE.get(action_id)
    if tpl is None:
        raise QueryCatalogueError(
            f"No reviewed read-only query template registered for action '{action_id}'."
        )
    return tpl


def default_params_for_action(action_id: str, *, date_day: str = "2011-10-12") -> tuple[object, ...]:
    """Return deterministic safe default parameters for offline mocked audit execution."""
    if action_id == "ACT_M1_INVESTIGATE_REVENUE_CONCENTRATION":
        return (date_day, 10)
    if action_id in (
        "ACT_M2_AUDIT_QUANTITY_TRANSFORMATION",
        "ACT_M3_AUDIT_PRICE_SCALE_AND_PRECISION",
    ):
        return ("VALID_SALE", date_day)
    if action_id in (
        "ACT_M4_REVIEW_WEEKDAY_KPI_VARIANCE",
        "ACT_M5_ESCALATE_CUSTOMER_ID_ATTRIBUTION",
    ):
        return (date_day,)
    raise QueryCatalogueError(f"Unsupported action_id '{action_id}'.")
