"""Fixed scenario suite: distinguish structural underwriting gap and timing risk."""
import argparse
from pathlib import Path
from hedgesure.data import ROOT,load
from hedgesure.decision import DEFAULT_LOCATIONS
from hedgesure.settlement import run_settlement,prepare
from run import export_routing,write_csv

BASE=dict(receipt_delay_days=7,matched_receipt_share=.5)
SCENARIOS=[
 ("base",{},{}),
 ("matched",dict(receipt_delay_days=0),{}),
 ("late14",dict(receipt_delay_days=14,matched_receipt_share=0.),{}),
 ("tight_line",{},dict(credit_limit_gbp=1000.)),
 ("no_credit",{},dict(credit_limit_gbp=0.)),
 ("long_bank_lag",{},dict(bank_receipt_lag=3)),
 ("tight_long_lag",{},dict(credit_limit_gbp=1000.,bank_receipt_lag=3)),
 ("expensive_credit",{},dict(credit_limit_gbp=1000.,bank_receipt_lag=3,borrowing_rate=.20,late_claim_rate=.50)),
 ("zero_bank_lag",{},dict(bank_receipt_lag=0)),
 ("high_margin",{},dict(initial_margin_rate=.10)),
 ("cheap_rail",{},dict(credit_limit_gbp=1000.,bank_receipt_lag=3,stablecoin_fee_bps=2.)),
 ("depeg_risk",{},dict(credit_limit_gbp=1000.,bank_receipt_lag=3,haircut_probability=.02,haircut_severity_bps=100.)),
 ("depeg_severe",{},dict(credit_limit_gbp=1000.,bank_receipt_lag=3,haircut_probability=.10,haircut_severity_bps=300.)),
 ("structural_underfunding",{},dict(support_ratio=.90,credit_limit_gbp=4000.)),
 ("zero_operating_allowance",{},dict(weekly_allowance_gbp=0.)),
 ("bank_fee",{},dict(bank_receipt_lag=3,credit_limit_gbp=1000.,bank_fee_bps=5.)),
]
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",choices=("demo","real"),default="demo")
    parser.add_argument("--locations",default=DEFAULT_LOCATIONS)
    parser.add_argument("--output",type=Path,default=ROOT/"outputs"/"routing_suite")
    parser.add_argument("--summaries-only",action="store_true")
    a=parser.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    metrics=[];comparisons=[];prepared={};coverage=None
    try:
        data={l.strip():load(a.source,l.strip()) for l in a.locations.split(",")}
        for name,d,t in SCENARIOS:
            print("Running:",name,flush=True)
            decision=dict(BASE,**d);key=tuple(sorted(decision.items()))
            if key not in prepared:prepared[key]=prepare(dict(source=a.source,locations=a.locations,**decision),data)
            r=run_settlement(settlement_config=t,prepared=prepared[key],include_details=not a.summaries_only)
            if coverage is None:coverage=r["cohort_dates"]
            elif coverage!=r["cohort_dates"]:raise RuntimeError("Cohort coverage mismatch")
            meta=dict(scenario=name,source=r["source"],cash_start=r["cash_start"],cash_end=r["cash_end"],
                      **r["decision_parameters"],**r["settlement_parameters"])
            metrics.extend(dict(meta,**m) for m in r["metrics"])
            comparisons.extend(dict(meta,**m) for m in r["comparisons"])
            if not a.summaries_only:export_routing(r,a.output/name)
            write_csv(a.output/"suite_settlement_metrics.csv",metrics)
            write_csv(a.output/"suite_settlement_comparisons.csv",comparisons)
    except Exception as e:parser.exit(1,f"Suite incomplete: {e}. Completed summaries retained.\n")
    print("Exported:",a.output)
if __name__=="__main__":main()
