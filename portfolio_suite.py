"""Run fixed research scenarios with no parameter selection on the holdout."""
import argparse
from pathlib import Path
from hedgesure.portfolio import run_portfolio
from run import export_portfolio,write_csv
from hedgesure.data import ROOT

SCENARIOS=[
 ("clustered_eur",dict(locations="Cologne,Bonn,Aachen")),
 ("clustered_no_ticket",dict(locations="Cologne,Bonn,Aachen",ticket_fee_gbp=0)),
 ("diversified_eur",dict(locations="Cologne,Paris,Dublin")),
 ("mixed_fx",dict(locations="Cologne,Paris,Dublin,Miami,Houston")),
 ("mixed_receipts",dict(locations="Cologne,Paris,Dublin,Miami,Houston",receivable_ratio=.1))
]
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--source",choices=("demo","real"),default="demo")
    p.add_argument("--output",type=Path,default=ROOT/"outputs"/"portfolio_suite")
    a=p.parse_args();metrics=[];comparisons=[]
    try:
        for name,c in SCENARIOS:
            print("Running:",name,flush=True)
            r=run_portfolio(source=a.source,**c);export_portfolio(r,a.output/name)
            metrics.extend(dict(scenario=name,source=a.source,**m) for m in r["metrics"])
            comparisons.extend(dict(scenario=name,source=a.source,**m) for m in r["comparisons"])
            write_csv(a.output/"suite_metrics.csv",metrics);write_csv(a.output/"suite_pooling.csv",comparisons)
    except Exception as e:
        p.exit(1,f"Suite incomplete: {e}. Earlier successful scenarios retained.\\n")
    print("Exported:",a.output)
