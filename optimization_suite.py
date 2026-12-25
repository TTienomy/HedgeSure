"""Matched funding-policy robustness and chronological routing diagnostic."""
import argparse,json,itertools
from pathlib import Path
from hedgesure.data import ROOT
from hedgesure.decision import DEFAULT_LOCATIONS
from hedgesure.settlement import prepare,terms,margin_schedule,SPONSOR_POLICIES
from hedgesure.research import run_research
from hedgesure.depeg import load_daily_price
from run import write_csv

def common_args(p,folder):
    p.add_argument("--source",choices=("demo","real"),default="demo")
    p.add_argument("--locations",default=DEFAULT_LOCATIONS)
    p.add_argument("--output",type=Path,default=ROOT/"outputs"/folder)
    p.add_argument("--depeg-csv",type=Path)
    p.add_argument("--depeg-source",help="Actual data provider and market (USDC/USD)")
    p.add_argument("--depeg-format",choices=("normalized","kraken"),default="normalized")
    p.add_argument("--depeg-valuation",choices=("historical_close","par_control"),default="historical_close",help="Matched hypothetical zero-haircut control retains exact price-coverage dates")
    p.add_argument("--depeg-coverage",choices=("strict","bank_warmup"),default="strict",
                   help="Explicit bank-only prefix before source has 30 completed daily closes; fail on later gaps")
    p.add_argument("--quick",action="store_true",help="Reduced grid smoke test")

def price_input(a,p):
    if a.depeg_csv:
        if not a.depeg_source:raise ValueError("--depeg-source required for provenance")
        price=load_daily_price(a.depeg_csv,a.depeg_source,a.depeg_format,a.depeg_coverage,a.depeg_valuation)
        price.validate(p)
        return price
    if a.depeg_source or a.depeg_coverage!="strict" or a.depeg_valuation!="historical_close":raise ValueError("Depeg source/coverage requires --depeg-csv")
    return None

def metadata(r):
    d=r["depeg_provenance"] or {}
    return dict(source=r["source"],cash_start=r["cash_start"],cash_end=r["cash_end"],
        haircut_mode=r["haircut_mode"],depeg_source=d.get("source",""),depeg_sha256=d.get("sha256",""),depeg_coverage_policy=d.get("coverage_policy",""),depeg_valuation_mode=d.get("valuation_mode",""),
        depeg_warmup_usd_receipts=d.get("warmup_usd_receipts",0),depeg_eligible_usd_receipts=d.get("eligible_usd_receipts",0),
        **r["decision_parameters"],**r["settlement_parameters"],sponsor_policy=r["sponsor_policy"])

def main():
    parser=argparse.ArgumentParser(description=__doc__);common_args(parser,"optimization_suite")
    parser.add_argument("--summaries-only",action="store_true",help="Suppress detailed ledgers; yearly metrics still exported")
    a=parser.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    p=prepare(dict(source=a.source,locations=a.locations))
    price=price_input(a,p);margin=margin_schedule(p,terms())
    ms=[];cs=[];ps=[];fund=[]
    lags=(3,) if a.quick else (1,3,5);lines=(2500.,) if a.quick else (2500.,5000.)
    (a.output/"manifest.json").write_text(json.dumps(dict(version="0.7",source=a.source,
        completed=False,expected_scenarios=len(lags)*len(lines)*len(SPONSOR_POLICIES),
        depeg=price.validate(p) if price else None),indent=2))
    for lag,line,policy in itertools.product(lags,lines,SPONSOR_POLICIES):
        print(f"Lag {lag} | line £{line:,.0f} | {policy}",flush=True)
        r=run_research(prepared=p,settlement_config=dict(bank_receipt_lag=lag,credit_limit_gbp=line),
                       sponsor_policy=policy,price=price,margin=margin,include_details=True)
        meta=metadata(r);ms.extend(dict(meta,**m) for m in r["metrics"])
        cs.extend(dict(meta,**m) for m in r["comparisons"]);ps.extend(dict(meta,**m) for m in r["periods"])
        if not a.summaries_only:
            out=a.output/f"lag{lag}_line{int(line)}_{policy}";out.mkdir(exist_ok=True)
            for k in ("daily","ledger","routing"):write_csv(out/(k+".csv"),r[k])
        write_csv(a.output/"suite_optimization_metrics.csv",ms)
        write_csv(a.output/"suite_optimization_comparisons.csv",cs)
        write_csv(a.output/"suite_optimization_periods.csv",ps)
    # Compare the two sponsor rules at identical credit and lag, and bank lag
    # shifts at matched sponsor rule and credit. Positive delta = second minus first.
    def delta(a,b,kind):
        return dict(source=a["source"],haircut_mode=a["haircut_mode"],depeg_source=a["depeg_source"],depeg_sha256=a["depeg_sha256"],
            comparison=kind,id=a["id"],credit_limit_gbp=a["credit_limit_gbp"],
            from_lag=a["bank_receipt_lag"],to_lag=b["bank_receipt_lag"],
            from_sponsor_policy=a["sponsor_policy"],to_sponsor_policy=b["sponsor_policy"],
            from_full_cycle=a["full_cycle_feasible"],to_full_cycle=b["full_cycle_feasible"],
            **{k+"_delta":b[k]-a[k] for k in ("peak_drawn_credit_gbp","peak_deferred_capital_return_gbp",
               "deferred_sponsor_amount_days_gbp","capital_cost_gbp","commitment_fees_gbp","borrowing_interest_gbp",
               "days_any_shortfall","days_sponsor_return_arrears","total_economic_cost_gbp")})
    by={(m["id"],m["credit_limit_gbp"],m["bank_receipt_lag"],m["sponsor_policy"]):m for m in ms}
    for (sid,line,lag,policy),m in by.items():
        if policy=="cash_only_daily":fund.append(delta(m,by[sid,line,lag,"strict_due"],"sponsor_policy"))
        if lag!=lags[0]:fund.append(delta(by[sid,line,lags[0],policy],m,"lag_vs_first"))
    write_csv(a.output/"funding_policy_diagnostics.csv",fund)
    (a.output/"manifest.json").write_text(json.dumps(dict(version="0.7",source=a.source,completed=True,
        scenarios=len(ms)//5,rows=len(ms),depeg=price.validate(p) if price else None,
        warning="Continuous reused holdout; model terms not observed contracts."),indent=2))
    print("Exported:",a.output)
if __name__=="__main__":main()
