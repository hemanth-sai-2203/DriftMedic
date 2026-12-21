# UCI Online Retail II — Actual Dataset Profiling Report

**Source workbook:** `data/raw/online_retail_II.xlsx` (UCI Repository ID `502`, DOI `10.24432/C5CG6D`)  
**File size / SHA-256:** `45,622,278` bytes / `bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980` (verified unchanged from Phase 2)  
**Reproducible script:** [profile_online_retail_ii.py](../analytics/profiling/profile_online_retail_ii.py) (single-pass read-only `openpyxl` streaming; no workbook modifications)  
**Structured outputs:** `analytics/profiling/outputs/profile_summary.json` and `analytics/profiling/outputs/stockcode_catalogue.csv` (`*.csv` is gitignored per repo policy)  
**Environment:** Python `3.12.2`, `pandas 2.2.2`, `openpyxl 3.1.5`, `numpy 2.2.6`, `matplotlib 3.9.2`

> **Fact vs. provisional label:** Counts, types, overlap checks, and temporal statistics below are **verified facts** read directly from the workbook. Record-class and `StockCode` group assignments (`VALID_SALE`, `MERCHANDISE_PROVISIONAL`, etc.) are **provisional read-only groupings** applying the Phase 0 rules for exploration only — no rows were deleted, cleaned, or modified.

---

## 1. Workbook & Worksheet Overview

The documented two-sheet structure matches the actual workbook exactly. Both sheets contain identical headers with zero leading/trailing spaces and zero rows outside the 8-column layout.

| Sheet Name | `openpyxl` `max_row` | Data Rows (excl. header) | Cols | Exact Header Names | Min `InvoiceDate` | Max `InvoiceDate` |
| --- | ---: | ---: | ---: | --- | --- | --- |
| `Year 2009-2010` | `525,462` | `525,461` | `8` | `Invoice`, `StockCode`, `Description`, `Quantity`, `InvoiceDate`, `Price`, `Customer ID`, `Country` | `2009-12-01 07:45:00` | `2010-12-09 20:01:00` |
| `Year 2010-2011` | `541,911` | `541,910` | `8` | Same 8 headers verbatim | `2010-12-01 08:26:00` | `2011-12-09 12:50:00` |

- **Combined raw rows (before overlap resolution):** `1,067,371`
- **Combined date coverage:** `2009-12-01 07:45:00` through `2011-12-09 12:50:00` (note: final day `2011-12-09` ends at midday `12:50`)
- **Timestamp precision:** **Minute precision** — `0` rows have non-zero seconds or microseconds; `0` rows sit at midnight `00:00:00`; `0` non-datetime values.

---

## 2. Column-Level Data-Quality Profile (Combined Raw: `1,067,371` rows)

| Column | Null | Blank Str | Missing % | Distinct (Raw) | Raw Excel Python Types | Trimming Diffs | Notable Formatting / Quality Issues |
| --- | ---: | ---: | ---: | ---: | --- | ---: | --- |
| `Invoice` | `0` | `0` | `0.00%` | `53,628` | `int`: `1,047,871`; `str`: `19,500` | `0` | Mixed `int`/`str` Excel storage. Strictly 3 patterns: `^[0-9]{6}$` (`1,047,871`), `^C[0-9]{6}$` (`19,494`), `^A[0-9]{6}$` (`6`: `A506401`, `A516228`, `A528059`, `A563185`, `A563186`, `A563187`). |
| `StockCode` | `0` | `0` | `0.00%` | `5,305` (`5,131` upper+trim) | `int`: `932,385`; `str`: `134,986` | `1` (`'47503J '`) | **174** case/whitespace collisions (173 upper/lower pairs like `15056BL`/`15056bl`, `47566B`/`47566b`, `M`/`m`, plus 1 trailing-space `'47503J '`). |
| `Description` | `4,382` | `0` | `0.41%` | `5,698` | `str`: `1,062,985`; `None`: `4,382`; **`int`: `4`** | **`213,035`** | 20% of rows have leading/trailing spaces. **4 integer descriptions** (SKU swaps/typos; see below). **1,190** normalized `StockCode`s map to >1 normalized description (incl. internal notes like `check`, `damages`, `damaged`, `?`, `found`, `missing`, `ALAN HODGE CANT MAMAGE THIS SECTION`). |
| `Quantity` | `0` | `0` | `0.00%` | — | `int`: `1,067,371` | `0` | `0` non-integer values; `0` zero values; `22,950` negative; extreme wholesale outliers (`+80,995`, `-80,995`, `+74,215`, `-74,215`). |
| `InvoiceDate` | `0` | `0` | `0.00%` | — | `datetime`: `1,067,371` | `0` | Clean Excel timestamps; hours range `06:00`–`21:00` (`1` row at 21:00); zero parse failures. |
| `Price` | `0` | `0` | `0.00%` | — | `float`: `1,057,347`; `int`: `10,024` | `0` | `5` negative (all `A`-prefix bad debt), `6,202` zero, `1,061,164` positive; **`18` rows with >2 decimals** (`PADS=0.001`: 17 rows; **`BANK CHARGES=0.001`: 1 row**). |
| `Customer ID` | `243,007` | `0` | `22.77%` | `5,942` (non-null) | `int`: `824,364`; `None`: `243,007` | `0` | **Zero float values in raw Excel** (float `17850.0` only appears if loaded naively into Pandas float64). All `824,364` non-null IDs are strictly 5-digit integers. |
| `Country` | `0` | `0` | `0.00%` | `43` | `str`: `1,067,371` | `0` | Includes non-sovereign/catch-all labels (`Unspecified`, `EIRE`, `RSA`, `European Community`, `Channel Islands`, `West Indies`, `Hong Kong` & `Bermuda` at 100% null `Customer ID`). |

