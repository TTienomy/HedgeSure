"""v0.9 paired close / intraday low stress / par-control risk audit.

Intraday minimum is an ex-post adverse mark, NOT executable fill. All
strategies except S5 use prior closes as expected haircut. S5 uses a
prescribed headroom and prior low-based stress haircut for its forecast.
"""
import argparse,csv,itertools,json
from collections import defaultdict
from datetime import date
from pathlib import Path
from hedgesure.data import ROOT
from hedgesure.decision import DEFAULT_LOCATIONS
from hedgesure.settlement import prepare,replay,terms,margin_schedule
from hedgesure.depeg import load_daily_price
from hedgesure.sponsor import validate_facility
from run import write_csv

SCENARIOS=("par_control","historical_close","historical_low")
POLICIES=("S0","S1","S2","S3","S4","S5")
def metrics_summary(rows):
    groups=defaultdict(list)
    for m in rows:groups[(m["id"],m["sponsor_cap_gbp"],m["credit_limit_gbp"])].append(m)
    out=[]
    for (sid,cap,line),g in sorted(groups.items()):
        by={m["valuation"]:m for m in g}
        if set(by)!=set(SCENARIOS):raise RuntimeError("Incomplete scenario pair")
        p,c,l=(by[k] for k in SCENARIOS)
        costs=[m["settlement_incremental_cost_gbp"] for m in g]
        out.append(dict(id=sid,sponsor_cap_gbp=cap,credit_limit_gbp=line,joint_committed_gbp=cap+line,
            par_feasible=p["full_cycle_feasible"],close_feasible=c["full_cycle_feasible"],low_feasible=l["full_cycle_feasible"],
            all_three_feasible=all(m["full_cycle_feasible"] for m in g),
            par_cost_gbp=p["settlement_incremental_cost_gbp"],
            close_cost_gbp=c["settlement_incremental_cost_gbp"],low_cost_gbp=l["settlement_incremental_cost_gbp"],
            close_vs_par_cost_delta_gbp=c["settlement_incremental_cost_gbp"]-p["settlement_incremental_cost_gbp"],
            low_vs_close_cost_delta_gbp=l["settlement_incremental_cost_gbp"]-c["settlement_incremental_cost_gbp"],
            worst_scenario_cost_gbp=max(costs),close_haircut_loss_gbp=c["realized_haircut_loss_gbp"],low_haircut_loss_gbp=l["realized_haircut_loss_gbp"],
            par_stable_receipts=p["stablecoin_count"],close_stable_receipts=c["stablecoin_count"],low_stable_receipts=l["stablecoin_count"],
            close_shortfall_days=c["days_any_shortfall"],low_shortfall_days=l["days_any_shortfall"],
            max_scenario_shortfall_days=max(m["days_any_shortfall"] for m in g),
            worst_peak_joint_usage_gbp=max(m["peak_joint_funding_usage_gbp"] for m in g)))
    return out

