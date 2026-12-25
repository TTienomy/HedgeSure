# HedgeSure v0.5 — Treasury & Liquidity Engine

A local, no-paid-API Python 3.10+ research application for cross-border
parametric insurance cashflow risk. v0.5 extends the v0.4 D-series FX
decision engine; the old backtests, UI and commands remain available.

## Quick start

Extract the ZIP and open the new folder in VS Code. Do not overwrite v0.4.
No pip/npm install required.

```sh
python3 run.py
```

Open http://127.0.0.1:8501/treasury.html. The dashboard runs the synthetic
demo or historical replay with local real data, displays daily funding,
collateral, reserve and debt profiles, and exports a strategy summary.
Legacy pages: /decision.html, /portfolio.html and /.

For the quickest offline test (deliberately thin budget):

```sh
python3 run.py treasury --source demo --weekly-budget-gbp 0 --opening-buffer-gbp 1000 --credit-limit-gbp 10000
```

## Run the real historical experiment

Copy the five existing `data/real_*.json` files from your local v0.3/v0.4
directory into this version's `data/`. If absent locally, fetch them using
the existing free ECB/Open-Meteo downloader:

```sh
python3 run.py download-portfolio --locations Cologne,Paris,Dublin,Miami,Houston
```

Then run the fixed suite:

```sh
python3 treasury_suite.py --source real --summaries-only
```

For full reproducible event and daily ledgers in a single real scenario:

```sh
python3 run.py treasury --source real --receipt-delay-days 7 --matched-receipt-share .5 --output outputs/treasury_real
```

Full scenario suite: remove `--summaries-only` (larger exports). Each real
cohort uses v0.4 weather/ECB fixings; no fake historical fallback. See
`python3 run.py treasury --help` for parameters. Example stress:

```sh
python3 run.py treasury --source real --weekly-budget-gbp 1500 --borrowing-rate .15 --initial-margin-rate .10 --output outputs/treasury_real_stress
```

Share these two files first:
- `outputs/treasury_suite/suite_treasury_metrics.csv`
- `outputs/treasury_suite/suite_treasury_comparisons.csv`

Then share `treasury_daily.csv` and `treasury_ledger.csv` from selected
scenarios to audit timing and explain excess credit usage. Every receipt in the
ledger records contractual date, cash posting date, currency and rail.

## Research questions and T-series comparison

Can institution-level cash allocation, collateral modeling and settlement
timing improve liquidity without increasing total economic cost too much?
Use paired comparisons on **identical cohorts** to isolate each change.
Each T-strategy reuses unchanged D-series hedge decisions.

| ID | FX model | Reserve | Same-day GBP cash handling | USD receipts |
| -- | -- | -- | -- | -- |
| T0 | D0 no hedge | Fixed | Gross debits first | Bank lag |
| T1 | D5 full signed rebalance | Fixed | Gross debits first | Bank lag |
| T2 | D9 cost-aware | Fixed | Gross debits first | Bank lag |
| T3 | D9 | Dynamic | Gross debits first | Bank lag |
| T4 | D9 | Dynamic | Synchronous daily pooling | Bank lag |
| T5 | D9 | Dynamic | Synchronous daily pooling | Hypothetical stablecoin rail |

T1/T2 compare FX hedging and the associated margin/fee costs; T2/T3 isolates
reserve allocation; T3/T4 isolates settlement pooling; T4/T5 evaluates the
rail's marginal costs versus the timing effect. T4 pools **GBP cash postings
on their actual availability date**, including postings from different
cohorts. It does not offset native EUR against USD or compress forward trades.
T5 uses an assumed USD rail only; no EUR conversion benefit is assumed.

## Ledger, funding, margin and capital mechanics

* Gross claims payable at their contractual FX fixings; matched and delayed
  receipts converted at their own contractual fixings, then available after
  a modeled bank posting lag (weekdays, not holidays). The GBP conversion
  is fixed at contractual maturity, not delayed to posting date.
* Cash-settled forward P&L on contractual maturity; execution fee paid on
  trade date. No physical principal delivery. The total decision cost
  **reconciles to v0.4 D0/D5/D9** independently of liquidity terms.
* A single GBP account tracks every event per day. Its signed balance is
  opening balance + external budget + reserve transfer + actual net postings
  − borrowing interest − intraday fee. Positive balance is cash, negative
  is financing outstanding. No automatic write-off or cash injection.