**Notable verified `Description` integer anomalies (all 4 rows, all `Price = 0`, `Customer ID = NULL`):**
- `490007` (`2009-12-03`): `StockCode=84347`, `Description=21494`, `Quantity=-720`
- `516016` & `516017` (`2010-07-16 10:11`): `StockCode=22467` (`Description=22719`, `Qty=+2`) paired with `StockCode=22719` (`Description=22467`, `Qty=-2`) — SKU swap/transfer pair
- `572891` (`2011-10-26`): `StockCode=23343`, `Description=20713`, `Quantity=-400`

**Invoice-level and customer-level consistency (checked on `1,033,036` deduplicated rows):**
- Multi-`Country` invoices: **`0`**
- Multi-`Customer ID` invoices: **`0`**
- Mixed null/non-null `Customer ID` invoices: **`0`**
- Multi-date invoices: **`0`**
- Mixed positive/negative `Quantity` invoices: **`0`**
- Customers associated with >1 `Country`: **`13`** (e.g., `12370`: Austria/Cyprus; `12394`: Belgium/Denmark; `12413`: France/Spain; `12417`: Belgium/Spain; `12422`: Australia/Switzerland)

---

## 3. Actual Dataset Statistics (Per Sheet vs. Combined Views)

| Statistic | `Year 2009-2010` | `Year 2010-2011` | Combined Raw (incl. overlap) | Overlap-Resolved (`s1 < Dec 1`) | Overlap-Resolved + Exact Dedup |
| --- | ---: | ---: | ---: | ---: | ---: |
| **Total rows** | `525,461` | `541,910` | `1,067,371` | `1,044,848` | **`1,033,036`** |
| **Distinct `Invoice` (raw)** | `28,816` | `25,900` | `53,628` | `53,628` | `53,628` |
| **Distinct `StockCode` (raw / norm)** | `4,632` / `4,480` | `4,070` / `3,958` | `5,305` / `5,131` | `5,305` / `5,131` | `5,305` / `5,131` |
| **Distinct non-null `Customer ID`** | `4,383` | `4,372` | `5,942` | `5,942` | `5,942` |
| **Distinct `Country`** | `40` | `38` | `43` | `43` | `43` |
| **Min `InvoiceDate`** | `2009-12-01 07:45` | `2010-12-01 08:26` | `2009-12-01 07:45` | `2009-12-01 07:45` | `2009-12-01 07:45` |
| **Max `InvoiceDate`** | `2010-12-09 20:01` | `2011-12-09 12:50` | `2011-12-09 12:50` | `2011-12-09 12:50` | `2011-12-09 12:50` |
| **`Quantity < 0 / = 0 / > 0`** | `12,326 / 0 / 513,135` | `10,624 / 0 / 531,286` | `22,950 / 0 / 1,044,421` | `22,557 / 0 / 1,022,291` | `22,496 / 0 / 1,010,540` |
| **`Price < 0 / = 0 / > 0`** | `3 / 3,687 / 521,771` | `2 / 2,515 / 539,393` | `5 / 6,202 / 1,061,164` | `5 / 6,024 / 1,038,819` | `5 / 6,014 / 1,027,017` |
| **Missing `Description`** | `2,928` (`0.56%`) | `1,454` (`0.27%`) | `4,382` (`0.41%`) | `4,275` (`0.41%`) | `4,275` (`0.41%`) |
| **Missing `Customer ID`** | `107,927` (`20.54%`) | `135,080` (`24.93%`) | `243,007` (`22.77%`) | `235,287` (`22.52%`) | `235,151` (`22.76%`) |
| **Missing other 6 cols** | `0` | `0` | `0` | `0` | `0` |

*(Distinct counts of `Invoice`, `StockCode`, `Customer ID`, and `Country` match across Raw, Overlap-Resolved, and Exact-Dedup views because no unique key exists exclusively inside removed duplicate rows.)*

---

## 4. December 1–9, 2010 Sheet Overlap & Duplicate Analysis

**Verified result: Both sheets are 100.00% identical across `2010-12-01`–`2010-12-09`, including duplicate multiplicities.**

