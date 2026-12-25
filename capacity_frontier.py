"""Exhaustive sampled credit grid. Never assumes monotonic feasibility."""
import argparse,itertools,json
from hedgesure.settlement import prepare,terms,margin_schedule,RESEARCH_MODELS,SPONSOR_POLICIES
from hedgesure.research import run_research
from optimization_suite import common_args,price_input,metadata
from run import write_csv

def summarize(rows,lines):
    result=[]
    for key, group in itertools.groupby(sorted(rows,key=lambda r:(r["bank_receipt_lag"],r["stablecoin_fee_bps"],r["sponsor_policy"],r["id"],r["credit_limit_gbp"])),
            key=lambda r:(r["bank_receipt_lag"],r["stablecoin_fee_bps"],r["sponsor_policy"],r["id"])):
        g=list(group)
        full=[m for m in g if m["full_cycle_feasible"]]
        feasible=[m for m in g if m["feasible_all_contracts"]]
        first=full[0] if full else None;best=min(full,key=lambda m:m["total_economic_cost_gbp"]) if full else None
        # Detect discrete nonmonotonicity instead of silently binary-searching.
        reversals=sum(x["full_cycle_feasible"] and not y["full_cycle_feasible"] for x,y in zip(g,g[1:]))
        lag,fee,sponsor,sid=key
        result.append(dict(source=g[0]["source"],haircut_mode=g[0]["haircut_mode"],depeg_source=g[0]["depeg_source"],
            depeg_sha256=g[0]["depeg_sha256"],bank_receipt_lag=lag,stablecoin_fee_bps=fee,sponsor_policy=sponsor,id=sid,
            tested_lines_gbp=",".join(str(x) for x in lines),tested_count=len(g),feasible_count=len(feasible),full_cycle_count=len(full),
            minimum_tested_contract_feasible_line_gbp=feasible[0]["credit_limit_gbp"] if feasible else None,
            minimum_tested_full_cycle_line_gbp=first["credit_limit_gbp"] if first else None,
            cost_at_minimum_line_gbp=first["total_economic_cost_gbp"] if first else None,
            peak_draw_at_minimum_line_gbp=first["peak_drawn_credit_gbp"] if first else None,
            commitment_at_minimum_line_gbp=first["commitment_fees_gbp"] if first else None,
            capital_cost_at_minimum_line_gbp=first["capital_cost_gbp"] if first else None,
            stable_receipts_at_minimum_line=first["stablecoin_count"] if first else None,
            lowest_tested_feasible_cost_gbp=best["total_economic_cost_gbp"] if best else None,
            line_at_lowest_tested_feasible_cost_gbp=best["credit_limit_gbp"] if best else None,
            adjacent_feasibility_reversals=reversals,
            full_cycle_feasible_lines_gbp=",".join(str(m["credit_limit_gbp"]) for m in full)))
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__);common_args(parser,"capacity_frontier")
    parser.add_argument("--step",type=int,default=250);parser.add_argument("--max-line",type=int,default=5000)
    parser.add_argument("--lags",type=int,nargs="+",default=[1,3,5])
    parser.add_argument("--fees",type=float,nargs="+",default=[10.])
    parser.add_argument("--sponsor-policy",choices=SPONSOR_POLICIES,default="cash_only_daily")
    a=parser.parse_args()
    if a.step<=0 or a.max_line<0:parser.error("Require positive step and nonnegative max line")
    lines=sorted(set(range(0,a.max_line+1,a.step))|{a.max_line})
    if a.quick:lines=[1000,2500,5000];a.lags=[3];a.fees=[10.]
    a.output.mkdir(parents=True,exist_ok=True);p=prepare(dict(source=a.source,locations=a.locations));price=price_input(a,p)
    margin=margin_schedule(p,terms());ms=[];cs=[]
    manifest=dict(version="0.7",source=a.source,completed=False,tested_lines=lines,lags=a.lags,fees=a.fees,
                  sponsor_policy=a.sponsor_policy,depeg=price.validate(p) if price else None)
    (a.output/"manifest.json").write_text(json.dumps(manifest,indent=2))
    for lag,fee,line in itertools.product(sorted(set(a.lags)),sorted(set(a.fees)),lines):
        print(f"Lag {lag} | fee {fee:g} bps | line £{line:,.0f}",flush=True)
        r=run_research(prepared=p,settlement_config=dict(bank_receipt_lag=lag,credit_limit_gbp=line,stablecoin_fee_bps=fee),
                       sponsor_policy=a.sponsor_policy,price=price,margin=margin,include_details=False)
        meta=metadata(r);ms.extend(dict(meta,**m) for m in r["metrics"]);cs.extend(dict(meta,**m) for m in r["comparisons"])
        write_csv(a.output/"capacity_metrics.csv",ms)
        write_csv(a.output/"capacity_comparisons.csv",cs)
    summary=summarize(ms,lines);write_csv(a.output/"capacity_summary.csv",summary)
    bank={(m["bank_receipt_lag"],m["stablecoin_fee_bps"],m["sponsor_policy"]):m for m in summary if m["id"]=="S0"}
    deltas=[]
    for m in summary:
        if m["id"]=="S0":continue
        b=bank[m["bank_receipt_lag"],m["stablecoin_fee_bps"],m["sponsor_policy"]]
        def diff(k):
            return None if b[k] is None or m[k] is None else b[k]-m[k]
        deltas.append(dict(source=m["source"],haircut_mode=m["haircut_mode"],depeg_source=m["depeg_source"],depeg_sha256=m["depeg_sha256"],
            bank_receipt_lag=m["bank_receipt_lag"],stablecoin_fee_bps=m["stablecoin_fee_bps"],sponsor_policy=m["sponsor_policy"],
            candidate=m["id"],bank_min_line_gbp=b["minimum_tested_full_cycle_line_gbp"],candidate_min_line_gbp=m["minimum_tested_full_cycle_line_gbp"],
            sampled_line_reduction_gbp=diff("minimum_tested_full_cycle_line_gbp"),peak_draw_reduction_gbp=diff("peak_draw_at_minimum_line_gbp"),
            cost_saving_at_respective_min_lines_gbp=diff("cost_at_minimum_line_gbp"),
            commitment_saving_at_respective_min_lines_gbp=diff("commitment_at_minimum_line_gbp"),
            capital_cost_saving_at_respective_min_lines_gbp=diff("capital_cost_at_minimum_line_gbp")))
    write_csv(a.output/"capacity_bank_comparison.csv",deltas)
    manifest.update(completed=True,rows=len(ms));(a.output/"manifest.json").write_text(json.dumps(manifest,indent=2))
    print("Exported:",a.output)
if __name__=="__main__":main()
