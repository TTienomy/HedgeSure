# HedgeSure — Cross-Border Parametric Insurance & Hedging Lab

**可直接執行的金融研究 MVP / Research prototype v0.2**  
Python 3.10+ standard library · Local dashboard · No paid APIs · No real-money transactions.

HedgeSure models a hypothetical UK insurer with GBP reporting currency and EUR-denominated rainfall-triggered claims. It compares ten FX hedging strategies, replays selected public CCRIF USD payouts, and simulates an optional stablecoin payment rail with fiat fallback.

## 0. What's new in v0.2

**舊版相容性：** M0–M5 在原本設定（額外付款延遲 0 天、M5 reservation premium 0 bps）下保留原有定義及回測結果；新增 M3B、M6、M7、M8。舊版 `data/real_Cologne.json` 可直接複製到新版 `data/`，不用重新下載。請勿覆蓋舊版資料夾。

| Model | v0.2 specification |
|---|---|
| M3B FX residual minimum variance | Fitted on training only: residual exposure Y = L × (ST − F); unit hedge X = ST − F − S0 × fee rate. h = clip(Cov(Y,X)/Var(X), 0, limit). Distinct from M3 gross liability objective. |
| M6 Post-trigger forward | First reference fixing on/after assumed weather release; hedge the now-known claim only if this fixing precedes settlement. No forward when both dates coincide. |
| M7 FX call option | Unconditional cash-settled EUR call; notional = limit × option ratio; strike = ordinary forward proxy; payoff h × max(ST − F, 0). Premium paid for every policy even if claim never occurs. |
| M8 Hybrid | Enter rolling-probability forward at policy inception; after confirmed claim, hedge remaining liability using M6 rules. No event: initial hedge still settles. |
| M5 extended pricing | Conditional strike markup, conditional execution fee AND optional unconditional reservation premium (bps × limit × inception spot) on every policy, carried to settlement. |

**定價：** M7 採 Black-76 ATM-forward call 的簡化公式，volatility 僅使用 2010–2019 ECB 日 fixing log return 的樣本標準差 × √252。這是 historical-vol scenario 而非 implied-vol market quote；程式將 option premium 以到期價值記帳，等於折現後的理論到期價值再以同一假設利率 carry 至到期。假設 FX reference fixing 可代表定價及結算、忽略 bid/ask 之外的實際 execution/credit/collateral frictions。

M5 的 pricing diagnostics 另計算 training sample 中折現的 conditional hedge payout，在固定另一種收費的條件下推導使交易對手平均現金流為零的 empirical markup 或 reservation bps（未計執行費收入、資本、風險溢酬）。**這是 physical-measure historical scenario，可能為負，不是 risk-neutral fair value，也不是可取得的 dealer quote。** 另有兩維 conditional markup × unconditional premium 壓力測試。

**時間順序：** v0.1 的假設是週日才確認數據、隔天週一結算。M6 在兩個 fixing 同日時等同 M0，M8 等同 M4。使用 `--settlement-delay-days 7` 才形成事件確認之後的遠期交易窗口。會同時改變所有策略的結算 horizon 和可能的訓練樣本，不能把兩個 tenor 的結果當成同一曝險直接比較；每個 experiment 內用相同 horizon。7 天是為了相容舊版已下載 FX 尾端資料；不是實際 CCRIF 付款延遲的估計。

**保留真實基準：** `reference_v01/` 包含使用者上傳的 Cologne 2020–2025 逐週結果與 metrics，以及從這 312 筆資料重新計算的 M5 費用壓力測試。它並非原始 2010–2019 訓練資料或事件確認日 fixing，不能據此回填 M3B/M6/M7/M8 的真實樣本外數字。執行 `python3 reference_v01/analyse.py` 可重算；以自己的完整 JSON 資料跑下方正式實驗。

### 推薦執行順序

```sh
# 1. 原本設定，供 v0.1 直接比較
python3 run.py backtest --source real --location Cologne --output outputs/real_base

# 2. 允許 post-trigger hedge；全部模型用相同的延後付款日
python3 run.py backtest --source real --location Cologne --settlement-delay-days 7 --output outputs/real_delay7

# 3. 加入每張保單無條件支付的 reservation premium
python3 run.py backtest --source real --location Cologne --settlement-delay-days 7 --contingent-reservation-bps 5 --output outputs/real_delay7_reserve5
```

