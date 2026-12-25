"""v0.7 comparable policy experiments and chronological diagnostics."""
from collections import defaultdict
from .settlement import RESEARCH_MODELS, SPONSOR_POLICIES, replay, terms, margin_schedule, prepare, EPS

COST_KEYS=("rail_fees_gbp","realized_haircut_loss_gbp","borrowing_interest_gbp","commitment_fees_gbp","sponsor_commitment_fee_gbp","capital_cost_gbp","claim_delay_cost_gbp")
def comparisons(metrics):
    by={r["id"]:r for r in metrics}
    out=[]
    for a,b in [("S0",x) for x in ("S1","S2","S3","S4")]+[("S3","S4")]:
        x,y=by[a],by[b]
        out.append(dict(benchmark=a,candidate=b,benchmark_full_cycle=x["full_cycle_feasible"],
            candidate_full_cycle=y["full_cycle_feasible"],both_full_cycle=x["full_cycle_feasible"] and y["full_cycle_feasible"],
            economic_saving_gbp=x["total_economic_cost_gbp"]-y["total_economic_cost_gbp"],
            peak_draw_reduction_gbp=x["peak_drawn_credit_gbp"]-y["peak_drawn_credit_gbp"],
            compulsory_shortfall_days_avoided=x["days_any_shortfall"]-y["days_any_shortfall"],
            claim_amount_days_reduction=x["claim_amount_days_gbp"]-y["claim_amount_days_gbp"],
            sponsor_arrears_days_avoided=x["days_sponsor_return_arrears"]-y["days_sponsor_return_arrears"],
            **{k+"_saving":x[k]-y[k] for k in COST_KEYS}))
    return out

def yearly(daily,ledger,route):
    """Partition the single continuous cash path. Not separate yearly replays."""
    groups=defaultdict(list);costs=defaultdict(lambda:defaultdict(float));counts=defaultdict(lambda:defaultdict(float))
    for e in daily:groups[e["date"][:4]].append(e)
    for e in ledger:
        target=costs[e["date"][:4]]
        if e["category"].startswith("rail_fee_"):target["rail_fees"]-=e["cash_delta_gbp"]
        elif e["category"]=="rail_haircut":target["haircut"]-=e["cash_delta_gbp"]
        elif e["category"] in ("capital_return","paid_sponsor_return"):target["capital_return_paid"]-=e["cash_delta_gbp"]
        elif e["category"]=="claims_capital_support":target["support"]+=e["cash_delta_gbp"]
    for e in route:
        c=counts[e["date"][:4]];c["usd_receipt_count"]+=1
        if e["selected_rail"]=="stablecoin":c["stablecoin_count"]+=1;c["stablecoin_volume"]+=e["amount_gbp"]
    out=[]
    for year,rows in sorted(groups.items()):
        c=costs[year];n=counts[year]
        charge={k:sum(e[k] for e in rows) for k in ("borrowing_interest_gbp","commitment_fee_gbp","sponsor_commitment_fee_gbp","claim_delay_cost_gbp","capital_cost_gbp")}
        out.append(dict(year=year,first_date=rows[0]["date"],last_date=rows[-1]["date"],days=len(rows),
            opening_balance_gbp=rows[0]["opening_balance_gbp"],ending_balance_gbp=rows[-1]["closing_balance_gbp"],
            peak_drawn_credit_gbp=max(e["drawn_credit_gbp"] for e in rows),
            peak_deferred_capital_return_gbp=max(e["deferred_capital_return_gbp"] for e in rows),
            ending_deferred_capital_return_gbp=rows[-1]["deferred_capital_return_gbp"],
            claim_arrears_days=sum(e["claim_arrears_gbp"]>EPS for e in rows),
            compulsory_shortfall_days=sum(e["total_shortfall_gbp"]>EPS for e in rows),
            sponsor_return_arrears_days=sum(e["sponsor_return_arrears_gbp"]>EPS for e in rows),
            claim_amount_days_gbp=sum(e["claim_arrears_gbp"] for e in rows),
            deferred_sponsor_amount_days_gbp=sum(e["deferred_capital_return_gbp"] for e in rows),
            rail_fee_gbp=c["rail_fees"],realized_haircut_gbp=c["haircut"],
            sponsor_return_paid_gbp=c["capital_return_paid"],sponsor_support_gbp=c["support"],
            usd_receipt_count=int(n["usd_receipt_count"]),stablecoin_count=int(n["stablecoin_count"]),
            stablecoin_volume_gbp=n["stablecoin_volume"],**charge,
            settlement_incremental_cost_gbp=sum(charge.values())+c["rail_fees"]+c["haircut"]))
    return out

