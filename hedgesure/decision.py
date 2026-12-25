"""v0.4 treasury decision experiment: known information, maturity buckets,
fee-aware post-release hedge, and sequential volatility calibration.
No live trades, no dealer quotes, no cross-cohort netting.
"""
from collections import defaultdict
from datetime import date, timedelta
import math
import statistics as st
from .data import load
from .engine import Quotes, weekly_windows, fair_forward, quantile, stats
from .portfolio import build_book, validate_book, shared_fx, execute, CUTOFF

DEFAULT_LOCATIONS="Cologne,Paris,Dublin,Miami,Houston"
STRATEGIES=[
 ("D0","No hedge"),
 ("D4","Strict pooled hybrid (buy only)"),
 ("D5","Strict full signed rebalance"),
 ("D6","Strict batched post-trigger"),
 ("D9F","Cost-aware, frozen volatility"),
 ("D9","Cost-aware, walk-forward volatility"),
 ("D9B","Cost-aware, buy only"),
]
FIELDS=("net_cost","fx_residual","hedge_pnl","variable_fee","ticket_fee","ticket_count","post_trade_count","turnover_gbp")
MAX_RECEIPT_DELAY=14

def decide(u,var,spot,fee_bps,ticket,tau,buy_only=False):
    """Minimize fee + remaining one-horizon variance / (2 * risk tolerance).
    u & q are signed native amounts, var is GBP/native squared per horizon,
    tau is GBP (not a probability or annual risk budget). Assuming zero mean
    post-forward payoff. No inventory beyond known remaining liability.
    """
    if not all(math.isfinite(x) for x in (u,var,spot,fee_bps,ticket,tau)) or var<0 or spot<=0 or fee_bps<0 or ticket<0 or tau<=0:
        raise ValueError("Invalid decision inputs")
    a=spot*fee_bps/10000
    before=u*u*var/(2*tau)
    band=None if var<=0 else a*tau/var+math.sqrt(2*tau*ticket/var)
    q=0.
    if var>0 and abs(u)>1e-8 and not (buy_only and u<0):
        candidate=math.copysign(max(0.,abs(u)-a*tau/var),u)
        if abs(candidate)>1e-8:
            obj=(u-candidate)**2*var/(2*tau)+a*abs(candidate)+ticket
            if obj<before-1e-10:q=candidate
    chosen=(u-q)**2*var/(2*tau)+a*abs(q)+(ticket if abs(q)>1e-8 else 0.)
    reason=("trade" if abs(q)>1e-8 else "buy_only_negative" if buy_only and u<0 else
            "zero_variance" if var<=0 else "no_exposure" if abs(u)<=1e-8 else "inside_no_trade_band")
    return dict(trade_native=q,no_trade_band_native=band,reason=reason,objective_no_trade_gbp=before,
                objective_trade_gbp=chosen,estimated_fee_gbp=a*abs(q)+(ticket if abs(q)>1e-8 else 0.),
                remaining_native=u-q,estimated_sd_before_gbp=abs(u)*math.sqrt(var),estimated_sd_after_gbp=abs(u-q)*math.sqrt(var))

def vol_estimate(windows,cutoff,lookback):
    """Only post-forward points whose settlement fixing is STRICTLY before cutoff.
    Window-level variation in GBP/native units; no annualization or forecast fit on future returns.
    """
    elig=[w for w in windows if w["post_forward"] is not None and w["settlement"]<cutoff]
    elig=sorted(elig,key=lambda w:(w["settlement"],w["start"]))[-lookback:]
    if len(elig)<20:return dict(variance=0.,sample_n=len(elig),last_settlement=elig[-1]["settlement"] if elig else None)
    var=st.variance(w["spot_end"]-w["post_forward"] for w in elig)
    return dict(variance=max(0.,var),sample_n=len(elig),last_settlement=elig[-1]["settlement"])