* At each cohort's first fixing, a **hypothetical external operational
  funding budget** is deposited. It is capital funding, never premium
  revenue or cost saving. Default £2,500/cohort is a scenario, not fitted to
  the holdout. Since actual underwriting funds are unavailable, aggregate
  debt can be structural underfunding, not solely receipt mismatch. The
  book starts isolated from legacy obligations. Reserve capital is separate
  callable equity; amounts can be allocated/returned from a hypothetical
  parent treasury at origination dates.
* Fixed reserve: £5,000 external cash allocation. Dynamic reserve: opening
  buffer floor, £25,000 cap; target 95th percentile of actual daily gross
  debits in preceding 90 calendar days (minimum 28 samples). Updated only
  at origination funding dates; excludes current/future balances. The reserve
  target is an equity allocation, not a guarantee of available residual cash.
  No interest on idle cash. Capital opportunity cost = annual hurdle rate ×
  allocated reserve / 365: an economic cost, not a cash ledger withdrawal.
* Collateral is per trade without CSA netting: initial margin equals 2% of
  GBP traded notional. Optional one-way variation margin equals max(0,
  negative mark-to-market) using strictly prior FX fixing and unchanged
  scenario rates. Daily margin changes move GBP cash; held balance is fully
  returned at settlement while full forward payoff is paid separately.
  No double counting margin as loss, no incoming counterparty margin,
  haircuts, remuneration, credit agreement or dealer quotation.
* T0–T3 conservatively assume debits precede operational credits within
  each day; T4–T5 assume synchronous GBP net cash settlement. Daily
  funding peak includes required interim bridge and closing debt. This is
  a conservative accounting bound vs an ideal synchronized pool, not
  timestamped execution.
* Overnight borrowing interest (8% per year by default) applied to the
  pre-financing negative closing balance; incremental intraday draw beyond
  opening/closing borrowing costs 0.1bp/day. Interest and intraday fee
  paid daily; reserve capital cost is noncash. Credit line £30,000 is a
  monitoring capacity **not a hard stop**: emergency debt still modeled,
  but excess and days over line explicitly reported.
* T5 posts USD receipts at contractual maturity rather than after modeled
  fiat posting delay (default 1 business day). It incurs 10bp rail fee
  and optional haircut; the converted gross receipt and charges remain
  separately auditable. T5 **does not** bring forward contractual
  delayed receipts, hedge USD/GBP, use EUR stablecoin, connect wallets,
  model token issuer/default risk or execute any blockchain transaction.

Total economic cost = FX decision cash expense + rail fee + rail haircut
+ borrowing interest + intraday fee + allocated reserve opportunity cost.
FX SD and FX ES95 are inherited D-series measures, excluding rail/funding
costs; never interpret them as new full-liquidity VaR/ES. Budget deposits
and residual reserve are not expenses; final cash/debt remains reported.

## Fixed scenario suite

11 predefined scenarios × 6 strategies: base, fully matched, full 14-day
delay, no weekly funding/thin liquidity, thin liquidity + 14-day delay,
constrained weekly funding (£250), thin liquidity + rail stress,
expensive funding, high margin, zero bank posting lag, high rail fees/haircut.
All compare the same weekly cohort dates, while cash posting end dates may
differ by scenario. Each strategy in a scenario uses the same cash date range.
These are sensitivity scenarios, not probabilities or holdout optimization.
The prior 2020–2025 cohort holdout has guided earlier development and is not
a pristine external validation period.

## Validation and provenance

- 52 unit and integration tests covering all legacy models plus T-series
  accounting, cash timing, strictly past reserve data, fee and lag zero
  equivalence, collateral release, no-margin limit, gross-first vs pool,
  credit breach monitoring, exports and HTTP routes.
- JavaScript syntax tested; actual browser visual rendering not tested.
- `demo_checks_v05/` contains the **synthetic** suite summaries from the
  build, not historical results. The demo data deliberately stress some
  scenarios with inadequate operational funding.
- `reference_v04/` contains the user's 2020–2025 real-weather/FX v0.4
  summary CSVs, 310 cohorts, not raw historical files. Reuse the prior
  data cache to run v0.5; the supplied summaries cannot reconstruct daily
  ledgers. The build environment had no raw real-data cache.
- See README_DECISION.md for D-series derivation, actual fixing and
  forecast-information timing.

Run the tests with `python3 -m unittest discover -s tests -v`.

This is an illustrative research system, not a financial institution's
production treasury, insurer solvency model, or blockchain settlement system.
