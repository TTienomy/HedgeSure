# HedgeSure v0.10 — frozen 2026 temporal holdout

The earlier risk and robustness CLIs, web UI and data format are preserved.
This release fixes a 2026 evaluation period and policy definitions before
outsample real-weather/FX outcomes are obtained. The original model and data
files remain unchanged unless you explicitly edit them.

## Run the fixed real-data test on macOS

Unzip into Downloads, then copy the **old weather/FX JSON files** from your
v0.9 project. Kraken USDCUSD_1440.csv is already included.

```bash
cd ~/Downloads/HedgeSure-v0.10
cp ../HedgeSure-v0.9/data/real_*.json data/
python3 oos_suite.py --source real --fetch
open outputs/oos_2026
```

The script uses the existing ECB and Open-Meteo ERA5 acquisition functions
to fetch only the extension 2026-01-17 through 2026-09-30. It downloads the
two common FX series once and rainfall for the five locations. It preserves
the historical data prefix and saves the combined files and file checksums
in data/oos_2026_cache/; it never overwrites data/real_*.json. If a complete
cache exists with matching original checksums, the script reuses it, so
reruns can omit --fetch. If an API fails, fix the data issue or retry.
There is no interpolation of missing rainfall, adaptive date trimming,
synthetic substitution, or automatic extension past the protocol end.
If the historical cache differs, preserve existing results and use a clean
--cache-dir or the proper original data. Cryptocurrency archives or other
price intervals are not needed.

For an offline software check only:
```bash
python3 oos_suite.py --source demo
python3 -m unittest discover -s tests -q
```
Demo uses artificial weather/FX and real USDC daily marks. It is not a
substantive out-of-sample result.

## Frozen protocol

oos_protocol.json defines all settings before real evaluation. Its SHA-256
and the underlying Python source checksums are recorded in manifest.json.

* Training thresholds and frozen volatility: original pre-2020 data only.
  The D9 rolling probability/volatility features may update from previously
  available/matured data, per their unchanged algorithm.
* Development cohort period: 2020-01-06 to 2025-12-08. This previously examined
  sample was reused in the robustness exercise; not independent anymore.
* Fixed evaluation cohort starts: every Monday from 2026-02-02 to
  2026-08-17 inclusive, exactly 29 cohorts. Data is appended only through
  2026-09-30 to cover settlement and receipt fixings. The evaluation book
  starts clean after the original ledger tail, with identical starting
  financing rules for all policies. This is not continuous actual funding.
* S0 bank only, S4 original rolling route, S5 original £250 forecast buffer,
  100 bps forecast floor and prior 30-day daily-low stress feature.
  S5B retains £250 forecast buffer, ordinary prior-close expectation, no
  extra prior-low feature or fixed floor. It is a prespecified secondary
  ablation, not a newly fitted winner.
* Lines £3,750 and £5,125; no additional optional sponsor capacity.
* Base lag/fee 3 business days / 10 bps. Secondary one-factor changes:
  1 day / 10 bps, 5 days / 10 bps, and 3 days / 25 bps.
* Par, historical close and daily-low adverse valuation scenarios.
  4 policies x 2 lines x 4 conditions x 3 valuations = 96 paths.
* Primary comparison under base terms: S5 at £3,750 vs S0 at £5,125.
  These are prespecified from the prior development results. They are not
  minimum capital estimates in the 2026 sample. Do not optimize on the new
  test. Report all outcomes, including failures and cost disadvantages.
  The baseline and candidate must both be feasible under all three matched
  scenarios before reporting conditional capacity/cost savings.

The script checks prior data hashes, exact dates, full USDC daily price
coverage, unchanged original calibration, no overlapping ledger periods,
and exact path count. It exits on incomplete cohorts instead of quietly
selecting a shorter favorable period.

## Outputs

| file | meaning |
|---|---|
| manifest.json | Protocol, SHA-256 hash of code and input data, training verification, dates, price coverage and lowest actual daily low on eligible receipt dates. complete=true only after full evaluation. |
| oos_cases.csv | 32 fixed settings, each paired across three scenarios, feasibility, cost and shortfalls. |
| oos_comparison.csv | Primary and secondary prespecified comparison pairs; cost/capital savings conditional on **both** feasible. |
| oos_metrics.csv | 96 paths, ledger-derived costs and feasibility metrics. |
| oos_shortfall_days.csv | End-of-day shortfall events, if any. |
| oos_receipts.csv | Per-USD-receipt audit, route, realized adverse mark and decision-time values. |

Send manifest.json, oos_cases.csv, and oos_comparison.csv for analysis.
Retain the full outputs and the unchanged protocol.

## Evidence retained from v0.9

The user-supplied real 396-path robustness results are in reference_v09. The
checks matched all 15 prior reference settings and all 3 fully disabled
S5-vs-S4 ablations. On the 25-point grid, S0 upper-tail floor was £5,125;
S4 had isolated passes at £3,750 and £4,625 but the upper-tail floor was
£5,125; S5 had 20 consecutive sampled passes starting at £3,625. Under
original terms, S5's lowest sampled worst-scenario cost was £879.10 at
£3,750 vs £930.46 at S0's £5,125. The £125 buffer also passed the three
ablation anchors; no-buffer variants passed only one. S5 with £3,750
failed the 5-day lag perturbation. These are development conclusions:
the new test does not search for an optimum or tune the £250 buffer.

## Limitations

All funding, weather-index insurance, FX hedge and settlement flows are
modeled, not executed contracts or quotes. ERA5 is retrospective reanalysis
with an assumed information-release lag rather than archived forecasts.
ECB rates are reference fixing observations. Bank days use the existing
weekday-only calendar. Daily low is an ex-post adverse stress mark; it does
not prove any execution price or intraday timeline. The 2026 USDC file was
already available through September; only the previously untested period's
outcomes enter this protocol. This is a fixed **historical temporal holdout**,
not a blind prospective trading trial. 29 cohorts are limited and may not
include a severe depeg; report that limitation and do not infer rare-event
probabilities or annualize short-sample results. Using a fresh book instead
of carrying the earlier ledger state is a deliberate matched assumption.

No real OOS run is included: the original user's raw historical weather/FX
caches are local to their computer, and the new weather/FX data have not been
fetched in this package. The supplied demo checks verify software only.

Older documentation: README_RISK.md, README_JOINT.md, README_RESEARCH.md.
