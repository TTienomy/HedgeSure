# HedgeSure v0.4 — Treasury Decision Engine

Python 3.10+ standard library only. No real financial orders, paid API or live-wallet connection. Legacy single-policy and portfolio labs remain available, alongside a new strict-information decision engine.

## Quick start

Open this folder in VS Code. To run locally:

```sh
python3 run.py
```

- Decision lab: http://127.0.0.1:8501/decision.html
- Portfolio lab (legacy v0.3): http://127.0.0.1:8501/portfolio.html
- Single-policy (legacy v0.2): http://127.0.0.1:8501/

Use Demo mode for synthetic weather and synthetic shared FX. The browser
Decision lab uses default fixed GBP/EUR/USD rates of 4%, 2%, 4%; CLI allows
changing them. These are scenarios, not observed yield curves.

## Run the historical experiment

Copy the `data/real_*.json` files from your v0.3 folder into this version's
`data/` folder. The default decision book is Cologne, Paris, Dublin (EUR) and
Miami, Houston (USD), equal 10,000 native currency limits. Existing historical
data are reusable; do not overwrite the old project.

If any files are missing:

```sh
python3 run.py download-portfolio --locations Cologne,Paris,Dublin,Miami,Houston
```

Run a single scenario:

```sh
python3 run.py decision --source real --output outputs/decision_matched
```

Run all nine scenarios with common coverage:

```sh
python3 decision_suite.py --source real
```

Or use `--source demo` to test without Internet. You can choose custom location
sets or a JSON book using the same portfolio contract schema. CLI examples:

```sh
python3 run.py decision --source real --receipt-delay-days 7 --matched-receipt-share .5 --output outputs/decision_partial
python3 run.py decision --source real --risk-tolerance-gbp 200 --output outputs/decision_loose
python3 run.py decision --source real --ticket-fee-gbp 10 --forward-fee-bps 10 --output outputs/decision_high_fee
python3 run.py decision --source demo --book portfolio_examples/mixed_book.json --output outputs/custom_decision
```

For detailed argument definitions use `python3 run.py decision --help`.
Prior project commands `portfolio`, `backtest` and `portfolio_suite.py` are
unchanged. Their old behavior is deliberately preserved so legacy results can
be reproduced; see `README_PORTFOLIO.md` and `README_SINGLE_POLICY.md`.

## D-series strategy definitions

New results have D-series IDs instead of P-series. These are **not numerically
identical to P-series**: all D-series benchmarks use strict as-of data rules
and the same maturity coverage.

| Model | Rule |
|---|---|
| D0 | No hedge on either claims or receipts |
| D4 | Strict pooled hybrid: rolling initial hedge, buy-only residual top-up |
| D5 | Strict full signed rebalance: rolling initial hedge; buy/sell entire residual at post-confirmation fixing |
| D6 | Hedge known receipts at inception; hedge actual claims after release |
| D9F | Cost-aware signed adjustment using training-only frozen post-forward volatility |
| D9 | Cost-aware signed adjustment using walk-forward matured post-forward volatility |
| D9B | Cost-aware buy-only adjustment with same walk-forward estimator |

All rolling strategies D4/D5/D9F/D9/D9B use identical initial positions.
Matched receipts offset expected claims at inception. Delayed receipts are
short-hedged independently at their own maturity. The optional buy-only
constraint does not close a net short residual by selling FX. D0 represents the
same modeled net cashflows without any FX derivative.

The initial trade uses only weather whose assumed publication is **strictly
before the initial fixing**, not merely before the next Monday's policy start.
This corrects a timing weakness discovered in v0.3: release on Sunday could
otherwise be included in a decision priced at the prior Friday. v0.4 also
prices the original forward to the actual maturity fixing rather than the
scheduled date if a holiday rolls settlement. Existing v0.3 data are reference
only; do not compare D-series directly with old P-series results as if like-for-like.

## Derivation: cost-aware optimal post-release action

For a known post-release net currency position remaining after the original hedge:

- u: signed residual native-currency exposure (positive payable, negative surplus)
- q: signed incremental forward trade; bounded to the residual in the same direction
- v: sample variance of settlement spot minus post-forward proxy, GBP/native squared over the remaining horizon
- a: variable fee per native unit = post spot × fee bps / 10,000
- K: fixed GBP fee for any nonzero trade
- tau: risk tolerance (GBP **per currency/maturity bucket and decision horizon**)

Assume zero conditional mean of the post-forward payoff, no price impact and
no other hedges. Solve

```text
min_q [ v (u-q)^2 /(2 tau) + a |q| + K 1(q != 0) ]
```

For v>0 the best candidate conditional on trading is

```text
q* = sign(u) × max(|u| - a × tau / v, 0)
no-trade band = a × tau / v + sqrt(2 × tau × K / v)
```

Execute the candidate only if it strictly improves the objective vs q=0.
The buy-only strategy additionally prohibits q<0. A zero estimated variance or
no time before settlement means no trade. Higher tau accepts more remaining
risk to avoid execution costs. This objective minimizes *estimated remaining
post-release risk and fees*, not the whole policy's FX variance or actual
insurer profit. The objective does not use the eventual settlement fixing to
decide q. The logged P&L uses that fixing only for ex-post valuation.

