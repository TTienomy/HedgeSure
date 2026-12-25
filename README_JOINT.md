# HedgeSure v0.8.1 — Historical USDC Import & Joint Funding Frontier

A standard-library Python 3.10+ research app. No pip/npm install or paid API.
Previous v0.1–v0.7 engines and interfaces remain available. See
`README_RESEARCH.md` for v0.7 and the USDC historical-price import instructions.

## 1. Start

Extract to a new directory. If you already have the real historical cache,
copy the five raw weather/FX data files into the new directory:

```sh
cd ~/Downloads/HedgeSure-v0.8.1
cp ../HedgeSure-v0.8/data/real_*.json data/
python3 run.py serve --port 8502
```

Open http://127.0.0.1:8502/joint.html. Use Control-C to stop. If port 8502
is occupied, use `python3 run.py serve --port 8503`. CLI experiments do not
require the server. Use another terminal if serving the dashboard.
If no data cache exists, see README_RESEARCH.md for the original free
ECB / Open-Meteo downloader. Real mode fails if required files are missing.
Demo is synthetic.

## 2. Motivation: the user's v0.7 strict-due result

With real historical weather/FX and hypothetical settlement terms (10 bps,
zero haircut probability), minimum sampled S0 bank lines for lag 1/3/5
were £5,250 / £5,250 / £6,000. S3 minima were £3,750 / £3,750 / £4,000
(28.57%, 28.57%, 33.33% reductions). But with three business days of bank
lag, S3/S4 passed at £3,750 and failed at every sampled £4,000–£5,000
before passing again at £5,250 and higher tested lines. Thus the sampled
upper-tail feasible floor is £5,250 for both S0 and S3 in that lag scenario.
This is not a robust 28.57% reduction under all larger credit limits.
The two reference exports and five earlier v0.7 exports are in
`reference_v07/`; no raw market data is contained in the summaries.

## 3. Bounded sponsor-return facility

Previously sponsor distributions could defer indefinitely until the modeled
cash-only sweep found surplus, or become payable immediately under strict due.
v0.8 explicitly contracts for a capped, limited-tenor deferral facility.

- **Bank limit B:** hard cap on drawn external bank credit, same as v0.7.
- **Sponsor cap C:** maximum optional retention of already scheduled return
  principal. This is NOT a new sponsor capital injection and NOT a cap on
  the gross underwriting/claims support. The original modeled claims support
  is unchanged. Cap zero reproduces strict-due accounting.
- **Tenor T:** each optional return batch expires T calendar days after
  its original scheduled return date. Excess optional principal above C is
  promoted FIFO to a compulsory return; expiry promotes the remaining batch.
  Both are due on the applicable promotion day. Claims, hedge, margin and
  financing retain their prior priority. Sponsor returns are junior.
- Bank credit may fund compulsory sponsor repayment. An unpaid compulsory
  sponsor return is arrears, never fresh permitted facility funding.
  Optional balances cannot exceed C. Total unpaid returns (including arrears)
  can exceed C on failed paths; those days are explicitly flagged.
- After all compulsory payments and margin, spare positive cash above the
  opening working-capital reserve may pay optional returns FIFO. No voluntary
  borrowing for these payments.
- The sponsor cap has an annual commitment fee (default 1%) on the full
  contracted limit, paid through the financing queue. This is a separate
  assumed cost, in addition to opportunity cost on opening capital plus
  outstanding returned-later principal (default 6%). Bank fees and interest
  retain v0.7 day-order conventions; interest is computed before the junior
  sponsor return, so new junior-return draws bear interest from the next day.

The new nominal aggregate capacity is B+C. Peak joint usage is the maximum
over dates of (drawn credit + all outstanding scheduled sponsor return
principal). This is **not** the sum of two separate peaks and is an exposure
proxy, not a regulatory capital measure. Opening cash and gross underwriting
support are held fixed and excluded from this sum. For failed paths the
joint usage includes overdue balances; these are not committed financing.
No sponsor counterparty default/solvency or gross funding-cap model.

S0–S4 retain identical route rules. Sponsor liabilities promoted today
enter the due-obligation calculation. S4's short projection does not
forecast newly expiring sponsor batches, new claims, future margin or
sponsor sweeps; it approximates existing current obligations and already
fixed bank postings. The new cap fee is included in current modeled due
amount; future sponsor-cap charges are not separately projected in S4.
No future realized depeg close informs the route.

## 4. Joint frontier (first real experiment)

```sh
python3 joint_frontier.py --source real
open outputs/joint_frontier
```

Default: bank limits £0, £1k, £2k, £3k, £3,750, £4k, £5k, £5,250,
£6k, £8k; sponsor limits £0, £1k, £2.5k, £5k; 7-calendar-day tenor;
1% annual sponsor commitment fee; bank lags 1/3/5 business days; 10 bps
stablecoin fee. 120 configurations × 5 models = 600 paths. Explicit scan,
not binary search. The grid is deliberately not equally spaced; the
£3,750 / £5,250 values capture the real v0.7 strict-due reversal.

`--quick` runs a smaller synthetic smoke grid (6 configurations).
Change `--lines`, `--caps`, `--tenor`, `--sponsor-rate`, `--lags`,
`--fees` to specify alternatives, always use different output folders.
Sponsor commitment rate is a decimal (0.01=1%). The rate and tenor are
not fitted on earlier holdout. To check a zero-fee sponsor facility, add
`--sponsor-rate 0 --output outputs/joint_zero_sponsor_fee`.

