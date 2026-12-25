"""Portfolio treasury experiment. Standard library only; no real orders.
All policies are one-week hypothetical cover; common holdout dates; GBP base.
Netting is strictly same currency, trade date and settlement fixing.
"""
from collections import defaultdict
from datetime import date
import math
import statistics as st
from .data import LOCATIONS, DEFAULT_CURRENCY, load, synthetic
from .engine import weekly_windows, quantile, bounded_mv, stats

STRATEGIES=[
 ("P0","No hedge"),
 ("P1","Separate rolling forwards"),
 ("P2","Pooled rolling forwards"),
 ("P3","Separate hybrid (buy only)"),
 ("P4","Pooled hybrid (buy only)"),
 ("P5","Pooled signed rebalance"),
 ("P6","Batched post-trigger"),
 ("P7","Contingent + receipt hedge"),
 ("P8","Pooled FX min variance"),
]
CUTOFF="2020-01-01"
DEFAULT_LOCATIONS="Cologne,Bonn,Aachen"
FXKEY={"EUR":"gbp_per_eur","USD":"gbp_per_usd"}

def build_book(locations=DEFAULT_LOCATIONS,payout=10000):
    names=locations.split(",") if isinstance(locations,str) else locations
    names=[x.strip() for x in names]
    if not names or len(names)!=len(set(names)) or any(x not in LOCATIONS for x in names):
        raise ValueError("Choose distinct supported locations: "+", ".join(LOCATIONS))
    return [dict(id=n,location=n,currency=DEFAULT_CURRENCY[n],limit=float(payout)) for n in names]

def validate_book(book):
    if not isinstance(book,list) or not 1<=len(book)<=50:
        raise ValueError("Book must contain 1–50 policies")
    ids=set(); out=[]
    for p in book:
        pid=p["id"];loc=p["location"];cur=p["currency"];limit=float(p["limit"])
        if not isinstance(pid,str) or not pid or len(pid)>80 or pid in ids or loc not in LOCATIONS or cur not in FXKEY or not math.isfinite(limit) or not 0<limit<=1e8:
            raise ValueError("Invalid/duplicate policy id, location, currency or limit")
        ids.add(pid);out.append(dict(id=pid,location=loc,currency=cur,limit=limit))
    return out

def shared_fx(datasets,source, demo_end=None):
    # In v0.2 each demo location invented a different FX path. Use ONE common
    # seeded currency path for the portfolio; old single-location demo unchanged.
    if source=="demo":
        a=synthetic("Cologne", end=demo_end) if demo_end is not None else synthetic("Cologne")
        return {c:a[k] for c,k in FXKEY.items()}
    # Fail closed: duplicated source fixings must agree on overlap; never
    # silently invent missing rates. Intersection ensures all are covered.
    out={}
    for c,k in FXKEY.items():
        arrays=[d[k] for d in datasets.values()]
        keys=set(arrays[0]).intersection(*(set(a) for a in arrays[1:]))
        if len(keys)<100: raise ValueError(f"Insufficient common {c} FX fixings")
        vals={}
        for day in sorted(keys):
            v=arrays[0][day]
            if not math.isfinite(v) or v<=0 or any(not math.isclose(v,a[day],rel_tol=1e-10,abs_tol=1e-12) for a in arrays):
                raise ValueError(f"Inconsistent {c} fixing on {day}; re-download real files")
            vals[day]=v
        out[c]=vals
    return out

def fit_signed(res,delta,spots,fee_bps,lo,hi):
    """Piecewise training-only variance optimization with linear absolute fees.
    Ticket fee is not optimized; no cross-currency hedge coefficients.
    """
    fee=[s*fee_bps/10000 for s in spots]
    cand=[0.]
    if hi>0:
        x=[a-b for a,b in zip(delta,fee)]
        cand.append(bounded_mv(res,x,hi)[0])
    if lo<0:
        x=[-a-b for a,b in zip(delta,fee)]
        cand.append(-bounded_mv(res,x,-lo)[0])
    def var(h):
        return st.pvariance(y-h*d+abs(h)*f for y,d,f in zip(res,delta,fee))
    return min(cand,key=var)

