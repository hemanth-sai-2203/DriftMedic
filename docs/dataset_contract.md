# DriftMedic — Online Retail II Authoritative Dataset Contract

**Status:** Phase 2 Final Contract (ready for Phase 3 ingestion implementation)  
**Source dataset:** `data/raw/online_retail_II.xlsx` (UCI Machine Learning Repository ID `502`, DOI `10.24432/C5CG6D`, CC BY 4.0)  
**Source fingerprint:** `45,622,278` bytes | SHA-256 `bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980` (immutable; never modify or overwrite)  
**Companion config:** [stockcode_classification.yaml](../analytics/config/stockcode_classification.yaml)  
**Empirical evidence:** [dataset_profile_online_retail_ii.md](dataset_profile_online_retail_ii.md) and `analytics/profiling/outputs/profile_summary.json`

> This document is the single authoritative contract for Phase 3 raw ingestion, staging deduplication, record classification, calendar construction, and downstream KPI / DQ metrics. Where source evidence is insufficient to prove business intent, uncertainty is preserved explicitly rather than guessed away.

---

## 1. Source Workbook & Sheet Authority

| Worksheet | Rows (excl. header) | Date Range | Authority Rule |
| --- | ---: | --- | --- |
| `Year 2009-2010` | `525,461` | `2009-12-01 07:45` → `2010-12-09 20:01` | Authoritative strictly for `InvoiceDate < 2010-12-01 00:00:00` |
| `Year 2010-2011` | `541,910` | `2010-12-01 08:26` → `2011-12-09 12:50` | **Authoritative** for `InvoiceDate >= 2010-12-01 00:00:00` |

- Exact column headers (both sheets, zero trimming issues): `Invoice`, `StockCode`, `Description`, `Quantity`, `InvoiceDate`, `Price`, `Customer ID`, `Country`.
- `Year 2009-2010` has `0` rows `>= 2010-12-10`; `Year 2010-2011` has `0` rows `< 2010-12-01`.
- Cross-sheet overlap (`2010-12-01`–`2010-12-09`) contains **`22,523` rows** (`1,088` invoices, `22,202` unique rows, `321` internal exact duplicates) in **both** sheets — **100.00% multiset-identical (`0` differences)**.
- Raw layer must store all `1,067,371` rows verbatim plus provenance metadata (`source_sheet`, `source_row_number`, `batch_id`, `ingested_at`).

---

## 2. Deduplication & Reconciliation Contract

Deduplication occurs strictly in **staging** (never in `raw`):

