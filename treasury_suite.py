"""Predefined treasury sensitivity suite with common D-series cohort coverage."""
import argparse
from pathlib import Path
from hedgesure.treasury import run_treasury
from hedgesure.decision import DEFAULT_LOCATIONS
from hedgesure.data import ROOT,load
from run import export_treasury,write_csv

SCENARIOS=[
 ("base",dict(receipt_delay_days=7,matched_receipt_share=.5),{}),
 ("matched",dict(receipt_delay_days=0),{}),
 ("late14",dict(receipt_delay_days=14,matched_receipt_share=0.),{}),
 ("thin_liquidity",dict(receipt_delay_days=7,matched_receipt_share=.5),dict(opening_buffer_gbp=1000.,weekly_budget_gbp=0.,credit_limit_gbp=10000.)),
 ("thin_late14",dict(receipt_delay_days=14,matched_receipt_share=0.),dict(opening_buffer_gbp=1000.,weekly_budget_gbp=0.,credit_limit_gbp=10000.)),
 ("constrained_budget",dict(receipt_delay_days=7,matched_receipt_share=.5),dict(opening_buffer_gbp=1000.,weekly_budget_gbp=250.,credit_limit_gbp=10000.)),
 ("thin_rail_stress",dict(receipt_delay_days=7,matched_receipt_share=.5),dict(opening_buffer_gbp=1000.,weekly_budget_gbp=0.,credit_limit_gbp=10000.,stablecoin_fee_bps=25.,stablecoin_haircut_bps=100.)),
 ("expensive_funding",dict(receipt_delay_days=7,matched_receipt_share=.5),dict(weekly_budget_gbp=1500.,borrowing_rate=.15,capital_rate=.10)),
 ("high_margin",dict(receipt_delay_days=7,matched_receipt_share=.5),dict(initial_margin_rate=.10)),
 ("zero_bank_lag",dict(receipt_delay_days=7,matched_receipt_share=.5),dict(bank_receipt_lag=0)),
 ("rail_stress",dict(receipt_delay_days=7,matched_receipt_share=.5),dict(stablecoin_fee_bps=25.,stablecoin_haircut_bps=100.)),
]
if __name__=="__main__":
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument("--source",choices=("demo","real"),default="demo")
 p.add_argument("--locations",default=DEFAULT_LOCATIONS)
 p.add_argument("--output",type=Path,default=ROOT/"outputs"/"treasury_suite")
 p.add_argument("--summaries-only",action="store_true")
 a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True);metrics=[];comps=[]
 try:
    data={l.strip():load(a.source,l.strip()) for l in a.locations.split(",")}
    coverage=None
    for name,d,t in SCENARIOS:
        print("Running:",name,flush=True)
        r=run_treasury(dict(source=a.source,locations=a.locations,**d),t,datasets=data)
        current=r["cohort_dates"]
        if coverage is None:coverage=current
        elif current!=coverage:raise RuntimeError("Cohort coverage mismatch")
        meta=dict(scenario=name,source=r["source"],cash_start=r["cash_start"],cash_end=r["cash_end"],
                  **r["decision_parameters"],**r["treasury_parameters"])
        metrics.extend(dict(meta,**m) for m in r["metrics"])
        comps.extend(dict(meta,**m) for m in r["comparisons"])
        if not a.summaries_only:export_treasury(r,a.output/name)
        write_csv(a.output/"suite_treasury_metrics.csv",metrics)
        write_csv(a.output/"suite_treasury_comparisons.csv",comps)
 except Exception as e:p.exit(1,f"Suite incomplete: {e}. Completed outputs retained.\n")
 print("Exported:",a.output)