- Rows in `Year 2009-2010` dated `>= 2010-12-10`: **`0`**
- Rows in `Year 2010-2011` dated `< 2010-12-01`: **`0`**
- Overlap window (`2010-12-01`–`2010-12-09`):
  - `Year 2009-2010`: **`22,523`** rows (`22,202` unique, `321` within-sheet exact duplicates, `1,088` distinct invoices)
  - `Year 2010-2011`: **`22,523`** rows (`22,202` unique, `321` within-sheet exact duplicates, `1,088` distinct invoices)
  - Multiset intersection: **`22,523`** (`0` rows only in sheet 1, `0` rows only in sheet 2; `0` unmatched invoices)
  - Daily counts (identical on both sheets; Dec 4 was Saturday with `0` rows): `12-01`: `3,108`; `12-02`: `2,109`; `12-03`: `2,202`; `12-05`: `2,725`; `12-06`: `3,878`; `12-07`: `2,963`; `12-08`: `2,647`; `12-09`: `2,891`.

**Exact workbook duplicate reconciliation:**

| Component | Count | Notes |
| --- | ---: | --- |
| `Year 2009-2010` within-sheet exact duplicates | `6,865` | Includes `321` inside Dec 1–9, 2010 |
| `Year 2010-2011` within-sheet exact duplicates | `5,268` | Includes the same `321` inside Dec 1–9, 2010 |
| Overlap rows removed (`s1`, `>= 2010-12-01`) | `22,523` | `100%` exact mirror of `s2` Dec 1–9 |
| Remaining within-sheet exact duplicates after overlap | `11,812` | Exact identity: `6,865 + 5,268 − 321 = 11,812` |
| **Total exact duplicates across full workbook** | **`34,335`** | `22,523 + 11,812 = 34,335` |
| **Final unique rows** | **`1,033,036`** | `1,067,371 − 34,335 = 1,033,036` (`diff` vs global dedup = `0`) |

**Repeated `(Invoice, StockCode)` pairs inside deduplicated `1,033,036` rows (do NOT auto-drop):**
- Distinct repeated pairs: **`11,165`** (`11,615` extra lines)
- Pairs with differing `Quantity`: **`10,970`**
- Pairs with differing `Price`: **`932`**
- Pairs with differing `InvoiceDate`: **`10`** (including `2` where *only* `InvoiceDate` differs)
- Pairs with differing `Description`: **`2`**

---

## 5. `StockCode` Catalogue & Classification Evidence

Full per-code inventory exported to `analytics/profiling/outputs/stockcode_catalogue.csv` (**`5,131`** normalized distinct codes from `5,305` raw variants).

### Pattern & Provisional Group Summary

| Pattern | Distinct Codes | Raw Rows | Dedup Rows | Net Line Revenue (£) |
| --- | ---: | ---: | ---: | ---: |
| `5_DIGIT` (`^[0-9]{5}$`) | `3,590` | `932,385` | `901,941` | `16,634,980.18` |
| `5_DIGIT_1_2_ALPHA` (`^[0-9]{5}[A-Za-z]{1,2}$`) | `1,480` | `128,893` | `125,115` | `2,291,286.00` |
| `NON_STANDARD` (all others) | `61` | `6,093` | `5,980` | `-70,732.48` |
| **Total** | **`5,131`** | **`1,067,371`** | **`1,033,036`** | **`18,855,533.70`** |

*(Zero codes matched `5_DIGIT_3+_ALPHA` or non-5-digit pure numeric patterns.)*

### Evidence Table for Requested Special & Ambiguous `StockCode`s (Deduplicated Rows)

