"""v0.5: GBP cash-account replay with timed postings, collateral and capital.
All funding, rail and margin terms are explicit scenarios, not observed quotes.
"""
from collections import defaultdict
from datetime import date, timedelta
from math import isfinite
import statistics as st
from .decision import run_decision, DEFAULT_LOCATIONS
from .data import load, days
from .portfolio import build_book, validate_book, shared_fx
from .engine import Quotes, fair_forward, quantile

TREASURY_STRATEGIES = [
    ("T0", "D0 · No FX hedge", "D0", False, False, False),
    ("T1", "D5 · Full signed rebalance", "D5", False, False, False),
    ("T2", "D9 · Cost-aware hedge", "D9", False, False, False),
    ("T3", "D9 · Dynamic cash buffer", "D9", True, False, False),
    ("T4", "D9 · Buffer + daily settlement pooling", "D9", True, True, False),
    ("T5", "D9 · Pooling + USD stablecoin rail", "D9", True, True, True),
]
DEFAULT_TREASURY = dict(opening_buffer_gbp=5000., weekly_budget_gbp=2500.,
    buffer_cap_gbp=25000., buffer_lookback_days=90, buffer_quantile=.95,
    capital_rate=.06, borrowing_rate=.08, credit_limit_gbp=30000.,
    intraday_fee_bps=.1, initial_margin_rate=.02, variation_margin=True,
    bank_receipt_lag=1, stablecoin_fee_bps=10., stablecoin_haircut_bps=0.)

def business_posting(day, lag):
    """Calendar scenario: Monday-Friday only, no bank holidays."""
    while lag:
        day += timedelta(days=1)
        if day.weekday()<5: lag-=1
    return day

def scenario_terms(terms):
    config=dict(DEFAULT_TREASURY, **(terms or {}))
    if set(config)!=set(DEFAULT_TREASURY): raise ValueError("Unknown treasury term")
    for k,v in config.items():
        if k=="variation_margin":
            if type(v) is not bool: raise ValueError("variation_margin must be boolean")
        elif type(v) not in (int,float) or not isfinite(v) or v<0:
            raise ValueError("Non-negative finite treasury term required: "+k)
    for k in ("bank_receipt_lag","buffer_lookback_days"):
        if type(config[k]) is not int: raise ValueError(k+" must be integer")
    if not 0<=config["bank_receipt_lag"]<=5: raise ValueError("Bank lag must be 0–5 business days")
    if not 28<=config["buffer_lookback_days"]<=365: raise ValueError("Buffer lookback must be 28–365 calendar days")
    if not .5<=config["buffer_quantile"]<=.99: raise ValueError("Buffer quantile must be .5–.99")
    if config["buffer_cap_gbp"]<config["opening_buffer_gbp"]: raise ValueError("Buffer cap must cover initial allocation")
    if any(config[k]>1 for k in ("capital_rate","borrowing_rate","initial_margin_rate")): raise ValueError("Rates must be in [0,1]")
    if config["stablecoin_haircut_bps"]+config["stablecoin_fee_bps"]>10000: raise ValueError("USD rail costs exceed receipt")
    if config["intraday_fee_bps"]>100: raise ValueError("Intraday fee exceeds scenario range")
    return config