def capacity_summary(summary):
    groups=defaultdict(list)
    for r in summary:groups[(r["id"],r["sponsor_cap_gbp"])].append(r)
    out=[]
    for (sid,cap),g in sorted(groups.items()):
        g=sorted(g,key=lambda r:r["credit_limit_gbp"]);ok=[r for r in g if r["all_three_feasible"]]
        tail=[]
        for r in reversed(g):
            if not r["all_three_feasible"]:break
            tail.append(r)
        best=min(ok,key=lambda r:r["worst_scenario_cost_gbp"]) if ok else None
        first=ok[0] if ok else None
        out.append(dict(id=sid,sponsor_cap_gbp=cap,tested_lines_gbp=",".join(str(r["credit_limit_gbp"]) for r in g),
            joint_feasible_lines_gbp=",".join(str(r["credit_limit_gbp"]) for r in ok),all_three_feasible_count=len(ok),
            minimum_line_all_three_gbp=first["credit_limit_gbp"] if first else None,
            upper_tail_floor_all_three_gbp=tail[-1]["credit_limit_gbp"] if tail else None,
            joint_committed_at_min_line_gbp=first["joint_committed_gbp"] if first else None,
            worst_cost_at_min_line_gbp=first["worst_scenario_cost_gbp"] if first else None,
            lowest_tested_worst_cost_gbp=best["worst_scenario_cost_gbp"] if best else None,
            line_at_lowest_worst_cost_gbp=best["credit_limit_gbp"] if best else None))
    return out

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source",choices=("demo","real"),default="demo");ap.add_argument("--locations",default=DEFAULT_LOCATIONS)
    ap.add_argument("--output",type=Path,default=ROOT/"outputs"/"risk_suite")
    ap.add_argument("--depeg-csv",type=Path,default=ROOT/"data"/"USDCUSD_1440.csv")
    ap.add_argument("--depeg-format",choices=("kraken","normalized"),default="kraken")
    ap.add_argument("--depeg-source",default="Kraken USDC/USD daily OHLCVT")
    ap.add_argument("--lines",nargs="+",type=int,default=[3750,4000,5000,5250,6000])
    ap.add_argument("--caps",nargs="+",type=int,default=[0,1000])
    ap.add_argument("--lag",type=int,default=3);ap.add_argument("--fee",type=float,default=10.)
    ap.add_argument("--tenor",type=int,default=7);ap.add_argument("--sponsor-rate",type=float,default=.01)
    ap.add_argument("--buffer",type=float,default=250.);ap.add_argument("--stress-floor-bps",type=float,default=100.)
    ap.add_argument("--quick",action="store_true");ap.add_argument("--all-receipts",action="store_true")
    a=ap.parse_args()
    if a.quick:a.lines=[3750,5250];a.caps=[0]
    # validate settings before starting
    from math import isfinite
    if not isfinite(a.buffer) or a.buffer<0 or not isfinite(a.stress_floor_bps) or not 0<=a.stress_floor_bps<=10000:ap.error("Invalid risk guardrail")
    for c in a.caps:validate_facility(c,a.tenor,a.sponsor_rate)
    for line in a.lines:terms(dict(credit_limit_gbp=line,bank_receipt_lag=a.lag,stablecoin_fee_bps=a.fee))
    a.output.mkdir(parents=True,exist_ok=True);p=prepare(dict(source=a.source,locations=a.locations))
    prices={s:load_daily_price(a.depeg_csv,a.depeg_source,a.depeg_format,"bank_warmup",s) for s in SCENARIOS}
    prov={s:v.validate(p) for s,v in prices.items()}
    manifest=dict(version="0.9",source=a.source,complete=False,valuation_provenance=prov,lines=sorted(set(a.lines)),caps=sorted(set(a.caps)),
        bank_lag=a.lag,stablecoin_fee_bps=a.fee,sponsor_tenor_days=a.tenor,sponsor_commitment_rate=a.sponsor_rate,risk_buffer_gbp=a.buffer,risk_floor_bps=a.stress_floor_bps,
        event_window="2023-03-08 to 2023-03-17 inclusive; and any receipt date with known market low <0.995",
        warning="Same reused weather/FX holdout. Daily low is stress, not observed execution. S5 is heuristic; parameters not calibrated.")
    (a.output/"manifest.json").write_text(json.dumps(manifest,indent=2))
    margins=margin_schedule(p,terms());rows=[];receipts=[];events=[];shortfalls=[];event_daily=[]
    for s,cap,line in itertools.product(SCENARIOS,manifest["caps"],manifest["lines"]):
        print(f"{s}: sponsor £{cap}, line £{line}",flush=True)
        cfg=terms(dict(bank_receipt_lag=a.lag,stablecoin_fee_bps=a.fee,credit_limit_gbp=line))
        meta=dict(source=a.source,valuation=s,bank_receipt_lag=a.lag,stablecoin_fee_bps=a.fee,sponsor_cap_gbp=cap,credit_limit_gbp=line,
                  risk_buffer_gbp=a.buffer,risk_floor_bps=a.stress_floor_bps,depeg_sha256=prov[s]["sha256"])
        for sid in POLICIES:
            m,daily,ledger,routes=replay(p,cfg,sid,margins,True,sponsor_policy="bounded",price=prices[s],
                sponsor_cap_gbp=cap,sponsor_tenor_days=a.tenor,sponsor_commitment_rate=a.sponsor_rate,
                risk_buffer_gbp=a.buffer,risk_floor_bps=a.stress_floor_bps)
            rows.append(dict(meta,**m,settlement_incremental_cost_gbp=m["total_economic_cost_gbp"]-m["decision_cost_gbp"]))
            bad_dates={d["date"] for d in daily if d["total_shortfall_gbp"]>1e-8}
            for d in daily:
                if d["date"] in bad_dates:shortfalls.append(dict(meta,id=sid,**d))
                if "2023-03-08"<=d["date"]<="2023-03-17":event_daily.append(dict(meta,id=sid,**d))
            for r in routes:
                event="2023-03-08"<=r["date"]<="2023-03-17" or (r["market_low_ex_post"] is not None and r["market_low_ex_post"]<.995)
                if event:events.append(dict(meta,id=sid,**r))
                if a.all_receipts or event or r["selected_rail"]=="stablecoin" or r["date"] in bad_dates:
                    receipts.append(dict(meta,id=sid,**r))
    summary=metrics_summary(rows)
    for name,values in (("risk_metrics",rows),("risk_scenario_comparison",summary),("risk_capacity_summary",capacity_summary(summary)),("risk_receipt_audit",receipts),("risk_event_receipts",events),("risk_event_daily",event_daily),("risk_shortfall_days",shortfalls)):
        write_csv(a.output/(name+".csv"),values)
    manifest.update(complete=True,policy_paths=len(rows));(a.output/"manifest.json").write_text(json.dumps(manifest,indent=2))
    print("Exported:",a.output)
if __name__=="__main__":main()
