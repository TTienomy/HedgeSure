# HedgeSure v0.11 — Treasury risk workspace

Research prototype using the user's historical backtest outputs. The home
page now provides the integrated evidence workspace; the seven existing
interactive simulation laboratories are available in its sidebar. The
underlying model files and frozen OOS protocol remain unchanged from v0.10.

## Start on macOS

```bash
cd ~/Downloads/HedgeSure-v0.11
python3 run.py serve --port 8503
```

Open http://127.0.0.1:8503/ in your browser. Port 8503 is chosen to avoid
the earlier default-port conflict. If already occupied, use another free
port and open the matching URL. To stop the server, press Control-C.

The default dashboard needs no data re-download or extra dependencies.
The verified, supplied summary files are bundled in web/evidence-data/.
Its filters only select previously completed settings: they do not perform
new optimization or simulate an untested scenario. Click policy names or
capital frontier cells for details. Original simulation tools are accessible
at /risk-lab.html, /portfolio.html, /decision.html, /treasury.html,
/routing.html, /optimization.html and /joint.html.

If you want to run the older simulations in real mode or reproduce the
OOS test, reuse your previous local data (not needed for the dashboard):

```bash
cp ../HedgeSure-v0.10/data/real_*.json data/
cp -R ../HedgeSure-v0.10/data/oos_2026_cache data/
```

The second command is needed only for OOS reproduction if the completed
cache exists. Otherwise follow README_OOS.md for the append-only fetch.
Do not overwrite an existing unrelated data cache. Do not rerun or retune
the frozen holdout as part of viewing the dashboard.

## What the workspace presents

* Prespecified primary OOS comparison — explicitly **not supported**.
  Neither S0 at £5,125 nor S5 at £3,750 fully passed the three scenarios.
  The credit saving and cost saving are therefore not reported.
* Matched-capital comparison, all 32 fixed OOS settings, individual
  scenario cost and feasibility, shortfall magnitude/days, and modeled
  stablecoin receipt count/discount loss.
* Retrospective five-day settlement example, including buffer-only S5B.
* 25-line development frontier with the upper-tail tested floor, isolated
  successes and ablation anchors; visibly distinct from the 2026 holdout.
* Source manifest, checksums and original output downloads.

The snapshot is not a live quote, an insurer balance sheet, or a
blockchain transaction interface. All four operating-term scenarios and two bank lines refer to recorded
experiments, with three valuation marks (par, historical close, adverse daily low). The daily low
is an adverse mark, not a verified execution price.

## Rebuild and validate

```bash
python3 evidence_bundle.py
python3 -m unittest discover -s tests -q
```

An optional Node.js test verifies client logic via a minimal DOM harness:
```bash
node tests/workspace_dom_test.cjs
```

The bundle builder checks the frozen protocol and model-code hashes against
the supplied OOS manifest, the original Kraken file hash, 32 OOS and
132 development settings, all three valuation statuses/costs,
primary/secondary comparison rows and development frontier summaries.
It rejects inconsistent or modified inputs. This is output-level consistency
verification, not an independent replay of the original user-local weather
and FX data or a reconciliation of every cash flow. The user supplied
aggregate cases and manifest, not individual OOS receipt/shortfall ledgers.
Those ledgers can be examined separately for exact shortfall-event dates.

The development and OOS results have different lengths, initial ledgers
and weather states. Do not compare total cost across them or claim a
portable capital-saving rate. The observation period has 31 USD receipt
dates, none with market low below $0.995; it does not validate severe-depeg
performance. No deployment or trading functionality is provided.

See web/evidence-data/research_summary.md for findings, and README_OOS.md
for the originally frozen protocol implementation.
