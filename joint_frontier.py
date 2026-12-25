"""Joint sampled bank line × sponsor deferral facility frontier.

Only full-cycle feasible paths may qualify for cost or Pareto comparison.
No monotonicity assumption, continuous optimization or live recommendation.
"""
import argparse,itertools,json
from collections import defaultdict
from math import isfinite
from hedgesure.settlement import prepare,terms,margin_schedule
from hedgesure.research import run_research
from hedgesure.sponsor import validate_facility
from optimization_suite import common_args,price_input,metadata
from run import write_csv

def incremental(m):return m["total_economic_cost_gbp"]-m["decision_cost_gbp"]
def summarize(rows):
    groups=defaultdict(list)
    for m in rows:groups[(m["bank_receipt_lag"],m["stablecoin_fee_bps"],m["sponsor_cap_gbp"],m["id"])].append(m)
    out=[]
    for (lag,fee,cap,sid),g in sorted(groups.items()):
        g=sorted(g,key=lambda m:m["credit_limit_gbp"])
        full=[m for m in g if m["full_cycle_feasible"]]
        first=full[0] if full else None
        # A sampled upper-tail floor requires *all* higher sampled lines
        # to pass; do not assume unsampled or out-of-range feasibility.
        tail=[]
        for m in reversed(g):
            if not m["full_cycle_feasible"]:break
            tail.append(m)
        tail_floor=tail[-1] if tail else None
        best=min(full,key=lambda m:(incremental(m),m["credit_limit_gbp"])) if full else None
        row=dict(source=g[0]["source"],haircut_mode=g[0]["haircut_mode"],depeg_source=g[0]["depeg_source"],depeg_sha256=g[0]["depeg_sha256"],
                 depeg_coverage_policy=g[0].get("depeg_coverage_policy",""),depeg_valuation_mode=g[0].get("depeg_valuation_mode",""),
                 depeg_warmup_usd_receipts=g[0].get("depeg_warmup_usd_receipts",0),depeg_eligible_usd_receipts=g[0].get("depeg_eligible_usd_receipts",0),
                 bank_receipt_lag=lag,stablecoin_fee_bps=fee,sponsor_cap_gbp=cap,sponsor_tenor_days=g[0]["sponsor_tenor_days"],
                 sponsor_commitment_rate=g[0]["sponsor_commitment_rate"],id=sid,tested_count=len(g),full_cycle_count=len(full),
                 tested_lines_gbp=",".join(str(m["credit_limit_gbp"]) for m in g),
                 full_cycle_feasible_lines_gbp=",".join(str(m["credit_limit_gbp"]) for m in full),
                 adjacent_feasibility_reversals=sum(a["full_cycle_feasible"] and not b["full_cycle_feasible"] for a,b in zip(g,g[1:])),
                 minimum_tested_bank_line_gbp=first["credit_limit_gbp"] if first else None,
                 minimum_tested_upper_tail_feasible_line_gbp=tail_floor["credit_limit_gbp"] if tail_floor else None,
                 upper_tail_feasible_count=len(tail),
                 minimum_joint_committed_capacity_gbp=first["combined_committed_capacity_gbp"] if first else None,
                 line_at_lowest_feasible_cost_gbp=best["credit_limit_gbp"] if best else None,
                 lowest_feasible_incremental_cost_gbp=incremental(best) if best else None)
        for name,key in (("incremental_cost",None),("peak_bank_draw","peak_drawn_credit_gbp"),
                         ("peak_sponsor_deferred","peak_deferred_capital_return_gbp"),("peak_joint_usage","peak_joint_funding_usage_gbp"),
                         ("commitment_cost","commitment_fees_gbp"),("sponsor_commitment_cost","sponsor_commitment_fee_gbp"),
                         ("sponsor_capital_cost","capital_cost_gbp"),("stablecoin_count","stablecoin_count")):
            row[name+"_at_minimum_line"]=None if first is None else (incremental(first) if key is None else first[key])
        out.append(row)
    return out

