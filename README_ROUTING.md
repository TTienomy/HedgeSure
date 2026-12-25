# HedgeSure v0.6 — Liquidity-Constrained Settlement Routing

A local standard-library Python 3.10+ research application for cross-border
parametric insurance. v0.6 retains the v0.4 D9 FX policy and legacy v0.5
treasury engine, but replaces the settlement experiment with an actual hard
credit cap, a conditional sponsor-funding mechanism and four USD receipt
routing policies. No paid API, pip/npm install, wallet or live trade required.

## Quick start

Extract into a **new** directory. Copy cached `data/real_*.json` from v0.5
to this version's `data/` if you want the real historical experiment.

```sh
python3 run.py
```

Open http://127.0.0.1:8501/routing.html. Choose Demo or Real and a scenario.
Legacy pages remain at /treasury.html, /decision.html, /portfolio.html and /.
Use Control-C to stop the server. If port 8501 is occupied:

```sh
python3 run.py serve --port 8502
```

Offline demonstration with a deliberately tight facility:

```sh
python3 run.py routing --source demo --credit-limit-gbp 1000 --bank-receipt-lag 3
```

## Run the real historical suite and frontier

If you do not yet have local historical data, use the existing free downloader:

```sh
python3 run.py download-portfolio --locations Cologne,Paris,Dublin,Miami,Houston
```

Run the fixed scenario suite (16 scenarios × 4 strategies):

```sh
python3 routing_suite.py --source real --summaries-only
```

Run the rail-fee × bank-delay × credit-capacity grid (64 configurations × 4
strategies). This is an actual daily replay at each grid point, not the
v0.5 static break-even calculator:

```sh
python3 routing_frontier.py --source real
```

Optional seeded haircut stress:

```sh
python3 routing_frontier.py --source real --haircut-probability .02 --haircut-severity-bps 100 --output outputs/frontier_haircut
```

Send these five files first:
- `outputs/routing_suite/suite_settlement_metrics.csv`
- `outputs/routing_suite/suite_settlement_comparisons.csv`
- `outputs/routing_frontier/frontier_metrics.csv`
- `outputs/routing_frontier/frontier_comparisons.csv`
- `outputs/routing_frontier/frontier_capacity.csv`

To audit an individual path:

```sh
python3 run.py routing --source real --credit-limit-gbp 1000 --bank-receipt-lag 3 --output outputs/settlement_tight
```

This exports dated contractual obligations, actual cash transfers, daily
balances, and per-USD-receipt routing decisions. Share `settlement_daily.csv`,
`settlement_ledger.csv`, `settlement_routing.csv` for selected scenarios.
The suite can also export all path details by omitting `--summaries-only`.
Full CLI help: `python3 run.py routing --help`.

## Research design

Question: **When does a faster settlement rail improve payment feasibility
and risk-adjusted treasury costs under binding credit limits, relative to
efficient pooled fiat settlement?**

Every S policy retains the same D9 hedge, same historical cohort dates,
same contractual claim and receipt maturities, same external funding plan,
same credit capacity, and synchronous GBP cash posting within each day.

| ID | Routing policy |
| -- | -- |
| S0 | Bank for all receipts |
| S1 | Hypothetical instant USD stablecoin rail for every USD receipt; bank for EUR |
| S2 | Cost-aware: choose stablecoin for a USD receipt when estimated marginal net benefit is positive |
| S3 | Feasibility-first: choose stablecoin if it reduces today's projected compulsory shortfall, or meets the S2 cost rule |

S2/S3 use only information observed at the current contractual receipt
fixing. They are interpretable one-step heuristics, **not** optimal
multi-period policies, causal estimates, or guarantees of feasibility.
At zero modeled bank lag, adaptive policies use the bank by design.
S1 remains always-on even with zero bank lag. No actual distributed ledger
or asset is used; GBP-equivalent conversion at the contractual fixing,
instant USD rail posting and no exchange or issuer default are assumptions.
EUR receipts never use the USD rail.

## Funding and hard credit constraints