| Code / Family | Raw Vars | Dedup Rows | Sheets | Qty `(min, med, max)` | Price `(min, med, max)` £ | Inv `(Num / C / A)` | Cust % | Net Sum £ | Observed Description / Evidence |
| --- | --- | ---: | --- | --- | --- | --- | ---: | ---: | --- |
| `POST` | `POST` | `2,086` | Both | `(-16, 2, 1000)` | `(0.0, 18.0, 8142.75)` | `1858 / 228 / 0` | `95.1%` | `110,430.41` | `POSTAGE` (2,079); 7 `Price=0` |
| `DOT` | `DOT` | `1,425` | Both | `(-1, 1, 1000)` | `(0.0, 152.8, 4505.17)` | `1422 / 3 / 0` | `1.1%` | `309,844.10` | `DOTCOM POSTAGE` (1,423); 7 `Price=0` |
| `C2` | `C2` | `277` | Both | `(-1, 1, 200)` | `(0.0, 50.0, 150.0)` | `270 / 7 / 0` | `91.7%` | `13,136.00` | `CARRIAGE` (274); 3 `Price=0` — **confirmed delivery/carriage fee** |
| `D` | `D` | `173` | Both | `(-720, -1, 192)` | `(0.01, 18.42, 1867.86)` | `5 / 168 / 0` | `98.3%` | `-12,879.63` | `Discount` (173). **5 positive `D` rows**, all in `Year 2009-2010` (`504700`, `509979`, `519808` qty 192, `535657`, `536158`) |
| `M` | `M\|m` | `1,392` | Both | `(-1350, 1, 1600)` | `(0.0, 12.78, 38970.0)` | `858 / 534 / 0` | `78.0%` | `-83,311.28` | `Manual` (1,392). Includes **`C496350`** (only `C` row with `Qty=+1`) & **`C556445`** (`-£38,970.00` reversing `556444`!) |
| `B` | `B` | `6` | Both | `(1, 1, 1)` | `(-53594.36, -24993.97, 11062.06)` | `0 / 0 / 6` | `0.0%` | `-147,614.08` | `Adjust bad debt` (6). `A563185` is **`+£11,062.06`**; other 5 are negative (`A506401`, `A516228`, `A528059`, `A563186`, `A563187`) |
| `BANK CHARGES` | `BANK CHARGES` | `100` | Both | `(-11, -1, 1)` | `(0.001, 42.12, 18910.69)` | `34 / 66 / 0` | `37.0%` | `-35,482.25` | `Bank Charges` (94) / ` Bank Charges` (6); 1 row at `£0.001` |
| `AMAZONFEE` | `AMAZONFEE` | `36` | Both | `(-1, -1, 1)` | `(1.0, 5942.57, 17836.46)` | `3 / 33 / 0` | `0.0%` | `-221,520.50` | `AMAZON FEE` (36) |
| `CRUK` | `CRUK` | `16` | `2010-2011` only | `(-1, -1, -1)` | `(1.6, 471.77, 1100.44)` | `0 / 16 / 0` | `100.0%` | `-7,933.43` | `CRUK Commission` (16) |
| `ADJUST` | `ADJUST` | `67` | `2009-2010` only | `(-1, 1, 1)` | `(4.57, 49.35, 5117.03)` | `36 / 31 / 0` | `91.0%` | `6,835.24` | `Adjustment by john on 26/01/2010 ...` |
| `ADJUST2` | `ADJUST2` | `3` | `2009-2010` only | `(1, 1, 1)` | `(72.45, 300.13, 358.47)` | `3 / 0 / 0` | `100.0%` | `731.05` | `Adjustment by Peter on Jun 25 2010 ` |
| `S` | `S` | `101` | Both | `(-1, -1, 1)` | `(2.8, 30.0, 605.18)` | `3 / 98 / 0` | `0.0%` | `-5,991.11` | `SAMPLES` (101) — **confirmed non-merchandise samples** |
| `TEST001`, `TEST002` | Exact | `15`, `2` | `2009-2010` only | `(-2..10)` / `(1)` | `(0..4.5)` / `(0..1.0)` | `11/4/0`, `2/0/0` | `100%`, `50%` | `202.50`, `1.00` | `This is a test product.` |
| `PADS` | `PADS` | `19` | Both | `(-1, 1, 1)` | `(0.0, 0.001, 36.6)` | `18 / 1 / 0` | `100.0%` | `-36.58` | `PADS TO MATCH ALL CUSHIONS` (19); **17 rows priced at `£0.001`**, 1 at `£0`, 1 cancel at `£36.60` (looks like cushion add-on/placeholder fee) |
| `gift_0001_10..90` (9 codes) | Lowercase | `100` | `10..50`: Both; `60..90`: `2009-10` | `(-1, 1, 30)` | `(0.0, —, 69.56)` | `99 / 1 / 0` | `0.0%` | `1,686.60` | `Dotcomgiftshop Gift Voucher £XX.00` (excl. tax); 1 anomalous note `'to push order througha s stock was '` (`gift_0001_20`); 22 rows at `£0` |
| `DCGS*` (34 codes) | Uppercase | `149` | Mixed | `(-90, —, 100)` | `(0.0, —, 17.35)` | `149 / 0 / 0` | `0.0%` | `1,118.23` | **Retail SKUs sold via dotcom/ebay guest channel** (e.g., `DCGS0058` *MISO PRETTY GUM*, `DCGS0076` *SUNJAR LED NIGHT NIGHT LIGHT*, `DCGSSGIRL`/`DCGSSBOY` party bags) mixed with `£0` negative-qty `ebay`/`update`/null write-offs |
| `SP1002` | `SP1002` | `3` | `2009-2010` only | `(-27, 1, 4)` | `(0.0, 2.95, 2.95)` | `3 / 0 / 0` | `66.7%` | `14.75` | `KID'S CHALKBOARD/EASEL` (2); 1 write-off (`Qty=-27, Price=0`) |
| **`C3` (UNKNOWN)** | `C3` | `1` | `2009-2010` only | `(-4999)` | `(0.0)` | `1 / 0 / 0` | `0.0%` | `0.00` | Null description; zero-price write-off |
| **`GIFT` (UNKNOWN)** | `GIFT` | `1` | `2009-2010` only | `(-9)` | `(0.0)` | `1 / 0 / 0` | `0.0%` | `0.00` | Null description; zero-price write-off |