def pareto(rows):
    """Non-dominated across the sampled bank limit, sponsor cap and cost.
    Compare only within lag, fee, tenor, sponsor rates and price scenario.
    """
    groups=defaultdict(list)
    for m in rows:
        if m["full_cycle_feasible"]:groups[(m["bank_receipt_lag"],m["stablecoin_fee_bps"])].append(m)
    out=[]
    def v(m):return (m["credit_limit_gbp"],m["sponsor_cap_gbp"],incremental(m))
    def dominates(a,b):
        a,b=v(a),v(b)
        return all(x<=y+1e-7 for x,y in zip(a,b)) and any(x<y-1e-7 for x,y in zip(a,b))
    for g in groups.values():
        for m in g:
            if not any(dominates(a,m) for a in g):
                out.append(dict(m,settlement_incremental_cost_gbp=incremental(m)))
    return sorted(out,key=lambda m:(m["bank_receipt_lag"],m["stablecoin_fee_bps"],m["credit_limit_gbp"],m["sponsor_cap_gbp"],m["id"]))

def comparisons(summary):
    lookup={(r["bank_receipt_lag"],r["stablecoin_fee_bps"],r["sponsor_cap_gbp"],r["id"]):r for r in summary}
    out=[]
    for r in summary:
        if r["id"]=="S0":continue
        b=lookup[(r["bank_receipt_lag"],r["stablecoin_fee_bps"],r["sponsor_cap_gbp"],"S0")]
        def diff(k):return None if b[k] is None or r[k] is None else b[k]-r[k]
        out.append(dict(source=r["source"],haircut_mode=r["haircut_mode"],depeg_source=r["depeg_source"],depeg_sha256=r["depeg_sha256"],
           depeg_coverage_policy=r.get("depeg_coverage_policy",""),depeg_valuation_mode=r.get("depeg_valuation_mode",""),
           depeg_warmup_usd_receipts=r.get("depeg_warmup_usd_receipts",0),depeg_eligible_usd_receipts=r.get("depeg_eligible_usd_receipts",0),
           bank_receipt_lag=r["bank_receipt_lag"],stablecoin_fee_bps=r["stablecoin_fee_bps"],sponsor_cap_gbp=r["sponsor_cap_gbp"],
           sponsor_tenor_days=r["sponsor_tenor_days"],sponsor_commitment_rate=r["sponsor_commitment_rate"],candidate=r["id"],
           bank_min_line_gbp=b["minimum_tested_bank_line_gbp"],candidate_min_line_gbp=r["minimum_tested_bank_line_gbp"],
           both_full_cycle=b["full_cycle_count"]>0 and r["full_cycle_count"]>0,
           bank_line_reduction_gbp=diff("minimum_tested_bank_line_gbp"),
           bank_upper_tail_floor_gbp=b["minimum_tested_upper_tail_feasible_line_gbp"],candidate_upper_tail_floor_gbp=r["minimum_tested_upper_tail_feasible_line_gbp"],
           upper_tail_floor_reduction_gbp=diff("minimum_tested_upper_tail_feasible_line_gbp"),nominal_joint_capacity_reduction_gbp=diff("minimum_joint_committed_capacity_gbp"),
           peak_joint_usage_reduction_gbp=diff("peak_joint_usage_at_minimum_line"),
           economic_saving_at_minimum_lines_gbp=diff("incremental_cost_at_minimum_line"),
           economic_saving_at_lowest_feasible_cost_gbp=diff("lowest_feasible_incremental_cost_gbp"),
           bank_best_line_gbp=b["line_at_lowest_feasible_cost_gbp"],candidate_best_line_gbp=r["line_at_lowest_feasible_cost_gbp"]))
    return out

def fee_boundaries(comp):
    groups=defaultdict(list)
    for r in comp:groups[(r["bank_receipt_lag"],r["sponsor_cap_gbp"],r["candidate"])].append(r)
    out=[]
    for (lag,cap,sid),g in sorted(groups.items()):
        g=sorted(g,key=lambda r:r["stablecoin_fee_bps"])
        both=[r for r in g if r["both_full_cycle"]]
        saving=[r for r in both if r["economic_saving_at_lowest_feasible_cost_gbp"]>1e-8]
        out.append(dict(source=g[0]["source"],haircut_mode=g[0]["haircut_mode"],depeg_source=g[0]["depeg_source"],depeg_sha256=g[0]["depeg_sha256"],
                 depeg_coverage_policy=g[0].get("depeg_coverage_policy",""),depeg_valuation_mode=g[0].get("depeg_valuation_mode",""),
                 depeg_warmup_usd_receipts=g[0].get("depeg_warmup_usd_receipts",0),depeg_eligible_usd_receipts=g[0].get("depeg_eligible_usd_receipts",0),
             bank_receipt_lag=lag,sponsor_cap_gbp=cap,sponsor_tenor_days=g[0]["sponsor_tenor_days"],sponsor_commitment_rate=g[0]["sponsor_commitment_rate"],candidate=sid,
             tested_fee_bps=",".join(str(r["stablecoin_fee_bps"]) for r in g),both_feasible_fee_bps=",".join(str(r["stablecoin_fee_bps"]) for r in both),
             saving_fee_bps=",".join(str(r["stablecoin_fee_bps"]) for r in saving),
             highest_tested_positive_saving_fee_bps=max((r["stablecoin_fee_bps"] for r in saving),default=None),
             higher_fees_not_tested=bool(saving and saving[-1]["stablecoin_fee_bps"]==g[-1]["stablecoin_fee_bps"]),
             adjacent_saving_to_no_saving_transitions=sum(a in saving and b not in saving for a,b in zip(g,g[1:])),
             adjacent_no_saving_to_saving_transitions=sum(a not in saving and b in saving for a,b in zip(g,g[1:]))))
    return out