def process_bucket(group, matched, delayed, receipt_quote, fee_bps,ticket,tau,frozen,rolling):
    w=group[0];cur=w["currency"];L=sum(p["liability"] for p in group);H=sum(p["expected"] for p in group)
    S=w["spot_end"];F=w["forward"];s0=w["spot_start"]
    # Later-date receipt is priced separately and settled on its own fixing.
    rd,rs,rf=receipt_quote if delayed>0 else (w["settlement"],S,F)
    gross=L*S;inc=matched*S+delayed*rs;bench=(L-matched)*F-delayed*rf
    initial=H-matched;u=L-matched-initial
    results={};audits=[]
    for sid,_ in STRATEGIES:
        legs=[]
        def pre(q,policy=None):
            execute(legs,q,w["quote_date"],w["settlement"],s0,F,S,fee_bps,ticket,cur,"initial",policy)
        def receipt_leg():
            if delayed:
                execute(legs,-delayed,w["quote_date"],rd,s0,rf,rs,fee_bps,ticket,cur,"delayed_receipt","separate maturity")
        def post(q):
            if w["post_forward"] is not None:
                execute(legs,q,w["post_quote_date"],w["settlement"],w["post_spot"],w["post_forward"],S,fee_bps,ticket,cur,"post")
        if sid=="D6":
            pre(-matched);receipt_leg();post(L)
        elif sid!="D0":
            pre(initial);receipt_leg()
            if sid=="D4":post(max(0.,u))
            elif sid=="D5":post(u)
            else:
                est=frozen if sid=="D9F" else rolling
                if w["post_forward"] is None:
                    a=dict(trade_native=0.,no_trade_band_native=None,reason="no_post_forward_tenor",objective_no_trade_gbp=None,
                           objective_trade_gbp=None,estimated_fee_gbp=0.,remaining_native=u,estimated_sd_before_gbp=None,estimated_sd_after_gbp=None)
                else:
                    a=decide(u,est["variance"],w["post_spot"],fee_bps,ticket,tau,sid=="D9B")
                    post(a["trade_native"])
                audits.append(dict(strategy=sid,currency=cur,start=w["start"],initial_quote_date=w["quote_date"],information_available=w["available"],
                      decision_date=w["post_quote_date"],settlement=w["settlement"],native_claim=L,native_matched_receipt=matched,
                      initial_native=initial,residual_before_native=u,forecast_variance=est["variance"],vol_sample_n=est["sample_n"],
                      vol_last_settlement=est["last_settlement"],**a))
        pnl=sum(x["hedge_pnl"] for x in legs)
        variable=sum(x["variable_fee"] for x in legs);fixed=sum(x["ticket_fee"] for x in legs)
        cost=gross-inc-pnl+variable+fixed
        final=sum(x["signed_notional"] for x in legs if x["settlement"]==w["settlement"])
        late_final=sum(x["signed_notional"] for x in legs if x["phase"]=="delayed_receipt")
        results[sid]=dict(net_cost=cost,fx_residual=cost-bench,hedge_pnl=pnl,variable_fee=variable,ticket_fee=fixed,
             ticket_count=len(legs),post_trade_count=sum(x["phase"]=="post" for x in legs),turnover_gbp=sum(x["gbp_turnover"] for x in legs),
             claim_maturity_remaining_native=L-matched-final,late_maturity_remaining_native=-delayed-late_final,legs=legs)
    # Not a funded liquidity or margin model. Only native cashflow principal
    # available at claim maturity; delayed receipt is NOT netted before it is due.
    return dict(currency=cur,start=w["start"],quote_date=w["quote_date"],settlement=w["settlement"],receipt_settlement=rd,
                claims_native=L,matched_receipt_native=matched,delayed_receipt_native=delayed,
                claim_maturity_net_native=L-matched,claim_maturity_net_gbp=(L-matched)*S,
                delayed_receipt_gbp=delayed*rs,gross_claim_gbp=gross,total_receipt_gbp=inc,benchmark_gbp=bench,
                bridge_proxy_native=min(max(0.,L-matched),delayed),bridge_proxy_gbp=min(max(0.,L-matched),delayed)*S,
                bridge_days=(date.fromisoformat(rd)-date.fromisoformat(w["settlement"])).days,
                results=results,audits=audits)

