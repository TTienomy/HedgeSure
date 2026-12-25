"""Strict daily USDC/USD valuation-price import; no data fabrication.

Normalized CSV: date,close[,low] (UTC date, USD per USDC). Source label required.
Kraken raw OHLCVT: 7-column format (legacy 8-column files also accepted), one UTC daily row per date.
A venue close is not an executable settlement price.
"""
import csv
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from math import isfinite
from hashlib import sha256

class DailyPrice:
    def __init__(self, prices, source, digest="", coverage="strict", valuation="historical_close", lows=None):
        if not source or not source.strip() or not prices:
            raise ValueError("Explicit USDC/USD source and nonempty data required")
        self.prices=dict(prices)
        if any(type(d) is not date or not isfinite(p) or p<=0 for d,p in self.prices.items()):
            raise ValueError("Invalid date or positive finite price required")
        self.source=source
        self.digest=digest
        if coverage not in ("strict","bank_warmup"):
            raise ValueError("Unknown depeg coverage policy")
        self.coverage=coverage
        if valuation not in ("historical_close","par_control","historical_low"):
            raise ValueError("Unknown depeg valuation mode")
        self.valuation=valuation
        self.lows=dict(lows or {})
        if self.lows and (self.lows.keys()!=self.prices.keys() or any(not isfinite(v) or v<=0 or v>self.prices[d]+1e-8 for d,v in self.lows.items())):
            raise ValueError("Daily low must cover identical dates, be positive finite and no higher than close")
        if valuation=="historical_low" and not self.lows:raise ValueError("Historical low stress requires actual daily low prices")
        self.first_date=min(self.prices)

    def eligible(self,d,lookback=30):
        # Bank-only prefix is fixed by the first observed source date, not
        # by the realized price on the decision date.
        return self.coverage=="strict" or d>=self.first_date+timedelta(days=lookback)

    def validate(self, prepared, lookback=30):
        required=set();warmup_days=set();warmup_receipts=0;eligible_receipts=0
        for d, rows in prepared["receipts"].items():
            count=sum(x["currency"]=="USD" for x in rows)
            if count:
                if not self.eligible(d,lookback):
                    warmup_days.add(d);warmup_receipts+=count
                else:
                    eligible_receipts+=count
                    required.update(d-timedelta(days=i) for i in range(lookback+1))
        if not eligible_receipts:raise ValueError("No eligible USD receipt dates after historical price warmup")
        missing=sorted(required-self.prices.keys())
        if missing:
            raise ValueError(f"Depeg CSV missing {len(missing)} required UTC dates; first missing {missing[0]}, last {missing[-1]}. No interpolation or synthetic fallback.")
        return dict(source=self.source,sha256=self.digest,first_date=min(self.prices).isoformat(),
                    last_date=max(self.prices).isoformat(),rows=len(self.prices),required_dates=len(required),
                    coverage_policy=self.coverage,valuation_mode=self.valuation,eligible_from=(self.first_date+timedelta(days=lookback)).isoformat(),
                    warmup_usd_receipts=warmup_receipts,warmup_usd_receipt_days=len(warmup_days),eligible_usd_receipts=eligible_receipts,
                    lookback_days=lookback,price_type={"historical_close":"daily USDC/USD close; not executable rail quote","historical_low":"daily USDC/USD intraday minimum; adverse valuation scenario, not execution price","par_control":"matched hypothetical zero-haircut control; underlying price dates unchanged"}[self.valuation])

    @staticmethod
    def haircut(price,fee_bps):
        return min(10000-fee_bps,max(0.,(1-price)*10000))

    def expected(self, d, fee_bps, lookback=30):
        # Strictly previous completed UTC daily closes; no same-day close.
        if self.valuation=="par_control":return 0.
        return sum(self.haircut(self.prices[d-timedelta(days=i)],fee_bps)
                   for i in range(1,lookback+1))/lookback

    def stress_prior(self,d,fee_bps,lookback=30):
        # Previous completed UTC sessions only; current-day low is not known.
        if self.valuation=="par_control":return 0.
        if not self.lows:raise ValueError("Risk guardrail requires actual daily lows")
        return max(self.haircut(self.lows[d-timedelta(days=i)],fee_bps) for i in range(1,lookback+1))

    def realized(self,d,fee_bps):
        if self.valuation=="par_control":return 0.
        return self.haircut(self.lows[d] if self.valuation=="historical_low" else self.prices[d],fee_bps)

def load_daily_price(path,source,fmt="normalized",coverage="strict",valuation="historical_close"):
    path=Path(path);prices={};lows={}
    with path.open(newline="",encoding="utf-8-sig") as f:
        if fmt=="normalized":
            reader=csv.DictReader(f)
            if not reader.fieldnames or not {"date","close"}<=set(reader.fieldnames):
                raise ValueError("Normalized USDC/USD CSV requires date,close header")
            rows=((date.fromisoformat(r["date"]),float(r["close"]),float(r["low"]) if "low" in reader.fieldnames else None) for r in reader)
        elif fmt=="kraken":
            if path.name.upper()!="USDCUSD_1440.CSV":
                raise ValueError("Use Kraken USDCUSD_1440.csv; do not confuse currency pair or interval")
            def kraken_rows():
                for r in csv.reader(f):
                    if len(r) not in (7,8):raise ValueError("Expected 7-column Kraken OHLCVT row (or legacy 8-column format)")
                    ts=int(r[0])
                    if ts%86400:raise ValueError("Expected UTC daily candle opening timestamp")
                    yield datetime.fromtimestamp(ts,timezone.utc).date(),float(r[4]),float(r[3])
            rows=kraken_rows()
        else:raise ValueError("Unknown CSV format")
        for d,p,low in rows:
            if d in prices:raise ValueError(f"Duplicate USDC/USD date {d}")
            prices[d]=p
            if low is not None:lows[d]=low
    return DailyPrice(prices,source,sha256(path.read_bytes()).hexdigest(),coverage,valuation,lows)