也可加 `--option-ratio 0.2` 測試部分 option hedge（事先固定比例）。不要依 holdout 表現選最佳參數後宣稱獨立驗證；如需比較多個規格，後續另保留新的驗證期間。M5 的 0 bps reservation 情境不可當成免費取得的市場衍生品。

各路徑輸出 `metrics.csv`、`backtest.csv`、`pricing_grid.csv`、`report.json`、`ccrif_replay.csv`。report JSON 保存訓練估計、Brier score、價格壓力測試及 provenance。

## 1. Quick start（VS Code / macOS / Windows）

1. 解壓 ZIP，於 VS Code 使用 **File → Open Folder** 開啟 HedgeSure 資料夾（包含 run.py 的那一層）。
2. 開啟 Terminal → New Terminal。
3. 執行：
   ```sh
   python3 run.py
   ```
   Windows 如沒有 python3 指令，使用 `py run.py` 或 `python run.py`。
4. 在瀏覽器開啟 **http://127.0.0.1:8501**。預設會自動運行離線回測。
5. 停止：終端機 Ctrl+C。若 8501 被佔用，`python3 run.py serve --port 8502`。

**不需要 pip install、npm、Go、API key、虛擬環境或錢包。** 前端使用原生 HTML/CSS/JavaScript，後端與量化引擎使用 Python 標準函式庫。VS Code 的 Python extension 可選擇性用於 F5 debug（已有 .vscode/launch.json）。離線 demo 天氣與 FX 序列由固定 random seed 生成，不是歷史資料。

## 2. Download real data（有網路時）

在使用者自己的電腦執行：

```sh
python3 run.py download --location Cologne
```

下載 ECB 每日 EUR/GBP、EUR/USD 參考匯率以及 Open-Meteo ERA5 每日降雨資料。GBP/USD 由兩組 ECB 匯率交叉計算。免費非商業研究用，須遵循 Open-Meteo 的 API 及 CC BY 4.0 資料使用條款、ECB 資料條款。這個命令會產生 `data/real_Cologne.json`；也可以對 Bonn、Aachen 執行。若下載失敗，程式會明確報錯，不會把合成資料偽裝成 real；重試前檢查網路與 API 狀態。

下載完成後在 Dashboard 選 Historical 模式，再按 Run backtest。來源 URL、資料類型及研究限制顯示在頁面末端。**這次封裝的環境無法直接存取外部資料 API，因此真實下載流程已提供、解析器已測試，但未完成外部網路端到端下載。** 若 API 參數或限制改變，依官方文件調整 hedgesure/data.py。

## 3. CLI 回測及 CSV exports

```sh
python3 run.py backtest --source demo
python3 run.py backtest --source real --location Cologne --payout 10000 --percentile 0.95
python3 run.py backtest --source demo --gbp-rate 0.04 --eur-rate 0.02 --forward-fee-bps 5 --contingent-points-bps 25 --lookback 52 --output outputs/experiment
python3 -m unittest discover -s tests -v
```

CLI 產生 `report.json`、`backtest.csv`、`metrics.csv`、`pricing_grid.csv`、`ccrif_replay.csv`（如有事件）。Dashboard 也能匯出逐週結果。輸出 JSON 的 source、provenance 必須保留，匯出 CSV 也應和設定及來源檔案一同保存，不可將 demo 結果視為實證。

## 4. Model specification

