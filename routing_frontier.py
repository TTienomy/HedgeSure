"""Replay a prescribed rail-cost × bank-delay × line-capacity grid.
Do not interpret holdout diagnostic minimum tested lines as optimized live limits."""
import argparse,itertools
from pathlib import Path
from hedgesure.data import ROOT
from hedgesure.decision import DEFAULT_LOCATIONS
from hedgesure.settlement import prepare,run_settlement
from run import write_csv

LAGS=(0,1,3,5)
FEES=(0.,5.,10.,25.)
LIMITS=(1000.,2500.,5000.,10000.)
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",choices=("demo","real"),default="demo")
    parser.add_argument("--locations",default=DEFAULT_LOCATIONS)
    parser.add_argument("--output",type=Path,default=ROOT/"outputs"/"routing_frontier")
    parser.add_argument("--haircut-probability",type=float,default=0.)
    parser.add_argument("--haircut-severity-bps",type=float,default=100.)
    parser.add_argument("--quick",action="store_true",help="Reduced grid smoke test")
    a=parser.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    lags,fees,limits=((0,3),(0.,10.),(1000.,5000.)) if a.quick else (LAGS,FEES,LIMITS)
    p=prepare(dict(source=a.source,locations=a.locations,receipt_delay_days=7,matched_receipt_share=.5))
    ms=[];cs=[];front=[]
    try:
        for lag,fee,line in itertools.product(lags,fees,limits):
            print(f"Lag {lag} | fee {fee} bps | line GBP {line}",flush=True)
            r=run_settlement(prepared=p,settlement_config=dict(bank_receipt_lag=lag,
                stablecoin_fee_bps=fee,credit_limit_gbp=line,haircut_probability=a.haircut_probability,
                haircut_severity_bps=a.haircut_severity_bps),include_details=False)
            meta=dict(source=r["source"],cash_start=r["cash_start"],cash_end=r["cash_end"],**r["decision_parameters"],**r["settlement_parameters"])
            ms.extend(dict(meta,**m) for m in r["metrics"]);cs.extend(dict(meta,**m) for m in r["comparisons"])
        for lag,fee,model in itertools.product(lags,fees,("S0","S1","S2","S3")):
            rows=[m for m in ms if m["bank_receipt_lag"]==lag and m["stablecoin_fee_bps"]==fee and m["id"]==model]
            feasible=sorted((m for m in rows if m["feasible_all_contracts"]),key=lambda m:m["credit_limit_gbp"])
            first=feasible[0] if feasible else None
            full=sorted((m for m in rows if m["full_cycle_feasible"]),key=lambda m:m["credit_limit_gbp"])
            first_full=full[0] if full else None
            front.append(dict(source=a.source,bank_receipt_lag=lag,stablecoin_fee_bps=fee,id=model,
                haircut_probability=a.haircut_probability,haircut_severity_bps=a.haircut_severity_bps,
                tested_lines_gbp=",".join(str(int(x)) for x in limits),feasible_count=len(feasible),full_cycle_feasible_count=len(full),
                minimum_tested_full_cycle_line_gbp=first_full["credit_limit_gbp"] if first_full else None,
                cost_at_minimum_tested_full_cycle_line_gbp=first_full["total_economic_cost_gbp"] if first_full else None,
                minimum_tested_feasible_line_gbp=first["credit_limit_gbp"] if first else None,
                cost_at_minimum_tested_feasible_line_gbp=first["total_economic_cost_gbp"] if first else None,
                stablecoin_volume_at_minimum_line_gbp=first["stablecoin_volume_gbp"] if first else None))
    finally:
        write_csv(a.output/"frontier_metrics.csv",ms);write_csv(a.output/"frontier_comparisons.csv",cs);write_csv(a.output/"frontier_capacity.csv",front)
    print("Exported:",a.output)
if __name__=="__main__":main()
