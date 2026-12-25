"""Fixed 2026 temporal holdout; no tuning against evaluation outcomes.

Run: python3 oos_suite.py --source real --fetch
Uses old real_*.json through 2026-01-16, appends new weather/FX dates to a
separate hashed cache. Never edits the old files. No Kraken re-download.
Demo uses clearly synthetic weather/FX and is not substantive evidence.
"""
import argparse
import csv
import hashlib
import itertools
import json
from datetime import date, timedelta
from pathlib import Path

from hedgesure.data import ROOT, DATA, START, days, ecb, weather, synthetic
from hedgesure.decision import DEFAULT_LOCATIONS
from hedgesure.portfolio import shared_fx
from hedgesure.depeg import load_daily_price
from hedgesure.settlement import prepare, replay, terms, margin_schedule
from risk_suite import metrics_summary
from run import write_csv

PROTOCOL_PATH=ROOT/"oos_protocol.json"
PROTOCOL=json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
OLD_END=date.fromisoformat(PROTOCOL["historical_cache_cutoff"])
EXT_START=OLD_END+timedelta(days=1)
EXT_END=date.fromisoformat(PROTOCOL["extension_end"])
EVAL_START,EVAL_END=PROTOCOL["evaluation_cohorts"]
LOCATIONS=PROTOCOL["locations"].split(",")
SCENARIOS=PROTOCOL["valuations"]
KEYS=("rain","gbp_per_eur","gbp_per_usd")
PRICE_PATH=DATA/"USDCUSD_1440.csv"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def atomic_json(path, value):
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    tmp.replace(path)


def prefix(payload, location):
    if payload.get("source")!="real" or payload.get("location")!=location:
        raise ValueError(f"Invalid historical cache provenance: {location}")
    result=dict(payload)
    for k in KEYS:
        result[k]={d:v for d,v in payload[k].items() if d<=OLD_END.isoformat()}
        if not result[k]:
            raise ValueError(f"Empty historical {k} for {location}")
    # Jan 16 is a weekday in the frozen original cache.
    if OLD_END.isoformat() not in result["rain"]:
        raise ValueError(f"Historical weather cache does not extend to {OLD_END}: {location}")
    for k in KEYS[1:]:
        if (OLD_END-date.fromisoformat(max(result[k]))).days>7:
            raise ValueError(f"Historical FX cache too short: {location}, {k}")
    return result