def execute(legs,qty,quote,settlement,spot,strike,settle_spot,fee_bps,ticket,currency,phase,policy=None):
    if abs(qty)<1e-8:return
    if quote is None or quote>=settlement:raise ValueError("Forward must be quoted before settlement")
    if spot is None or strike is None:raise ValueError("Missing trade fixing")
    legs.append(dict(currency=currency,quote_date=quote,settlement=settlement,phase=phase,policy=policy,
                     signed_notional=qty,strike=strike,spot=spot,gbp_turnover=abs(qty)*spot,
                     variable_fee=abs(qty)*spot*fee_bps/10000,ticket_fee=ticket,
                     hedge_pnl=qty*(settle_spot-strike)))

def group_strategies(group,receipt,fee_bps,ticket,markup_bps,reservation_bps,gbp_rate,opt):
    """All group policies share currency, trade/settlement dates and fixings."""
    w=group[0];cur=w["currency"];F=w["forward"];S=w["spot_end"];s0=w["spot_start"]
    L=sum(p["liability"] for p in group);H=sum(p["expected"] for p in group)
    cap=sum(p["limit"] for p in group)
    gross=L*S; incoming=receipt*S; net=gross-incoming; bench=(L-receipt)*F
    results={}
    for sid,_ in STRATEGIES:
        legs=[]; premium=0.
        def pre(q,policy=None):
            execute(legs,q,w["quote_date"],w["settlement"],s0,F,S,fee_bps,ticket,cur,"initial",policy)
        def post(q,policy=None):
            if w["post_forward"] is not None:
                execute(legs,q,w["post_quote_date"],w["settlement"],w["post_spot"],w["post_forward"],S,fee_bps,ticket,cur,"post",policy)
        if sid in ("P1","P3"):
            for p in group:
                pre(p["expected"],p["id"])
                if sid=="P3":post(max(0.,p["liability"]-p["expected"]),p["id"])
            pre(-receipt,"booked receipt")
        elif sid in ("P2","P4","P5"):
            pre(H-receipt)
            if sid=="P4":post(max(0.,L-H))
            elif sid=="P5":post(L-H)  # unwind excess, including no-claim weeks
        elif sid=="P6":
            pre(-receipt);post(L)
        elif sid=="P7":
            pre(-receipt)
            # Pre-contracted conditional leg; ticket counted only if activated.
            execute(legs,L,w["quote_date"],w["settlement"],s0,F*(1+markup_bps/10000),S,fee_bps,ticket,cur,"conditional")
            premium=cap*s0*reservation_bps/10000*math.exp(gbp_rate*w["tenor_years"])
        elif sid=="P8":pre(opt)
        pnl=sum(x["hedge_pnl"] for x in legs)
        variable=sum(x["variable_fee"] for x in legs); fixed=sum(x["ticket_fee"] for x in legs)
        cost=net-pnl+variable+fixed+premium
        final=sum(x["signed_notional"] for x in legs)
        results[sid]=dict(net_cost=cost,fx_residual=cost-bench,hedge_pnl=pnl,
                          variable_fee=variable,ticket_fee=fixed,premium=premium,
                          ticket_count=len(legs),post_trade_count=sum(x["phase"]=="post" for x in legs),
                          turnover_gbp=sum(x["gbp_turnover"] for x in legs),
                          initial_signed_notional=sum(x["signed_notional"] for x in legs if x["phase"]=="initial"),
                          final_signed_notional=final,remaining_net_native=L-receipt-final,
                          legs=legs)
    return dict(currency=cur,quote_date=w["quote_date"],settlement=w["settlement"],
                post_quote_date=w["post_quote_date"],post_eligible=w["post_forward"] is not None,
                gross_claim_native=L,booked_receipt_native=receipt,net_liability_native=L-receipt,
                initial_expected_claim_native=H,limit_native=cap,gross_claim_gbp=gross,
                booked_receipt_gbp=incoming,benchmark_gbp=bench,net_unhedged_gbp=net,
                native_cashflow_offset=min(L,receipt),results=results)

