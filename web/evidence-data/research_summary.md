# HedgeSure: Cross-Border Insurance Treasury & Liquidity Risk Management

## Research summary — December 2026
**Historical simulation, not executed transactions.**  
**Research status:** prespecified capital-reduction hypothesis not supported; matched-capital liquidity benefit observed.

### 1. Research question

Can dynamic receipt routing between bank settlement and USDC settlement improve the funding feasibility and incremental settlement economics of a modeled cross-border parametric insurance portfolio? Does a forecast liquidity headroom buffer improve feasibility across bank credit limits, and does stress-aware haircut forecasting add value over a buffer-only control?

HedgeSure models a GBP treasury supporting weekly rainfall-index policies in Cologne, Paris, Dublin, Miami and Houston. The underlying D9 FX hedge is held fixed in the routing experiments. USDC receipt routing, contractual and funding obligations, credit limits, modeled bank settlement delays and daily funding charges are evaluated together. The model assumes a weekday bank calendar, modeled cash flows, and an assumed weather information-release lag; no real contracts or blockchain payments are executed.

### 2. Data and methodology

- Weather: ERA5 retrospective reanalysis, not contemporaneous forecast archives.
- FX: ECB reference rates, not execution quotes.
- Stablecoin price: Kraken USDC/USD daily OHLCVT, 2020-01-08 through 2026-09-30; no interpolation or added market data in the valuation files.
- Model training: pre-2020 training cutoff. D9 rolling features use previously available or matured observations.
- Development: 2020-01-06 to 2025-12-08 cohort starts. This sample informed strategy design, so results are exploratory.
- Fixed temporal holdout: 2026-02-02 to 2026-08-17, 29 weekly cohorts. New book starts on 2026-01-30 after the prior ledger's 2026-01-19 end; calendar tail extends to 2026-09-28. The simulated book starts clean using the same funding rules rather than carrying the prior ledger.
- Valuation treatments: par control, historical close, historical daily low. Daily lows are adverse same-day marks applied after modeled route selection, not observed fills, event chronology or estimated stress probabilities.
- Case feasibility: all three modeled valuations must complete the full funding/obligation cycle without shortfalls. Compare incremental settlement cost only as savings when both compared configurations pass.
- Four prespecified policies: bank-only S0, rolling known-cash routing S4, S5 with £250 forecast headroom/100 bps stress floor/prior 30-day low stress, and S5B with £250 headroom but without the additional prior-low stress forecast or floor (ordinary prior-close mean remains). Headroom is forecast-side, not a guaranteed ring-fenced reserve.

Before evaluation, the fixed protocol specified two credit lines (£3,750 and £5,125), no additional optional sponsor capacity, four operating conditions (3 days/10 bps as primary, 1 day/10 bps, 5 days/10 bps and 3 days/25 bps), and three valuation treatments. This produces 32 settings and 96 paths. The frozen primary comparison is S0 at £5,125 against S5 at £3,750 at base terms. Both must pass to claim conditional cost/capacity savings.

### 3. Development results (exploratory)

The 396-path robustness study evaluated 132 unique settings, including 25 credit levels between £3,000 and £6,000 (step £125) for S0, S4, and S5 at 3-day lag, 10 bps fee and no extra sponsor.

| Policy | All-three pass count | Lowest sampled feasible line | Upper-tail sampled feasible floor | Lowest tested feasible worst cost |
|---|---:|---:|---:|---:|
| S0 | 8/25 | £5,125 | £5,125 | £930.46 at £5,125 |
| S4 | 10/25 | £3,750 | £5,125 | £873.27 at £3,750 |
| S5 | 20/25 | £3,625 | £3,625 | £879.10 at £3,750 |

The S5 upper-tail sampled floor was £1,500 (29.27%) lower than S0. Every tested higher point passed; no conclusion applies to unsampled lines. S4's £3,750 and £4,625 points were isolated successes. The buffer ablation showed 1/3 anchor lines passed without headroom, whereas £125, £250 and £500 headroom passed all three at the default stress settings. The buffer-only S5 variant passed all three anchors too. These results were not independent validation, and the original £250 / 100 bps design was frozen without selecting a cheaper buffer.

### 4. Prespecified temporal holdout (primary outcome)