def real_datasets(fetch, cache_dir):
    """Existing old caches are authoritative for the prefix; never revise them."""
    old={};old_hashes={}
    for loc in LOCATIONS:
        path=DATA/f"real_{loc}.json"
        if not path.exists():
            raise FileNotFoundError(f"Missing {path}. Copy real_*.json from your previous v0.9 data directory.")
        old_hashes[loc]=digest(path)
        old[loc]=prefix(json.loads(path.read_text(encoding="utf-8")),loc)
    shared_fx(old,"real")
    cache_dir.mkdir(parents=True,exist_ok=True)
    stamp=cache_dir/"extension_manifest.json"
    if stamp.exists():
        meta=json.loads(stamp.read_text(encoding="utf-8"))
        if (meta.get("old_sha256")!=old_hashes or meta.get("extension_start")!=EXT_START.isoformat()
                or meta.get("extension_end")!=EXT_END.isoformat()):
            raise ValueError("Existing OOS cache differs from old sources or prescribed dates. Preserve it; use a new --cache-dir.")
        extended={}
        for loc in LOCATIONS:
            path=cache_dir/f"extended_{loc}.json"
            if not path.exists() or digest(path)!=meta["extended_sha256"][loc]:
                raise ValueError(f"OOS extended cache checksum mismatch: {loc}")
            extended[loc]=json.loads(path.read_text(encoding="utf-8"))
            if any(prefix(extended[loc],loc)[k]!=old[loc][k] for k in KEYS):
                raise ValueError(f"Historical prefix changed: {loc}")
        shared_fx(extended,"real")
        return old,extended,meta
    if not fetch:
        raise FileNotFoundError("No completed real OOS cache. Run with --fetch to append 2026 weather/FX.")
    print("Downloading appended ECB FX only...",flush=True)
    gbp,gbp_url=ecb("D.GBP.EUR.SP00.A",EXT_START,EXT_END)
    usd,usd_url=ecb("D.USD.EUR.SP00.A",EXT_START,EXT_END)
    def within(series):
        return {d:v for d,v in series.items() if EXT_START.isoformat()<=d<=EXT_END.isoformat()}
    gbp=within(gbp);usd=within(usd)
    if len(gbp)<100 or len(usd)<100:
        raise ValueError("Insufficient extension FX observations")
    gbpusd={d:v/usd[d] for d,v in gbp.items() if d in usd}
    if any((EXT_END-date.fromisoformat(max(x))).days>7 for x in (gbp,gbpusd)):
        raise ValueError("FX extension does not reach prescribed end")
    extended={};new_hashes={};sources={}
    expected_rain={d.isoformat() for d in days(EXT_START,EXT_END)}
    for loc in LOCATIONS:
        print(f"Downloading appended ERA5 weather: {loc}",flush=True)
        rain,rain_url=weather(loc,EXT_START,EXT_END)
        rain=within(rain)
        if set(rain)!=expected_rain:
            missing=sorted(expected_rain-set(rain))
            raise ValueError(f"Incomplete new weather for {loc}: {len(missing)} days; first {missing[:3]}. No imputation.")
        payload=dict(old[loc])
        payload.update(rain=dict(old[loc]["rain"],**rain),
                       gbp_per_eur=dict(old[loc]["gbp_per_eur"],**gbp),
                       gbp_per_usd=dict(old[loc]["gbp_per_usd"],**gbpusd))
        payload["provenance"]=dict(original=old[loc]["provenance"],
                                    extension=dict(weather=rain_url,eur_gbp=gbp_url,eur_usd=usd_url),
                                    weather_type="ERA5 retrospective reanalysis; assumed release lag, not archived forecast",
                                    fx_type="ECB reference spot rates, not executable quotes")
        assert all(prefix(payload,loc)[k]==old[loc][k] for k in KEYS)
        path=cache_dir/f"extended_{loc}.json"
        atomic_json(path,payload)
        extended[loc]=payload;new_hashes[loc]=digest(path);sources[loc]=payload["provenance"]["extension"]
    shared_fx(extended,"real")
    meta=dict(source="real",old_sha256=old_hashes,extended_sha256=new_hashes,extension_sources=sources,
              extension_start=EXT_START.isoformat(),extension_end=EXT_END.isoformat(),prefix_preserved=True)
    atomic_json(stamp,meta)
    return old,extended,meta


def demo_datasets():
    return ({loc:synthetic(loc) for loc in LOCATIONS},
            {loc:synthetic(loc,end=EXT_END) for loc in LOCATIONS},
            dict(source="demo",warning="SYNTHETIC weather/FX, not validation evidence"))


def training_signature(prepared):
    r=prepared["r"]
    return dict(train_n=r["train_n"],
                thresholds={x["id"]:[x["threshold_mm"],x["train_probability"]] for x in r["validation"]},
                frozen_volatility=r["frozen_volatility"])


class NoPriorLow:
    """Only suppress the extra prior-low forecast; actual stress marks unchanged."""
    def __init__(self,price):self.price=price
    def __getattr__(self,name):return getattr(self.price,name)
    def stress_prior(self,d,fee_bps,lookback=30):return 0.


def policy_terms(policy,price):
    if policy=="S5B":
        return "S5",NoPriorLow(price),PROTOCOL["s5b_buffer_gbp"],PROTOCOL["s5b_floor_bps"]
    return policy,price,PROTOCOL["s5_buffer_gbp"],PROTOCOL["s5_floor_bps"]