1. **Step A — Cross-sheet overlap removal:** Exclude rows where `source_sheet = 'Year 2009-2010'` AND `invoice_date >= '2010-12-01 00:00:00'`. Removes **`22,523`** rows (including Sheet 1's copy of the `321` duplicates inside Dec 1–9, 2010). Remaining: `1,044,848`.
2. **Step B — Exact 8-column deduplication:** Group remaining rows by `(invoice_raw_str, stock_code_raw_str, description_raw_str, quantity, invoice_date, price, customer_id_raw_str, country_raw_str)`. Keep the first occurrence (deterministic order by `source_sheet`, `source_row_number`); route excess copies to an audit table/flag (`is_exact_duplicate = true`, `duplicate_reason = 'EXACT_WITHIN_DATASET'`).
3. **Accounting for the `321` shared overlap duplicates (no double-counting):**
   - `Year 2009-2010` has `6,865` within-sheet exact duplicates (`321` inside Dec 1–9 + `6,544` before Dec 1).
   - `Year 2010-2011` has `5,268` within-sheet exact duplicates (`321` inside Dec 1–9 + `4,947` from Dec 10 onward).
   - Step A removes Sheet 1's `22,523` overlap rows (absorbing Sheet 1's `321`).
   - Step B removes `6,544` (Sheet 1 pre-Dec) + `5,268` (all Sheet 2 dups, incl. Sheet 2's `321`) = **`11,812`** exact duplicates.
4. **Reconciliation identity (mandatory Phase 3 dbt test):**

   `raw_rows = overlap_removed + within_dataset_exact_duplicates_removed + staged_deduplicated_rows`  
   `1,067,371 = 22,523 + 11,812 + 1,033,036`

5. **Repeated `(Invoice, StockCode)` pairs (retain & flag only):**
   - Inside `1,033,036` deduplicated rows, **`11,165` pairs** repeat (`11,615` extra lines; `10,970` differ in `Quantity`, `932` in `Price`, `10` in `InvoiceDate`, `2` in `Description`).
   - **Policy:** Never auto-deduplicate non-identical `(Invoice, StockCode)` rows. Set `is_repeated_invoice_stock = true` and monitor via DQ Metric Group 3 to catch join fan-out.

---

## 3. Raw vs. Normalized Values

Raw values are preserved verbatim in `raw` and carried as `*_raw` columns in `staging`. Normalized columns are added separately — never overwriting originals:

| Field | Raw Preservation Rule | Normalized Column & Rule | Profile Evidence |
| --- | --- | --- | --- |
| `Invoice` | Store exact text (`invoice_raw`); Excel `int` cast to integer string without `.0` | `invoice_norm = UPPER(TRIM(invoice_raw))` | `1,047,871` 6-digit ints, `19,494` `C`+6, `6` `A`+6; `0` whitespace diffs |
| `StockCode` | Store exact text (`stock_code_raw`); Excel `int` cast to integer string | `stock_code_norm = UPPER(TRIM(stock_code_raw))` | `5,305` raw → `5,131` norm (`173` case pairs incl. `M`/`m`, `1` trailing space `'47503J '`). Never merge distinct alphanumeric SKUs (e.g., `85123A` ≠ `85123B`). |
| `Description` | Store exact text (`description_raw`); `int` cells cast to text string (`21494`, `22719`, `22467`, `20713`); `NULL` stays `NULL` | `description_norm = NULLIF(UPPER(REGEXP_REPLACE(TRIM(description_raw), '\s+', ' ', 'g')), '')` | `213,035` rows have leading/trailing spaces; `4` raw `int` values; `4,275` dedup nulls |
| `Customer ID` | Store exact text (`customer_id_raw`); Excel `int` cast to 5-digit string; `NULL` stays `NULL` | Same as trimmed text (`customer_id_norm`); never float (`17850.0`) | `0` floats in raw Excel; all `824,364` non-null raw IDs are 5-digit ints |
| `Country` | Store exact text (`country_raw`) | `country_norm = TRIM(country_raw)` (preserve original labels: `EIRE`, `RSA`, `Unspecified`, etc. — do not remap silently) | `43` distinct labels; max length `20` |
| `InvoiceDate` | Original timestamp (`invoice_date`) | Event date `event_date = invoice_date::DATE`; kept strictly separate from `ingested_at` | Minute precision; `0` non-zero seconds, `0` parse failures |

---

## 4. Numeric & Identifier Representation (PostgreSQL Target Spec)

*Specification only — no tables created in Phase 2.*

| Logical Field | Target Type | Nullable | Justification from Profile |
| --- | --- | --- | --- |
| `invoice_raw` / `invoice_norm` | `VARCHAR(16)` | `NOT NULL` | Strictly identifier, never numeric (`C`/`A` prefixes); observed lengths `6`–`7` |
| `stock_code_raw` / `stock_code_norm` | `VARCHAR(32)` | `NOT NULL` | Strictly identifier (preserves leading zeros & suffixes); max observed length `12` (`BANK CHARGES`, `gift_0001_10`) |
| `description_raw` / `description_norm` | `TEXT` | `NULL` | Observed max length `35`, arbitrary free text; `4,275` dedup nulls; `4` Excel ints coerced to text |
| `quantity` | `INTEGER` | `NOT NULL` | Strictly `int` (`0` floats); range `−80,995` to `+80,995` (well within ±2.14B) |
| `invoice_date` | `TIMESTAMP` (naive UK wall-clock as stored) | `NOT NULL` | Source carries no timezone metadata; minute precision (`YYYY-MM-DD HH:MM:00`) |
| `ingested_at` | `TIMESTAMPTZ` | `NOT NULL` | Loader/replay clock — strictly distinct from `invoice_date` |
| `price` | **`NUMERIC(14, 3)`** | `NOT NULL` | Exact base-10 decimal required; **`18` raw rows carry `0.001`** (`17` `PADS` + `1` `BANK CHARGES`), max abs `53,594.36` (11 integer digits + 3 decimals = ~£99.9B headroom, zero floating-point drift) |
| `customer_id_raw` / `customer_id_norm` | `VARCHAR(16)` | `NULL` | Identifier, never numeric/float; `22.76%` dedup nulls; all non-nulls strictly 5 digits |
| `country_raw` / `country_norm` | `VARCHAR(64)` | `NOT NULL` | Max observed length `20` (`United Arab Emirates`) |
| `line_revenue` (derived) | `NUMERIC(18, 3)` | `NOT NULL` | `quantity * price`; max single-line observed magnitude `168,469.60` |

*Invalid-value ingestion rule:* In raw landing tables, malformed values received in future fault injections (e.g., non-numeric `Quantity`/`Price`, unparseable `InvoiceDate`, NULL keys) must land in raw text columns (or quarantine columns with parse-error flags) so Phase 3 can count schema-cast errors without aborting the entire batch before DQ profiling.

---

## 5. Seven Mutually Exclusive Top-Level Record Classes

Every deduplicated staging row maps to **exactly one** top-level `record_class`. Former provisional profiling labels (`PENDING_UNKNOWN_STOCKCODE`, `NON_MERCHANDISE_TEST_SAMPLE`) are **retired as top-level classes** and represented via `record_subtype` and `stockcode_status` (`CONFIRMED` | `UNRESOLVED` | `UNKNOWN`).

| # | Top-Level `record_class` | Purpose | Included in Core Merchandise Sales KPIs? |
| --- | --- | --- | --- |
| 1 | `VALID_SALE` | Confirmed merchandise line, numeric 6-digit invoice, `quantity > 0`, `price > 0` | **Yes** (Gross/Net Sales, Inv Count, Line Count, Gross Qty, AIV, ASP) |
| 2 | `CANCELLATION_RETURN` | Confirmed merchandise line, `C`-prefix invoice, `quantity < 0`, `price > 0` | **Yes** (Returned Qty, Return Value, Net Sales only) |
| 3 | `NON_MERCHANDISE_FEE` | Confirmed delivery/carriage, discount, gift voucher, sample, or test product | No (separate non-merchandise ledger) |
| 4 | `ACCOUNTING_ADJUSTMENT` | `A`-prefix bad debt, manual (`M`/`m`), staff adjustments, marketplace/bank/charity fees, unexpected `price < 0` | No (separate accounting/ops ledger) |
| 5 | `INVENTORY_ADJUSTMENT` | Non-`C` invoice with `quantity < 0` (internal write-offs, damages, stock counts, unpriced write-offs) | No (separate inventory ledger) |
| 6 | `ZERO_PRICE_LINE` | Confirmed merchandise pattern, non-`C` invoice, `quantity > 0`, `price = 0` | No (flagged for promo/missing-price review) |
| 7 | `ANOMALOUS_RECORD` | Structural/format/sign anomalies **plus** unresolved or unknown `StockCode`s not caught by Steps 1–4 | No (quarantined/preserved + DQ alert) |

*Companion metadata flags (orthogonal to `record_class`):* `record_subtype`, `stockcode_status` (`CONFIRMED` / `UNRESOLVED` / `UNKNOWN`), `is_unknown_stockcode`, `is_zero_price`, `is_c_prefix_positive_qty`, `is_unexpected_non_c_neg_qty_priced`, `is_documented_clerical_reversal_note`, `is_repeated_invoice_stock`.

---

## 6. Deterministic Classification Precedence

**First matching rule wins.** Evaluated on each deduplicated staging row using `*_norm` fields and `stockcode_classification.yaml`:

| Priority | Condition | Assigned `record_class` | `record_subtype` / Flags |
| --- | --- | --- | --- |
| **1** | Missing/blank `invoice_norm`, `stock_code_norm`; NULL/unparseable `invoice_date`, `quantity`, `price`; `quantity = 0`; or `invoice_norm` ∉ `^[CA]?[0-9]{6}$` | `ANOMALOUS_RECORD` | `STRUCTURAL_INVALID_FIELD`, `ZERO_QUANTITY`, `INVALID_INVOICE_FORMAT` |
| **2** | `invoice_norm` starts with `A`, OR `stock_code_norm ∈ {B, ADJUST, ADJUST2, AMAZONFEE, BANK CHARGES, CRUK, M}`, OR `price < 0` | `ACCOUNTING_ADJUSTMENT` | `BAD_DEBT_ADJUSTMENT` (`A`/`B`); `MANUAL_ENTRY_SIGN_ANOMALY` (`M` + `C`-prefix + `qty >= 0`, flag `is_c_prefix_positive_qty=true`); `MANUAL_ADJUSTMENT` (`M`); `STAFF_ADJUSTMENT` (`ADJUST*`); `MARKETPLACE_FEE` (`AMAZONFEE`); `BANK_FEE` (`BANK CHARGES`); `CHARITY_COMMISSION` (`CRUK`); `UNEXPECTED_NEGATIVE_PRICE` (fallback) |
| **3** | `stock_code_norm` in confirmed non-merchandise override list (`POST`, `DOT`, `C2`, `23444`, `D`, `22016`, `gift_0001_*`, `S`, `TEST*`) | `NON_MERCHANDISE_FEE` | `POSTAGE_CARRIAGE`, `DISCOUNT` (plus `discount_direction`: `negative_reversal` vs `positive_charge`), `GIFT_VOUCHER`, `SAMPLE`, `TEST_PRODUCT` (preserve `is_zero_price`) |
| **4** | `invoice_norm` does NOT start with `C` AND `quantity < 0` *(explicitly BEFORE zero-price check!)* | `INVENTORY_ADJUSTMENT` | `INVENTORY_ADJ_MERCHANDISE` / `INVENTORY_ADJ_UNRESOLVED_CODE` / `INVENTORY_ADJ_UNKNOWN_CODE` (set `is_unknown_stockcode` if unknown; flag `is_unexpected_non_c_neg_qty_priced` if `price > 0`) |
| **5** | `stock_code_norm` in `unresolved` list (`PADS`, `SP1002`, `DCGS*`) OR does not match confirmed merchandise regex `^[0-9]{5}([A-Za-z]{1,2})?$` | `ANOMALOUS_RECORD` | `UNRESOLVED_PLACEHOLDER_ITEM` (`PADS`), `UNRESOLVED_LEGACY_CHANNEL_SKU` (`DCGS*`), `UNRESOLVED_NONSTD_SKU` (`SP1002`), or `UNKNOWN_STOCKCODE` (`is_unknown_stockcode=true`) |
| **6** | `invoice_norm` does NOT start with `C` AND `quantity > 0` AND `price = 0` | `ZERO_PRICE_LINE` | `ZERO_PRICE_PROMO_OR_CHECK` |
| **7** | `invoice_norm` starts with `C`: if `quantity < 0` AND `price > 0` → `CANCELLATION_RETURN`; else → `ANOMALOUS_RECORD` | `CANCELLATION_RETURN` / `ANOMALOUS_RECORD` | `MERCHANDISE_CANCELLATION` / `INVALID_CANCELLATION_SIGN_OR_PRICE` |
| **8** | `invoice_norm` matches `^[0-9]{6}$` AND `quantity > 0` AND `price > 0` | `VALID_SALE` | `MERCHANDISE_SALE` |
| **9** | Safety fallback (mathematically unreachable) | `ANOMALOUS_RECORD` | `UNCLASSIFIED_FALLBACK` |

**Conflict-resolution rationale:**
- Step 2 precedes Step 3/4/7 so `A563185` (`+£11,062.06`), `C496350` (`M`, `C`, `+1`), `C556445` (`M`, `C`, `−1`), and `BANK CHARGES` (`0.001`) always land in `ACCOUNTING_ADJUSTMENT`.
- Step 3 precedes Step 5/8 so **hidden 5-digit non-merchandise codes (`23444` *Next Day Carriage*, `22016` *Gift Voucher £100*)** are never treated as merchandise.
- Step 4 precedes Step 6 so **all `3,393` non-`C` negative-quantity write-offs** (all observed with `price = 0`, `customer_id = NULL`) land in `INVENTORY_ADJUSTMENT`, never swallowed by `ZERO_PRICE_LINE`.
- Step 5 precedes Step 6/7/8 so no unresolved or unseen `StockCode` can ever leak into `VALID_SALE` or `CANCELLATION_RETURN`.

### Reference Pseudocode (for Phase 3 translation)

```text
function classify_row(row, config):
    # 1. Structural validity
    if row.invoice_norm missing or row.stock_code_norm missing
       or row.invoice_date invalid or row.quantity is null or row.price is null
       or row.quantity == 0 or not matches(row.invoice_norm, "^[CA]?[0-9]{6}$"):
        return ANOMALOUS_RECORD(subtype=structural_reason(row))

    is_c = row.invoice_norm.startswith("C")
    is_a = row.invoice_norm.startswith("A")
    sc   = row.stock_code_norm
    meta = lookup_stockcode_policy(sc, config)   # CONFIRMED_ACCOUNTING | CONFIRMED_NON_MERCH |
                                                  # UNRESOLVED | CONFIRMED_MERCH_PATTERN | UNKNOWN

    # 2. Accounting & negative price
    if is_a or meta.category == "ACCOUNTING" or row.price < 0:
        if sc == "M" and is_c and row.quantity >= 0:
            return ACCOUNTING_ADJUSTMENT(subtype="MANUAL_ENTRY_SIGN_ANOMALY", is_c_prefix_positive_qty=True)
        return ACCOUNTING_ADJUSTMENT(subtype=accounting_subtype(row, meta))

    # 3. Confirmed non-merchandise overrides (includes 23444, 22016, gift_0001_*, S, TEST*)
    if meta.category == "NON_MERCHANDISE":
        return NON_MERCHANDISE_FEE(subtype=meta.subtype, is_zero_price=(row.price == 0))

    # 4. Non-C negative quantity inventory write-offs (BEFORE zero-price!)
    if not is_c and row.quantity < 0:
        return INVENTORY_ADJUSTMENT(
            subtype=inventory_subtype(meta),
            stockcode_status=meta.status,
            is_unknown_stockcode=(meta.status == "UNKNOWN"),
            is_unexpected_non_c_neg_qty_priced=(row.price > 0)
        )

    # 5. Unresolved / unknown StockCodes
    if meta.status in ("UNRESOLVED", "UNKNOWN"):
        return ANOMALOUS_RECORD(
            subtype=meta.subtype,   # UNRESOLVED_* or UNKNOWN_STOCKCODE
            stockcode_status=meta.status,
            is_unknown_stockcode=(meta.status == "UNKNOWN")
        )

    # 6. Zero-price merchandise lines (non-C, qty > 0)
    if not is_c and row.quantity > 0 and row.price == 0:
        return ZERO_PRICE_LINE(subtype="ZERO_PRICE_PROMO_OR_CHECK", is_zero_price=True)

    # 7. C-prefix merchandise lines
    if is_c:
        if row.quantity < 0 and row.price > 0:
            return CANCELLATION_RETURN(subtype="MERCHANDISE_CANCELLATION")
        return ANOMALOUS_RECORD(subtype="INVALID_CANCELLATION_SIGN_OR_PRICE")

    # 8. Valid merchandise sales
    if matches(row.invoice_norm, "^[0-9]{6}$") and row.quantity > 0 and row.price > 0:
        return VALID_SALE(subtype="MERCHANDISE_SALE")

    # 9. Exhaustive fallback
    return ANOMALOUS_RECORD(subtype="UNCLASSIFIED_FALLBACK")
```

---

## 7. `StockCode` Classification Decisions & Exceptional Cases

Full machine-readable rules live in [stockcode_classification.yaml](../analytics/config/stockcode_classification.yaml). All **61 `NON_STANDARD` codes** were verified individually, and a description scan across all **5,070** `5_DIGIT` / `5_DIGIT_1_2_ALPHA` codes caught **2 hidden non-merchandise items (`23444`, `22016`)**.

### Confirmed Overrides

- **Accounting (`ACCOUNTING_ADJUSTMENT`):** `B` (`Adjust bad debt`, 6 rows incl. positive `A563185`), `ADJUST` (67), `ADJUST2` (3), `AMAZONFEE` (36), `BANK CHARGES` (100, incl. `£0.001`), `CRUK` (16), `M` / `m` (`Manual`, 1,392; all 5 lowercase `m` rows confirmed identical *Manual* charges).
- **Non-merchandise (`NON_MERCHANDISE_FEE`):**
  - Postage/carriage: `POST` (2,086), `DOT` (1,425), `C2` (`CARRIAGE`, 277), **`23444`** (`Next Day Carriage`, 80 + 1 null-desc `£0` row, 1 `C`-prefix cancel).
  - Discounts: `D` (173; 168 negative `C`-rows + 5 positive `Year 2009-2010` reversals).
  - Gift vouchers: `gift_0001_10`–`gift_0001_90` (9 codes, 100 rows, ex-VAT gift vouchers, 0% `Customer ID`, 22 `£0` rows incl. stock-override note on `556955`) and **`22016`** (3 rows, `Dotcomgiftshop Gift Voucher £100.00` at `£83.33` ex-VAT + 2 `£0` rows, 0% `Customer ID`).
  - Samples / tests: `S` (`SAMPLES`, 101 rows, 0% `Customer ID`), `TEST001` (15), `TEST002` (2).
- **Merchandise pattern (`CONFIRMED_MERCH_PATTERN`):** `^[0-9]{5}$` (3,588 remaining after removing `23444`, `22016`) and `^[0-9]{5}[A-Za-z]{1,2}$` (1,480 codes). *(Note: 12 other 5-digit codes matched keywords like `CARRIAGE CLOCK` / `CARRIAGE LANTERN` / `Show Samples` on 1 write-off row; those are genuine merchandise SKUs and stay in the pattern!)*

### Unresolved & Unknown Codes (Excluded from Sales KPIs, Never Deleted)

| Code(s) | Dedup Rows | Evidence | V1 Treatment & Status |
| --- | ---: | --- | --- |
| `PADS` | `19` | `PADS TO MATCH ALL CUSHIONS`; `17` at `£0.001`, `1` at `£0` (`568158`), `1` cancel at `£36.60` (`C513477`, same Customer `14459` who had a `£0.001` row in `499399`). 100% `Customer ID`. | **`UNRESOLVED`** → `ANOMALOUS_RECORD` (`UNRESOLVED_PLACEHOLDER_ITEM`). Cannot establish clean unit-price merchandise semantics. |
| `SP1002` | `3` | Two sales of `KID'S CHALKBOARD/EASEL` at `£2.95` (`525772`, `525837` to regular customers `12748`, `17841`) + one `Qty=-27, Price=0` write-off (`530135`). | **`UNRESOLVED`** → write-off row hits `INVENTORY_ADJUSTMENT`; 2 positive rows hit `ANOMALOUS_RECORD` (`UNRESOLVED_NONSTD_SKU`) rather than joining confirmed allowlist on 2 rows. |
| `DCGS*` (34 codes) | `149` | `0.0%` `Customer ID` across all 34 codes; mixes guest/dotcom retail products (`DCGS0058`, `DCGS0076`, `DCGSSBOY`/`DCGSSGIRL`) with `ebay`/`update`/null `£0` write-offs. Positive rev only `~£1,118`. | **`UNRESOLVED`** → non-`C` `Qty < 0` rows hit `INVENTORY_ADJUSTMENT`; remaining rows hit `ANOMALOUS_RECORD` (`UNRESOLVED_LEGACY_CHANNEL_SKU`). |
| `C3`, `GIFT` | `1` each | `518785` (`C3`, `Qty=-4999`, `Price=0`, NULL desc/cust); `497107` (`GIFT`, `Qty=-9`, `Price=0`, NULL desc/cust). | **`UNKNOWN`** → Step 4 routes both to `INVENTORY_ADJUSTMENT` (`INVENTORY_ADJ_UNKNOWN_CODE`, `is_unknown_stockcode=true`). |

*(Impact note: Finalizing `23444` and `22016` moves ~`84` rows out of Phase 2's provisional `MERCHANDISE_PROVISIONAL` count into `NON_MERCHANDISE_FEE`; exact final counts will be computed and reconciled in Phase 3 staging — do not reuse provisional counts as final.)*

### Exceptional Invoice Determinations

- **`C496350`** (`Year 2009-2010`, row `76801`, `2010-02-01 08:24:00`): Single-line `StockCode=M`, `Description='Manual'`, **`Quantity=+1`**, `Price=£373.57`, `Customer ID=NULL`, flanked by normal sales `496349` (`08:13`) and `496351` (`08:35`). **Decision:** Classified as **`ACCOUNTING_ADJUSTMENT`** (`subtype = MANUAL_ENTRY_SIGN_ANOMALY`, `is_c_prefix_positive_qty = true`). Not forced into `CANCELLATION_RETURN`.
- **`556444` & `C556445`** (Customer `15098`, `2011-06-10`, 5 rows in 17 min):
  - `15:22` `556442`: `22502`, `Qty=+60`, `£4.95` (`£297.00`)
  - `15:28` **`556444`**: `22502` (*60 PIECES*), `Qty=+60`, `£649.50` (**`+£38,970.00`**)
  - `15:31` **`C556445`**: `M` (*Manual*), `Qty=−1`, `£38,970.00` (**`−£38,970.00`**)
  - `15:33` `556446`: `22502` (*60 PIECES*), `Qty=+1`, `£649.50` (`£649.50`)
  - `15:39` `C556448`: `22502`, `Qty=−60`, `£4.95` (`−£297.00`)
  - **Evidence:** Clerical entry of `60` bundles instead of `1`, offset 3 minutes later via a manual `M` credit note (`C556445`), then re-entered as `556446`. **Decision:** Preserve Phase 0 rule — **no heuristic return-to-sale matching and no reclassification of `M` into `CANCELLATION_RETURN`**. `556444` remains `VALID_SALE` and `C556445` remains `ACCOUNTING_ADJUSTMENT` (`MANUAL_ADJUSTMENT`, flagged `is_documented_clerical_reversal_note=true`). The un-offset `+£38,970.00` on `2011-06-10` is recorded as a **known source-ledger limitation** (not hidden by ad-hoc patches).

---

## 8. Revenue & Return Calculation Rules

- **Line revenue:** `quantity × price` (`NUMERIC(18, 3)`).
- **Transaction-date attribution:** All `CANCELLATION_RETURN` rows hit their own cancellation `event_date` (no heuristic sale matching in V1).
- **Gross Merchandise Sales:** `Σ (quantity × price)` over `VALID_SALE`.
- **Return Value** *(auxiliary audit measure alongside Returned Quantity)*: `Σ |quantity × price|` over `CANCELLATION_RETURN`.
- **Net Merchandise Sales:** `Gross Merchandise Sales − Return Value`.
- **Invoice-level aggregation rule:** Compute `inv_rev = Σ (quantity × price)` per `invoice_norm` over `VALID_SALE` **before** computing Average Invoice Value (`AIV`) or invoice quantiles.
- **Zero denominators:** Return `NULL` (never `0`).

---

## 9. Calendar, Closure & Partial-Day Policy (`dim_trading_calendar`)

Span: `2009-12-01` through `2011-12-09` (**`739` calendar days**: `604` with rows, `135` with no rows).

### Proposed `dim_trading_calendar` Fields
`calendar_date` (PK, `DATE`), `day_of_week`, `is_saturday`, `expected_day_status` (`EXPECTED_TRADING_DAY` | `SPECIAL_TRADING_SATURDAY` | `NON_TRADING_SATURDAY` | `CONFIRMED_BANK_HOLIDAY` | `INFERRED_HOLIDAY_CLOSURE` | `PARTIAL_BOUNDARY_DAY`), `closure_verification` (`STATUTORY_VERIFIED` | `INFERRED_FROM_DATA` | `OBSERVED_EXCEPTION` | `NONE`), `holiday_name` (`NULL` if none), `is_full_day_comparable` (`BOOLEAN`), `notes`.

### Verified Calendar Classification (All `739` Days Accounted For)

| Category | Days | Exact Dates / Rule | `is_full_day_comparable` |
| --- | ---: | --- | --- |
| Regular active days (Sun–Fri) | `602` | All active non-Saturday days except `2011-12-09` | `true` |
| **Special trading Saturday** | `1` | **`2009-12-05`** (`402` rows, `32` invoices, `0` `C`-invoices, `10:00`–`16:00`) — legitimate daytime trading session | `true` *(treat as special exception; do NOT assume all Saturdays closed)* |
| **Partial dataset-boundary day** | `1` | **`2011-12-09`** (`49` invoices, ends abruptly at `12:50`; also holds `80,995`-unit same-day reversal pair) | **`false`** *(exclude from full-day volume-drop comparisons)* |
| Non-trading Saturdays | `104` | All Saturdays except `2009-12-05` (includes Sat `2009-12-26`, `2010-01-02`, `2010-12-25`, `2011-01-01`) | `false` |
| **Confirmed UK Bank Holidays** (England & Wales statutory, verified) | `17` | **2009:** `12-25`, `12-28` (sub); **2010:** `01-01`, `04-02`, `04-05`, `05-03`, `05-31`, `08-30`, `12-27` (sub), `12-28` (sub); **2011:** `01-03` (sub), `04-22`, `04-25`, `04-29` (Royal Wedding), `05-02`, `05-30`, `08-29` | `false` |
| **Inferred holiday / shutdown closures** *(zero rows observed; NOT statutory bank holidays)* | `14` | 6 holiday-weekend Sundays (`2009-12-27`, `2010-01-03`, `2010-04-04`, `2010-12-26`, `2011-01-02`, `2011-04-24`) + 8 Christmas–New Year shutdown weekdays (`2009-12-24`, `12-29`, `12-30`, `12-31`; `2010-12-24`, `12-29`, `12-30`, `12-31`) | `false` |

- **Missing-day distinction:** Never zero-fill missing dates blindly. Join daily marts and `etl_batch_log` to `dim_trading_calendar`:
  - `CONFIRMED_BANK_HOLIDAY` / `NON_TRADING_SATURDAY` / `INFERRED_HOLIDAY_CLOSURE` with 0 rows → closed day (`NULL` KPIs, no missing-batch alert).
  - Unexpected rows on a closed day → `UNEXPECTED_ACTIVITY` (flag for review).
  - `EXPECTED_TRADING_DAY` with missing batch in replay → `MISSING_BATCH` (`NULL` KPIs, alerts volume/freshness).
  - `EXPECTED_TRADING_DAY` with arrived batch containing `0` `VALID_SALE` rows → `VALID_EMPTY_DAY` (`0` counts, `NULL` ratios).
- **Freshness boundary:** Event date (`invoice_date`) and ingestion time (`ingested_at`) are strictly separate. Ingestion freshness **cannot** be measured from the static workbook; it will be implemented and tested via simulated chronological batch replay in later phases.

---

## 10. Confirmed Eight Business KPIs & Nine DQ Metric Groups

All approved Phase 0 definitions remain unchanged. Profiling evidence adds explicit applicability notes without redefining metrics:

### Eight Core Business KPIs (Daily, `VALID_SALE` / `CANCELLATION_RETURN` Only)
1. **Gross merchandise sales** (`Σ qty × price` over `VALID_SALE`) — note `2011-06-10` includes un-offset `556444` (`+£38,970`).
2. **Net merchandise sales** (`Gross Sales − Σ |qty × price|` over `CANCELLATION_RETURN`) — `0` negative days in archive; may still turn negative under future/injected cross-day cancels.
3. **Invoice count** (`COUNT(DISTINCT invoice_norm)` over `VALID_SALE`).
4. **Transaction-line count** (`COUNT(*)` over `VALID_SALE`).
5. **Gross quantity sold** (`Σ quantity` over `VALID_SALE`).
6. **Returned quantity** (`Σ |quantity|` over `CANCELLATION_RETURN`).
7. **Average invoice value (AIV)** (`Σ inv_rev ÷ COUNT(DISTINCT invoice_norm)` over `VALID_SALE`, `NULL` if denom = 0) — invoice-level aggregation first; heavily right-skewed (`p50 = £301`, `max = £168,470`).
8. **Average selling price (ASP)** (`Gross Sales ÷ Gross Quantity` over `VALID_SALE`, `NULL` if denom = 0).

*(All 8 exclude `2011-12-09` from full-day volume-drop alerting via `is_full_day_comparable = false`.)*

### Nine Core Data-Quality Metric Groups
1. **Column NULL rates** (denom: `raw_rows` per column; `Customer ID` shows strong seasonal wave `14.6%`→`37.9%` — require rolling baseline, not fixed threshold!).
2. **Exact & overlap duplicate rate** (denom: `raw_rows`; split `overlap_removed` vs `within_dataset_exact_duplicates_removed`).
3. **Repeated `(Invoice, StockCode)` rate** (denom: `staged_dedup_rows`; monitor-only spike detector).
4. **Invalid `Quantity` rate** (denom: `staged_dedup_rows`; `qty = 0` OR non-`C` `qty < 0` OR non-int).
5. **Invalid `Price` rate** (denom: `staged_dedup_rows`; **split explicitly** into `price = 0` share and `price < 0` share, plus non-`A` negative-price count).
6. **Invalid date & ID format rate** (denoms: `raw_rows` for dates; `staged_dedup_rows` for invoice regex & `is_unknown_stockcode`).
7. **Schema & invoice consistency** (denoms: `raw_rows` for type-cast failures; `COUNT(DISTINCT invoice_norm)` for multi-country / multi-customer / mixed-null / multi-date / mixed-sign invoices — all `0` in clean archive, strong regression invariants! Do **not** enforce 1 country per `Customer ID` because `13` customers span >1 country).
8. **Raw & deduplicated volume + missing batch** (counts + calendar-spine check against `dim_trading_calendar`; `2011-12-09` excluded from full-day drop tests).
9. **Simulated event & ingestion freshness** (lag metrics using `ingested_at` vs `invoice_date` under batch replay — **not applicable** to static archive load).

*(Statistical baselines on KPIs and `Customer ID` NULL rate must remain strictly causal: `calendar_date < d` and `is_full_day_comparable = true`.)*

---

## 11. Unresolved Limitations & Explicit Non-Goals

- **No source-side confirmation for 14 inferred shutdown days** (6 holiday Sundays + 8 Xmas/NY shutdown weekdays) — absence of transactions alone cannot prove formal store closure; tagged `INFERRED_FROM_DATA`.
- **No external catalog/ERP key** to definitively resolve `PADS` (19 rows), `SP1002` (3 rows), `DCGS*` (149 rows), `C3` (1 row), or `GIFT` (1 row) — preserved explicitly as `UNRESOLVED` / `UNKNOWN`.
- **No parent-invoice foreign key** linking cancellations to original sales; heuristic matching remains excluded from V1 KPIs (`556444` ↔ `C556445` `£38,970` stays an explicit documented exception).
- **No VAT, COGS, payment settlement, or timezone metadata** in Online Retail II — "revenue" means gross/net merchandise line value as recorded in GBP, not audited GAAP/IFRS revenue.
- **Explicit non-goals in Phase 2:** No database tables, dbt models, ingestion pipeline, anomaly detectors, backend routes, or frontend components are built here.