Exports:
- **joint_metrics.csv**: every replay, actual drawn credit, outstanding
  optional and overdue sponsor principal, peak simultaneous usage, cost
  components, claims/margin/return breaches, and full-cycle flag.
- **joint_capacity_summary.csv**: least sampled bank limit, lowest feasible
  cost, all feasible sampled lines, adjacent reversals, and **upper-tail
  floor** (least tested line for which all higher tested lines in *this
  finite grid* pass). A missing value means no such point.
- **joint_pareto.csv**: all non-dominated feasible paths when minimizing
  bank capacity, sponsor capacity, and settlement incremental cost jointly,
  grouped by the same lag/fee scenario. Ties retained.
- **joint_bank_comparison.csv**: fixed sponsor cap/tenor/fees; compares
  S0 and candidate at their own least sampled bank lines, their upper-tail
  floors, and their respective lowest feasible cost points. No saving computed
  when a required feasible path is absent.
- **joint_matched_comparisons.csv**: policy pairs at exactly the same
  bank and sponsor limits; feasibility flags accompany cost differences.
- **joint_fee_boundaries.csv**: sampled fee sensitivity summary (see below).
- **manifest.json**: provenance, exact grid and completed flag. A partially
  run grid is not a complete result.

## 5. Fee sensitivity / sampled break-even region

```sh
python3 joint_frontier.py --source real --lags 3 --caps 0 2500 \
  --lines 3000 3750 4500 5250 6000 \
  --fees 0 5 10 20 50 100 --output outputs/joint_fee
```

The scan holds sponsor terms and the sampled line menu constant. At
each fee, compare each route's lowest-cost full-cycle feasible bank line
with the bank-only lowest-cost full-cycle feasible line from the same menu.
This estimates conditional capacity-adjusted economic savings, not a
provider quote, fixed-line price ceiling, analytically solved break-even,
or monotonic threshold. Report the entire tested saving region and its
highest positive sampled fee. The true boundary may be above/between
tested levels or nonmonotone. No saving reported without both paths feasible.
A fixed-line comparison is available separately in joint_matched_comparisons.

## 6. Historical depeg replay (v0.8.1)

The original user-supplied Kraken USDC/USD daily CSV is bundled unmodified at
`data/USDCUSD_1440.csv`. 2,458 rows, UTC 2020-01-08 to 2026-09-30 inclusive,
no duplicates or date gaps. Seven-column OHLCVT format is now accepted
(legacy eight-column also supported). The file was supplied by the user;
the archive checksum was not independently verified. The daily close on
2023-03-11 is 0.967 USD/USDC and that day's intraday low is 0.874 (not the
valuation used in this daily-close experiment).

The raw price file begins after the original replay start. Strict coverage
remains the default. Explicit `--depeg-coverage bank_warmup` limits all
strategies to bank-only until 30 completed UTC daily prices exist (first
eligible date 2020-02-07); the entire contract cash path is retained. Every
USD receipt that lacks this initial 30-day window is bank-only in ALL
policies, even S1. This is a prespecified availability restriction, not a
zero-price or zero-haircut replacement. Missing dates after warmup still
cause an error. Coverage source/digest, eligible receipts and warmup counts
are recorded in the manifests and exported metrics/summary.

Run the **historical close** experiment after copying your raw weather/FX
data from v0.8:

```sh
python3 joint_frontier.py --source real --lags 3 --caps 0 1000 2500 \
  --lines 3750 4000 5000 5250 6000 \
  --depeg-csv data/USDCUSD_1440.csv --depeg-format kraken \
  --depeg-source "Kraken USDC/USD daily OHLCVT" \
  --depeg-coverage bank_warmup --output outputs/joint_historical_depeg
```

Run the **matched par control** on the identical sample/eligibility dates:

```sh
python3 joint_frontier.py --source real --lags 3 --caps 0 1000 2500 \
  --lines 3750 4000 5000 5250 6000 \
  --depeg-csv data/USDCUSD_1440.csv --depeg-format kraken \
  --depeg-source "Kraken USDC/USD daily OHLCVT" \
  --depeg-coverage bank_warmup --depeg-valuation par_control \
  --output outputs/joint_matched_par
```

The control explicitly sets expected and realized haircut to zero while
retaining identical price eligibility; it does not replace historical data
or masquerade as history. Route decisions may differ between the two
experiments since expected prior prices differ, which is the intended
policy adaptation. The historical valuation uses prior 30 completed UTC
daily positive discounts at decision and the selected date's close only
after routing. It ignores premiums above par. This is neither actual
execution nor an intraday worst-price guarantee. It can miss transient
intraday discounts or depeg on non-receipt days. No observed real
weather/FX cache was available here, so the supplied demo experiments
use synthetic weather/FX together with uploaded real USDC prices (clearly
labelled demo). No new independent evaluation window is claimed.

## 7. Validation and scope

```sh
python3 -m unittest discover -s tests -v
```

The reference files are historical-weather/FX modeled outputs, not raw weather or FX observations. The supplied raw USDC daily file is separately in data/. The packaged demo output grids are explicitly
synthetic and use the precise settings recorded in their manifests (the
full demo uses an earlier 8-line grid; the real default includes two more
focused lines). No fresh independent holdout was acquired, and a genuine
walk-forward policy and capacity selection process remains future work.
The research compares a fixed underlying book and D9 contracts on an
already-used holdout. No claim of causality, regulatory capital compliance,
deployable credit pricing, insurance solvency, or actual blockchain
payments. Never treat a failed-path cost as a bankable saving.