def run_decision(source="demo",locations=DEFAULT_LOCATIONS,payout=10000.,book=None,percentile=.90,lookback=52,
                 gbp_rate=.04,eur_rate=.02,usd_rate=.04,settlement_delay_days=7,forward_fee_bps=5.,
                 ticket_fee_gbp=2.,receivable_ratio=.1,receipt_delay_days=0,matched_receipt_share=.5,
                 risk_tolerance_gbp=50.,vol_lookback=104,datasets=None,
                 evaluation_start=None,evaluation_end=None):
    if not (source in ("real","demo") and .5<=percentile<=.99 and isinstance(lookback,int) and 4<=lookback<=520
            and isinstance(vol_lookback,int) and 20<=vol_lookback<=520
            and isinstance(settlement_delay_days,int) and 0<=settlement_delay_days<=7
            and isinstance(receipt_delay_days,int) and 0<=receipt_delay_days<=MAX_RECEIPT_DELAY
            and all(-.05<=x<=.30 for x in (gbp_rate,eur_rate,usd_rate))
            and 0<=forward_fee_bps<=1000 and 0<=ticket_fee_gbp<=10000
            and 0<=receivable_ratio<=1 and 0<=matched_receipt_share<=1 and 0<risk_tolerance_gbp<=1e8):
        raise ValueError("Decision input outside supported range")
    explicit_period=evaluation_start is not None or evaluation_end is not None
    if explicit_period:
        if evaluation_start is None or evaluation_end is None:raise ValueError("Specify both evaluation dates")
        period_start=date.fromisoformat(evaluation_start)
        period_end=date.fromisoformat(evaluation_end)
        evaluation_start,evaluation_end=period_start.isoformat(),period_end.isoformat()
        if period_start.weekday()!=0 or period_end.weekday()!=0 or period_start.isoformat()<CUTOFF or period_end<period_start:
            raise ValueError("Evaluation dates must be Mondays at/after training cutoff, start <= end")
        expected_days=(period_end-period_start).days//7+1
        if expected_days<20:raise ValueError("Explicit period requires at least 20 full weekly cohorts")
    book=validate_book(book if book is not None else build_book(locations,payout))
    locs=sorted({p["location"] for p in book})
    if datasets is None:datasets={l:load(source,l) for l in locs}
    if any(datasets[l]["source"]!=source or datasets[l]["location"]!=l for l in locs):raise ValueError("Mixed data provenance")
    datasets={l:datasets[l] for l in locs}
    demo_end=(date.fromisoformat(max(max(d["rain"]) for d in datasets.values())) if explicit_period and source=="demo" else None)
    fx=shared_fx(datasets,source,demo_end=demo_end);quotes={c:Quotes(a) for c,a in fx.items()}
    rates={"EUR":eur_rate,"USD":usd_rate};variants={}
    for p in book:
        key=p["location"],p["currency"]
        if key not in variants:
            seq=weekly_windows(dict(datasets[key[0]],gbp_per_eur=fx[key[1]]),gbp_rate,rates[key[1]],settlement_delay_days,
                                   last_monday=period_end if explicit_period else None)
            # v0.4 consistently price to the actual settlement fixing date
            # (rather than scheduled date if holiday rolled it forward).
            for w in seq:
                w["tenor_years"]=(date.fromisoformat(w["settlement"])-date.fromisoformat(w["quote_date"])).days/365
                w["forward"]=fair_forward(w["spot_start"],w["tenor_years"],gbp_rate,rates[key[1]])
            variants[key]={w["start"]:w for w in seq}
    common=sorted(set.intersection(*(set(v) for v in variants.values())))
    groups=defaultdict(list)
    for p in book:groups[p["currency"]].append(p)
    # Hold ALL scenarios to common sample with maximum 14-day receipt delay.
    # Training uses only settled windows; late receipt coverage check is applied
    # only to test valuation dates; no future fixing enters forecast features.
    train=[d for d in common if d<CUTOFF and all(v[d]["available"]<CUTOFF and v[d]["settlement"]<CUTOFF for v in variants.values())]
    raw_test=[d for d in common if (evaluation_start<=d<=evaluation_end if explicit_period else d>=CUTOFF)]
    test=[];missing_maturity=[]
    for d in raw_test:
        try:
            for c,ps in groups.items():
                w=variants[ps[0]["location"],c][d]
                # Fixing availability, not price, controls common-date retention.
                quotes[c].next(date.fromisoformat(w["settlement"])+timedelta(days=MAX_RECEIPT_DELAY))
            test.append(d)
        except ValueError:missing_maturity.append(d)
    if explicit_period:
        expected=[(period_start+timedelta(days=7*i)).isoformat() for i in range(expected_days)]
        if test!=expected:
            missing=sorted(set(expected)-set(test))
            raise ValueError(f"Incomplete fixed evaluation period: {len(missing)} missing cohorts; first missing {missing[:3]}. No adaptive trimming.")
    if len(train)<100 or len(test)<(20 if explicit_period else 50):raise ValueError("Insufficient common decision windows")
    cfg={}
    for p in book:
        v=variants[p["location"],p["currency"]]
        t=quantile([v[d]["rainfall"] for d in train],percentile)
        cfg[p["id"]]=dict(p,threshold=t,train_probability=st.mean(v[d]["rainfall"]>=t for d in train))
    hist={c:[variants[ps[0]["location"],c][d] for d in common] for c,ps in groups.items()}
    frozen={c:vol_estimate(seq,CUTOFF,vol_lookback) for c,seq in hist.items()}
    rows=[];audit=[];policies=[]
    for d in test:
        buckets=[]
        for c,ps in sorted(groups.items()):
            g=[]
            for p0 in ps:
                p=cfg[p0["id"]];v=variants[p["location"],c];w=v[d]
                # **strictly prior to trade fixing**, not merely prior to Monday inception.
                past=[k for k in common if v[k]["available"]<w["quote_date"]][-lookback:]
                probability=(sum(v[k]["rainfall"]>=p["threshold"] for k in past)+8*p["train_probability"])/(len(past)+8)
                flag=int(w["rainfall"]>=p["threshold"])
                a=dict(w,id=p["id"],location=p["location"],currency=c,limit=p["limit"],threshold_mm=p["threshold"],
                       train_probability=p["train_probability"],probability=probability,trigger=flag,liability=p["limit"]*flag,
                       expected=p["limit"]*probability,feature_last_available=v[past[-1]]["available"] if past else None)
                g.append(a);policies.append(a)
            keys=("quote_date","settlement","post_quote_date","forward","post_forward","spot_start","spot_end","post_spot")
            if any(any(p[k]!=g[0][k] for k in keys) for p in g):raise ValueError("Inconsistent same-currency maturity bucket")
            w=g[0];R=sum(p["limit"] for p in g)*receivable_ratio
            match=R if receipt_delay_days==0 else R*matched_receipt_share
            late=R-match
            if late:
                rd,rs=quotes[c].next(date.fromisoformat(w["settlement"])+timedelta(days=receipt_delay_days))
                rf=fair_forward(w["spot_start"],(date.fromisoformat(rd)-date.fromisoformat(w["quote_date"])).days/365,gbp_rate,rates[c])
            else:rd,rs,rf=w["settlement"],w["spot_end"],w["forward"]
            rolling=vol_estimate(hist[c],w["post_quote_date"],vol_lookback) if w["post_quote_date"] else dict(variance=0.,sample_n=0,last_settlement=None)
            z=process_bucket(g,match,late,(rd,rs,rf),forward_fee_bps,ticket_fee_gbp,risk_tolerance_gbp,frozen[c],rolling)
            buckets.append(z);audit.extend(z["audits"])
        results={sid:{k:sum(g["results"][sid][k] for g in buckets) for k in FIELDS} for sid,_ in STRATEGIES}
        rows.append(dict(start=d,buckets=buckets,event_count=sum(p["trigger"] for p in policies[-len(book):]),
             gross_claim_gbp=sum(g["gross_claim_gbp"] for g in buckets),total_receipt_gbp=sum(g["total_receipt_gbp"] for g in buckets),
             benchmark_gbp=sum(g["benchmark_gbp"] for g in buckets),
             claim_maturity_positive_cash_need_gbp=sum(max(0.,g["claim_maturity_net_gbp"]) for g in buckets),
             bridge_proxy_gbp=sum(g["bridge_proxy_gbp"] for g in buckets),strategies=results))
    metrics=[]
    eligible_count=sum(g["audits"][0]["reason"]!="no_post_forward_tenor" for r in rows for g in r["buckets"])
    flags=[r["event_count"]>0 for r in rows]
    for sid,label in STRATEGIES:
        seq=[r["strategies"][sid] for r in rows]
        m=stats([x["net_cost"] for x in seq],[x["fx_residual"] for x in seq],[x["turnover_gbp"] for x in seq],flags)
        m.pop("no_event_loss_rate");m["mean_turnover_gbp"]=m.pop("mean_notional")
        m.update(id=sid,name=label,net_cashflow_es95=m.pop("es95"),net_cashflow_var95=m.pop("var95"),
             **{k:sum(x[k] for x in seq) for k in ("variable_fee","ticket_fee","ticket_count","post_trade_count","turnover_gbp")})
        m["eligible_post_buckets"]=eligible_count
        m["post_trade_rate"]=m["post_trade_count"]/eligible_count if eligible_count else None
        metrics.append(m)
    base=metrics[0]
    for m in metrics:
        m["incremental_cost"]=m["total"]-base["total"]
        m["fx_sd_reduction"]=1-m["fx_sd"]/base["fx_sd"] if base["fx_sd"] else None
        m["fx_es_reduction"]=1-m["fx_es95"]/base["fx_es95"] if base["fx_es95"]>0 else None
    dictionary={m["id"]:m for m in metrics}
    comparisons=[]
    for a,b in (("D4","D9"),("D5","D9"),("D9F","D9"),("D4","D9B"),("D9B","D9")):
        x,y=dictionary[a],dictionary[b]
        fixed=x["ticket_fee"]-y["ticket_fee"];var=x["variable_fee"]-y["variable_fee"];saving=x["total"]-y["total"]
        comparisons.append(dict(benchmark=a,candidate=b,cost_saving_gbp=saving,ticket_saving=x["ticket_count"]-y["ticket_count"],
              fixed_fee_saving_gbp=fixed,variable_fee_saving_gbp=var,historical_pnl_difference_gbp=saving-fixed-var,
              post_trade_saving=x["post_trade_count"]-y["post_trade_count"],fx_sd_change=y["fx_sd"]-x["fx_sd"],fx_es_change=y["fx_es95"]-x["fx_es95"]))
    yearly=[]
    for year in sorted({r["start"][:4] for r in rows}):
        ys=[r for r in rows if r["start"].startswith(year)]
        for sid,_ in STRATEGIES:
            yearly.append(dict(year=year,id=sid,weeks=len(ys),fx_sd=st.pstdev(r["strategies"][sid]["fx_residual"] for r in ys),
                    incremental_cost=sum(r["strategies"][sid]["net_cost"]-r["strategies"]["D0"]["net_cost"] for r in ys),
                    post_trade_count=sum(r["strategies"][sid]["post_trade_count"] for r in ys)))
    maturity=[]
    for c in sorted(groups):
        bs=[g for r in rows for g in r["buckets"] if g["currency"]==c]
        maturity.append(dict(currency=c,claims_native=sum(g["claims_native"] for g in bs),matched_receipts_native=sum(g["matched_receipt_native"] for g in bs),
            delayed_receipts_native=sum(g["delayed_receipt_native"] for g in bs),net_at_claim_maturity_native=sum(g["claim_maturity_net_native"] for g in bs),
            sum_bridge_proxy_gbp=sum(g["bridge_proxy_gbp"] for g in bs),peak_single_cohort_bridge_proxy_gbp=max(g["bridge_proxy_gbp"] for g in bs),
            max_delay_days=max(g["bridge_days"] for g in bs)))
    validation=[]
    for pid,p in cfg.items():
        pr=[a for a in policies if a["id"]==pid];flags_p=[a["trigger"] for a in pr]
        validation.append(dict(id=pid,location=p["location"],currency=p["currency"],threshold_mm=p["threshold"],train_probability=p["train_probability"],
            test_probability=st.mean(flags_p),brier_rolling=st.mean((a["probability"]-a["trigger"])**2 for a in pr),
            brier_fixed=st.mean((p["train_probability"]-f)**2 for f in flags_p)))
    return dict(version="0.4",source=source,book=book,parameters=dict(percentile=percentile,lookback=lookback,gbp_rate=gbp_rate,eur_rate=eur_rate,usd_rate=usd_rate,
          settlement_delay_days=settlement_delay_days,forward_fee_bps=forward_fee_bps,ticket_fee_gbp=ticket_fee_gbp,receivable_ratio=receivable_ratio,
          receipt_delay_days=receipt_delay_days,matched_receipt_share=matched_receipt_share,risk_tolerance_gbp=risk_tolerance_gbp,vol_lookback=vol_lookback),
          train_n=len(train),test_n=len(test),common_excluded_dates=missing_maturity,test_start=test[0],test_end=test[-1],
          training_cutoff=CUTOFF,explicit_evaluation_period=explicit_period,
          frozen_volatility=frozen,eligible_post_buckets=eligible_count,metrics=metrics,comparisons=comparisons,yearly_metrics=yearly,
          maturity_summary=maturity,validation=validation,rows=rows,audits=audit,policy_rows=policies,provenance={l:datasets[l]["provenance"] for l in locs},
          warnings=[
          "v0.4 decision baselines are distinct from legacy P models: feature publication strictly predates initial fixing; initial forward tenor uses actual settlement fixing. All D models use same common sample with 14-day late-receipt fixing coverage.",
          "D9 minimizes estimated post-release residual variance divided by 2*tau plus incremental execution fees; assumes zero mean post-forward payoff. This is not total FX risk, joint currency optimization, risk-neutral pricing or an optimal trading recommendation.",
          "D9F frozen volatility vs D9 rolling volatility uses only matured observations strictly before decision fixing; no forecast of weather after release; thresholds remain fixed on training data.",
          "Known receipts are hypothetical fully certain future native cashflows. Only same-currency, same-maturity WITHIN same cohort receipts offset claims. Later receipts get separate signed forward and actual date fixing; no cross-cohort netting even if calendar dates align.",
          "Funding bridge proxy is principal of delayed receipts potentially needed at claim maturity, not actual loan, funding expense, margin or daily liquidity; overlapping cohorts and liquid cash balances not modeled.",
          "Rates, variable fee and ticket fee are scenarios; ECB historical fixes are not executable quotes. No real orders, insurer profits, dealer capital, provisioning, counterparty risk or collateral.",
          "Fee/risk-tolerance grid is predefined sensitivity, not holdout-tuned optimal policy. The holdout used previously to guide development, not a pristine external validation set. Training labels fixed; walk-forward refits post-return variance only.",
          "Demo uses artificial shared FX and location-specific rainfall; not financial or commercial evidence."])