def make_events(decision, sid, config, stable=False):
    """Positive values are available GBP; negative values are payments.
    Conversion is on contractual fixing date, cash availability can be later.
    Never advance receipts before their contractual maturity.
    """
    events=defaultdict(list); trades=[]; budgets=defaultdict(int)
    def add(day, category, amount, cohort, currency, contractual_date=None, rail=None):
        if abs(amount)>1e-10:
            events[date.fromisoformat(day) if isinstance(day,str) else day].append(
                dict(category=category,amount_gbp=amount,cohort=cohort,currency=currency,contractual_date=contractual_date,rail=rail))
    for w in decision["rows"]:
        cohort=w["start"]
        # Same externally committed operational budget for all T strategies.
        # Deposited at earliest origination quote, before any initial trades.
        budgets[min(date.fromisoformat(b["quote_date"]) for b in w["buckets"])]+=1
        for b in w["buckets"]:
            c=b["currency"]; s=b["settlement"]; late=b["receipt_settlement"]
            add(s,"claim",-b["gross_claim_gbp"],cohort,c)
            for due,amt in [(s,b["total_receipt_gbp"]-b["delayed_receipt_gbp"]),(late,b["delayed_receipt_gbp"])]:
                if amt<=0: continue
                rail=stable and c=="USD"
                avail=business_posting(date.fromisoformat(due),0 if rail else config["bank_receipt_lag"])
                add(avail,"receipt",amt,cohort,c,due,"USD_stablecoin_scenario" if rail else "bank_scenario")
                if rail:
                    add(avail,"stablecoin_fee",-amt*config["stablecoin_fee_bps"]/10000,cohort,c,due,"USD_stablecoin_scenario")
                    add(avail,"stablecoin_haircut",-amt*config["stablecoin_haircut_bps"]/10000,cohort,c,due,"USD_stablecoin_scenario")
            for leg in b["results"][sid]["legs"]:
                add(leg["quote_date"],"execution_fee",-leg["variable_fee"]-leg["ticket_fee"],cohort,c)
                add(leg["settlement"],"forward_pnl",leg["hedge_pnl"],cohort,c)
                trades.append(dict(leg,cohort=cohort))
    return events,trades,budgets

def collateral_changes(trades, fx, parameters, config, start, end):
    """Per-trade non-netted IM + one-way VM collateral. Prior-day fixing
    only; posted balance returned at settlement, then full hedge P&L paid.
    Not daily-settled futures, not a CSA model, no incoming VM or haircuts.
    """
    quotes={c:Quotes(series) for c,series in fx.items()}
    opened=defaultdict(list)
    for i,t in enumerate(trades): opened[date.fromisoformat(t["quote_date"])].append((i,t))
    active={}; outstanding=0.; moves=defaultdict(list); balances={}
    for d in days(start,end):
        for i,t in opened.get(d,[]): active[i]=(t,0.)
        for i,(t,old) in list(active.items()):
            settle=date.fromisoformat(t["settlement"]); quote=date.fromisoformat(t["quote_date"])
            if d>=settle: target=0.
            else:
                im=config["initial_margin_rate"]*t["gbp_turnover"]
                vm=0.
                if config["variation_margin"] and d>quote:
                    mark_date,spot=quotes[t["currency"]].prior(d,strict=True)
                    rate=parameters["eur_rate"] if t["currency"]=="EUR" else parameters["usd_rate"]
                    # Prior fixing; remaining tenor measured from that fixing.
                    fwd=fair_forward(spot,(settle-date.fromisoformat(mark_date)).days/365,parameters["gbp_rate"],rate)
                    vm=max(0.,-t["signed_notional"]*(fwd-t["strike"]))
                target=im+vm
            change=target-old
            if abs(change)>1e-10:
                moves[d].append(dict(category="collateral",amount_gbp=-change,cohort=t["cohort"],currency=t["currency"]))
                outstanding+=change
            if d>=settle: del active[i]
            else: active[i]=(t,target)
        balances[d]=max(0.,outstanding)
    if active or abs(outstanding)>1e-5: raise RuntimeError("Collateral closure failed")
    return moves,balances

