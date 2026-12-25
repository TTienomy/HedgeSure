# HedgeSure v0.3 – Portfolio Treasury Risk Lab

**Python 3.10+ | no third-party packages | no paid API key | local web dashboard | research simulation only.**

This version preserves the v0.2 single-policy M0–M8 lab and adds a distinct
nine-strategy portfolio research engine. It separates *order pooling*, *natural
cashflow offset* and *post-event rebalancing*. Existing historical JSON files
from v0.2 can be reused. Full legacy documentation: [README_SINGLE_POLICY.md](README_SINGLE_POLICY.md).

## Quick start (VS Code / macOS)

Open this directory in VS Code and run:

```sh
python3 run.py
```

- Single-policy lab: http://127.0.0.1:8501/
- Portfolio lab: http://127.0.0.1:8501/portfolio.html

In Demo mode every FX rate and rainfall observation is artificial. Demo results
test the implementation, not commercial performance.

## Historical experiments

Copy the original `data/real_Cologne.json` (and any existing Bonn/Aachen files)
from the older directory into the new `data/` folder. Do not overwrite the
old project. Download missing locations (ECB official reference fixes and
Open-Meteo historical ERA5 rainfall reanalysis).

```sh
python3 run.py download-portfolio --locations Cologne,Bonn,Aachen,Paris,Dublin,Miami,Houston
```

Existing files are reused; add `--refresh` if data fixings differ across cached
files or a refresh is intentionally wanted. No automatic synthetic fallback.
German locations and Paris/Dublin use EUR by default; Miami/Houston use USD by
default. Location/currency and policy terms are constructed scenarios, not
actual insurer products.

Run the preregistered illustrative scenario suite (all fee and receipt settings
are predefined, no holdout fitting):

```sh
python3 portfolio_suite.py --source real
```

Or run separate experiments:

```sh
# A: concentrated EUR book, no natural receipts
python3 run.py portfolio --source real --locations Cologne,Bonn,Aachen --output outputs/clustered_eur

# B: identical book and risks, remove fixed ticket cost to isolate order batching
python3 run.py portfolio --source real --locations Cologne,Bonn,Aachen --ticket-fee-gbp 0 --output outputs/clustered_no_ticket

# C: EUR-only wider geography, equal number of policies and currency
python3 run.py portfolio --source real --locations Cologne,Paris,Dublin --output outputs/diversified_eur

# D: two-currency book; no cross-currency netting
python3 run.py portfolio --source real --locations Cologne,Paris,Dublin,Miami,Houston --output outputs/mixed_fx

# E: same mixed book with hypothetical certain same-currency maturity receipts
python3 run.py portfolio --source real --locations Cologne,Paris,Dublin,Miami,Houston --receivable-ratio 0.1 --output outputs/mixed_receipts
```

For instant offline testing use `--source demo` in place of `--source real`.
The default payout is 10,000 **native units**, so EUR and USD contracts are not
identical GBP-equivalent sums insured. Customize book limits using:

```sh
python3 run.py portfolio --source demo --book portfolio_examples/mixed_book.json --output outputs/custom
```

The book is a JSON list with distinct `id`, supported `location`, `currency`
(EUR or USD), and positive `limit`. Repeated locations share the same rainfall
series, which is intentional for multiple contracts on the same risk.

## Strategy definitions (portfolio IDs distinct from M-series)

| ID | Strategy | Trade rule |
|---|---|---|
| P0 | No hedge | Keep gross claims minus booked receipts unhedged |
| P1 | Separate rolling forwards | Buy each policy's rolling expected liability; separately sell any booked receivable |
| P2 | Pooled rolling forwards | Buy or sell aggregate expected liability less booked receipts once per currency/maturity |
| P3 | Separate hybrid | P1 + positive post-trigger top-ups separately for each claimed policy; no unwind |
| P4 | Pooled hybrid, buy only | P2 + max(0, total realized claims - total expected claims); reuse surplus hedge capacity |
| P5 | Pooled signed rebalance | P2 + signed (realized - expected) adjustment after release, including unwinding excess |
| P6 | Batched post-trigger | Hedge booked receipts at inception; buy actual claim amount only after release if forward tenor remains |
| P7 | Event-contingent | Pre-agreed conditional strike on known claim; separate receipt hedge; reservation on full policy cap |
| P8 | Pooled FX min variance | Train-only signed, bounded constant hedge coefficient per currency, not joint cross-currency optimization |

**Hedge convention**: positive signed notional buys foreign currency, negative
sells it. All GBP cashflow and risk comparisons use the same matched net-claim
forward benchmark. For a currency/maturity group with realized claims L, known
future receipts R, inception forward F, settlement spot S and signed trades h_j:

```text
Net expense = (L − R) × S − Σ h_j × (S − F_j)
               + variable fees + ticket fees + premium (settlement value)
FX residual = Net expense − (L − R) × F
```