*(Total `NON_STANDARD` = 61 codes: 7 accounting + 3 postage + 1 discount + 3 test/sample + 9 `gift_0001_*` + 34 `DCGS*` + `PADS` + `SP1002` + `C3` + `GIFT` = **61 exact**!)*

---

## 6. Transaction & Business Distribution Analysis (Provisional, Dedup Rows)

### Provisional Record-Class Reconciliation (`1,033,036` exact)

| Provisional `record_class` | Rows | Share % | `Customer ID` Null % | Sum `Qty × Price` (£) |
| --- | ---: | ---: | ---: | ---: |
| `VALID_SALE` | `1,003,214` | `97.11%` | `22.59%` | `19,642,692.15` |
| `CANCELLATION_RETURN` | `17,914` | `1.73%` | `1.83%` | `-716,425.97` |
| `ZERO_PRICE_LINE` *(incl. all non-`C` `Qty < 0` write-offs)* | `5,928` | `0.57%` | `98.99%` | `0.00` |
| `NON_MERCHANDISE_FEE` (`POST`, `DOT`, `C2`, `D`) | `3,961` | `0.38%` | `38.83%` | `420,530.88` |
| `ACCOUNTING_ADJUSTMENT` (`B`, `ADJUST*`, `AMAZONFEE`, `BANK CHARGES`, `CRUK`, `M`) | `1,620` | `0.16%` | `25.80%` | `-488,295.25` |
| `PENDING_UNKNOWN_STOCKCODE` (`PADS`, `gift_0001_*`, `DCGS*`, `SP1002`, `C3`, `GIFT`) | `281` | `0.03%` | `92.53%` | `2,819.50` |
| `NON_MERCHANDISE_TEST_SAMPLE` (`S`, `TEST001`, `TEST002`) | `118` | `0.01%` | `86.44%` | `-5,787.61` |
| **Total** | **`1,033,036`** | **`100.00%`** | **`22.76%`** | **`18,855,533.70`** |

- **Pending-code revenue sensitivity:** Only `220` rows (`£2,925.66`, **`0.015%`** of provisional gross sales) inside `PENDING_UNKNOWN_STOCKCODE` have `Qty > 0` and `Price > 0`.
- **Non-`C` negative-quantity discovery:** All **`3,393`** non-`C` rows with `Quantity < 0` have **`Price = 0` AND `Customer ID = NULL`** (`2,633` null descriptions; top notes: `check` 121, `damages` 83, `?` 81, `damaged` 78, `missing` 27, `sold as set on dotcom` 20). In the profiling script's `if` precedence, `price == 0` ran before `qty < 0`, placing them under `ZERO_PRICE_LINE` instead of `INVENTORY_ADJUSTMENT`.
- **`C`-prefix edge cases:** Only **`1`** row has `C`-prefix + `Quantity >= 0`: `C496350` (`StockCode=M`, `Manual`, `Qty=+1`, `Price=£373.57`, `2010-02-01`). **`0`** `C`-prefix rows have `Price <= 0`.

### Daily & Line-Level Distributions (`604` Active Days, `39,516` Valid Sales Invoices)

| Series | Min | p05 | p25 | Median (p50) | p75 | p90 | p99 | Max | Mean |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Daily dedup lines | `273` | `775` | `1,204` | `1,552` | `2,005` | `2,850` | `4,007` | `5,292` | `1,710.3` |
| Daily valid sales invoices | `11` | `30` | `49` | `62` | `78` | `102` | `131` | `151` | `65.4` |
| Daily gross sales (£) | `3,439.67` | `10,693.60` | `21,277.93` | `28,180.09` | `39,971.86` | `54,880.05` | `88,769.13` | `198,094.64` | `32,521.01` |
| Daily net sales (£) | `3,439.67` | `10,567.30` | `20,724.39` | `27,623.17` | `38,656.46` | `53,128.12` | `82,727.73` | `110,623.68` | `31,334.88` |
| Daily return value (£) | `0.00` | `19.05` | `132.22` | `346.31` | `776.59` | `1,581.77` | `8,753.61` | `168,564.38` | `1,186.14` |
| Daily AIV (£) | `228.07` | `302.90` | `375.46` | `446.96` | `541.63` | `682.92` | `1,203.95` | `4,502.15` | `495.40` |
| Daily ASP (£) | `0.31` | `1.36` | `1.65` | `1.79` | `1.96` | `2.18` | `2.77` | `5.78` | `1.82` |
| Line `Quantity` (`VALID_SALE`) | `1` | `1` | `1` | `4` | `12` | `24` | `108` | `80,995` | `11.15` |
| Line `Price` £ (`VALID_SALE`) | `0.03` | `0.42` | `1.25` | `2.10` | `4.13` | `7.62` | `16.95` | `1,157.15` | `3.34` |
| Invoice revenue £ (`VALID_SALE`) | `0.19` | `20.40` | `150.32` | `301.23` | `484.40` | `905.56` | `4,103.92` | `168,469.60` | `497.08` |