def build_comparisons(summaries):
    by={(r["id"],r["credit_limit_gbp"],r["bank_receipt_lag"],r["stablecoin_fee_bps"]):r for r in summaries}
    out=[]
    for t in PROTOCOL["terms"]:
        lag,fee=t["bank_lag"],t["fee_bps"]
        pairs=[("fixed_capital_reduction","S0",5125,"S5",3750),
               ("matched_3750","S0",3750,"S5",3750),("matched_5125","S0",5125,"S5",5125),
               ("matched_S4","S4",3750,"S5",3750),("buffer_only_ablation","S5B",3750,"S5",3750)]
        for name,a,la,b,lb in pairs:
            x,y=by[(a,la,lag,fee)],by[(b,lb,lag,fee)]
            feasible=x["all_three_feasible"] and y["all_three_feasible"]
            out.append(dict(comparison=name,primary=(name=="fixed_capital_reduction" and lag==3 and fee==10),
                            bank_receipt_lag=lag,stablecoin_fee_bps=fee,benchmark=a,benchmark_line_gbp=la,
                            candidate=b,candidate_line_gbp=lb,benchmark_feasible=x["all_three_feasible"],
                            candidate_feasible=y["all_three_feasible"],both_feasible=feasible,
                            benchmark_worst_cost_gbp=x["worst_scenario_cost_gbp"],
                            candidate_worst_cost_gbp=y["worst_scenario_cost_gbp"],
                            conditional_worst_cost_saving_gbp=(x["worst_scenario_cost_gbp"]-y["worst_scenario_cost_gbp"]) if feasible else None,
                            conditional_credit_reduction_gbp=(la-lb) if feasible else None,
                            benchmark_max_shortfall_days=x["max_scenario_shortfall_days"],
                            candidate_max_shortfall_days=y["max_scenario_shortfall_days"],
                            benchmark_worst_peak_shortfall_gbp=x["worst_peak_shortfall_gbp"],
                            candidate_worst_peak_shortfall_gbp=y["worst_peak_shortfall_gbp"]))
    return out


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source",choices=("real","demo"),default="demo")
    ap.add_argument("--fetch",action="store_true",help="Append public 2026 weather/FX to separate cache if absent")
    ap.add_argument("--cache-dir",type=Path,default=DATA/"oos_2026_cache")
    ap.add_argument("--output",type=Path)
    a=ap.parse_args()
    if a.fetch and a.source!="real":ap.error("--fetch is for real data only")
    out=a.output or ROOT/"outputs"/("oos_2026" if a.source=="real" else "oos_2026_demo")
    out.mkdir(parents=True,exist_ok=True)
    manifest=dict(protocol=PROTOCOL,protocol_sha256=digest(PROTOCOL_PATH),source=a.source,complete=False,
                  code_sha256={str(f.relative_to(ROOT)):digest(f) for f in
                               [ROOT/"oos_suite.py",ROOT/"risk_suite.py",*sorted((ROOT/"hedgesure").glob("*.py"))]})
    atomic_json(out/"manifest.json",manifest)
    old,extended,meta=real_datasets(a.fetch,a.cache_dir) if a.source=="real" else demo_datasets()
    # Hold existing model calibration and book definition fixed, verify on both prefixes.
    args=dict(source=a.source,locations=PROTOCOL["locations"])
    baseline=prepare(args,datasets=old)
    if (baseline["r"]["test_start"],baseline["r"]["test_end"])!=tuple(PROTOCOL["development_cohorts"]):
        # Demo cohort end can differ with synthetic weekday coverage. Real reference must match.
        if a.source=="real":raise ValueError("Development period differs from v0.9 reference; verify original cache.")
    prep=prepare(dict(args,evaluation_start=EVAL_START,evaluation_end=EVAL_END),datasets=extended)
    sig=training_signature(prep);ref=training_signature(baseline)
    if sig!=ref:raise ValueError("Original pre-2020 calibration changed; refusing OOS evaluation")
    if prep["r"]["test_n"]!=PROTOCOL["weekly_cohort_count"]:raise RuntimeError("Unexpected cohort count")
    if prep["start"]<=baseline["end"]:raise RuntimeError("OOS new-book start overlaps development ledger tail")
    prices={s:load_daily_price(PRICE_PATH,"Kraken USDC/USD daily OHLCVT","kraken","bank_warmup",s) for s in SCENARIOS}
    prov={s:v.validate(prep) for s,v in prices.items()}
    if any(v["warmup_usd_receipts"] for v in prov.values()):raise RuntimeError("Unexpected OOS price warmup")
    usd_dates=sorted(d for d,rs in prep["receipts"].items() if any(r["currency"]=="USD" for r in rs))
    lo=prices["historical_low"].lows
    manifest.update(input_cache=meta,training_signature=sig,training_signature_identical=True,valuation_provenance=prov,
                    calendar_start=prep["start"].isoformat(),calendar_end=prep["end"].isoformat(),
                    prior_ledger_end=baseline["end"].isoformat(),cohort_count=prep["r"]["test_n"],
                    usd_receipt_days=len(usd_dates),lowest_usdc_low_on_receipt_date=min(lo[d] for d in usd_dates),
                    usd_receipt_days_low_below_0995=sum(lo[d]<.995 for d in usd_dates))
    atomic_json(out/"manifest.json",manifest)
    margins=margin_schedule(prep,terms())
    raw=[];sums=[];short=[];receipts=[]
    settings=list(itertools.product(PROTOCOL["terms"],PROTOCOL["bank_lines_gbp"],PROTOCOL["policies"]))
    for i,(t,line,policy) in enumerate(settings,1):
        lag,fee=t["bank_lag"],t["fee_bps"]
        print(f"{i}/{len(settings)}: {policy}, line {line}, lag {lag}, fee {fee}",flush=True)
        cfg=terms(dict(credit_limit_gbp=line,bank_receipt_lag=lag,stablecoin_fee_bps=fee))
        case=[]
        for scenario in SCENARIOS:
            model,price,buffer,floor=policy_terms(policy,prices[scenario])
            m,daily,_,routes=replay(prep,cfg,model,margins,True,sponsor_policy="bounded",price=price,
                                    sponsor_cap_gbp=0.,sponsor_tenor_days=7,sponsor_commitment_rate=.01,
                                    risk_buffer_gbp=buffer,risk_floor_bps=floor)
            labels=dict(id=policy,credit_limit_gbp=line,bank_receipt_lag=lag,stablecoin_fee_bps=fee,
                        valuation=scenario,source=a.source)
            cost=m["total_economic_cost_gbp"]-m["decision_cost_gbp"]
            row=dict(m,**labels,settlement_incremental_cost_gbp=cost,
                     incremental_cost_per_cohort_gbp=cost/prep["r"]["test_n"],
                     risk_buffer_gbp=buffer if policy in ("S5","S5B") else None,
                     risk_floor_bps=floor if policy in ("S5","S5B") else None)
            case.append(row);raw.append(row)
            for d in daily:
                if d["total_shortfall_gbp"]>1e-8:short.append(dict(labels,**d))
            for route in routes:receipts.append(dict(labels,**route))
        s=metrics_summary(case)[0]
        s.update(bank_receipt_lag=lag,stablecoin_fee_bps=fee,source=a.source,
                 worst_peak_shortfall_gbp=max(r["peak_total_shortfall_gbp"] for r in case),
                 worst_peak_drawn_credit_gbp=max(r["peak_drawn_credit_gbp"] for r in case),
                 worst_cost_per_cohort_gbp=s["worst_scenario_cost_gbp"]/prep["r"]["test_n"])
        sums.append(s)
    if len(raw)!=PROTOCOL["prespecified_paths"]:raise RuntimeError("Protocol path count mismatch")
    comp=build_comparisons(sums)
    for name,rows in (("oos_metrics",raw),("oos_cases",sums),("oos_comparison",comp),
                      ("oos_shortfall_days",short),("oos_receipts",receipts)):
        write_csv(out/(name+".csv"),rows)
    manifest.update(complete=True,policy_paths=len(raw),settings=len(sums))
    atomic_json(out/"manifest.json",manifest)
    print("Exported:",out,flush=True)


if __name__=="__main__":
    main()