- 7-day policy: Monday–Sunday. Full weekly precipitation observed from ERA5 (real) or generated (demo).
- Train: 2010–2019, with both availability and settlement before 2020. Holdout: 2020–2025. No incomplete weeks.
- Threshold: training-only empirical quantile (default 90%). Trigger = rainfall >= threshold. Claim = EUR limit × trigger.
- FX quote: last available ECB fixing strictly before inception. Planned settlement: Monday 8 days after Sunday, conservative assumed seven-day weather publication lag. Next available FX reference quote used as settlement proxy (not a bank execution). Missing weeks/quotes excluded.
- Simple forward proxy: F = S0(1 + rGBP × tau)/(1 + rEUR × tau). **Rates are fixed user assumptions**, not market curves; no SONIA/€STR fetched automatically. Cross-currency basis, collateral, actual bid/ask and holiday tenor mismatch not modelled.
- FX convention is GBP per EUR. A long-EUR forward profit = notional × (ST − F). Net GBP expense = claim × ST − hedge profit + illustrative fee. Fee = notional × S0 × bps/10,000; ignores timing/financing.
- M0 = unhedged; M1 = full notional; M2 = train probability × limit; M3 = training sample covariance of gross GBP liability and per-unit forward payoff / variance of payoff (bounded to 0…limit); M4 = rolling released historical-week trigger frequency, shrunk toward training mean by eight pseudo-observations; rebalances **between weekly policies**, not intra-week daily forecasts; M5 = hypothetical contingent forward activates only on claim trigger, markup applied to F on event.
- v0.2 introduces modeled M7 cash-settled FX call options (see Section 0). Exchange-traded futures, variation margin, collateral, market implied volatility and calibrated dealer pricing are not implemented. M5 markup and reservation premium are scenarios, not tradable quotes. No actual derivatives trading or solvency claim.
- FX residual = net cost − actual EUR claim × ordinary forward proxy. Compare mean, standard deviation, worst-5% mean (ES95), and no-claim positive net expense rate. Claims ES and FX-residual ES measure different risks. No statistical significance claimed; portfolio concentration, correlation and overlapping settlement windows require further study.

## 5. CCRIF event replay

Six public parametric payouts are transcribed in `data/ccrif_cases.csv`. These are actual published payout amounts, NOT a full policy history. Only Guatemala uses a confirmed payment date; the others use event-end or month-end proxies as labelled. The model pretends a GBP-reporting UK entity hedged the known USD payout 30 days before reference date, using synthetic FX in demo or ECB cross rates in real mode. Hindsight event-only scenario: cannot estimate trigger probabilities, causal hedging effectiveness or actual insurer FX exposure.

## 6. Payment simulation

The dashboard can replay any holdout policy. Use **Use claim in settlement** to load its validated trigger and liability into the payment sandbox. Simulated Fiat and GBP-token routes show hypothetical fees and redemption-value loss. If the loss threshold is breached or token rail fails, route to fiat; a no-trigger policy sends no payout. **No blockchain deployment, oracle signatures, real funds, wallets or smart contract on-chain execution in v0.1.** This is an offline state/settlement simulation; production smart contract, oracle and regulated PSP integrations are future work. USDC, actual stablecoin market history, gas and redemption quote collection are not yet implemented.

## 7. Source attribution and further reading

- ECB SDMX data API: https://data.ecb.europa.eu/help/api/data ; FX reference rates https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html
- Open-Meteo Historical Weather API (ERA5 reanalysis, attribution to Open-Meteo & ECMWF/Copernicus): https://open-meteo.com/en/docs/historical-weather-api
- Open-Meteo Previous Runs API (future intra-week forecast experiment): https://open-meteo.com/en/docs/previous-runs-api
- CCRIF SPC selected payout list: https://www.ccrif.org/aboutus/ccrif-spc-payouts ; verified Guatemala payment date in case CSV.
- Bank of England SONIA: https://www.bankofengland.co.uk/markets/sonia-benchmark/
- ECB €STR: https://data.ecb.europa.eu/data/datasets/est/data-information
- Kerkvliet & Moffett (1991), The Hedging of an Uncertain Future Foreign Currency Cash Flow: https://ideas.repec.org/a/cup/jfinqa/v26y1991i04p565-578_00.html
- Clarke (2016), A Theory of Rational Demand for Index Insurance: https://doi.org/10.1257/mic.20140103

## 8. Files

```
HedgeSure/
  run.py                   # CLI and local HTTP server
  hedgesure/data.py        # public API downloads, seed-based offline dataset
  hedgesure/engine.py      # insurance, hedge, CCRIF and settlement models
  data/ccrif_cases.csv     # small public payout subset with source & date quality
  web/                    # local dashboard, no external JS dependencies
  tests/test_engine.py    # model tests
  .vscode/launch.json      # VS Code debug shortcuts
```

Educational research only. Not a live insurance, investment, trading or payment system. Do not interpret simulated results as a recommendation or real historical performance.

**Verification v0.2:** 23 unit/API tests passed, including v0.1 Demo baseline regression, no-lookahead tests, post-trigger timing, Black-76 sanity check, and pricing-grid accounting. Both default and 7-day delay Demo CLI exports passed; JavaScript syntax check passed. The supplied actual holdout M5 stress was reproduced. Full real v0.2 backtest requires the original raw JSON, not available in this workspace; rendered browser test not completed. No live transaction or market quote verification.