D9F fits v on the last 104 already-settled training windows before 2020-01-01.
D9/D9B estimate variance on the latest up to 104 post-forward payoff windows
whose settlement fixing is **strictly prior** to the current decision quote
(with minimum 20 samples). Actual horizons may differ slightly due to holidays.
Both use the same weekly forecast policy, fixed rainfall thresholds fitted in
2010–2019, observed historical fixing values and assumed rates. The latter
recalibrates volatility only; no full rolling retraining of the insurance
contract or threshold, no future weather forecast. Date-only fixing rules are
conservative, not a timestamped executable market feed.

## Maturity matching

`--receivable-ratio .1` denotes a **hypothetical certain booked future cash receipt**
equal to 10% of the total policy limit within each currency/cohort. It is neither
observed insurance revenue nor a generated profit.

- At receipt delay 0 all these receipts match the claim settlement date.
- At delay 7 and matched share 0.5, only half are in the claim-date bucket.
- At delay 14 and matched share 0, all receipts mature separately.
- Delayed receipts are separately valued at their actual later currency fixing,
  with a different forward strike, booked at initial quote. No presumed FX or
  principal netting against a date on which cash has not arrived.

For each currency & weekly origination cohort the cashflow benchmark is the
matched native net cashflow times its initial forward less delayed receipt
times its own maturity forward. Costs sum the eventual net GBP expense minus
signed hedge P&L plus modeled fees. EUR and USD amounts are never combined as
native notional. A known receipt from a different cohort is not netted even
if its settlement happens to coincide; actual daily enterprise-wide liquidity
management and margin are future work.

The **bridge proxy** is min(max(claim - same-date receipts,0),delayed receipts),
translated at the claim-date FX fixing. This is a principal-only potential
maturity mismatch measure, not financing expense, outstanding aggregate daily
borrowing, credit loss, collateral or cash balances.

All D-series scenario tests drop weeks without fixing coverage for the maximum
14-day receipt delay, even when the scenario is fully matched. Consequently
this version's demo has 310 instead of 312 holdout weeks. The actual output
explicitly records dates excluded; common coverage avoids varying the sample
when changing settlement mismatch. The training sample is independently
restricted to pre-2020 released and settled claim observations.

## Fixed research suite

| Scenario | Changed assumption |
|---|---|
| matched_base | 10% certain receipts matched; 5 bps variable, £2 ticket, tau £50 |
| partial_delay7 | Half of receipts delayed 7 days |
| full_delay14 | All receipts delayed 14 days |
| no_receipts | No known receipts |
| no_ticket | £0 fixed ticket, 5 bps variable |
| zero_fees | Both variable and fixed fee zero; D9 must equal D5 |
| higher_fees | 10 bps variable and £10 fixed |
| risk_tight | tau £10 |
| risk_loose | tau £200 |

The whole suite is prescribed in advance. Comparing scenario results is a
sensitivity analysis, not optimization on the 2020–2025 holdout. This period
has been used to guide earlier research and is not pristine unseen validation.
Use a future independent evaluation period or a properly nested model selection
protocol before claiming a best strategy. Never optimize tau by the reported
holdout results and advertise those same results as independent evidence.

## Exports to share

Suite folder `outputs/decision_suite/`:

- `suite_decision_metrics.csv` — all nine scenarios × seven strategies
- `suite_decision_comparisons.csv` — marginal cost savings, fee/P&L attribution,
  avoided post orders, SD and ES change
- `suite_maturity_summary.csv` — matched/delayed native cashflows and bridge proxy

Each scenario additionally exports:

- `decision_metrics.csv`, `decision_weekly.csv`, `decision_yearly.csv`
- `decision_audit.csv` — information, quote and settlement dates, variance sample,
  last settled observation, signed residual, no-trade band, chosen action,
  estimated objective before/after trade and estimated remaining SD
- `policy_timing.csv`, `forecast_validation.csv`
- `maturity_buckets.csv`, `maturity_summary.csv`, `decision_trade_ledger.csv`
- `decision_report.json` — all data, parameters, warnings and nested ledger

Share the three suite summaries first; for robustness checks share selected
`decision_weekly.csv`, `decision_audit.csv` and `maturity_buckets.csv`.
Full suite outputs are intentionally verbose (about 137 MB uncompressed in
the demo); ZIP the output folder if sharing full audit data.

## Verification and limitations

42 unit/integration tests passed, including legacy regression, strict initial
quote and post-settlement information timing, zero fee identity, no-trade
formula, higher fee/tolerance monotonicity, future weather perturbation,
no tenor, separate maturity, signed per-date cashflow and fee accounting,
export and HTTP API. All nine synthetic scenarios ran on common dates; synthetic
summary tables are in `demo_checks_v04/`. `reference_v03/` holds user-supplied
historical portfolio summaries, not raw weather/FX. Historical v0.4 backtesting
requires the complete local cached JSON; not available in the build environment.
JS syntax and HTTP routes tested, browser visual rendering not exercised.
No live bank API, smart contract, dealer quote, capital or collateral model,
full portfolio risk-averse optimization or exposure netting across cohort
origination dates. No new live historical forecast vintage download.

This remains a research tool, not trading advice or a production system.