def run_portfolio(source="demo",locations=DEFAULT_LOCATIONS,payout=10000.,book=None,
                  percentile=.90,lookback=52,gbp_rate=.04,eur_rate=.02,usd_rate=.04,
                  settlement_delay_days=7,forward_fee_bps=5.,ticket_fee_gbp=2.,
                  receivable_ratio=0.,contingent_points_bps=25.,contingent_reservation_bps=5.,
                  datasets=None):
    """Run synchronized train/holdout portfolio. Receipts are hypothetical future,
    fully certain booked receivables per currency and maturity, not observed.
    """
    if not (source in ("real","demo") and .5<=percentile<=.99 and isinstance(lookback,int) and 4<=lookback<=520
            and isinstance(settlement_delay_days,int) and 0<=settlement_delay_days<=7
            and all(-.05<=x<=.30 for x in (gbp_rate,eur_rate,usd_rate))
            and 0<=forward_fee_bps<=1000 and 0<=ticket_fee_gbp<=10000
            and 0<=receivable_ratio<=1 and 0<=contingent_points_bps<=2000 and 0<=contingent_reservation_bps<=1000):
        raise ValueError("Portfolio input outside supported range")
    book=validate_book(book if book is not None else build_book(locations,payout))
    locs=sorted({p["location"] for p in book})
    if datasets is None:datasets={loc:load(source,loc) for loc in locs}
    if any(datasets[loc]["source"]!=source or datasets[loc]["location"]!=loc for loc in locs):
        raise ValueError("Mixed or inconsistent data provenance")
    datasets={l:datasets[l] for l in locs}
    fx=shared_fx(datasets,source)
    rates={"EUR":eur_rate,"USD":usd_rate}
    variants={}
    for p in book:
        key=(p["location"],p["currency"])
        if key not in variants:
            ds=datasets[p["location"]]
            seq=weekly_windows(dict(ds,gbp_per_eur=fx[p["currency"]]),gbp_rate,rates[p["currency"]],settlement_delay_days)
            variants[key]={w["start"]:w for w in seq}
    all_dates=sorted(set.intersection(*(set(v) for v in variants.values())))
    train=[d for d in all_dates if d<CUTOFF and all(v[d]["available"]<CUTOFF and v[d]["settlement"]<CUTOFF for v in variants.values())]
    test=[d for d in all_dates if d>=CUTOFF]
    if len(train)<100 or len(test)<50:raise ValueError("Insufficient synchronized training/holdout weeks")
    configs={}
    for p in book:
        v=variants[p["location"],p["currency"]]
        t=quantile([v[d]["rainfall"] for d in train],percentile)
        prob=st.mean(v[d]["rainfall"]>=t for d in train)
        configs[p["id"]]=dict(p,threshold=t,train_probability=prob)
    grouped=defaultdict(list)
    for p in configs.values():grouped[p["currency"]].append(p)
    receipts={c:sum(p["limit"] for p in ps)*receivable_ratio for c,ps in grouped.items()}
    optimal={}
    for c,ps in grouped.items():
        # Shared currency fixings + maturity: group is exactly synchronized.
        w=[variants[(ps[0]["location"],c)][d] for d in train]
        ds=[a["spot_end"]-a["forward"] for a in w]
        cap=sum(p["limit"] for p in ps);R=receipts[c]
        exposure=[(sum(p["limit"]*(variants[p["location"],c][d]["rainfall"]>=p["threshold"]) for p in ps)-R)*dd for d,dd in zip(train,ds)]
        optimal[c]=fit_signed(exposure,ds,[a["spot_start"] for a in w],forward_fee_bps,-R,cap-R)
    rows=[];policy_rows=[]
    for d in test:
        groups=[]
        for c,ps in sorted(grouped.items()):
            g=[]
            for p in ps:
                v=variants[p["location"],c]; w=v[d]
                # Released weather only, and common usable date history.
                past=[k for k in all_dates if v[k]["available"]<d][-lookback:]
                p_hat=(sum(v[k]["rainfall"]>=p["threshold"] for k in past)+8*p["train_probability"])/(len(past)+8)
                flag=int(w["rainfall"]>=p["threshold"])
                r=dict(w,id=p["id"],location=p["location"],currency=c,limit=p["limit"],
                       probability=p_hat,trigger=flag,liability=p["limit"]*flag,expected=p["limit"]*p_hat)
                g.append(r);policy_rows.append(r)
            same=("quote_date","settlement","post_quote_date","forward","post_forward","spot_start","spot_end","post_spot")
            if any(any(p[k]!=g[0][k] for k in same) for p in g):
                raise ValueError("Cannot pool inconsistent quote/settlement windows")
            groups.append(group_strategies(g,receipts[c],forward_fee_bps,ticket_fee_gbp,contingent_points_bps,contingent_reservation_bps,gbp_rate,optimal[c]))
        fields=("net_cost","fx_residual","hedge_pnl","variable_fee","ticket_fee","premium","ticket_count","post_trade_count","turnover_gbp")
        results={sid:{k:sum(g["results"][sid][k] for g in groups) for k in fields} for sid,_ in STRATEGIES}
        rows.append(dict(start=d,groups=groups,event_count=sum(p["trigger"] for p in policy_rows[-len(book):]),
                         gross_claim_gbp=sum(g["gross_claim_gbp"] for g in groups),
                         booked_receipt_gbp=sum(g["booked_receipt_gbp"] for g in groups),
                         benchmark_gbp=sum(g["benchmark_gbp"] for g in groups),
                         strategies=results))
    flags=[r["event_count"]>0 for r in rows]
    metrics=[]
    for sid,label in STRATEGIES:
        a=[r["strategies"][sid] for r in rows]
        m=stats([x["net_cost"] for x in a],[x["fx_residual"] for x in a],[x["turnover_gbp"] for x in a],flags)
        m["mean_turnover_gbp"]=m.pop("mean_notional")
        m.pop("no_event_loss_rate")  # booked receipts can make net expense negative
        m.update(id=sid,name=label,net_cashflow_es95=m.pop("es95"),net_cashflow_var95=m.pop("var95"),
                 **{k:sum(x[k] for x in a) for k in ("variable_fee","ticket_fee","premium","ticket_count","post_trade_count","turnover_gbp")})
        metrics.append(m)
    base=metrics[0]
    for m in metrics:
        m["incremental_cost"]=m["total"]-base["total"]
        m["fx_sd_reduction"]=1-m["fx_sd"]/base["fx_sd"] if base["fx_sd"] else None
        m["fx_es_reduction"]=1-m["fx_es95"]/base["fx_es95"] if base["fx_es95"]>0 else None
        m["efficient_cost_sd"]=not any(n["total"]<=m["total"] and n["fx_sd"]<=m["fx_sd"] and
             (n["total"]<m["total"]-1e-7 or n["fx_sd"]<m["fx_sd"]-1e-9) for n in metrics)
    validation=[];trigger_map={}
    for p in configs.values():
        pr=[a for a in policy_rows if a["id"]==p["id"]]
        trig=[a["trigger"] for a in pr]; trigger_map[p["id"]]=trig
        residual0=[a["liability"]*(a["spot_end"]-a["forward"]) for a in pr]
        residualroll=[x-a["expected"]*(a["spot_end"]-a["forward"])+a["expected"]*a["spot_start"]*forward_fee_bps/10000+(ticket_fee_gbp if a["expected"]>1e-8 else 0) for x,a in zip(residual0,pr)]
        postres=[x-(a["liability"]*(a["spot_end"]-a["post_forward"])-a["liability"]*a["post_spot"]*forward_fee_bps/10000-ticket_fee_gbp if a["liability"] and a["post_forward"] is not None else 0) for x,a in zip(residual0,pr)]
        validation.append(dict(id=p["id"],location=p["location"],currency=p["currency"],limit=p["limit"],
                          threshold_mm=p["threshold"],train_probability=p["train_probability"],test_probability=st.mean(trig),event_count=sum(trig),
                          brier_fixed=st.mean((p["train_probability"]-f)**2 for f in trig),
                          brier_rolling=st.mean((a["probability"]-a["trigger"])**2 for a in pr),
                          fx_sd_nohedge=st.pstdev(residual0),fx_sd_separate_rolling=st.pstdev(residualroll),fx_sd_post_trigger=st.pstdev(postres)))
    corr=[]
    for a,xa in trigger_map.items():
        for b,xb in trigger_map.items():
            corr.append(dict(policy_a=a,policy_b=b,correlation=st.correlation(xa,xb) if st.pstdev(xa) and st.pstdev(xb) else None))
    # Yearly robustness, not independent resampling or model selection.
    yearly=[]
    for year in sorted({r["start"][:4] for r in rows}):
        ys=[r for r in rows if r["start"].startswith(year)]
        base_sd=st.pstdev(r["strategies"]["P0"]["fx_residual"] for r in ys)
        for sid,_ in STRATEGIES:
            sd=st.pstdev(r["strategies"][sid]["fx_residual"] for r in ys)
            yearly.append(dict(year=year,id=sid,weeks=len(ys),fx_sd=sd,fx_sd_reduction=1-sd/base_sd if base_sd else None,
                               incremental_cost=sum(r["strategies"][sid]["net_cost"]-r["strategies"]["P0"]["net_cost"] for r in ys)))
    dictionary={m["id"]:m for m in metrics}
    compare=[]
    for a,b,note in [("P1","P2","Same rolling forecast: single-ticket pooling and net booked receipts"),("P3","P4","Share same-currency unused hedge balances; buy-only adjustment"),("P4","P5","Allow signed post-release trades, including unwind"),("P3","P5","Separate hybrid versus centralized signed rebalance")]:
        x,y=dictionary[a],dictionary[b]
        compare.append(dict(separate=a,pooled=b,description=note,cost_saving_gbp=x["total"]-y["total"],
                            ticket_saving=x["ticket_count"]-y["ticket_count"],turnover_saving_gbp=x["turnover_gbp"]-y["turnover_gbp"],
                            fx_sd_change=y["fx_sd"]-x["fx_sd"],fx_es_change=y["fx_es95"]-x["fx_es95"]))
    currency_summary=[]
    for c in sorted(grouped):
        gs=[g for r in rows for g in r["groups"] if g["currency"]==c]
        currency_summary.append(dict(currency=c,policy_count=len(grouped[c]),gross_claim_native=sum(g["gross_claim_native"] for g in gs),
             booked_receipt_native=sum(g["booked_receipt_native"] for g in gs),net_liability_native=sum(g["net_liability_native"] for g in gs),
             offset_native=sum(g["native_cashflow_offset"] for g in gs),training_optimal_signed_notional=optimal[c]))
    return dict(version="0.3",source=source,book=book,parameters=dict(percentile=percentile,lookback=lookback,gbp_rate=gbp_rate,eur_rate=eur_rate,usd_rate=usd_rate,
         settlement_delay_days=settlement_delay_days,forward_fee_bps=forward_fee_bps,ticket_fee_gbp=ticket_fee_gbp,receivable_ratio=receivable_ratio,
         contingent_points_bps=contingent_points_bps,contingent_reservation_bps=contingent_reservation_bps),
         train_n=len(train),test_n=len(test),event_count=sum(r["event_count"] for r in rows),validation=validation,trigger_correlation=corr,
         currency_summary=currency_summary,comparisons=compare,metrics=metrics,yearly_metrics=yearly,rows=rows,policy_rows=policy_rows,
         provenance={l:datasets[l]["provenance"] for l in locs},
         warnings=["Hypothetical contracts, fixed assumed rates, linear and per-ticket fees; historical FX fixings are not executable dealer quotes.",
         "All results use synchronized common dates; location/currency assignments and policy limits are hypothetical. Repeated policies in the same location share the weather event.",
         "Receivables represent certain future same-currency same-maturity inflows, not observed premiums; default zero. No default, liquidity, regulatory or collateral modelling.",
         "Netting is confined to identical currency and maturity. EUR and USD native notionals are never added; GBP turnover is gross trading activity, not outstanding exposure.",
         "P1→P2 isolates fixed ticket savings when receipts=0 and quotes align. P3→P4/P5 changes hedge positions and can help or hurt due to FX; not guaranteed transaction savings.",
         "P5 can sell the excess hedge after ALL policies in that currency/date bucket are assumed released. No adjustment at or after settlement.",
         "P7 conditional protection assumes contract availability; conditional execution tickets charged upon trigger, reservation premium on every limit, no dealer capital or risk-neutral calibration.",
         "P8 minimizes historical currency-bucket FX residual variance using training only; not joint cross-currency portfolio optimization. Fixed ticket excluded from fit.",
         "Separate-policy validation excludes receipts; includes illustrative fixed trade fee. Portfolio weekly cohorts have overlapping forward maturities; no p-values or independent weekly risk scaling.",
         "FX residual is relative to matched NET cashflow at initial forward, not total insurer profit. Underwriting revenue and capital requirements are not modelled.",
         "The DEMO portfolio uses one shared synthetic FX history for all locations, with artificial location-specific rain. It is not market or climate evidence."])