- **Negative net-sales days:** **`0`** (the two largest mega-orders were reversed on the *same day*).
- **Extreme wholesale + cancellation pairs:**
  - `581483` (`2011-12-09 09:15`, `23843`, `+80,995 × £2.08 = £168,469.60`) ↔ `C581484` (`09:27`, `−80,995`, `−£168,469.60`) — reversed **12 min later** (explaining `2011-12-09` gross peak `£198,094.64` vs. net `£29,530.26`).
  - `541431` (`2011-01-18 10:01`, `23166`, `+74,215 × £1.04 = £77,183.60`) ↔ `C541433` (`10:17`, `−74,215`, `−£77,183.60`) — reversed **16 min later**.
  - Cross-day bulk cancel: `2010-09-27` (`gross_qty = 125,468`) vs. `2010-09-28` (`C524235`, France, **`−87,167`** units, `£11,880.84`).
  - **Manual cancellation of a merchandise sale:** `556444` (`2011-06-10`, `Qty=60`, `£38,970.00`, `Customer ID=15098`) ↔ **`C556445`** (`2011-06-10 15:31`, `StockCode=M`, `Qty=−1`, `£38,970.00`).
- **Top countries (43 total):** United Kingdom dominates (`91.80%` of dedup rows, `85.53%` of provisional gross sales, `£16.80M`), followed by EIRE (`3.17%` sales, `£623k`), Netherlands (`2.80%`, `£550k`), Germany (`1.95%`, `£383k`), France (`1.58%`, `£311k`), and Australia (`0.85%`, `£168k`). Long tail includes 15 countries below `0.05%` of rows (smallest: Saudi Arabia, `10` rows).

![Daily Volume and Provisional Sales](assets/profiling/daily_volume_and_revenue.png)
![Log-Scale Distributions](assets/profiling/distributions_qty_price_invrev.png)
![Customer ID Missingness Over Time](assets/profiling/customer_id_missingness_over_time.png)
![Countries and Record Classes](assets/profiling/country_and_record_class_breakdown.png)

- **`Customer ID` missingness spikes:** Monthly missingness ranges from `14.64%` (`2010-10`) to **`37.22%` (`2010-12`)** and **`37.91%` (`2011-01`)**, with daily peaks up to `87.53%` (`2011-08-30`). That seasonal/holiday-adjacent wave matters for statistical baseline false-positive control.

---

## 7. Temporal & Trading-Calendar Analysis

- **Calendar span:** `2009-12-01` to `2011-12-09` = **`739` calendar days** (`604` days with transactions, **`135` missing days**).
- **Missing days breakdown (`135` total):** **`104` Saturdays** + **`31` non-Saturday dates** — **every single non-Saturday gap aligns with UK public holidays or Christmas–New Year closures:**
  - `2009-12-24` to `2010-01-03` (Christmas/New Year; Sat `12-26` & Sat `01-02` included in Saturday count)
  - `2010`: Good Friday (`04-02`), Easter Sun/Mon (`04-04`, `04-05`), Early May (`05-03`), Spring (`05-31`), Summer (`08-30`)
  - `2010-12-24` to `2011-01-03` (Christmas/New Year)
  - `2011`: Good Friday (`04-22`), Easter Sun/Mon (`04-24`, `04-25`), **Royal Wedding Bank Holiday (`2011-04-29`)**, Early May (`05-02`), Spring (`05-30`), Summer (`08-29`)
- **Active Saturday contradiction:** **`2009-12-05` (Saturday)** has **`402` dedup lines, `30` valid sales invoices, `£9,803.05` provisional gross sales**. All other 104 Saturdays are empty.
- **Weekday means (active days only):** Thu (`79.3` inv, `£38.9k`) > Tue (`68.7`, `£37.3k`) ≈ Wed (`68.4`, `£32.5k`) ≈ Mon (`66.4`, `£36.3k`) > Fri (`60.5`, `£32.0k`) > Sun (`48.7`, `£18.0k`) > Sat (`30.0`, `£9.8k`, n=1).
- **Hours of day:** `06:00`–`21:00` (peak `12:00` with `154,256` lines; `1` row at `21:00`).
- **Year-1 vs. Year-2 (exact 12-month non-overlapping comparison):**

| Period | Active Days | Dedup Lines | Valid Invoices | Gross Qty | Gross Sales (£) | Return Value (£) | Net Sales (£) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `2009-12-01`–`2010-11-30` | `299` | `496,394` | `19,743` | `5,626,494` | `9,395,871.28` | `240,524.81` | `9,155,346.47` |
| `2010-12-01`–`2011-11-30` | `297` | `511,395` | `18,957` | `5,248,634` | `9,632,333.24` | `301,809.80` | `9,330,523.44` |

