"""Fixed scenarios; evaluate all, never choose risk tolerance by holdout score."""
import argparse
from pathlib import Path
from hedgesure.data import ROOT,load
from hedgesure.decision import run_decision,DEFAULT_LOCATIONS
from run import export_decision,write_csv
SCENARIOS=[
 ("matched_base",{}),
 ("partial_delay7",dict(receipt_delay_days=7,matched_receipt_share=.5)),
 ("full_delay14",dict(receipt_delay_days=14,matched_receipt_share=0.)),
 ("no_receipts",dict(receivable_ratio=0.)),
 ("no_ticket",dict(ticket_fee_gbp=0.)),
 ("zero_fees",dict(ticket_fee_gbp=0.,forward_fee_bps=0.)),
 ("higher_fees",dict(ticket_fee_gbp=10.,forward_fee_bps=10.)),
 ("risk_tight",dict(risk_tolerance_gbp=10.)),
 ("risk_loose",dict(risk_tolerance_gbp=200.)),
]
if __name__=="__main__":
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument("--source",choices=("demo","real"),default="demo")
 p.add_argument("--locations",default=DEFAULT_LOCATIONS)
 p.add_argument("--output",type=Path,default=ROOT/"outputs"/"decision_suite")
 a=p.parse_args();metrics=[];comparisons=[];maturity=[]
 try:
    data={loc.strip():load(a.source,loc.strip()) for loc in a.locations.split(",")}
    expected_dates=None
    for name,c in SCENARIOS:
        print("Running:",name,flush=True)
        r=run_decision(source=a.source,locations=a.locations,datasets=data,**c)
        dates=[w["start"] for w in r["rows"]]
        if expected_dates is None:expected_dates=dates
        elif expected_dates!=dates:raise RuntimeError("Scenario dates mismatch")
        export_decision(r,a.output/name)
        meta=dict(scenario=name,source=a.source,test_n=r["test_n"],**r["parameters"])
        metrics.extend(dict(meta,**m) for m in r["metrics"])
        comparisons.extend(dict(meta,**m) for m in r["comparisons"])
        maturity.extend(dict(meta,**m) for m in r["maturity_summary"])
        write_csv(a.output/"suite_decision_metrics.csv",metrics)
        write_csv(a.output/"suite_decision_comparisons.csv",comparisons)
        write_csv(a.output/"suite_maturity_summary.csv",maturity)
 except Exception as e:
    p.exit(1,f"Suite incomplete: {e}. Completed scenario exports retained.\n")
 print("Exported:",a.output)