The default variable fee is 5 bps of trade-date GBP-equivalent absolute
notional. The default flat fee is £2 per executed nonzero leg. Both are
**assumptions**. The P7 fixed ticket is upon conditional activation only;
contract setup costs are not modeled. Reservation premium is charged on all
insured limits, independent of whether they trigger.

At zero receipts P1 and P2 have identical FX payoff before ticket fees; P2
saves the difference in order count times ticket fee; GBP turnover is unchanged.
If both transaction cost components are zero, P1 and P2 exactly coincide.
Pooling alone cannot reduce the amount of same-direction obligations.

P2 with receipts is different: signed inception quantity = total expected
liability minus booked receipts. Receipts are an **explicit hypothetical
certain cashflow** of a user-specified fraction of that currency book's insured
limits, falling due exactly on the matched settlement date. Default **0%**.
They are not observed reinsurance recoveries, assumed premium receipts, or free
funding. All strategies use the same receipts in that scenario. EUR can never
net USD directly. GBP gross turnover measures traded activity rather than
outstanding exposure or capital relief.

P4 and P5 may reduce or increase trading turnover / cost relative to P3.
P5 unwinds excess after no claims as well, so signed rebalancing can generate
extra tickets. P6/M6-style ordinary forward cannot eliminate pre-trigger
currency moves. P7 assumes availability of conditional forwards; pricing is
not dealer-quoted or risk-neutral calibrated.

P8 minimizes training-sample FX residual variance per currency (linear
absolute-notional fees included, fixed ticket fee excluded from the fit),
using separate positive and negative candidate coefficients bounded by
[-R, total limit − R]. FX correlation is not used to construct proxy positions
across currencies.

## Information timing and validation

- Policies begin Monday; rainfall is the seven-day sum. Assumed release is
  seven days after Sunday; settlement is normally next Monday plus selectable
  extra lag (up to seven days); post-trigger quotes must precede settlement.
- Synchronized complete windows across all selected location/currency series.
  Training uses only weeks with release and settlement before 2020-01-01;
  testing starts in 2020 through last full week of 2025. Local thresholds
  estimated from training only; rolling probabilities use previously released
  rainfall and eight prior pseudo-observations, not forecast vintages.
- Shared EUR/USD fixings are reconciled across local historical files; conflicts
  fail closed. Real data from user machine not replaced by synthetic.
  Portfolio Demo uses one shared seeded EUR/USD path across locations; previous
  single-location v0.2 Demo unchanged.
- Regional trigger correlation, Brier scores, conditional claim frequency,
  separate model SD, yearly performance and cost/SD Pareto indicator are
  diagnostic only. Keep a new evaluation period to select parameters: comparisons
  on 2020–2025 are not independent out-of-sample selection evidence if used to tune.
- No actual policy/claims dataset; no executable FX quotes, receivable default,
  collateral, variation margin, cross-entity legal netting, event-dependent
  liquidity, underwriting revenues, solvency or capital relief. 
- Distinct cohort forward maturities can overlap. Risk is measured per weekly
  *inception cohort*, not daily treasury equity or margin account P&L.

## Exports

`portfolio_report.json` includes full model assumptions, rows, ledger and
diagnostics. Smaller CSV exports:
- `portfolio_metrics.csv`, `portfolio_weekly.csv`: aggregate performance
- `pooling_comparison.csv`: P1→P2, P3→P4, P4→P5, P3→P5 marginal savings
- `currency_summary.csv`, `currency_buckets.csv`: signed native exposures by
  currency, quote date and settlement; residual nominal exposure auditable
- `trade_ledger.csv`: each executed leg, policy/group, dates, direction,
  GBP-equivalent turnover, fees and hedge P&L
- `location_validation.csv`, `trigger_correlation.csv`, `yearly_metrics.csv`,
  `policy_rows.csv`: regional or cohort-level diagnostic outputs

Suite also writes `suite_metrics.csv` and `suite_pooling.csv` combining scenarios
for convenient comparison. Scenario comparisons across different currency
composition should account for GBP-equivalent exposure and not infer geography
effects from differences in native insured limits.

Reference folder `reference_v02/` retains the three single-location empirical
metrics CSVs supplied by the user. They do not contain raw weather/FIX data for
the new regions, so they are not treated as portfolio evidence.
`demo_checks/` includes selected synthetic result CSVs generated in the build.

## Verification / scope

32 unit and API tests passed (legacy regression, trade and cashflow conservation,
currency separation, receipt offset, zero-fee pooling identity, no future
rain leakage, timing, custom book and exports). Separate and mixed synthetic
CLI runs completed. JS syntax and local HTML/API route tested; browser rendering
not exercised. Real multi-location experiment requires raw historical JSON on
your machine, which is not available here. FX funding, risk-neutral conditional
pricing, archived weather forecast models, live blockchain/settlement and
licensing are future research, not implemented in the portfolio engine.