def run_research(decision_config=None, settlement_config=None, *, prepared=None, sponsor_policy="cash_only_daily", price=None, include_details=True, margin=None, sponsor_cap_gbp=None,sponsor_tenor_days=0,sponsor_commitment_rate=0.):
    cfg=terms(settlement_config)
    p=prepared if prepared is not None else prepare(decision_config)
    provenance=price.validate(p) if price is not None else None
    margin=margin if margin is not None else margin_schedule(p,cfg)
    metrics=[];daily=[];ledger=[];routing=[];periods=[]
    for model,_ in RESEARCH_MODELS:
        m,d,l,a=replay(p,cfg,model,margin,include_details,sponsor_policy=sponsor_policy,price=price,sponsor_cap_gbp=sponsor_cap_gbp,sponsor_tenor_days=sponsor_tenor_days,sponsor_commitment_rate=sponsor_commitment_rate)
        metrics.append(m)
        if include_details:
            daily.extend(dict(strategy=model,**x) for x in d)
            ledger.extend(dict(strategy=model,**x) for x in l)
            routing.extend(dict(strategy=model,**x) for x in a)
            periods.extend(dict(strategy=model,**x) for x in yearly(d,l,a))
    core=p["r"]
    return dict(version="0.7",source=core["source"],test_n=core["test_n"],test_start=core["test_start"],test_end=core["test_end"],
        cash_start=p["start"].isoformat(),cash_end=p["end"].isoformat(),decision_parameters=core["parameters"],
        settlement_parameters=cfg,sponsor_policy=sponsor_policy,provenance=core["provenance"],
        depeg_provenance=provenance,haircut_mode=({"historical_close":"historical_daily_close","historical_low":"historical_daily_low_stress","par_control":"matched_par_control"}[price.valuation]) if price is not None else "scenario_bernoulli",
        metrics=metrics,comparisons=comparisons(metrics),daily=daily,ledger=ledger,routing=routing,periods=periods,
        warnings=["S0–S3 legacy policies; S4 two-branch rolling rule uses already-fixed GBP bank credits and current obligations only. It excludes future new claims, margin changes, receipts, support, sponsor returns and discretionary sweeps. This is not a globally optimal policy or guarantee.",
            "Strict-due sponsor return is a contractual obligation paid after claims, hedge, margin and financing; it may use the committed facility, and arrears count as breaches. Cash-only daily mode is the v0.6 voluntary sweep.",
            "Historical close mode applies positive discount to par after route selection; forecast is mean haircut of prior 30 completed UTC daily closes. Daily close is a valuation proxy, not execution or true rail loss. Missing coverage fails by default. Explicit bank_warmup mode forces every policy onto bank before 30 completed source days; missing later dates fail. No synthetic fallback. Explicit par_control uses zero haircut as a hypothetical comparison with the same availability dates.",
            "Chronological reports partition the continuous path with balances carried forward. They are not independent out-of-sample tests; the same holdout was used in previous development.",
            "All financial contracts, support, rail fees, execution and credit terms remain modeled. A missed contract leaves subsequent contractual cashflows in diagnostic replay only."])