def replay(events, trades, budgets, fx, parameters, config, start, end, dynamic=False, netted=False):
    cm,collateral=collateral_changes(trades,fx,parameters,config,start,end)
    daily=[]; ledger=[]; balance=0.; reserve=0.; gross_history=[]; totals=defaultdict(float)
    for d in days(start,end):
        first=not daily
        opening=balance
        # Strictly previous dates only; reserve is external callable equity,
        # allocated/returned at cohort budget dates, not an insurance receipt.
        new_reserve=reserve
        if first:new_reserve=config["opening_buffer_gbp"]
        elif dynamic and budgets.get(d):
            past=gross_history[-config["buffer_lookback_days"]:]
            if len(past)>=28:
                new_reserve=max(config["opening_buffer_gbp"],min(config["buffer_cap_gbp"],quantile(past,config["buffer_quantile"])))
        reserve_flow=new_reserve-reserve;reserve=new_reserve
        budget=budgets.get(d,0)*config["weekly_budget_gbp"]
        opening_funded=opening+budget+reserve_flow
        ops=list(events.get(d,[]))+cm.get(d,[])
        gross_debit=-sum(min(0.,e["amount_gbp"]) for e in ops)
        gross_credit=sum(max(0.,e["amount_gbp"]) for e in ops)
        pre_financing=opening_funded+gross_credit-gross_debit
        # Same-day netting assumes synchronous pooled GBP posting, not native
        # exposure netting, trade compression, or acceleration of legal maturity.
        intraday_need=max(0.,-opening_funded,-pre_financing if netted else gross_debit-opening_funded)
        overnight_need=max(0.,-pre_financing)
        excess_intraday=max(0.,intraday_need-max(0.,-opening_funded,overnight_need))
        intraday_cost=excess_intraday*config["intraday_fee_bps"]/10000
        interest=overnight_need*config["borrowing_rate"]/365
        capital_cost=reserve*config["capital_rate"]/365
        # Capital cost is a noncash opportunity cost, not paid twice from cash.
        balance=pre_financing-interest-intraday_cost
        end_debt=max(0.,-balance);peak=max(intraday_need,end_debt)
        for event in ops: ledger.append(dict(date=d.isoformat(),**event))
        for cat,amount in (("operating_budget",budget),("reserve_transfer",reserve_flow),
                           ("borrowing_interest",-interest),("intraday_fee",-intraday_cost)):
            if abs(amount)>1e-10: ledger.append(dict(date=d.isoformat(),category=cat,amount_gbp=amount,cohort="",currency="GBP"))
        for e in ops:totals[e["category"]]+=e["amount_gbp"]
        for k,v in (("budget",budget),("reserve_flow",reserve_flow),("interest",interest),("intraday_fee",intraday_cost),("capital_cost",capital_cost)):
            totals[k]+=v
        daily.append(dict(date=d.isoformat(),opening_balance_gbp=opening,operating_budget_gbp=budget,
            reserve_transfer_gbp=reserve_flow,reserve_allocation_gbp=reserve,gross_debit_gbp=gross_debit,
            gross_credit_gbp=gross_credit,claim_payment_gbp=-sum(e["amount_gbp"] for e in ops if e["category"]=="claim"),
            posted_receipts_gbp=sum(e["amount_gbp"] for e in ops if e["category"]=="receipt"),
            collateral_gbp=collateral[d],collateral_flow_gbp=sum(e["amount_gbp"] for e in ops if e["category"]=="collateral"),
            interest_gbp=interest,intraday_fee_gbp=intraday_cost,capital_cost_gbp=capital_cost,
            closing_balance_gbp=balance,closing_debt_gbp=end_debt,closing_cash_gbp=max(0.,balance),
            peak_funding_need_gbp=peak,intraday_extra_draw_gbp=excess_intraday,
            line_excess_gbp=max(0.,peak-config["credit_limit_gbp"])))
        gross_history.append(gross_debit)
    cash_change=sum(e["amount_gbp"] for e in ledger)
    if abs(cash_change-balance)>1e-5:raise RuntimeError("Ledger cash does not reconcile")
    return daily,ledger,totals