*(Strong Q4 seasonality: November peaks at `£1.43M` in 2010-11 and `£1.45M` in 2011-11 — >2.5× February's ~`£508k–£538k`. `2011-12` is partial: 8 active days, Dec 1–9 only.)*

![Weekday and Monthly Seasonality](assets/profiling/weekday_and_monthly_seasonality.png)

> **Freshness note:** The original workbook contains **no ingestion timestamps or batch IDs**. Ingestion freshness was **not** measured here and will only be testable via simulated replay in later phases.

---

## 8. Dataset-Specific Risks & Observations

1. **Case/whitespace fragmentation on `StockCode` (`174` collisions):** Joins or DQ checks without `TRIM(UPPER(StockCode))` silently split 174 codes across variants (and `'47503J '` has trailing whitespace).
2. **`Description` whitespace (`213,035` rows) & mixed Excel types (`4` ints):** Naive string assumptions fail on integer cells unless explicitly coerced to text on load; internal notes (`check`, `?`, `damages`, typos) contaminate product labels.
3. **Invoice/reversal asymmetry via `M` (`Manual`):** `556444` (`+£38,970.00` valid sale) is offset by `C556445` (`StockCode=M`, `−£38,970.00`). Excluding `M` from `CANCELLATION_RETURN` leaves a phantom `£38,970` in `Net Merchandise Sales` on `2011-06-10`.
4. **Partial final day (`2011-12-09`, ends `12:50`):** Combined with the `£168.5k` same-day order/cancel pair, `2011-12-09` produces severe volume/AIV/return distortions in raw monitoring unless flagged as a partial day.
5. **High-amplitude `Customer ID` NULL seasonality (`14.6%`→`37.9%`):** Winter `2010-12`/`2011-01` roughly doubles mid-year missingness — naive fixed thresholds around `22.8%` will generate chronic false positives.
6. **Sub-penny prices (`£0.001`):** `17` `PADS` rows + `1` `BANK CHARGES` row require at least `NUMERIC(12, 3)` (or `4` dp) in PostgreSQL so precision is not silently rounded to `0.00`.
7. **Multi-country customers (`13`):** Do not add a hard dbt uniqueness test asserting 1 `Country` per `Customer ID` (1 `Country` per `Invoice` *is* 100% invariant).

---

## 9. Comparison Against Phase 0 Assumptions

| Phase 0 Assumption | Actual Verified Finding | Impact / Action |
| --- | --- | --- |
| 2 sheets, ~1,067,371 rows, Dec 1 2009–Dec 9 2011 | **Confirmed** (`525,461 + 541,910 = 1,067,371`) | Locked |
| Dec 1–9, 2010 overlap duplicates rows; confirm identity | **Confirmed 100% identical** (`22,523` rows, `0` diffs, incl. `321` internal dups) | Sheet-overlap rule (`Year 2010-2011` canonical) is lossless |
| `Customer ID` stored as float (`17850.0`) | **Refuted for raw Excel** (`int` + `NoneType`, 0 floats) | Artifact came from Pandas/CSV coercion; cast directly to text ID |
| Saturdays never have transactions | **Refuted by 1 date:** `2009-12-05` (`402` lines, `£9,803.05`) | Record `2009-12-05` as trading day exception in `dim_trading_calendar` |
| Missing non-Saturday dates = unknown gaps | **Explained:** all `31` match UK public holidays / Xmas–NY / 2011 Royal Wedding | Seed exact 31 closure dates cleanly; zero unexplained gaps |
| `C`-invoices might have `Qty ≥ 0` or `Price ≤ 0` | `1` `C` row has `Qty=+1` (`C496350`, `M`); `0` have `Price ≤ 0` | Handled by `ACCOUNTING_ADJUSTMENT` / `ANOMALOUS_RECORD` guardrails |
| `D` (Discount) always negative | **Refined:** `168` negative `C`-rows + `5` positive rows (2009-10) | Keep all `D` in `NON_MERCHANDISE_FEE` (discount subcategory) |
| Non-`C` `Qty < 0` vs `Price = 0` precedence | **Important finding:** ALL `3,393` non-`C` `Qty < 0` rows also have `Price = 0` | Check `non-C Qty < 0` **before** `Price = 0` in Phase 1 staging so `INVENTORY_ADJUSTMENT` isn't masked by `ZERO_PRICE_LINE` |
| `A`-prefix bad debt all `Price < 0` | **Refined:** `5` negative + `1` positive (`A563185`: `+£11,062.06`) | Route all `A`-prefix / `B` rows to `ACCOUNTING_ADJUSTMENT` regardless of sign |

---

## 10. Remaining Uncertainties Identified During Initial Profiling *(Resolved Below)*

*(Original questions recorded at the end of initial profiling; see Section 11 and [dataset_contract.md](dataset_contract.md) for final Phase 2 decisions.)*

1. **Final classification of `DCGS*` (34 codes, `149` rows):** Evidence shows mixed retail guest-channel items + `ebay`/`update`/null write-offs (0% `Customer ID`, `£1,118.23`). Confirm whether to keep excluded in `NON_MERCHANDISE`/guest channel or treat `Qty > 0, Price > 0` `DCGS*` rows as `VALID_SALE`.
2. **Final classification of `gift_0001_*` (`100` rows), `PADS` (`19` rows, `£0.001`), `SP1002` (`3` rows), `C3` (`1`), and `GIFT` (`1`):** Recommend `gift_0001_*` → `NON_MERCHANDISE_FEE` (vouchers), `PADS` → `NON_MERCHANDISE_FEE` (packaging/placeholder) or `VALID_SALE` exclusion, `SP1002` → `VALID_SALE` (2 positive rows are *KID'S CHALKBOARD/EASEL*), and `C3`/`GIFT` → `INVENTORY_ADJUSTMENT` / `UNKNOWN_STOCKCODE` quarantine.
3. **Rule precedence between `INVENTORY_ADJUSTMENT` and `ZERO_PRICE_LINE`:** Because all `3,393` non-`C` `Qty < 0` rows have `Price = 0`, confirm ordering `INVENTORY_ADJUSTMENT` *before* `ZERO_PRICE_LINE` (so `ZERO_PRICE_LINE` tracks strictly positive-qty zero-price lines).
4. **Handling `M` manual reversals of real sales (`C556445` vs. `556444`, `£38,970`):** Confirm whether to keep `M` strictly out of V1 `Net Merchandise Sales` (documenting `£38,970` as a known source-system quirk) or add an explicit paired-exception note in the audit ledger.
5. **Handling `2009-12-05` (Saturday) and `2011-12-09` (partial half-day):** Mark `2009-12-05` explicitly in `dim_trading_calendar` as an active exception (`EXPECTED_TRADING_DAY` or `SPECIAL_TRADING_SATURDAY`), and exclude partial `2011-12-09` from full-day statistical volume-drop evaluation.
6. **Price column scale in PostgreSQL:** Use at least `NUMERIC(14, 3)` (or `NUMERIC(14, 4)`) to preserve `£0.001` values on `PADS` and `BANK CHARGES`.

---

## 11. Final Phase 2 Policy Close-Out (Separate from Empirical Observations)

Sections 1–9 preserve the original **empirical read-only profiling facts** as observed. All final **policy decisions** for Phase 3 ingestion are now frozen in:

- **Authoritative contract:** [dataset_contract.md](dataset_contract.md)
- **Machine-readable `StockCode` rules:** [stockcode_classification.yaml](../analytics/config/stockcode_classification.yaml)

**Key updates discovered during targeted Phase 2 close-out verification:**
- **Two hidden 5-digit non-merchandise codes discovered** via description scan across all `5,070` numeric/suffixed codes: `23444` (`81` rows; `80` *Next Day Carriage* at `£15`/`£30` + `1` null-desc `£0` row) and `22016` (`3` rows; *Dotcomgiftshop Gift Voucher £100.00* at `£83.33` ex-VAT + `2` `£0` rows). Both are now explicitly overridden as `NON_MERCHANDISE_FEE` **before** the merchandise regex. *(Note: the provisional counts in Section 6 predate those two overrides; exact finalized counts will be reconciled in Phase 3 staging.)*
- **Exact invoice-context verification:** `C496350` (`M`, `Qty=+1`, `£373.57`) is finalized as `ACCOUNTING_ADJUSTMENT` (`MANUAL_ENTRY_SIGN_ANOMALY`, not `CANCELLATION_RETURN`). Customer `15098`'s 17-minute timeline on `2011-06-10` confirms `C556445` (`M`, `−£38,970.00`) reversed clerical entry `556444` (`60 × £649.50`) before re-entry `556446` (`1 × £649.50`); deterministic rules keep `C556445` in `ACCOUNTING_ADJUSTMENT` with an explicit audit flag (no heuristic return matching).
- **Seven top-level classes finalized:** Retired provisional labels `PENDING_UNKNOWN_STOCKCODE` and `NON_MERCHANDISE_TEST_SAMPLE` as top-level classes; `S`/`TEST*` sit inside `NON_MERCHANDISE_FEE` subtypes, `INVENTORY_ADJUSTMENT` runs **before** `ZERO_PRICE_LINE`, and unresolved/unknown codes (`PADS`, `SP1002`, `DCGS*`, `C3`, `GIFT`, unseen future codes) are explicitly preserved and excluded from sales KPIs.
- **Calendar verification refined:** `17` of the `31` non-Saturday gaps are confirmed official England & Wales statutory bank holidays (incl. `2011-04-29` Royal Wedding); the remaining `14` (`6` holiday Sundays + `8` Xmas–NY shutdown weekdays) are explicitly labelled `INFERRED_HOLIDAY_CLOSURE`, not statutory holidays. `2009-12-05` (`10:00`–`16:00`, `32` invoices, `0` `C`-invoices) is a confirmed special trading Saturday; `2011-12-09` (`08:00`–`12:50`, `49` invoices) is excluded from full-day volume-drop comparisons.
- **Target `Price` type locked:** `NUMERIC(14, 3)` (exact decimal preserving `£0.001` rows).
