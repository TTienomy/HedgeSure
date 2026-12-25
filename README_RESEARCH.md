# HedgeSure v0.7 — Credit Capacity & Rolling Settlement Research

Python 3.10+ standard library. No pip/npm installation, wallet, paid API or live
transaction. v0.1–v0.6 interfaces and CLI scripts remain available.
v0.7 holds D9 hedge contracts and the underlying book fixed, varying only
payment routing, facility capacity and sponsor return terms.

## Start locally (Mac / VS Code)

Extract into a new folder. Preserve your existing versions. Copy the real
data cache from v0.6 if you already collected it:

```sh
cd ~/Downloads/HedgeSure-v0.7
cp ../HedgeSure-v0.6/data/real_*.json data/
python3 run.py serve --port 8502
```

Open http://127.0.0.1:8502/optimization.html. Demo is synthetic; choose Real
only if the required files exist. Stop with Control-C. If port 8501 is busy,
inspect the listener with `lsof -nP -iTCP:8501 -sTCP:LISTEN`. Do not kill
an unknown process. A different port is the safest alternative.

If no real data cache exists, run the existing free public-data downloader
from the new directory:

```sh
python3 run.py download-portfolio --locations Cologne,Paris,Dublin,Miami,Houston
```

The server is optional for the CLI tests below. Open a second terminal if
serving the dashboard.

## 1. Fine-grained credit capacity frontier

```sh
python3 capacity_frontier.py --source real
```

Default: 0 to £5,000, £250 increments, with bank lag 1/3/5 business days,
stablecoin fee 10 bps, and voluntary cash-only sponsor sweep. All 63
configurations × 5 routing policies are replayed (315 policy paths).
No monotonicity or binary-search assumption: each line is independently
tested. A minimum is the least *sampled* full-cycle feasible line, not a
continuous optimum or a line recommended for live deployment. A separate
field reports the lowest economic cost among sampled full-cycle feasible
lines. Blank means none in the grid. Increase the range when no feasible
line exists.

Outputs under `outputs/capacity_frontier/`:
- `capacity_metrics.csv`: all paths and contractual feasibility.
- `capacity_comparisons.csv`: matched-line policy comparisons.
- `capacity_summary.csv`: minimum sampled lines, peak draw, cost and
  reversals (a feasible lower sampled line followed by infeasible higher line).
- `capacity_bank_comparison.csv`: differences vs S0 at each policy's own
  least sampled full-cycle feasible line; distinguish commitment-limit savings,
  peak drawn reductions and actual economic cost differences.
- `manifest.json`: settings/provenance and completion flag.

Extended experiments, writing to separate directories:

```sh
python3 capacity_frontier.py --source real --sponsor-policy strict_due --max-line 10000 --output outputs/capacity_strict
python3 capacity_frontier.py --source real --lags 0 1 3 5 --fees 0 5 10 25 --step 500 --output outputs/capacity_fee_sensitivity
```

## 2. Matched sponsor return robustness & chronological diagnostics

```sh
python3 optimization_suite.py --source real --summaries-only
```

Bank delay 1/3/5, line £2,500/£5,000, two sponsor policies, five routes =
60 policy paths. These settings are pre-specified and not fitted on holdout.

- `cash_only_daily`: original v0.6 policy. Scheduled sponsor returns
  are deferred until all compulsory payments and margin are met and positive
  cash exceeds opening working capital. No borrowing for returns.
- `strict_due`: sensitivity scenario in which the same sponsor return
  principal becomes a contractual payment due on the scheduled date. Sponsor
  return is junior to claims, hedge fees/losses, margin and accrued facility
  charges, but may draw the committed line. Unpaid returns join the obligation
  queue and constitute a breach. Unreturned equity remains observable and
  bears the same capital-cost assumption. There is no double counting of
  unpaid returns as both new expense and claim.

Exports under `outputs/optimization_suite/`:
- `suite_optimization_metrics.csv`, `suite_optimization_comparisons.csv`
- `suite_optimization_periods.csv`: year partitions of each single continuous
  path, preserving cash/credit/margin/arrears between years; includes annual
  settlement incremental cost (rail + haircut + interest + commitment +
  opportunity cost + claim-delay penalty), not total underwriting cost.
- `funding_policy_diagnostics.csv`: matched sponsor-policy contrasts and
  lag contrasts at the same line and sponsor policy. Positive delta = second
  minus first. `deferred_sponsor_amount_days_gbp` measures the cumulative
  daily end-of-day deferred sponsor principal in GBP-days.
- `manifest.json`: completion flag and price provenance.

Remove `--summaries-only` to retain individual daily, cash and routing audits.
Use `--quick` for smaller demo smoke tests.