def run_treasury(decision_config=None,treasury_config=None,datasets=None):
    if decision_config is not None and not isinstance(decision_config,dict):raise ValueError("decision config must be an object")
    if treasury_config is not None and not isinstance(treasury_config,dict):raise ValueError("treasury config must be an object")
    config=scenario_terms(treasury_config)
    args=dict(decision_config or {})
    allowed={"source","locations","book","payout","percentile","lookback","gbp_rate","eur_rate","usd_rate",
             "settlement_delay_days","forward_fee_bps","ticket_fee_gbp","receivable_ratio","receipt_delay_days",
             "matched_receipt_share","risk_tolerance_gbp","vol_lookback"}
    if not set(args)<=allowed:raise ValueError("Unknown decision input")
    # v0.4 strict information and common sample preserved.
    source=args.get("source","demo")
    book=validate_book(args.get("book") or build_book(args.get("locations",DEFAULT_LOCATIONS),args.get("payout",10000.)))
    locs={p["location"] for p in book}
    if datasets is None:datasets={l:load(source,l) for l in locs}
    r=run_decision(**args,datasets=datasets);fx=shared_fx({l:datasets[l] for l in locs},source)
    models={};all_start=[];all_end=[]
    for tid,label,sid,dynamic,netted,stable in TREASURY_STRATEGIES:
        events,trades,budgets=make_events(r,sid,config,stable)
        all_start.append(min(budgets))
        all_end.extend(date.fromisoformat(b["receipt_settlement"]) for w in r["rows"] for b in w["buckets"])
        # Common terminal date even when some rail/strategy has no delayed postings.
        all_end.extend([*events.keys(),*budgets.keys(),*(date.fromisoformat(t["settlement"]) for t in trades)])
        models[tid]=(events,trades,budgets)
    start=min(all_start);end=max(all_end)
    metrics=[];all_daily=[];all_events=[]
    base={m["id"]:m for m in r["metrics"]}
    for tid,label,sid,dynamic,netted,stable in TREASURY_STRATEGIES:
        daily,ledger,total=replay(*models[tid],fx,r["parameters"],config,start,end,dynamic,netted)
        m=base[sid]
        operating=-(total["claim"]+total["receipt"]+total["forward_pnl"]+total["execution_fee"])
        if abs(operating-m["total"])>1e-5:raise RuntimeError("FX decision cost does not reconcile: "+tid)
        stable_cost=-total["stablecoin_fee"]-total["stablecoin_haircut"]
        full_cost=operating+stable_cost+total["interest"]+total["intraday_fee"]+total["capital_cost"]
        m2=dict(id=tid,name=label,fx_model=sid,days=len(daily),cohorts=r["test_n"],decision_cost_gbp=operating,
            fx_sd=m["fx_sd"],fx_es95=m["fx_es95"],execution_fees_gbp=m["variable_fee"]+m["ticket_fee"],
            rail_fee_gbp=-total["stablecoin_fee"],rail_haircut_gbp=-total["stablecoin_haircut"],
            borrowing_interest_gbp=total["interest"],intraday_fee_gbp=total["intraday_fee"],
            buffer_capital_cost_gbp=total["capital_cost"],total_economic_cost_gbp=full_cost,
            operational_budget_gbp=total["budget"],final_reserve_gbp=daily[-1]["reserve_allocation_gbp"],
            average_reserve_gbp=st.mean(x["reserve_allocation_gbp"] for x in daily),
            max_reserve_gbp=max(x["reserve_allocation_gbp"] for x in daily),
            closing_cash_gbp=daily[-1]["closing_cash_gbp"],closing_debt_gbp=daily[-1]["closing_debt_gbp"],
            max_daily_debt_gbp=max(x["closing_debt_gbp"] for x in daily),
            peak_funding_need_gbp=max(x["peak_funding_need_gbp"] for x in daily),
            peak_collateral_gbp=max(x["collateral_gbp"] for x in daily),
            mean_collateral_gbp=st.mean(x["collateral_gbp"] for x in daily),
            days_with_debt=sum(x["closing_debt_gbp"]>1e-8 for x in daily),
            days_line_exceeded=sum(x["line_excess_gbp"]>1e-8 for x in daily),
            peak_line_excess_gbp=max(x["line_excess_gbp"] for x in daily),
            gross_debit_gbp=sum(x["gross_debit_gbp"] for x in daily),gross_credit_gbp=sum(x["gross_credit_gbp"] for x in daily))
        metrics.append(m2)
        all_daily.extend(dict(strategy=tid,**x) for x in daily);all_events.extend(dict(strategy=tid,**e) for e in ledger)
    for m in metrics:m["incremental_economic_cost_gbp"]=m["total_economic_cost_gbp"]-metrics[0]["total_economic_cost_gbp"]
    pairs=[("T0","T1"),("T1","T2"),("T2","T3"),("T3","T4"),("T4","T5")]
    lookup={m["id"]:m for m in metrics}
    comparisons=[]
    for a,b in pairs:
        x,y=lookup[a],lookup[b]
        comparisons.append(dict(benchmark=a,candidate=b,economic_cost_saving_gbp=x["total_economic_cost_gbp"]-y["total_economic_cost_gbp"],
            peak_funding_reduction_gbp=x["peak_funding_need_gbp"]-y["peak_funding_need_gbp"],
            line_breach_days_avoided=x["days_line_exceeded"]-y["days_line_exceeded"],
            decision_cost_saving_gbp=x["decision_cost_gbp"]-y["decision_cost_gbp"],
            borrowing_interest_saving_gbp=x["borrowing_interest_gbp"]-y["borrowing_interest_gbp"],
            intraday_fee_saving_gbp=x["intraday_fee_gbp"]-y["intraday_fee_gbp"],
            reserve_cost_saving_gbp=x["buffer_capital_cost_gbp"]-y["buffer_capital_cost_gbp"],
            rail_cost_saving_gbp=x["rail_fee_gbp"]+x["rail_haircut_gbp"]-y["rail_fee_gbp"]-y["rail_haircut_gbp"]))
    return dict(version="0.5",source=source,test_n=r["test_n"],test_start=r["test_start"],test_end=r["test_end"],
        cohort_dates=[w["start"] for w in r["rows"]],cash_start=start.isoformat(),cash_end=end.isoformat(),decision_parameters=r["parameters"],treasury_parameters=config,
        book=r["book"],provenance=r["provenance"],metrics=metrics,comparisons=comparisons,daily=all_daily,ledger=all_events,
        warnings=[
        "All treasury inputs, receipt timing, rail prices and budgets are hypothetical; real mode uses historical weather/FX only.",
        "Cash book isolated to tested cohorts, no opening legacy obligations, no observed capital or premiums. Weekly budget is external funding, not income; closing debt is cumulative and may reflect underfunding, not just rail delays.",
        "Initial reserve is callable external equity; dynamic reserve targets prior observed 90-day gross debit quantile (configurable) at origination dates. Reserve transfers change cash and external capital, with noncash annual opportunity cost; no idle cash interest.",
        "GBP cash-settled forward proxy; underlying cashflows converted at contractual FX fixing, execution charges on trade date. Receipt availability lag is weekdays only, no bank holidays.",
        "T0–T3 gross-first debit ordering is a conservative intraday bound; T4–T5 synchronous GBP cash pooling assumes all posted same-day flows available for one settlement. No legal native or derivative cross-cohort netting / trade compression.",
        "Collateral is non-netted scenario IM + one-way prior-fixing VM, held until released, never counted as final expense; no collateral remuneration, bilateral agreement, or physical forward settlement.",
        "Borrowing rate on pre-interest overnight deficit, incremental intraday draw charged separately; credit-limit breaches are reported, emergency funding still assumed available. Not a default simulation.",
        "T5 only accelerates modeled USD receipt postings after contractual maturity, not EUR or hedge P&L. Immediate parity conversion assumed except scenario fee/haircut; no actual stablecoin, wallet, blockchain transaction, compliance or counterparty integration.",
        "FX SD and ES reflect underlying D-series model excluding all liquidity and rail terms. This is a research sensitivity exercise, not optimization or commercial advice."])