v0.5 allowed the cash account to borrow past the credit line, and some
scenarios had no recurring funding for years of claims. v0.6 explicitly
separates pre-agreed sponsor support for underlying liabilities from
temporary liquidity demand. This is an isolation experiment, **not
empirically calibrated premiums, profitability or sustainable insurer
capital requirements**.

At each claim maturity:
- net native liability = gross claims − all booked receipts, including
  late receipts. The sponsor contributes the positive net amount × the
  claim-date FX fixing × support ratio. Confirmed loss support is fully
  pre-agreed and assumed available on the claim maturity date; the
  underlying premium/claim expense remains in the economic cost.
- Negative net liability becomes a scheduled sponsor capital return,
  measured at the claim fixing and scheduled for the last contractual
  receipt maturity. It is a discretionary surplus sweep, paid only from
  excess positive cash above opening working capital after compulsory
  obligations and margin are satisfied. The remaining unpaid return is
  reported separately and incurs opportunity cost. It is not a credit
  default or late insurance claim. This can temporarily support liquidity
  when the sponsor is not fully funded, so report deferred returns.
- Fixed working capital (£1,000 default) and £30/cohort operating allowance
  are hypothetical additional equity/operating financing, not revenue.
  They are not estimated using the holdout to make results favorable.
- Structural gap before financing = D9 contractual expense − actual
  positive sponsor support − operating allowance + **scheduled** capital
  returns, whether paid or deferred. It excludes opening equity, rails,
  financing and delay charges. Positive values indicate planned net
  funding insufficiency before settlement/financing, not a separate
  estimate of insurer insolvency. The 90% support scenario intentionally
  creates a structural gap and must not be presented as pure timing risk.

The common signed GBP cash account can draw only up to its committed
credit capacity. Receipts reduce drawn debt automatically before cash
accumulates. A day's same-day available funds pay claims first (FIFO),
then forward losses/fees, then margin and financing obligations; partial
payments allowed. Unpaid compulsory obligations are tracked in a queue
and carried forward; interest and facility fees themselves obey the
credit cap. Credit never exceeds the limit. Parent surplus sweeps never
use borrowed money. Priority is an explicit simulation assumption, not
legal advice or a real CSA.

Required per-trade IM/VM uses the v0.5 prior-fixing mark methodology.
Actual margin posted is limited by available cash plus credit. A fall
in required margin returns only amounts previously posted; unpaid
margin targets cannot generate phantom release cash. Unlike temporary
ordinary arrears, unmet margin is measured as a balance shortfall which
can disappear as the requirement changes or at contract maturity.
Days of hedge payment or margin failure are separately marked infeasible.
Subsequent D9 contractual P&L is retained conditional on the contracts
continuing even if collateral or fees are unpaid. **This is a diagnostic
path, not an enforceable strategy or a dealer close-out/default model.**

## Routing rule and economic cost

At USD contractual maturity, the bank lag is modeled in weekdays (no
bank holidays); the stable rail is immediately available. The bank fee,
stable fee and actual haircut are deducted from the receipt when posted.
No route accelerates legal receipt maturity. S2/S3 know only today's
observed cash balance, currently due obligations, credit line and the
expected haircut probability × severity. A deterministic hash of the
receipt ID and seed assigns a hypothetical Bernoulli haircut **after**
selection; the same receipt receives the same shock across policies
and fee/line sensitivities. The default probability is zero. Scenario
haircuts are not calibrated depeg observations and independent receipt
shocks are not a realistic persistent issuer run.

For a receipt amount R and calendar posting delay L, let the expected
immediate amount be R less stable fee and expected haircut. Compare
projected drawn debt and claim arrears with/without the immediate net
credit, assuming today's obligations and marginal savings stay constant
over L days. The S2 estimate is:

```text
estimated net benefit =
    (avoided drawn principal × borrowing rate × L/365)
  + (avoided claim arrears × late-claim rate × L/365)
  - (stable fee + expected haircut - bank fee)
```

S3 also chooses stable if it reduces the current projected mandatory
shortfall (claims + hedge/fee obligations + margin/financing gaps),
regardless of positive net benefit. Multiple USD receipts on a day are
processed deterministically; earlier realized receipts can affect later
decisions. Future receipts or realized haircuts are not consulted.
The actual economic cost is computed ex post on the entire daily path:

```text
D9 contractual expense (including accrued unpaid claims/fees)
+ bank or stable settlement fees + realized haircut loss
+ daily borrowing interest + committed line fee
+ noncash capital opportunity cost + noncash claim delay cost
```

Credit commitment fee is a hypothetical annual rate on full facility
capacity; drawn principal also accrues borrowing interest. Capital
opportunity cost is the hurdle rate on opening equity plus deferred
capital returns. Claim delay cost uses end-of-day unpaid claim principal
× scenario annual rate/365. This is a proxy, not an actual statutory
penalty, or a monetary value of customer distress. Unpaid claims are
never counted as savings. Economic cost can be negative in synthetic
data when hypothetical receipts exceed claims; that is not measured
insurance profit.

## Metrics and comparison standards

- **Claim arrears days**, delayed claim principal (newly late amount only,
  not double-counted daily), claim amount-days and on-time principal share.
- Hedge/margin shortfall days, posted vs required collateral, unpaid
  financing, peak total compulsory shortfall, terminal unpaid balance.
- Peak drawn credit never exceeds line: under a hard cap, reduced arrears
  are more meaningful than peak debt alone.
- Actual sponsor support, scheduled vs actual capital returns, structural
  gap before financing, credit interest, fees, haircut and proxy delay
  costs, and number/volume of USD receipts routed.
- Contract feasibility = no end-of-day compulsory arrears or margin gap on
  any date. Full-cycle feasibility additionally requires nonpositive
  structural gap, no terminal borrowing and no deferred sponsor return.
  This is a conservative diagnostic and not a solvency guarantee.
- Paired comparisons include S0 vs S1/S2/S3, S1 vs S2, S2 vs S3. Report cost
  and actual shortfalls separately. Never call an infeasible cheap strategy
  the winner.

## Fixed scenarios and capacity frontier

16 predefined scenario settings (base, matched, 14-day delay, tight line,
no credit, long bank lag, tight + long lag, expensive credit, same-day bank,
high margin, cheap rail, two haircut stresses, structural underfunding,
zero allowance, and bank fee). Four policies per scenario; all use the same
v0.4 common cohort dates. Cash calendar held common within each scenario
and over all permissible bank posting lags, with a short trailing window.

Grid: bank delay 0/1/3/5 business days × USD rail fee 0/5/10/25 bps × credit
cap £1,000/2,500/5,000/10,000; other terms fixed to base, optional haircut.
64 settings × 4 policies. Every cell produces observed replay cost and
feasibility, not inferred break-even from a straight line. The capacity
summary finds the **minimum tested** line associated with no contract gap
and, separately, with the full-cycle criterion. Blanks mean no tested line
passed; do not extrapolate minimum capacity beyond the sampled lines.
This grid is a prescribed sensitivity analysis on an already-used
historical holdout, not independent out-of-sample tuning or a recommendation
for a real institution. Terms should later be calibrated using execution,
facility, payment SLA and stablecoin data.

## Validation

- 63 automated tests (legacy + v0.6) covering cap/arrears conservation,
  no phantom margin releases, sponsor return rule, contemporaneous routing,
  expected vs realized haircut, same-day/zero-fee control, structural
  funding gap, calendar and cost reconciliation, and API/export.
- `demo_checks_v06/` holds the synthetic 64-row scenario summary and
  256-row frontier. These are code validation results, not historical
  evidence. `reference_v05/` retains the user's real v0.5 summary.
- No raw historical caches were available in the build environment;
  real v0.6 execution remains to be run locally. JavaScript syntax and
  HTTP route tested; visual browser rendering not exercised.
- See README_TREASURY.md and README_DECISION.md for prior models. Existing
  v0.5 `treasury`, legacy `decision`, `portfolio` and `backtest` commands
  are retained.
- Run tests: `python3 -m unittest discover -s tests -v`.

No production lending, insurer closure, wallet, smart contract, transaction
signing, payment-network integration or regulatory capital calculation.