A lower cost on an infeasible path is not equivalent to an investable saving.
For a full-cycle comparison, require both paths to satisfy all daily
compulsory obligations and margin targets, nonpositive pre-financing
structural gap, no ending debt and no deferred sponsor return. Opening working
capital is not necessarily fully returned under this definition.

## 3. Routing benchmark

| ID | Rule |
|---|---|
| S0 | Bank only |
| S1 | All USD receipts via same-day stablecoin |
| S2 | v0.6 cost-aware heuristic |
| S3 | v0.6 day-of-payment feasibility-first heuristic |
| S4 | Rolling known-cash controller |

S4 enumerates two choices for each USD receipt at contractual maturity:
bank vs stablecoin. It projects current cash, unpaid claims, other due
principal, margin gap and already-fixed GBP bank receipts already scheduled
through the bank posting date (inclusive). It pays claims first, then the
aggregate other balance, and accrues facility charges under the hard line.
It ranks the two choices by (1) forecast cumulative compulsory shortfall
GBP-days, then (2) forecast interest + claim arrears penalty + rail fee +
expected haircut. Bank is preferred on ties and zero actual delay.

The simulation assumes today's obligations persist until paid; it cannot
predict new future claims, margin release/target changes, sponsor capital,
future FX, new receipts or voluntary future distributions. The projection
aggregates other obligations (including sponsor due obligations): it is not
an exact future priority/CSA model. Other same-day receipts not yet processed
are not included. This is a receding, limited-information two-branch
heuristic, not globally optimal MPC/LP, not a solver for facility size,
and not a proof that the policy is feasible. Audit fields record known bank
volume, horizon, shortfall/claim GBP-days, cost and selected route. S4 may
match S3 on many days; no assumption of superior performance.

## 4. Historical USDC/USD depeg replay (optional data import)

No real USDC price history is bundled. The `reference_v06/` directory holds
the five **user-supplied historical-weather/FX scenario summary CSVs**, not
the raw data and not USDC price history. The existing v0.6 Bernoulli haircut
scenario remains available on the Dashboard.

Free download option: Kraken's official daily OHLCVT archive instructions:
https://support.kraken.com/articles/360047124832-downloadable-historical-ohlcvt-open-high-low-close-volume-trades-data
Extract the USDC/USD 1440-minute candle file if available, named
`USDCUSD_1440.csv` (the importer expects eight headerless columns,
Unix UTC candle-open timestamp, O/H/L/C, VWAP, volume, count).
Archive pair/date coverage and file contents must be checked; this project
has not downloaded or verified a specific file. Alternatively normalize a
reliable USD-per-USDC daily source to a UTF-8 CSV with header `date,close`,
ISO dates, positive prices, unique dates, and one completed UTC daily close
per day.

```sh
python3 optimization_suite.py --source real --summaries-only \
  --depeg-csv ~/Downloads/USDCUSD_1440.csv --depeg-format kraken \
  --depeg-source "Kraken USDC/USD daily OHLCVT" \
  --output outputs/historical_depeg
```

For a normalized CSV omit `--depeg-format kraken`. Same flags apply to
`capacity_frontier.py`. Coverage must include every USD receipt date and
the 30 preceding calendar dates; missing dates or duplicates raise an
explicit error. No fabricated prices, forward-fill or extrapolation; missing
archive coverage must be resolved or the historical experiment cannot run.

The realized value haircut is max(0, 1 − close), capped so haircut + fee
cannot exceed principal. Premiums above par are ignored (conservative
valuation convention). Decisions use the arithmetic mean of prior 30 **completed**
UTC daily positive discounts, never the receipt-date close. The close on
the receipt date is used only ex post if stablecoin is selected. Daily venue
close is a coarse valuation proxy, not an execution price, observed real
insurance loss or actual settlement. The modeled same-day completion does
not prove a real rail operates this way. Input checksum, source and coverage
are stored in manifest; normalized-file source claims are user-supplied.

## 5. Validation and limitations

```sh
python3 -m unittest discover -s tests -v
```

All legacy scenarios are still runnable; v0.6 endpoints intentionally return
four strategies. `demo_checks_v07/` contains synthetic smoke and grid
outputs, not real observations. Real ECB/ERA5 files and USDC data are not
included. `README_ROUTING.md` describes v0.6; earlier READMEs describe
the older engines.

No fresh independent holdout exists in this package. The annual liquidity
reports are chronological diagnostic segments on a previously used holdout,
not an independently selected out-of-sample policy validation. A genuine
walk-forward policy calibration/facility selection process would also need
a pre-specified training policy and available operating information before
each selection date, realistic switching/state carry, and a fresh untouched
evaluation window. The rolling historical haircut estimate is strictly
backward-looking; this alone is not independent validation. No actual
blockchain payments, insurance balance-sheet solvency, dealer close-outs,
credit underwriting, execution access or bank holiday calendar are modeled.