| 3-day bank lag, 10 bps | S0 (benchmark) | S5 (candidate) |
|---|---:|---:|
| Fixed bank line | £5,125 | £3,750 |
| Joint feasibility | Fail | Fail |
| Worst incremental settlement cost | £111.16 | £107.67 |
| Maximum shortfall days | 3 | 3 |
| Worst peak shortfall | £540.91 | £405.51 |

**The primary hypothesis is not supported.** Both policies failed at their predeclared lines. Conditional cost savings and credit reduction are therefore undefined, not zero and not £1,375. No claim of validated 29.27% capital reduction is justified.

### 5. Secondary outcomes: matched funding

At the same £3,750 line (base condition), S5 reduced peak shortfall from £1,908.76 to £405.51 (78.76%) and maximum shortfall days from 18 to 3. Both still failed.

| Same £5,125 line at base terms | Joint feasibility | Worst incremental cost | Max shortfall days |
|---|---:|---:|---:|
| S0 | Fail | £111.16 | 3 |
| S4 | Pass | £111.81 | 0 |
| S5 | Pass | £111.81 | 0 |
| S5B | Pass | £111.81 | 0 |

At £5,125, S4, S5 and S5B passed all four prespecified operating conditions, with S0 failing all four. At £3,750 all four policies failed all four operating conditions. Across the holdout, 12/32 settings were jointly feasible (three policies × four conditions at the higher line). These are deterministic case counts, not probability estimates. The small cost differences relative to a failed benchmark do not constitute economic savings; the feasibility comparison is informative.

### 6. Secondary outcome: five-day bank settlement

At £5,125 and 10 bps:

| Policy | Joint feasibility | Worst incremental cost | Stablecoin receipts (daily-low case) | Direct haircut loss (daily-low case) |
|---|---:|---:|---:|---:|
| S4 | Pass | £181.55 | 55 | £19.42 |
| S5 | Pass | £176.35 | 2 | £0.60 |
| S5B | Pass | £181.55 | 55 | £19.42 |

The S5 result supports a conditional reduction in stablecoin usage and modeled settlement cost under the extended bank delay (about £5.21 less worst-case incremental cost than S4 or S5B). The added floor and prior-low feature were bundled in this comparison; their individual OOS effects are not identified. At the base, one-day and 25 bps conditions, these three routing policies have the same observed costs and feasibility at the higher line. The simpler strategies remain important comparators.

### 7. Limitations and interpretation

- The supplied manifest reports completed processing of all 96 paths, 29 cohorts, unchanged training signature and preserved historical prefix; the dashboard builder checks recorded protocol, engine and Kraken hashes, case counts, comparison arithmetic and frontier summaries. Original weather/FX files and detailed OOS ledgers were not supplied with the summary outputs, so the individual obligations and exact shortfall dates have not been independently reconciled.
- There were 58 eligible USD receipts across 31 dates; lowest market low on a receipt date was $0.997, and no such date had a low below $0.995. This is a short temporal test with no severely stressed USDC receipt dates, not validation of severe-depeg protection. The file already existed before freezing the protocol, so this is historical temporal validation rather than a blinded prospective trial.
- Development and evaluation book sizes and weather/FX conditions differ. Avoid comparing their aggregate costs or annualizing 29-week results. Credit lines sampled are not global optima. Fixed terms are modeled not observed commercial contracts. No statistical generalization, counterparty/default or regulatory solvency claims are made.
- Five-day terms reduce feasibility at the lower funding line. A capital adequacy assertion requires broader unseen testing and credible execution/funding data, not more tuning on this holdout.

### 8. Product implication

The defensible prototype is a **cross-border insurance treasury and liquidity risk management** workspace, integrating FX/insurance simulation, payment-rail routing, funding feasibility, scenario analysis, and evidence lineage. The new dashboard keeps development and holdout results visibly separate, highlights failure of the primary hypothesis, and lets the user inspect precomputed test settings and source files. It is not a production payment system or live on-chain protocol.

Freeze the research results. If exact failure attribution is useful, inspect the original OOS receipt and shortfall ledgers (not included in the supplied summary outputs) without reselecting the parameters. A future, separately defined evaluation would be needed to confirm capital savings or severe-depeg resilience.

### Evidence files
Development: `robustness_cases.csv`, `robustness_capacity.csv`, `robustness_manifest.json`. Holdout: `oos_cases.csv`, `oos_comparison.csv`, `oos_manifest.json` (original uploaded manifest(1).json). These user-supplied results are preserved in the dashboard package with their content hashes.