def main():
    parser=argparse.ArgumentParser(description=__doc__);common_args(parser,"joint_frontier")
    parser.add_argument("--lines",type=int,nargs="+",default=[0,1000,2000,3000,3750,4000,5000,5250,6000,8000])
    parser.add_argument("--caps",type=int,nargs="+",default=[0,1000,2500,5000])
    parser.add_argument("--tenor",type=int,default=7,help="Maximum voluntary deferral in calendar days")
    parser.add_argument("--sponsor-rate",type=float,default=.01,help="Annual commitment rate on entire sponsor deferral cap")
    parser.add_argument("--lags",type=int,nargs="+",default=[1,3,5])
    parser.add_argument("--fees",type=float,nargs="+",default=[10.])
    a=parser.parse_args()
    if a.quick:a.lines=[2500,5000,6000];a.caps=[0,2500];a.lags=[3];a.fees=[10.]
    lines,caps,lags,fees=[sorted(set(x)) for x in (a.lines,a.caps,a.lags,a.fees)]
    try:
        for cap in caps:validate_facility(cap,a.tenor,a.sponsor_rate)
        for line,lag,fee in itertools.product(lines,lags,fees):terms(dict(credit_limit_gbp=line,bank_receipt_lag=lag,stablecoin_fee_bps=fee))
    except ValueError as e:parser.error(str(e))
    a.output.mkdir(parents=True,exist_ok=True);p=prepare(dict(source=a.source,locations=a.locations));price=price_input(a,p)
    margin=margin_schedule(p,terms());rows=[];matched=[]
    manifest=dict(version="0.8.1",completed=False,source=a.source,lines=lines,sponsor_caps=caps,tenor_days=a.tenor,
        sponsor_commitment_rate=a.sponsor_rate,bank_lags=lags,stablecoin_fees_bps=fees,depeg=price.validate(p) if price else None)
    (a.output/"manifest.json").write_text(json.dumps(manifest,indent=2))
    for lag,fee,cap,line in itertools.product(lags,fees,caps,lines):
        print(f"Lag {lag} | fee {fee:g} bps | sponsor cap £{cap:,} | line £{line:,}",flush=True)
        r=run_research(prepared=p,settlement_config=dict(bank_receipt_lag=lag,stablecoin_fee_bps=fee,credit_limit_gbp=line),
            sponsor_policy="bounded",sponsor_cap_gbp=cap,sponsor_tenor_days=a.tenor,sponsor_commitment_rate=a.sponsor_rate,price=price,margin=margin,include_details=False)
        meta=metadata(r)
        rows.extend(dict(meta,**m,settlement_incremental_cost_gbp=incremental(m)) for m in r["metrics"])
        matched.extend(dict(meta,sponsor_cap_gbp=cap,sponsor_tenor_days=a.tenor,sponsor_commitment_rate=a.sponsor_rate,**m) for m in r["comparisons"])
    write_csv(a.output/"joint_metrics.csv",rows);write_csv(a.output/"joint_matched_comparisons.csv",matched)
    summary=summarize(rows);comp=comparisons(summary)
    write_csv(a.output/"joint_capacity_summary.csv",summary)
    write_csv(a.output/"joint_pareto.csv",pareto(rows))
    write_csv(a.output/"joint_bank_comparison.csv",comp)
    write_csv(a.output/"joint_fee_boundaries.csv",fee_boundaries(comp))
    manifest.update(completed=True,policy_paths=len(rows));(a.output/"manifest.json").write_text(json.dumps(manifest,indent=2))
    print("Exported:",a.output)
if __name__=="__main__":main()
